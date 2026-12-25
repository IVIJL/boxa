#!/usr/bin/env python3
"""The launcher wiring of the Git protection (ADR 0040, issue 13).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_launch   # repo root

What is load-bearing here:

  * the opt-in is a ``git-store`` target in the host policy; a converted
    checkout without one starts as before, and without a policy file the
    launcher runs no Python and no Docker call for it;
  * an opted-in Project with a missing, incomplete or foreign manifest, a
    broken layout or an unsupported platform stops the start with the reason
    and creates nothing;
  * the launcher's functions (``lib/protection.sh`` and the changed parts of
    ``docker-run.sh``) add exactly the plan's mounts, refuse a running
    Container without them without stopping it, and recreate a stopped one;
  * at start the rebase check prints the DANGER block on a terminal (real
    pty) and sends the danger notification without one;
  * in a real inner container with those mounts, the root-phase script pins
    and verifies the view, fails with the reason without the mounts, a Job
    started with ``boxa-job`` meets the same read-only ``.git/config``, and
    the launcher's report tells an image with ``boxa-review`` from one
    without.

Docker cases use the local ``golang:1.22`` image like
``test_review_gitcontainer`` and are skipped without it; nothing is built
or pulled.
"""

from __future__ import annotations

import io
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import review_support as rs  # noqa: E402
from review import gitlayout, launch  # noqa: E402
from review.paths import default_paths  # noqa: E402
from review.policy import POLICY_SCHEMA, channel_id  # noqa: E402

REPO = gs.REPO_ROOT
DOCKERFILE = os.path.join(REPO, "Dockerfile")
ENTRYPOINT = os.path.join(REPO, "scripts", "boxa-entrypoint.sh")


def write_policy(fx: gs.GitFixture, targets: list) -> None:
    fx.paths = default_paths({"HOME": fx.home})
    os.makedirs(os.path.dirname(fx.paths.policy_path), exist_ok=True)
    with open(fx.paths.policy_path, "w") as fh:
        json.dump({"schema": POLICY_SCHEMA,
                   "projects": [{"key": fx.project, "targets": targets}]}, fh)
    os.chmod(fx.paths.policy_path, 0o600)


def git_store_target(fx: gs.GitFixture) -> dict:
    return {"id": "git", "kind": "git-store", "path": fx.store,
            "effect": "Change the protected Git configuration, hooks or helpers",
            "scopes": ["project"]}


def rebase_state(fx: gs.GitFixture, line: str) -> None:
    head = fx.out("rev-parse", "HEAD")
    st = os.path.join(fx.gitdir, "rebase-merge")
    os.mkdir(st)
    for name, text in (("git-rebase-todo", line + "\n"), ("done", ""), ("onto", head),
                       ("orig-head", head), ("head-name", "refs/heads/main"),
                       ("interactive", "")):
        with open(os.path.join(st, name), "w") as fh:
            fh.write(text)


def rewrite_manifest(fx: gs.GitFixture, **changes) -> None:
    path = os.path.join(fx.store, gitlayout.MANIFEST_NAME)
    with open(path) as fh:
        doc = json.load(fh)
    doc.update(changes)
    with open(path, "w") as fh:
        json.dump(doc, fh)


class Base(unittest.TestCase):
    submodule = True

    def setUp(self):
        self.fx = gs.GitFixture(submodule=self.submodule)
        self.addCleanup(self.fx.cleanup)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.paths = default_paths({"HOME": self.fx.home})
        self.outbox = self.paths.channel_dir(channel_id(self.fx.project))

    def opt_in(self, convert: bool = True) -> None:
        if convert:
            gitlayout.convert(self.fx.project)
        write_policy(self.fx, [git_store_target(self.fx)])

    def refused(self, platform: str = "wsl2") -> str:
        with self.assertRaises(launch.Refused) as ctx:
            launch.plan(self.fx.project, platform, self.paths)
        self.assertFalse(os.path.exists(self.outbox), "a refused start created the outbox")
        return str(ctx.exception)


class Plan(Base):
    def test_without_a_policy_file_nothing_is_protected(self):
        gitlayout.convert(self.fx.project)
        self.assertEqual(launch.plan(self.fx.project, "wsl2", self.paths)["protected"], False)
        self.assertFalse(os.path.exists(self.paths.inbox_root))

    def test_the_manifest_alone_never_turns_the_protection_on(self):
        # A converted checkout, a policy, but no git-store target for it:
        # the store and its manifest are files the Container could plant.
        gitlayout.convert(self.fx.project)
        write_policy(self.fx, [])
        self.assertEqual(launch.plan(self.fx.project, "wsl2", self.paths)["protected"], False)
        self.assertFalse(os.path.exists(self.outbox))

    def test_an_opted_in_project_gets_the_layout_mounts_and_its_outbox(self):
        self.opt_in()
        result = launch.plan(self.fx.project, "wsl2", self.paths)
        self.assertTrue(result["protected"])
        layout = gitlayout.mount_plan(self.fx.project)
        expected = []
        for b in layout["binds"]:
            expected += ["-v", f"{b['path']}:{b['path']}" + (":ro" if b["readonly"] else "")]
        expected += ["-v", f"{self.outbox}:/run/boxa-review/outbox",
                     "-e", "BOXA_GIT_PROTECTION=1", "--label", "boxa.git-protection=1"]
        self.assertEqual(result["docker_args"], expected)
        # The launcher already mounts the Project itself; a second -v for it
        # would make Docker refuse the duplicate mount point.
        self.assertNotIn(f"{self.fx.project}:{self.fx.project}", result["docker_args"])
        self.assertEqual(result["required_mounts"],
                         [b["path"] for b in layout["binds"]] + ["/run/boxa-review/outbox"])
        self.assertEqual(result["required_env"], "BOXA_GIT_PROTECTION=1")
        # The review server finds the protected Containers by this label
        # (issue 14).
        self.assertEqual(result["required_label"], "boxa.git-protection=1")
        self.assertEqual(os.stat(self.outbox).st_mode & 0o777, 0o700)

    def test_a_target_without_a_converted_checkout_stops_the_start(self):
        self.opt_in(convert=False)
        msg = self.refused()
        self.assertIn("no complete Protected store", msg)
        self.assertIn("git-layout convert", msg)

    def test_an_unfinished_conversion_stops_the_start(self):
        self.opt_in()
        rewrite_manifest(self.fx, state="converting")
        self.assertIn("no complete Protected store", self.refused())

    def test_a_manifest_for_another_path_stops_the_start(self):
        self.opt_in()
        rewrite_manifest(self.fx, project="/elsewhere/proj")
        msg = self.refused()
        self.assertIn("'/elsewhere/proj'", msg)
        self.assertIn("not for the path in the policy", msg)

    def test_a_broken_layout_stops_the_start(self):
        self.opt_in()
        cfg = os.path.join(self.fx.gitdir, "config")
        os.unlink(cfg)
        with open(cfg, "w") as fh:
            fh.write("[core]\n")
        self.assertIn("is not the Boxa link", self.refused())

    def test_native_linux_and_macos_refuse_the_opt_in(self):
        self.opt_in()
        for platform, label in (("linux", "native Linux"), ("macos", "macOS"),
                                ("unknown", "unknown")):
            with self.subTest(platform=platform):
                msg = self.refused(platform)
                self.assertIn("not verified on this platform yet", msg)
                self.assertIn(label, msg)
                self.assertIn("Only WSL2 has evidence", msg)

    def test_a_project_without_the_target_starts_on_any_platform(self):
        write_policy(self.fx, [])
        for platform in ("linux", "macos"):
            self.assertFalse(launch.plan(self.fx.project, platform, self.paths)["protected"])

    def test_an_unreadable_policy_stops_the_start(self):
        self.opt_in()
        with open(self.paths.policy_path, "w") as fh:
            fh.write("{ not json")
        msg = self.refused()
        self.assertIn(self.paths.policy_path, msg)

    def test_rebase_state_does_not_block_the_start(self):
        self.opt_in()
        rebase_state(self.fx, "exec touch /nonexistent/x")
        self.assertTrue(launch.plan(self.fx.project, "wsl2", self.paths)["protected"])

    def test_cli_prints_json_or_the_reason(self):
        self.opt_in()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = launch.main(["plan", "--platform", "wsl2", self.fx.project],
                             env={"HOME": self.fx.home})
        self.assertEqual(rc, 0, err.getvalue())
        self.assertTrue(json.loads(out.getvalue())["protected"])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = launch.main(["plan", "--platform", "linux", self.fx.project],
                             env={"HOME": self.fx.home})
        self.assertEqual(rc, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("boxa: Git protection: the Git protection is not verified", err.getvalue())


_PTY_RUNNER = r"""
import sys
sys.path.insert(0, sys.argv[1])
from review.launch import main
from review.platform import Platform
class Marker(Platform):
    def warn(self, title, body, tag="", quiet=False):
        open(sys.argv[2], "a").write(title + "\n")
        return True
sys.exit(main(sys.argv[3:], platform=Marker()))
"""


class RebaseWarningAtStart(Base):
    submodule = False

    def setUp(self):
        super().setUp()
        self.opt_in()

    def test_without_a_terminal_the_danger_notification_is_sent(self):
        rebase_state(self.fx, "exec touch /tmp/AGENT-TEXT")
        rec = rs.Recorder()
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = launch.main(["rebase-warning", self.fx.project], platform=rec,
                             env={"HOME": self.fx.home}, terminal=False)
        self.assertEqual(rc, 0)
        self.assertEqual(len(rec.warnings), 1)
        title, body = rec.warnings[0]["title"], rec.warnings[0]["body"]
        self.assertEqual(title, "DANGER: do NOT continue the rebase yet")
        self.assertIn("In a terminal on this machine: boxa review show ", body)
        self.assertNotIn("AGENT-TEXT", title + body)
        self.assertIn("DANGER", err.getvalue())

    def test_nothing_without_rebase_state(self):
        rec = rs.Recorder()
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            launch.main(["rebase-warning", self.fx.project], platform=rec,
                        env={"HOME": self.fx.home}, terminal=False)
        self.assertEqual(rec.warnings, [])
        self.assertEqual(out.getvalue(), "")

    def test_on_a_terminal_the_danger_block_comes_first_and_nothing_is_sent(self):
        rebase_state(self.fx, "exec echo this-would-run")
        marker = os.path.join(self.fx.tmp, "warned")
        master, slave = pty.openpty()
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", _PTY_RUNNER, gs.SCRIPTS, marker, "rebase-warning",
             self.fx.project],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
            env={"PATH": os.environ["PATH"], "HOME": self.fx.home, "LC_ALL": "C",
                 "GIT_CONFIG_NOSYSTEM": "1"})
        os.close(slave)
        chunks = []
        while True:
            ready, _, _ = select.select([master], [], [], 30)
            if not ready:
                break
            try:
                data = os.read(master, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        os.close(master)
        self.assertEqual(proc.wait(timeout=30), 0)
        text = b"".join(chunks).decode("utf-8", "replace")
        first = text.strip().splitlines()[0]
        self.assertIn("\x1b[1;31m", first, "the block is not red on a terminal")
        self.assertIn("!!! DANGER", text)
        self.assertIn("exec echo this-would-run", text)
        self.assertIn("The Container starts anyway", text)
        self.assertFalse(os.path.exists(marker), "a terminal start also sent a notification")


# --- the launcher's bash functions ------------------------------------------------------

def extract_function(name: str) -> str:
    """One function of docker-run.sh, as tests/shared-config.sh extracts it."""
    with open(os.path.join(REPO, "docker-run.sh")) as fh:
        lines = fh.read().splitlines()
    start = lines.index(f"{name}() {{")
    end = lines.index("}", start)
    return "\n".join(lines[start:end + 1]) + "\n"


_BASH_PRELUDE = r"""
set -u
BOXA_DIR="$REPO"
source "$REPO/lib/host-platform.sh"
source "$REPO/lib/protection.sh"
log() { printf '%s\n' "$*" >> "$LOG"; }
docker() {
    log "docker $*"
    case "$1" in
        inspect)
            case "$*" in
                *".Mounts"*) cat "$MOUNTS_FILE" ;;
                *".Config.Env"*) cat "$ENV_FILE" ;;
                *".Config.Labels"*) cat "$LABELS_FILE" ;;
            esac
            ;;
        exec)
            case "$*" in
                *boxa-review*) return "${EXEC_RC:-0}" ;;
            esac
            ;;
    esac
    return 0
}
"""


class LauncherFunctions(Base):
    """``lib/protection.sh`` and the changed functions of ``docker-run.sh``
    with a recording ``docker`` and the real Python plan."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.fx.tmp, "calls.log")
        self.mounts_file = os.path.join(self.fx.tmp, "mounts")
        self.env_file = os.path.join(self.fx.tmp, "env")
        self.labels_file = os.path.join(self.fx.tmp, "labels")
        self.set_container(mounts=[self.fx.project], env=[])
        # Python processes (the review server life cycle) meet a stand-in
        # `docker` on PATH; the bash `docker` function shadows it for bash.
        self.fake = rs.fake_docker(self.fx.tmp)
        self.addCleanup(rs.stop_review_servers, self.fx.home)

    def set_container(self, mounts: list, env: list, labels: tuple = ()) -> None:
        with open(self.mounts_file, "w") as fh:
            fh.write("".join(m + "\n" for m in mounts))
        with open(self.env_file, "w") as fh:
            fh.write("".join(e + "\n" for e in env))
        with open(self.labels_file, "w") as fh:
            fh.write("".join(item + "\n" for item in labels))

    def bash_env(self, exec_rc: int = 0) -> dict:
        return {**self.fake, "HOME": self.fx.home, "LC_ALL": "C",
                "GIT_CONFIG_NOSYSTEM": "1", "REPO": REPO, "LOG": self.log,
                "MOUNTS_FILE": self.mounts_file, "ENV_FILE": self.env_file,
                "LABELS_FILE": self.labels_file,
                "EXEC_RC": str(exec_rc), "LAUNCH_RUNNER": _PTY_RUNNER,
                "WARN_LOG": os.path.join(self.fx.tmp, "warned")}

    def bash(self, script: str, exec_rc: int = 0, python_guard: bool = False,
             record_warnings: bool = False) -> tuple:
        if os.path.exists(self.log):
            os.unlink(self.log)
        prelude = _BASH_PRELUDE
        if python_guard:
            # Any Python run at all is recorded: without a policy file the
            # launcher must not start one.
            prelude += 'python3() { log "python3 $*"; return 99; }\n'
        if record_warnings:
            # The real launch module with a platform that records the danger
            # notification: on a WSL host the real one would show a toast.
            prelude += ('protection::review_py() { python3 -I -c "$LAUNCH_RUNNER" '
                        '"$BOXA_DIR/scripts" "$WARN_LOG" "$@"; }\n')
        env = self.bash_env(exec_rc)
        proc = subprocess.run(["bash", "-c", prelude + script], env=env, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)
        calls = []
        if os.path.exists(self.log):
            with open(self.log) as fh:
                calls = fh.read().splitlines()
        return proc, calls

    def full_container(self) -> dict:
        result = launch.plan(self.fx.project, "wsl2", self.paths)
        self.set_container(mounts=[self.fx.project] + result["required_mounts"],
                           env=["PATH=/usr/bin", result["required_env"]],
                           labels=("com.example=1", result["required_label"]))
        return result

    def test_without_a_policy_file_the_launcher_is_unchanged(self):
        gitlayout.convert(self.fx.project)  # a planted store changes nothing
        proc, calls = self.bash(f"""
            DOCKER_ARGS=(-v "{self.fx.project}:{self.fx.project}")
            protection::plan "{self.fx.project}" || exit 10
            protection::append_docker_args
            protection::container_complete boxa-proj || exit 11
            protection::refuse_unprotected_running boxa-proj "{self.fx.project}" || exit 12
            protection::after_start boxa-proj "{self.fx.project}" || exit 13
            protection::ensure_server
            printf '%s\\n' "${{DOCKER_ARGS[@]}}"
        """, python_guard=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["-v", f"{self.fx.project}:{self.fx.project}"])
        self.assertEqual(calls, [], "no Python and no Docker call without a policy file")
        self.assertFalse(os.path.exists(self.fake["FAKE_DOCKER_LOG"]))
        self.assertEqual(rs.review_servers(self.fx.home), [])
        self.assertEqual(proc.stderr, "")

    def test_the_plan_mounts_are_added_in_one_place(self):
        self.opt_in()
        expected = launch.plan(self.fx.project, "wsl2", self.paths)["docker_args"]
        proc, _ = self.bash(f"""
            DOCKER_ARGS=(--user 0)
            protection::plan "{self.fx.project}" || exit 10
            protection::append_docker_args
            printf '%s\\0' "${{DOCKER_ARGS[@]}}"
        """)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.split("\0")[:-1], ["--user", "0"] + expected)
        with open(os.path.join(REPO, "docker-run.sh")) as fh:
            source = fh.read()
        self.assertEqual(source.count("protection::append_docker_args"), 1)
        self.assertNotIn("PROTECTION_DOCKER_ARGS", source)

    def test_the_create_path_wires_the_plan_the_mounts_and_the_report(self):
        """The top-level create flow of docker-run.sh cannot run here (it
        needs the image and the shared infrastructure); its wiring is
        checked in source order instead."""
        with open(os.path.join(REPO, "docker-run.sh")) as fh:
            src = fh.read()
        flow = src[src.index("# --- Auto mode: create or attach"):]
        order = [
            'CONTAINER_NAME="$BOXA_CONTAINER_NAME"',
            'protection::plan "$PROJECT_PATH" || exit 1',
            'if docker ps --filter "name=^${CONTAINER_NAME}$"',
            'DOCKER_ARGS+=(-v "$PROJECT_PATH:$PROJECT_PATH")',
            "protection::append_docker_args",
            'docker run -d --name "$CONTAINER_NAME"',
            'if ! wait_for_boxa_ready "$CONTAINER_NAME"; then',
            'protection::after_start "$CONTAINER_NAME" "$PROJECT_PATH" || exit 1',
            'if [ "$MODE" = t3-start ]; then exit 0; fi',
        ]
        positions = [flow.index(needle) for needle in order]
        self.assertEqual(positions, sorted(positions))
        ide = extract_function("attach_ide")
        self.assertIn('protection::refuse_unprotected_running "$container" "$hostpath" || exit 1\n'
                      '    protection::ensure_server\n', ide)

    def test_a_refused_opt_in_stops_before_anything_starts(self):
        self.opt_in()
        proc, calls = self.bash(f"""
            host_platform::detect() {{ echo linux; }}
            DOCKER_ARGS=()
            protection::plan "{self.fx.project}" && exit 0
            echo "refused"
            protection::append_docker_args
            echo "args=${{#DOCKER_ARGS[@]}}"
        """)
        self.assertIn("refused", proc.stdout)
        self.assertIn("args=0", proc.stdout)
        self.assertIn("not verified on this platform yet (native Linux)", proc.stderr)
        self.assertIn("nothing was started or attached", proc.stderr)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.outbox))

    def test_a_running_container_without_the_mounts_is_refused_not_stopped(self):
        self.opt_in()
        proc, calls = self.bash(f"""
            protection::refuse_unprotected_running boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertIn("rc=1", proc.stdout)
        self.assertIn("running without the Git protection", proc.stderr)
        self.assertIn("boxa stop proj", proc.stderr)
        verbs = {c.split()[1] for c in calls if c.startswith("docker ")}
        self.assertEqual(verbs, {"inspect"}, f"only inspected, got {calls}")

    def test_a_running_container_with_the_mounts_is_attached(self):
        self.opt_in()
        self.full_container()
        proc, _ = self.bash(f"""
            protection::refuse_unprotected_running boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        # Without the marker the root phase would not pin: still incomplete.
        result = launch.plan(self.fx.project, "wsl2", self.paths)
        self.set_container(mounts=[self.fx.project] + result["required_mounts"], env=[],
                           labels=(result["required_label"],))
        proc, _ = self.bash(f"""
            protection::refuse_unprotected_running boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertIn("rc=1", proc.stdout)
        # Without the label the review server would not see it and could
        # end while it runs (issue 14): incomplete as well.
        self.set_container(mounts=[self.fx.project] + result["required_mounts"],
                           env=[result["required_env"]], labels=("boxa.git-protection=0",))
        proc, _ = self.bash(f"""
            protection::refuse_unprotected_running boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertIn("rc=1", proc.stdout)

    def test_t3_attach_is_refused_too(self):
        self.opt_in()
        proc, _ = self.bash(extract_function("attach_to_container") + f"""
            MODE=t3-start
            attach_to_container boxa-proj "{self.fx.project}"
        """)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("boxa stop proj", proc.stderr)

    def test_t3_attach_without_a_policy_file_is_unchanged(self):
        proc, calls = self.bash(extract_function("attach_to_container") + f"""
            MODE=t3-start
            attach_to_container boxa-proj "{self.fx.project}"
        """, python_guard=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [])

    def restart(self, exec_rc: int = 0) -> tuple:
        stubs = """
            SHARED_CONFIG_CONTAINER_DIR=/etc/boxa-shared/config
            _boxa::container_project_path() { log "project-path"; }
            _boxa::mkcert_root_ca() { return 1; }
            _boxa::remove_container_after_oom_sweep() { log "remove $1"; }
            write_dns_upstream_file() { :; }
            refresh_mac_claude_bin_volume() { :; }
            _boxa::converge_container_resources() { :; }
            wait_for_boxa_ready() { log "ready $1"; }
            _boxa::record_project() { log "record $1"; }
            reevaluate_pending_mcp() { :; }
            warn_if_dns_broken() { :; }
            apply_port_routes() { :; }
            start_boxa_connections() { :; }
        """
        with open(self.mounts_file, "a") as fh:
            fh.write("/etc/boxa-shared/config\n")
        return self.bash(stubs + extract_function("restart_exited_container") + f"""
            restart_exited_container boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """, exec_rc=exec_rc)

    def test_a_stopped_container_without_the_mounts_is_recreated(self):
        self.opt_in()
        proc, calls = self.restart()
        self.assertIn("Recreating container to add the Git protection mounts (ADR 0040)...",
                      proc.stdout)
        self.assertIn("rc=1", proc.stdout)
        self.assertIn("remove boxa-proj", calls)
        self.assertFalse([c for c in calls if c.startswith("docker start")])

    def test_a_stopped_container_with_the_mounts_restarts_and_reports(self):
        self.opt_in()
        self.full_container()
        proc, calls = self.restart()
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertIn("docker start boxa-proj", calls)
        self.assertNotIn("remove boxa-proj", calls)
        probe = [c for c in calls if "boxa-review git status" in c]
        self.assertEqual(len(probe), 1, calls)
        self.assertIn(f"-u node -w {self.fx.project} boxa-proj", probe[0])
        self.assertLess(calls.index("ready boxa-proj"), calls.index(probe[0]))

    def test_a_stopped_container_of_a_project_without_the_opt_in_is_unchanged(self):
        proc, calls = self.restart()
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertNotIn("Recreating", proc.stdout)
        self.assertFalse([c for c in calls if "boxa-review" in c])

    def test_after_start_reports_old_images_and_broken_views(self):
        self.opt_in()
        self.full_container()
        script = f"""
            protection::after_start boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """
        proc, _ = self.bash(script, exec_rc=127)
        self.assertIn("rc=0", proc.stdout, "an out-of-date image still starts")
        self.assertIn("The Git protection is NOT in effect in boxa-proj: its image has no "
                      "boxa-review", proc.stderr)
        proc, _ = self.bash(script, exec_rc=1)
        self.assertIn("rc=1", proc.stdout)
        self.assertIn("NOT in effect for the agent", proc.stderr)
        self.assertIn("boxa stop proj", proc.stderr)
        proc, _ = self.bash(script, exec_rc=0)
        self.assertIn("rc=0", proc.stdout)
        self.assertEqual(proc.stderr, "")

    def test_after_start_runs_the_rebase_check_without_blocking(self):
        self.opt_in()
        self.full_container()
        rebase_state(self.fx, "exec echo AGENT-TEXT")
        proc, _ = self.bash(f"""
            protection::after_start boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """, record_warnings=True)
        self.assertIn("rc=0", proc.stdout)
        # No terminal here (T3): the warning goes to the log and to the
        # desktop notification.
        self.assertIn("boxa: DANGER: the rebase state", proc.stderr)
        self.assertNotIn("AGENT-TEXT", proc.stderr)
        with open(os.path.join(self.fx.tmp, "warned")) as fh:
            self.assertEqual(fh.read(), "DANGER: do NOT continue the rebase yet\n")

    # --- the review server life cycle (issue 14) -----------------------------------

    def server(self) -> dict:
        from review.lifecycle import running_server
        from review.store import Store
        return running_server(Store(self.paths))

    def test_the_first_protected_container_starts_the_server_from_a_terminal(self):
        """`boxa` on a terminal: the server is started detached and lives
        on after the launcher and its terminal are gone; it ends by itself
        with the last protected Container."""
        self.opt_in()
        self.full_container()
        rs.set_protected(self.fake, ["c0ffee"])
        script = _BASH_PRELUDE + f"""
            protection::after_start boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """
        env = self.bash_env()
        pid, fd = pty.fork()
        if pid == 0:  # pragma: no cover - child
            os.execve("/bin/bash", ["bash", "-c", script], env)
        chunks = []
        while True:
            ready, _, _ = select.select([fd], [], [], 60)
            if not ready:
                break
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        os.waitpid(pid, 0)
        os.close(fd)  # the terminal is gone
        text = b"".join(chunks).decode(errors="replace")
        self.assertIn("rc=0", text)
        self.assertIn("boxa: Review server started on http://127.0.0.1:", text)
        info = self.server()
        self.assertIsNotNone(info)
        time.sleep(1.0)
        self.assertEqual(rs.review_servers(self.fx.home), [info["pid"]],
                         "the server did not outlive the launcher and its terminal")
        rs.set_protected(self.fake, [])
        deadline = time.monotonic() + 20
        while rs.review_servers(self.fx.home) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(rs.review_servers(self.fx.home), [],
                         "the server did not end with the last protected Container")

    def test_a_t3_start_without_a_terminal_returns_while_the_server_runs(self):
        """T3 reads the launcher's output from pipes: the server must not keep
        them open, or T3 would wait for it."""
        self.opt_in()
        self.full_container()
        rs.set_protected(self.fake, ["c0ffee"])
        started = time.monotonic()
        proc, _ = self.bash(f"""
            MODE=t3-start
            protection::after_start boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertIn("boxa: Review server started", proc.stdout)
        info = self.server()
        self.assertEqual(rs.review_servers(self.fx.home), [info["pid"]])
        # The next start finds it running: silent, still one server.
        proc, _ = self.bash(f"""
            protection::after_start boxa-proj "{self.fx.project}"
        """)
        self.assertNotIn("Review server", proc.stdout + proc.stderr)
        self.assertEqual(rs.review_servers(self.fx.home), [info["pid"]])

    def test_an_attach_or_start_of_any_project_brings_a_missing_server_back(self):
        """A protected Container runs, the server is gone (crash, WSL
        restart): attaching to any Project, protected or not, starts it."""
        self.opt_in()
        other = os.path.join(self.fx.tmp, "unprotected")
        os.mkdir(other)
        rs.set_protected(self.fake, ["c0ffee"])
        proc, _ = self.bash(extract_function("attach_to_container") + f"""
            MODE=t3-start
            attach_to_container boxa-unprotected "{other}"
        """)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("boxa: Review server started", proc.stdout)
        first = self.server()
        os.kill(first["pid"], signal.SIGKILL)
        deadline = time.monotonic() + 10
        while self.server() is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        proc, _ = self.bash(f"""
            protection::after_start boxa-unprotected "{other}"
            echo "rc=$?"
        """)
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertIn("boxa: Review server started", proc.stdout)
        self.assertNotEqual(self.server()["pid"], first["pid"])
        self.assertEqual(len(rs.review_servers(self.fx.home)), 1)

    def test_no_server_without_a_running_protected_container(self):
        self.opt_in()
        proc, _ = self.bash("""
            protection::ensure_server
            echo "rc=$?"
        """)
        self.assertIn("rc=0", proc.stdout)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(rs.review_servers(self.fx.home), [])
        with open(self.fake["FAKE_DOCKER_LOG"]) as fh:
            self.assertEqual(fh.read(), "docker ps -q --filter label=boxa.git-protection=1\n")

    def test_a_failed_server_start_does_not_block_the_container_start(self):
        self.opt_in()
        self.full_container()
        rs.set_protected(self.fake, ["c0ffee"])
        # A state directory the server refuses (a symlink).
        real = os.path.join(self.fx.tmp, "elsewhere")
        os.makedirs(real)
        os.makedirs(os.path.dirname(self.paths.state_dir), exist_ok=True)
        os.symlink(real, self.paths.state_dir)
        proc, calls = self.bash(f"""
            protection::after_start boxa-proj "{self.fx.project}"
            echo "rc=$?"
        """)
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertIn("boxa: WARNING: the review server did not start (", proc.stderr)
        self.assertIn("Proposed changes and rebase warnings are NOT delivered until it runs. "
                      "Start it by hand: boxa review serve", proc.stderr)
        self.assertTrue([c for c in calls if "boxa-review git status" in c],
                        "the start did not go on after the failed server start")
        self.assertEqual(rs.review_servers(self.fx.home), [])
        # Even a failing helper process does not stop an attach under the
        # launcher's `set -e`.
        proc, _ = self.bash(extract_function("attach_to_container") + f"""
            set -e
            eval "orig_$(declare -f protection::review_py)"
            protection::review_py() {{
                [ "$1" = ensure-server ] && return 7
                orig_protection::review_py "$@"
            }}
            MODE=t3-start
            attach_to_container boxa-proj "{self.fx.project}"
            echo "not reached: t3-start exits 0"
        """)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class EntrypointAndImage(unittest.TestCase):
    """The root-phase call in the entrypoint and what the image ships."""

    def entrypoint_block(self) -> str:
        with open(ENTRYPOINT) as fh:
            text = fh.read()
        m = re.search(r'\n(    if \[ "\$\{BOXA_GIT_PROTECTION:-\}" = 1 \]; then\n.*?\n    fi)\n',
                      text, re.S)
        self.assertIsNotNone(m, "the entrypoint has no Git protection block")
        return m.group(1)

    def run_block(self, marker: str, stub_rc: int) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            stub = os.path.join(tmp, "stub")
            calls = os.path.join(tmp, "calls")
            with open(stub, "w") as fh:
                fh.write(f"#!/bin/sh\necho called >> {calls}\nexit {stub_rc}\n")
            os.chmod(stub, 0o755)
            block = self.entrypoint_block().replace("/usr/local/bin/boxa-git-protection", stub)
            proc = subprocess.run(["bash", "-c", "set -euo pipefail\n" + block + "\necho continued"],
                                  env={"PATH": "/usr/bin:/bin", "BOXA_GIT_PROTECTION": marker,
                                       "BOXA_PROJECT_HOST_PATH": "/p"},
                                  capture_output=True, text=True, timeout=30)
            proc.called = os.path.exists(calls)
        return proc

    def test_the_root_phase_pins_only_on_the_launchers_marker_and_stops_on_failure(self):
        proc = self.run_block("", 0)
        self.assertEqual((proc.returncode, proc.called), (0, False))
        proc = self.run_block("1", 0)
        self.assertEqual((proc.returncode, proc.called), (0, True))
        self.assertIn("continued", proc.stdout)
        proc = self.run_block("1", 1)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("continued", proc.stdout)
        self.assertIn("could not be set up, so the Container stops", proc.stderr)

    def test_the_root_phase_pins_before_the_mcp_broker_namespace(self):
        with open(ENTRYPOINT) as fh:
            text = fh.read()
        self.assertLess(text.index("boxa-git-protection"), text.index("unshare --mount"))
        self.assertLess(text.index("boxa-git-protection"), text.index("exec setpriv"))

    def test_the_image_ships_review_and_its_commands(self):
        copies = image_copies()
        self.assertEqual(copies.get("scripts/review/"), "/usr/local/share/boxa/review/")
        self.assertEqual(copies.get("scripts/review-submit.sh"), "/usr/local/bin/boxa-review")
        self.assertEqual(copies.get("scripts/git-protection.sh"),
                         "/usr/local/bin/boxa-git-protection")
        with open(DOCKERFILE) as fh:
            text = fh.read()
        chmod = text[text.index("RUN chmod +x /usr/local/bin/init-firewall.sh"):]
        chmod = chmod[:chmod.index("\n\n")]
        for exe in ("/usr/local/bin/boxa-review", "/usr/local/bin/boxa-git-protection"):
            self.assertIn(exe, chmod)


def image_copies() -> dict:
    """``COPY src dest`` lines of the Dockerfile, source -> destination."""
    out = {}
    with open(DOCKERFILE) as fh:
        for line in fh:
            parts = line.split()
            if len(parts) == 3 and parts[0] == "COPY":
                out[parts[1]] = parts[2]
    return out


# --- a real inner container ----------------------------------------------------------

@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
class RealContainer(unittest.TestCase):
    """The launcher's mounts in a real inner container. The root phase is a
    privileged ``docker exec`` of the real root-phase script, as in
    ``test_review_gitcontainer``; the agent is the engine's uid 0 without
    ``CAP_SYS_ADMIN``."""

    def setUp(self):
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.fx = gs.GitFixture()
        self.addCleanup(self.fx.cleanup)
        # after_start against a real labelled container starts a real review
        # server (issue 14); it must not outlive the fixture.
        self.addCleanup(rs.stop_review_servers, self.fx.home)
        gitlayout.convert(self.fx.project)
        self.fx.start_review()
        self.plan = launch.plan(self.fx.project, "wsl2", self.fx.paths)
        self.assertTrue(self.plan["protected"])

    def container(self, args: list, image_layout: bool = False) -> gs.Container:
        # The plan mounts the outbox itself; the helper's own outbox mount
        # would be a duplicate mount point.
        outbox, self.fx.outbox = self.fx.outbox, None
        extra = []
        if image_layout:
            # The files the Dockerfile COPYs, mounted at its destinations.
            for src, dest in image_copies().items():
                if src in ("scripts/review/", "scripts/review-submit.sh",
                           "scripts/git-protection.sh"):
                    extra += ["-v", f"{os.path.join(REPO, src.rstrip('/'))}:{dest.rstrip('/')}:ro"]
        try:
            c = gs.Container(self.fx, ["-v", f"{self.fx.project}:{self.fx.project}"] + args + extra,
                             f"issue13-{os.getpid()}")
        finally:
            self.fx.outbox = outbox
        self.addCleanup(c.close)
        return c

    def root_phase(self, c: gs.Container, script: str = "/opt/boxa-scripts/git-protection.sh"):
        return c.sh(script, privileged=True, env={"BOXA_PROJECT_HOST_PATH": self.fx.project})

    def test_the_root_phase_pins_and_the_agent_and_a_job_meet_the_same_protection(self):
        c = self.container(self.plan["docker_args"])
        proc = self.root_phase(c)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Git protection is in effect for this view", proc.stdout)
        self.assertEqual(c.sh("printf %s \"$BOXA_GIT_PROTECTION\"").stdout, "1")
        self.assertEqual(c.sh("test -d /run/boxa-review/outbox").returncode, 0)
        status = c.sh(f"cd {gs.sq(self.fx.project)} && /opt/boxa-scripts/review-submit.sh git status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("Git protection: in effect", status.stdout)
        before = gitlayout.check(self.fx.project, self.fx.home)
        self.assertEqual(before["errors"], [])
        with open(os.path.join(self.fx.store, "config"), "rb") as fh:
            config = fh.read()
        direct = c.sh(f"cd {gs.sq(self.fx.project)} && git config core.fsmonitor 'touch /x'")
        self.assertNotEqual(direct.returncode, 0)
        self.assertIn("Read-only file system", direct.stderr)
        job_env = ("BOXA_JOB_PROJECT_KEY=/fixture XDG_STATE_HOME=/tmp/job-state "
                   "BOXA_JOB_RUN_ID_PATH=/tmp/run-id")
        job = c.sh(f"echo run-1 > /tmp/run-id && cd {gs.sq(self.fx.project)} && "
                   f"id=$(env {job_env} /opt/boxa-scripts/job.sh start --json --key cfg -- "
                   "git config core.fsmonitor 'touch /x' | python3 -c "
                   "'import json,sys; print(json.load(sys.stdin)[\"jobId\"])') && "
                   f"env {job_env} /opt/boxa-scripts/job.sh wait --json \"$id\" >/dev/null && "
                   f"env {job_env} /opt/boxa-scripts/job.sh result --json \"$id\" > /tmp/r.json && "
                   "cat /tmp/r.json && echo && "
                   "python3 -c 'import json; print(open(json.load(open(\"/tmp/r.json\"))"
                   "[\"paths\"][\"stderr\"]).read())'")
        self.assertEqual(job.returncode, 0, job.stdout + job.stderr)
        result = json.loads(job.stdout.splitlines()[0])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["exitCode"], direct.returncode)
        self.assertIn("Read-only file system", job.stdout)
        with open(os.path.join(self.fx.store, "config"), "rb") as fh:
            self.assertEqual(fh.read(), config, "the protected configuration changed")

    def test_the_root_phase_fails_with_the_reason_without_the_layout_mounts(self):
        c = self.container(["-e", "BOXA_GIT_PROTECTION=1"])
        proc = self.root_phase(c)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("NOT in effect", proc.stderr)
        self.assertIn(".git is not a mount point", proc.stderr)

    def test_the_root_phase_fails_when_the_store_is_writable(self):
        args = [a[:-3] if a.endswith(f"{self.fx.store}:ro") else a
                for a in self.plan["docker_args"]]
        self.assertNotEqual(args, self.plan["docker_args"])
        c = self.container(args)
        proc = self.root_phase(c)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is not mounted read-only", proc.stderr)

    def launcher_report(self, c: gs.Container) -> subprocess.CompletedProcess:
        """``protection::after_start`` against the real container. Only
        ``-u node`` is dropped: the fixture image has no such user, and here
        the agent is the engine's uid 0."""
        script = _BASH_PRELUDE.replace('docker() {', 'unused_docker() {') + f"""
            docker() {{
                if [ "$1" = exec ]; then
                    shift
                    [ "$1" = -u ] && shift 2
                    command docker exec "$@"
                else
                    command docker "$@"
                fi
            }}
            protection::after_start {c.name} "{self.fx.project}"
            echo "rc=$?"
        """
        env = {"PATH": os.environ["PATH"], "HOME": self.fx.home, "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "REPO": REPO, "LOG": os.devnull}
        env.update({k: os.environ[k] for k in ("DOCKER_HOST", "XDG_RUNTIME_DIR")
                    if k in os.environ})
        return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True,
                              timeout=120, stdin=subprocess.DEVNULL)

    def test_an_image_without_boxa_review_starts_and_reports_no_protection(self):
        c = self.container(self.plan["docker_args"])
        proc = self.launcher_report(c)
        self.assertIn("rc=0", proc.stdout, proc.stderr)
        self.assertIn("NOT in effect in", proc.stderr)
        self.assertIn("its image has no boxa-review", proc.stderr)

    def test_the_image_layout_pins_and_the_launcher_reports_it(self):
        c = self.container(self.plan["docker_args"], image_layout=True)
        proc = self.root_phase(c, "/usr/local/bin/boxa-git-protection")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = self.launcher_report(c)
        self.assertIn("rc=0", report.stdout, report.stderr)
        self.assertIn("boxa: Git protection: in effect (Git inside the attached Container).",
                      report.stdout)


if __name__ == "__main__":
    unittest.main()
