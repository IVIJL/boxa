"""Real-PTY coverage of `boxa stop <project> --force`, the emergency stop.

The stand-in `docker` prints what the inspect template of docker-run.sh should
give. So this proves the decisions of the CLI, not the template and not Docker.
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import signal
import sys
import tempfile
import time
import unittest
from collections.abc import Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from boxa_pty_support import ROOT, BoxaPtyTestCase  # noqa: E402

# Logs every call. $FORCE_FAKE/objects/<full ID> is what a query prints about
# that Container. A file $FORCE_FAKE/inspect-<n> is sourced before the n-th query
# answers, and $FORCE_FAKE/stop is sourced in place of a stop that works.
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$BOXA_PTY_DOCKER_LOG"
cd "$FORCE_FAKE" || exit 9
target="${@: -1}"
set_state() { sed -i "s/^state .*/state $1/" "objects/$target"; }
case "$1" in
    inspect)
        count=$(grep -c '^inspect ' "$BOXA_PTY_DOCKER_LOG")
        [ ! -f "inspect-$count" ] || . "./inspect-$count"
        for file in objects/*; do
            if [ "$file" = "objects/$target" ] || grep -qx "name /$target" "$file"; then
                cat "$file"
                echo
                exit 0
            fi
        done
        echo "Error: No such container: $target" >&2
        exit 1 ;;
    stop)
        if [ -f stop ]; then . ./stop; else set_state exited; echo "$target"; fi ;;
esac
exit 0
"""

# Stands in for `stat` of the Project path and its mount. $FORCE_FAKE/stat is
# sourced instead of the answer that both are the same directory.
STAT = r"""#!/bin/bash
[ "$1 $2" = "-c %f %d %i" ] || exec /usr/bin/stat "$@"
printf '%s\n' "$*" >> "$FORCE_FAKE/stat.log"
[ ! -f "$FORCE_FAKE/stat" ] || . "$FORCE_FAKE/stat"
printf '41ed 2096 77\n41ed 2096 77\n'
"""

# A `uname` that is slow once $FORCE_FAKE/slow exists and Docker was asked, so in
# the check of the platform and not in the start of the CLI.
UNAME_DELAY = 2.8
UNAME = f"""#!/bin/bash
[ ! -f "$FORCE_FAKE/slow" ] || [ ! -f "$BOXA_PTY_DOCKER_LOG" ] || sleep {UNAME_DELAY}
exec /usr/bin/uname "$@"
"""

ID = "a1" * 32
NEW_ID = "b2" * 32
OTHER_ID = "c3" * 32
STARTED = "2026-12-28T10:00:00.123456789Z"
LATER = "2026-12-28T11:00:00.5Z"
PATH = "/home/u/app"
IDENTITY = "/etc/boxa/identity.json"

# How Docker Desktop in WSL2 names the source of a Project path (host trial H5).
DATA = "boxa-app-docker:/home/node/.local/share/docker"
SHARED = "wsl/docker-desktop-bind-mounts"
HEX = "0f" * 32
SOURCE = f"/run/desktop/mnt/host/{SHARED}/Ubuntu-24.04/{HEX}"
NOT_SAME_PATH = "the Project path is not mounted at the same path"
# Other lines of a mount table in WSL2. 9p does not escape the spaces in its
# options, as in the mount that Docker Desktop makes of its folder in Windows.
MOUNTS = r"""60 1 8:48 / / rw,relatime shared:1 - ext4 /dev/sdd rw,discard
61 60 0:52 / /mnt/wsl rw,relatime shared:2 - tmpfs none rw
62 60 0:70 / /mnt/c rw,noatime - 9p C:\134 rw,aname=drvfs
63 61 0:4 net:[4026532201] /run/my\040ns rw shared:9 - nsfs nsfs rw
64 60 0:71 / /Docker/host rw - 9p C:\134Program\040Files rw,aname=drvfs;path=C:\Program Files\Docker;mmap
"""

BY_NAME = "inspect boxa-app"
BY_ID = f"inspect {ID}"
STOP = f"stop -t 10 {ID}"

CHECK = "  Check: docker inspect --type container -f '{{.State.Status}}' "
INTRO = "Emergency stop of the Project app\n"
SENDING = "Sending one docker stop"
SUCCESS = "Stopped by force: boxa-app. The Container and all volumes were kept.\n"
PROMPT = (
    "Type the name of the Project (app) to stop it by force. Anything else cancels: "
)
PROMPT_START = b"Type the name of the Project"
CANCELLED = "Cancelled. No stop was sent.\n"
# What only the picker or the ordinary stop prints.
ORDINARY = ("q) Cancel", "Nothing is stopped before you choose", "Stopping container")

SILENT = "exec sleep 30\n"
HANGS = f"echo hanging >&2; {SILENT}"
FAILS = "echo 'Error response from daemon: boom' >&2; exit 1\n"

# Limits for the cases that wait for real, in ms.
SHORT = {
    "BOXA_DOCKER_QUERY_LIMIT_MS": 900,
    "BOXA_BOUNDED_GRACE_MS": 200,
    "BOXA_STOP_FORCE_LIMIT_MS": 900,
}
TIGHT = {**SHORT, "BOXA_DOCKER_QUERY_LIMIT_MS": 1200, "BOXA_STOP_FORCE_TOTAL_MS": 1600}


def answer(
    ident: str = ID,
    name: str = "/boxa-app",
    started: str = STARTED,
    state: str = "running",
    hostname: str = "app",
    env: tuple[str, ...] = (
        "BOXA_PROJECT_NAME=app",
        f"BOXA_PROJECT_HOST_PATH={PATH}",
    ),
    binds: tuple[str, ...] = (
        "boxa-app-history:/home/node/.local/share/atuin",
        "boxa-app-docker:/home/node/.local/share/docker",
        "/home/u/.gitconfig:/home/node/.gitconfig-host:ro",
        f"{PATH}:{PATH}",
    ),
    auto: tuple[str, ...] = ("auto false",),
) -> str:
    def text(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    return "\n".join(
        [
            f"id {ident}",
            f"name {name}",
            f"started {started}",
            f"state {state}",
            f"hostname {text(hostname)}",
            *(f"env {text(value)}" for value in env),
            *(f"bind {text(value)}" for value in binds),
            *auto,
            "end\n",
        ]
    )


def translated(
    path: str = PATH, source: str = SOURCE, binds: tuple[str, ...] | None = None
) -> str:
    """The answer of Docker Desktop in WSL2 for the Project app."""
    return answer(
        env=(f"BOXA_PROJECT_HOST_PATH={path}", "BOXA_PROJECT_NAME=app"),
        binds=(f"{source}:{path}", DATA) if binds is None else binds,
    )


def answer_of(project: str, path: str, ident: str = ID, state: str = "running") -> str:
    """The answer for the Container of <project> with the Project path <path>."""
    return answer(
        ident=ident,
        name=f"/boxa-{project}",
        state=state,
        hostname=project,
        env=(f"BOXA_PROJECT_NAME={project}", f"BOXA_PROJECT_HOST_PATH={path}"),
        binds=(f"boxa-{project}-docker:/home/node/.local/share/docker", f"{path}:{path}"),
    )


class StopForcePtyTest(BoxaPtyTestCase):
    docker = DOCKER

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.copies = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.copies.cleanup)
        cls.cli = cls._copy("real", {})
        cls.short = cls._copy("short", SHORT)
        cls.tight = cls._copy("tight", TIGHT)
        cls.identity = os.path.join(cls.copies.name, "identity.json")
        cls.boxed = cls._copy(
            "boxed", {}, {"docker-run.sh": {IDENTITY: cls.identity}}
        )
        # What the check of a translated Project path reads. The paths are
        # literals too, no variable can redirect the check.
        cls.host = os.path.join(cls.copies.name, "host")
        cls.alias = f"{cls.host}/{SHARED}/Ubuntu-24.04/{HEX}"
        literals = {
            "docker-run.sh": {'"/mnt/$shared/': f'"{cls.host}/$shared/'},
            "lib/stop-force-proof.sh": {"/proc/self/mountinfo": f"{cls.host}/mountinfo"},
            "lib/host-platform.sh": {
                "[ -e /proc/sys/fs/binfmt_misc/WSLInterop ]": f"[ -e {cls.host}/WSLInterop ]",
                "' /proc/version ": f"' {cls.host}/version ",
            },
        }
        cls.wsl = cls._copy("wsl", {}, literals)
        cls.wsl_odd = cls._copy("wsl-odd", {}, literals)
        cls.wsl_tight = cls._copy("wsl-tight", TIGHT, literals)

    @classmethod
    def _copy(
        cls,
        name: str,
        limits: dict[str, int],
        literals: dict[str, dict[str, str]] | None = None,
    ) -> str:
        """The CLI with other limits, maybe other fixed paths in some files, and a
        sweep script that does nothing."""
        root = os.path.join(cls.copies.name, name)
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy(os.path.join(ROOT, "docker-run.sh"), root)
        shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(root, "lib"))
        shutil.copytree(os.path.join(ROOT, "config"), os.path.join(root, "config"))
        cls._write_bin(
            os.path.join(root, "scripts"), "sweep-oom-events.sh", "#!/bin/sh\nexit 0\n"
        )
        path = os.path.join(root, "lib", "deadline.sh")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for key, value in limits.items():
            text, count = re.subn(
                rf"^( *{key})=(\$\(\(.*?\)\)|\d+)", rf"\g<1>={value}", text, flags=re.M
            )
            assert count == 1, key
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        for file, changes in (literals or {}).items():
            path = os.path.join(root, file)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for old, new in changes.items():
                assert old in text, old
                text = text.replace(old, new)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        return os.path.join(root, "docker-run.sh")

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Outside of $HOME, so that nothing at all may change there.
        self.fake = tmp.name
        self.docker_log = os.path.join(self.fake, "docker.log")
        self.env.update(BOXA_PTY_DOCKER_LOG=self.docker_log, FORCE_FAKE=self.fake)
        # What boxa starts detached, which are the sweeps, is a call too.
        self._write_bin(
            os.path.join(self.home, "bin"),
            "setsid",
            '#!/bin/sh\necho "detached $*" >> "$BOXA_PTY_DOCKER_LOG"\n',
        )
        self._reset()

    def _reset(self) -> None:
        """The Project app and another one, both running."""
        for name in os.listdir(self.fake):
            path = os.path.join(self.fake, name)
            shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
        os.makedirs(os.path.join(self.fake, "objects"))
        self.other = answer_of("other", "/home/u/other", OTHER_ID)
        self._object(answer())
        self._object(self.other, OTHER_ID)

    def _object(self, text: str, ident: str = ID) -> None:
        self._write(os.path.join("objects", ident), text)

    def _remove(self, ident: str = ID) -> None:
        os.unlink(os.path.join(self.fake, "objects", ident))

    def _write(self, name: str, text: str) -> None:
        # In one step, a query may read it at the same time.
        path = os.path.join(self.fake, name)
        with open(f"{path}.new", "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(f"{path}.new", path)

    def _calls(self) -> list[str]:
        """The calls, each query without its template."""
        try:
            calls = super()._calls()
        except FileNotFoundError:
            return []
        shown = []
        for call in calls:
            query = re.fullmatch(r"inspect --type container -f (\{\{.*\}\}end) (\S+)", call)
            if query:
                # Only the two filtered variables may come out.
                self.assertEqual(query[1].count(".Config.Env"), 1)
                self.assertIn('{{if eq (index (split . "=") 0) "BOXA_PROJECT_NAME"', query[1])
                self.assertTrue(
                    query[1].endswith(
                        '{{println "auto" (json (index .HostConfig "AutoRemove"))}}end'
                    )
                )
                call = f"inspect {query[2]}"
            shown.append(call)
        return shown

    def _home(self) -> dict[str, tuple[int, int]]:
        found = {}
        for directory, _, files in os.walk(self.home):
            for name in ("", *files):
                path = os.path.join(directory, name)
                info = os.lstat(path)
                found[path] = (info.st_size, info.st_mtime_ns)
        return found

    def _run(
        self,
        args: list[str],
        steps: tuple[tuple[str, bytes | Callable[[int], bytes | None]], ...] = (),
        cli: str = "",
        redirect: str = "",
        terminal: bool = True,
        env: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        """Run boxa on a pty. A step waits for its text, then types its bytes or
        runs its function, which gets the PID and may return bytes to type."""
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            command = f'exec bash "$0" "$@" {redirect}'
            argv = ["bash", "-c", command, cli or self.cli, *args]
            if not terminal:
                argv = [
                    sys.executable,
                    "-c",
                    "import subprocess, sys;"
                    "sys.exit(subprocess.run(sys.argv[1:], start_new_session=True,"
                    " stdin=subprocess.DEVNULL).returncode)",
                    *argv,
                ]
            os.execvpe(argv[0], argv, {**self.env, **(env or {})})
        output = b""
        waiting = list(steps)
        deadline = time.monotonic() + 30
        try:
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], 0.1)[0]:
                    continue
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
                if waiting and waiting[0][0].encode() in output:
                    act = waiting.pop(0)[1]
                    typed = act(pid) if callable(act) else act
                    if typed:
                        os.write(fd, typed)
                elif not steps and PROMPT_START in output:
                    # Nobody would answer it.
                    os.kill(pid, signal.SIGKILL)
                    self.fail(f"boxa {args} asked:\n{output.decode(errors='replace')}")
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail(f"boxa {args} timed out:\n{output.decode(errors='replace')}")
        finally:
            os.close(fd)
            _, status = os.waitpid(pid, 0)
        text = output.decode(errors="replace").replace("\r\n", "\n")
        self.assertEqual(waiting, [], text)
        return os.waitstatus_to_exitcode(status), text

    def _force(
        self, calls: list[str], code: int = 1, project: str = "app", **options: object
    ) -> str:
        """Run the emergency stop and compare all calls from the entry on."""
        before = self._home()
        args = options.pop("args", ["stop", project, "--force"])
        got, output = self._run(args, **options)  # type: ignore[arg-type]
        self.assertEqual(self._calls(), calls, output)
        self.assertEqual(got, code, output)
        self.assertEqual(self._home(), before, output)
        for text in ORDINARY:
            self.assertNotIn(text, output)
        success = SUCCESS.replace("boxa-app", f"boxa-{project}")
        self.assertEqual(success in output, code == 0, output)
        with open(os.path.join(self.fake, "objects", OTHER_ID), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), self.other)
        return output

    def _confirm(
        self, calls: list[str], code: int = 1, change: Callable[[], object] | None = None,
        project: str = "app", **options: object,
    ) -> str:
        """The same with the right name typed, after <change> at the prompt."""

        def step(_pid: int) -> bytes:
            self.assertEqual(self._calls(), [f"inspect boxa-{project}"])
            if change:
                change()
            return f"{project}\n".encode()

        prompt = PROMPT.replace("(app)", f"({project})")
        return self._force(calls, code, project, steps=((prompt, step),), **options)

    def _stop_project(self, project: str, path: str) -> str:
        """A confirmed end of <project> with the Project path <path>."""
        self._reset()
        self._object(answer_of(project, path))
        output = self._confirm([f"inspect boxa-{project}", BY_ID, STOP, BY_ID], 0, project=project)
        self.assertIn(f"  Project path: {path}\n", output)
        return output

    # --- A confirmed end -----------------------------------------------------

    def test_healthy_stop(self) -> None:
        for args in (["stop", "app", "--force"], ["stop", "--force", "app"]):
            with self.subTest(args=args):
                self._reset()
                output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, args=args)
                before, _, after = output.partition(PROMPT)
                for text in (
                    INTRO,
                    "  Container:    boxa-app\n",
                    f"  Full ID:      {ID}\n",
                    f"  Started:      {STARTED}\n",
                    f"  Project path: {PATH}\n",
                    "All agents and terminals in it end.",
                    "without their Compose shutdown",
                    "without their own stop grace",
                    "Writes in progress and unsaved work can be lost.",
                    "Skipped: the inner cleanup, the closeout of Allow-for and Agent-browser",
                    "archive of OOM events, the removal of the Container",
                    "idle Traefik and DNS",
                    "The Container and all volumes are kept.",
                ):
                    self.assertIn(text, before)
                for text in (
                    SUCCESS,
                    f"docker logs --tail 200 {ID}\n",
                    "  - boxa stop app\n",
                    "The Inner containers were not shut down cleanly.",
                ):
                    self.assertIn(text, after)
                self.assertNotIn("did not confirm", output)
                # The Container is still there, only ended.
                with open(os.path.join(self.fake, "objects", ID), encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), answer(state="exited"))

    def _assert_advice(self, output: str, project: str, path: str) -> None:
        """Only the text of the report. No printed command is ever run."""
        self.assertNotRegex(output, rf"\bboxa\s+['\"]?{re.escape(project)}\b")
        report = output.partition("Stopped by force: ")[2]
        self.assertNotIn(path, report)
        self.assertEqual(re.findall(r"\bboxa +(\S+)", report), ["stop"])
        self.assertIn(f"  - boxa stop {project}\n", report)
        self.assertIn(
            "check that the Project path shown above is still the folder\n"
            "    of this Project, open that folder and only there run plain `boxa`, with no\n"
            "    argument.\n",
            report,
        )
        self.assertEqual(
            re.findall(r"docker inspect.*", report),
            [
                "docker inspect --type container -f '{{.State.Status}} {{.State.ExitCode}}"
                f" {{{{.State.OOMKilled}}}} {{{{.State.FinishedAt}}}}' {ID}"
            ],
        )

    def test_advice_is_safe_for_any_name(self) -> None:
        for project in ("uninstall", "prune", "app"):
            with self.subTest(project=project):
                path = f"/home/u/{project}"
                output = self._stop_project(project, path)
                self._assert_advice(output, project, path)
                self.assertIn("  - To start it again, check", output)
                self.assertIn("If it lacks a mount or Docker cannot start it, Boxa removes", output)

    def test_path_with_special_characters(self) -> None:
        self._stop_project("app", '/home/u/My "work" \\old & [x]/app')

    def test_name_is_the_one_of_the_path(self) -> None:
        for project, path in (
            ("App", "/work/App"),
            ("foo-bar", "/work/Foo X/other & stuff/foo_bar"),
        ):
            with self.subTest(project=project):
                self._stop_project(project, path)

    def test_dead_container_is_an_end_without_a_restart(self) -> None:
        self._write("stop", "set_state dead\n")
        output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0)
        self._assert_advice(output, "app", PATH)
        self.assertIn("Its state is dead, so it cannot be started again.", output)
        self.assertNotIn("To start it again", output)

    def test_time_at_the_prompt_does_not_count(self) -> None:
        self._confirm(
            [BY_NAME, BY_ID, STOP, BY_ID],
            0,
            change=lambda: time.sleep(TIGHT["BOXA_STOP_FORCE_TOTAL_MS"] / 1000 + 0.4),
            cli=self.tight,
        )

    # --- The translated Project path of Docker Desktop in WSL2 ---------------

    def _wsl(self, text: str | None = None, table: str | None = None) -> None:
        """A host in WSL2 where the translated path is a mount of the Project."""
        self._reset()
        self._object(translated() if text is None else text)
        self._write_bin(os.path.join(self.home, "bin"), "stat", STAT)
        shutil.rmtree(self.host, ignore_errors=True)
        os.makedirs(os.path.dirname(self.alias))
        self._write(f"{self.host}/version", "Linux version 6.6.87-microsoft-standard-WSL2\n")
        self._table(self._mount() if table is None else table)

    def _mount(
        self, root: str = PATH, device: str = "8:48", point: str = "",
        ident: int = 70, optional: str = "shared:1 ",
    ) -> str:
        return (
            f"{ident} 61 {device} {root} {point or self.alias} rw,relatime {optional}"
            "- ext4 /dev/sdd rw,discard\n"
        )

    def _stat(self, line: str) -> None:
        """`stat` prints <line> for both paths."""
        self._write("stat", f"echo {line}; echo {line}; exit 0\n")

    def _table(self, lines: str) -> None:
        self._write(f"{self.host}/mountinfo", MOUNTS + lines)

    def _looks(self) -> list[str]:
        """The arguments of every `stat` of the check."""
        try:
            with open(os.path.join(self.fake, "stat.log"), encoding="utf-8") as fh:
                return fh.read().splitlines()
        except FileNotFoundError:
            return []

    def _assert_refused(self, reason: str, looks: int = 0, cli: str = "") -> None:
        output = self._force([BY_NAME], cli=cli or self.wsl)
        self.assertIn(
            "UNVERIFIED: boxa-app is not verified as the Container of the Project app: "
            f"{reason}.\n  No stop was sent.\n{CHECK}boxa-app\n",
            output,
        )
        self.assertNotIn(INTRO, output)
        self.assertEqual(len(self._looks()), looks)

    def _assert_refused_later(
        self, reason: str, change: Callable[[], object], cli: str = ""
    ) -> None:
        """The first look passes, the one after <change> at the prompt does not."""
        output = self._confirm([BY_NAME, BY_ID], change=change, cli=cli or self.wsl)
        self.assertIn(
            "UNVERIFIED: boxa-app is not verified any more as the Container of the"
            f" Project app: {reason}.\n  No stop was sent.\n{CHECK}{ID}\n",
            output,
        )
        self.assertNotIn(SENDING, output)

    def test_translated_path_is_stopped(self) -> None:
        self._wsl()
        # The result is judged from Docker alone, the mount can be gone by then.
        self._write("stop", f"rm '{self.host}/mountinfo'; set_state exited\n")
        output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl)
        self.assertIn(f"  Project path: {PATH}\n", output)
        self._assert_advice(output, "app", PATH)
        self.assertEqual(self._looks(), [f"-c %f %d %i {self.alias} {PATH}"] * 2)

    def test_translated_path_cancelled(self) -> None:
        self._wsl()
        output = self._force([BY_NAME], steps=((PROMPT, b"other\n"),), cli=self.wsl)
        self.assertIn(f"{CANCELLED}{CHECK}{ID}\n", output)
        self.assertEqual(len(self._looks()), 1)

    def test_translated_path_with_escapes(self) -> None:
        for path, root in (
            ('/home/u/My "work" \\old/app', '/home/u/My\\040"work"\\040\\134old/app'),
            ("/home/u/a\\040b/app", "/home/u/a\\134040b/app"),
        ):
            with self.subTest(path=path):
                # The same mount twice is not a contradiction.
                self._wsl(translated(path), self._mount(root) * 2)
                output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl)
                self.assertIn(f"  Project path: {path}\n", output)

    def test_direct_path_needs_no_proof(self) -> None:
        self._wsl(answer())
        os.unlink(f"{self.host}/mountinfo")
        self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl)
        self.assertEqual(self._looks(), [])

    def test_only_the_one_translated_form(self) -> None:
        """The mount is right in all of these, only Docker's answer is not."""
        remote = SOURCE.rpartition("/Ubuntu")[0]
        bind = f"{SOURCE}:{PATH}"
        for label, binds in (
            ("wrong direction", (f"{PATH}:{SOURCE}",)),
            ("elsewhere", (f"{SOURCE}:/workspace",)),
            ("other prefix", (f"/mnt/{SHARED}/Ubuntu-24.04/{HEX}:{PATH}",)),
            ("longer prefix", (f"/x{bind}",)),
            ("read-only", (f"{bind}:ro",)),
            ("options", (f"{bind}:rw",)),
            ("next to a direct one", (bind, f"{PATH}:{PATH}")),
            ("doubled", (bind, bind)),
            ("short component", (f"{SOURCE[:-1]}:{PATH}",)),
            ("long component", (f"{SOURCE}0:{PATH}",)),
            ("upper case", (f"{remote}/Ubuntu-24.04/{HEX.upper()}:{PATH}",)),
            ("no distribution", (f"{remote}/{HEX}:{PATH}",)),
            ("parent as distribution", (f"{remote}/../{HEX}:{PATH}",)),
            ("two components", (f"{remote}/a/Ubuntu-24.04/{HEX}:{PATH}",)),
            ("space in the distribution", (f"{remote}/Ubuntu 24/{HEX}:{PATH}",)),
            ("deeper", (f"{SOURCE}/app:{PATH}",)),
        ):
            with self.subTest(label=label):
                self._wsl(translated(binds=(*binds, DATA)))
                self._assert_refused(NOT_SAME_PATH)
        with self.subTest(label="no inner Docker volume"):
            self._wsl(translated(binds=(bind,)))
            self._assert_refused("the volume boxa-app-docker is not mounted for its inner Docker")

    def test_mount_table_must_prove_the_translated_path(self) -> None:
        none = "the translated source of its Project path is not a mount in this WSL distribution"
        other = "the translated source of its Project path is a mount of something else"
        mixed = (
            "this WSL distribution has different mounts at the translated source"
            " of its Project path"
        )
        form = "the mount table of this WSL distribution is not readable or has an unexpected form"
        good = self._mount()
        for label, text, table, reason in (
            ("no entry", None, "", none),
            ("another distribution", translated(source=SOURCE.replace("Ubuntu-24.04", "Debian")),
             good, none),
            ("mount below it", None, self._mount(point=f"{self.alias}/x"), none),
            ("another folder", None, self._mount("/home/u/other"), other),
            ("folder above", None, self._mount("/home/u"), other),
            ("another file system", None, self._mount("/app"), other),
            ("deleted folder", None, self._mount(f"{PATH}//deleted"), other),
            ("two folders", None, good + self._mount("/home/u/other"), mixed),
            ("two devices", None, good + self._mount(device="8:64"), mixed),
            ("space is not its escape", translated("/home/u/a b/app"),
             self._mount("/home/u/a\\134040b/app"), other),
            ("unknown escape", None, self._mount("/home/u/\\043/app"), form),
            ("cut line", None, good + "71 61 8:48 /home", form),
        ):
            with self.subTest(label=label):
                self._wsl(text, table)
                self._assert_refused(reason)

        def directory() -> None:
            os.unlink(f"{self.host}/mountinfo")
            os.mkdir(f"{self.host}/mountinfo")

        unreadable = [
            ("missing", lambda: os.unlink(f"{self.host}/mountinfo")),
            ("directory", directory),
        ]
        if os.geteuid() != 0:
            unreadable.append(("no permission", lambda: os.chmod(f"{self.host}/mountinfo", 0)))
        for label, change in unreadable:
            with self.subTest(label=label):
                self._wsl()
                change()
                self._assert_refused(form)

    def test_translated_path_outside_of_wsl(self) -> None:
        self._wsl()
        self._write(f"{self.host}/version", "Linux version 6.8.0-generic\n")
        self._assert_refused(
            "Docker gave a translated source for its Project path, and that can be"
            " verified only in WSL2"
        )

    def test_both_must_be_the_same_directory(self) -> None:
        differ = (
            "the translated source of its Project path is not the same directory as that path"
        )
        unread = (
            "the translated source of its Project path or the path itself could not be read"
        )
        for label, stat, reason in (
            ("inode", "echo 41ed 2096 77; echo 41ed 2096 78; exit 0\n", differ),
            ("device", "echo 41ed 2096 77; echo 41ed 2097 77; exit 0\n", differ),
            ("files", "echo 81a4 2096 77; echo 81a4 2096 77; exit 0\n", differ),
            ("one line", "echo 41ed 2096 77; exit 0\n", differ),
            ("nothing", "exit 0\n", differ),
            ("error", "echo 41ed 2096 77; exit 1\n", unread),
        ):
            with self.subTest(label=label):
                self._wsl()
                self._write("stat", stat)
                self._assert_refused(reason, 1)

        # The real `stat` on real files.
        project = os.path.join(self.fake, "real", "app")
        for label, make, reason in (
            ("symlink", lambda: os.symlink(project, self.alias), differ),
            ("another directory", lambda: os.mkdir(self.alias), differ),
            ("missing", lambda: None, unread),
        ):
            with self.subTest(label=label):
                self._wsl(translated(project), self._mount(project))
                self._write("stat", 'exec /usr/bin/stat "$@"\n')
                os.makedirs(project)
                make()
                self._assert_refused(reason, 1)

    def test_blocked_path_is_refused_in_time(self) -> None:
        for label, stat in (
            ("hangs", SILENT),
            # Like a process in uninterruptible sleep: the kill does not end it and
            # it keeps the output open.
            ("survives the kill", f"/usr/bin/setsid sleep 6 & {SILENT}"),
        ):
            with self.subTest(label=label):
                self._wsl()
                self._write("stat", stat)
                start = time.monotonic()
                self._assert_refused(
                    "the translated source of its Project path could not be verified in time", 1
                )
                self.assertLess(time.monotonic() - start, 3)

    def test_mount_changed_at_the_prompt(self) -> None:
        """Docker gives the same answer in all of these."""
        for label, change, reason in (
            ("gone", lambda: self._table(""), "is not a mount in this WSL distribution"),
            ("another folder", lambda: self._table(self._mount("/home/u/other")),
             "is a mount of something else"),
            ("another directory",
             lambda: self._write("stat", "echo 41ed 2096 77; echo 41ed 2096 78; exit 0\n"),
             "is not the same directory as that path"),
            ("blocked", lambda: self._write("stat", SILENT), "could not be verified in time"),
        ):
            with self.subTest(label=label):
                self._wsl()
                self._assert_refused_later(
                    f"the translated source of its Project path {reason}", change
                )

    def test_second_look_must_see_the_directory_of_the_first(self) -> None:
        """At each look both paths are one directory that fits the mount table."""

        def mounted_again() -> None:
            self._table(self._mount(ident=85))
            self._stat("41ed 2096 99")

        def other_device() -> None:
            self._table(self._mount(device="8:64"))
            self._stat("41ed 2112 77")

        for label, change in (
            ("inode", lambda: self._stat("41ed 2096 78")),
            ("mount and inode", mounted_again),
            ("device", other_device),
        ):
            with self.subTest(label=label):
                self._wsl()
                self._assert_refused_later(
                    "the translated source of its Project path is not the directory of the"
                    " first look any more",
                    change,
                )
                self.assertEqual(len(self._looks()), 2)

    def test_chmod_at_the_prompt_is_the_same_directory(self) -> None:
        self._wsl()
        self._confirm(
            [BY_NAME, BY_ID, STOP, BY_ID], 0,
            change=lambda: self._stat("41c0 2096 77"), cli=self.wsl,
        )

    def test_mount_table_and_stat_must_agree(self) -> None:
        device = (
            "the translated source of its Project path is not on the device that the mount"
            " table gives for it"
        )
        differ = (
            "the translated source of its Project path is not the same directory as that path"
        )
        for label, table, stat, reason in (
            ("other minor", self._mount(device="8:64"), "41ed 2096 77", device),
            ("other major", self._mount(device="9:48"), "41ed 2096 77", device),
            # 8:300. A plain division by 256 gives 4104:44.
            ("divided", self._mount(device="4104:44"), "41ed 1050668 77", device),
            ("hex device", self._mount(), "41ed 0x830 77", differ),
            ("octal device", self._mount(), "41ed 02096 77", differ),
            # 2 ** 64 + 2096 is 2096 in the arithmetic of the shell.
            ("long device", self._mount(), "41ed 18446744073709553712 77", differ),
        ):

            def change(table: str = table, stat: str = stat) -> None:
                self._table(table)
                self._stat(stat)

            with self.subTest(label=label, at="first look"):
                self._wsl()
                change()
                self._assert_refused(reason, 1)
            with self.subTest(label=label, at="prompt"):
                self._wsl()
                self._assert_refused_later(reason, change)

    def test_every_record_must_be_complete(self) -> None:
        form = "the mount table of this WSL distribution is not readable or has an unexpected form"
        good = self._mount()
        for label, table in (
            ("target cut after the separator", good.split(" - ext4")[0] + " - \n"),
            ("target without its options", good.replace(" rw,discard", "")),
            ("line after the target", good + "71 61 8:48 / /extra rw - \n"),
            ("last line without its newline", good[:-1]),
        ):
            with self.subTest(label=label, at="first look"):
                self._wsl(table=table)
                self._assert_refused(form)
            with self.subTest(label=label, at="prompt"):
                self._wsl()
                self._assert_refused_later(form, lambda table=table: self._table(table))

    def test_valid_records_are_accepted(self) -> None:
        for label, table, stat in (
            ("no optional field", self._mount(optional=""), "41ed 2096 77"),
            ("optional fields", self._mount(optional="shared:7 master:1 propagate_from:2 "),
             "41ed 2096 77"),
            ("large minor", self._mount(device="8:300"), "41ed 1050668 77"),
        ):
            with self.subTest(label=label):
                self._wsl(table=table)
                self._stat(stat)
                self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl)

    def test_only_the_exact_result_of_the_look_counts(self) -> None:
        with open(
            os.path.join(os.path.dirname(self.wsl_odd), "lib", "stop-force-proof.sh"),
            "w", encoding="utf-8",
        ) as fh:
            fh.write('. "$FORCE_FAKE/proof"\n')
        good = "echo same 8:48 77"
        for label, proof in (
            ("nothing", ""),
            ("status", f"{good}; exit 1"),
            ("second line", f"{good}; echo x"),
            ("no inode", "echo same 8:48"),
            ("unknown word", "echo no idea"),
            ("refusal and result", f"echo no differ; {good}"),
        ):
            with self.subTest(label=label):
                self._wsl()
                self._write("proof", f"{proof}\n")
                self._assert_refused(
                    "the check of the translated source of its Project path gave no usable"
                    " answer",
                    cli=self.wsl_odd,
                )
        self._wsl()
        self._write("proof", f"{good}\n")
        self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl_odd)

    def test_long_mount_table_fits_the_limit(self) -> None:
        layers = ":".join(f"/var/lib/docker/overlay2/{number:064x}/diff" for number in range(12))
        self._wsl(table="".join(
            f"{number} 61 0:{number} / /var/lib/docker/{number}/merged rw,relatime shared:{number}"
            f" - overlay overlay rw,lowerdir={layers}\n"
            for number in range(100, 500)
        ) + self._mount())
        self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0, cli=self.wsl)

    def test_slow_platform_check_is_refused_in_time(self) -> None:
        late = "the translated source of its Project path could not be verified in time"
        # The look has 0.4 s and 0.2 s for its end. The rest is for the CLI itself
        # and is still well below the delay.
        bound = 2.0
        self.assertLess(bound, UNAME_DELAY)
        self._write_bin(os.path.join(self.home, "bin"), "uname", UNAME)
        started = []

        def slow() -> None:
            self._write("slow", "")
            started.append(time.monotonic())

        with self.subTest(at="first look"):
            self._wsl()
            slow()
            self._assert_refused(late, cli=self.wsl_tight)
            self.assertLess(time.monotonic() - started.pop(), bound)
        with self.subTest(at="prompt"):
            self._wsl()
            self._assert_refused_later(late, slow, cli=self.wsl_tight)
            self.assertLess(time.monotonic() - started.pop(), bound)
            self.assertEqual(len(self._looks()), 1)

    def test_no_time_left_for_the_second_look(self) -> None:
        self._wsl()
        self._write("inspect-1", "sleep 0.7\n")
        self._write("inspect-2", "sleep 0.5\n")
        output = self._confirm([BY_NAME, BY_ID], cli=self.wsl_tight)
        self.assertIn("could not be verified in time.\n  No stop was sent.", output)
        self.assertEqual(len(self._looks()), 1)

    # --- Refusals ------------------------------------------------------------

    def test_wrong_shape_needs_no_docker(self) -> None:
        for args in (
            ["--force"],
            ["app", "--force", "--force"],
            ["app", "--force", "--clean"],
            ["--all", "--force"],
            ["app", "--force", "--reason", "x"],
            ["--reason", "--force"],
            ["app", "other", "--force"],
            ["app", "--force", "--now"],
            ["app", "--", "--force"],
            ["", "--force"],
            [".", "--force"],
            ["_", "--force"],
            ["a.b", "--force"],
            ["foo_bar", "--force"],
            ["app\n", "--force"],
            ["/home/u/app", "--force"],
            ["./app", "--force"],
        ):
            with self.subTest(args=args):
                output = self._force([], args=["stop", *args])
                self.assertIn("ERROR: ", output)
                self.assertIn(
                    "Nothing was stopped.\n  Usage: boxa stop <project> --force\n", output
                )
                self.assertNotIn(INTRO, output)

    def test_canonical_name_is_never_converted(self) -> None:
        # These have the form of a Project name, so Docker is asked about them.
        # They are not taken for the Project app.
        for name in ("App", "boxa-app"):
            with self.subTest(name=name):
                self._reset()
                output = self._force([f"inspect boxa-{name}"], args=["stop", name, "--force"])
                self.assertIn(f"{CHECK}boxa-{name}\n", output)
                self.assertNotIn(INTRO, output)

    def test_only_on_the_host(self) -> None:
        for key in ("BOXA_PROJECT_HOST_PATH", "BOXA_PROJECT_NAME"):
            with self.subTest(key=key):
                output = self._force([], env={key: "x"})
                self.assertIn("works only on the host", output)

    def test_identity_file_means_a_container(self) -> None:
        self.assertFalse({"BOXA_PROJECT_HOST_PATH", "BOXA_PROJECT_NAME"} & set(self.env))
        for label, make in (
            ("file", lambda: self._write(self.identity, "{}\n")),
            ("dangling link", lambda: os.symlink("missing", self.identity)),
        ):
            with self.subTest(label=label):
                make()
                try:
                    output = self._force([], cli=self.boxed)
                finally:
                    os.unlink(self.identity)
                self.assertIn("works only on the host", output)
                self.assertNotIn(INTRO, output)

    def test_needs_a_terminal(self) -> None:
        errors = os.path.join(self.fake, "errors")
        for options in (
            {"redirect": "< <(echo app)"},
            {"redirect": "</dev/null"},
            {"redirect": "| cat; exit ${PIPESTATUS[0]}"},
            {"redirect": f"2>'{errors}'"},
            {"terminal": False},
        ):
            with self.subTest(options=options):
                self._reset()
                output = self._force([], **options)
                if errors in str(options):
                    with open(errors, encoding="utf-8") as fh:
                        output += fh.read()
                self.assertIn("needs a terminal", output)

    def test_help_stops_nothing(self) -> None:
        for args in (["app", "--force", "--help"], ["-h", "--force"]):
            with self.subTest(args=args):
                got, output = self._run(["stop", *args])
                self.assertEqual((got, self._calls()), (0, []), output)
                self.assertIn("boxa stop <project> --force", output)

    def test_target_that_must_not_be_stopped(self) -> None:
        """Each of these is a refusal with its own reason, before the prompt."""
        name = "BOXA_PROJECT_NAME=app"
        data = "boxa-app-docker:/home/node/.local/share/docker"
        form = "the answer of Docker is incomplete or has an unexpected form"
        other = "its Project path does not belong to the Project app"
        never = "it has no start time, so it was never started"
        for label, text, reason in (
            ("path of another", answer_of("app", "/work/other"), other),
            ("path in other case", answer_of("app", "/work/App"), other),
            ("path without a name", answer(
                env=(name, "BOXA_PROJECT_HOST_PATH=/"), binds=(data, "/:/")
            ), other),
            ("zero start", answer(started="0001-01-01T00:00:00Z"), never),
            ("zero start, fraction", answer(started="0001-01-01T00:00:00.000000000Z"), never),
            ("auto-remove", answer(auto=("auto true",)), "Docker removes it when it ends (--rm)"),
            ("auto missing", answer(auto=()), form),
            ("auto malformed", answer(auto=("auto null",)), form),
            ("auto quoted", answer(auto=('auto "false"',)), form),
            ("auto doubled", answer(auto=("auto false", "auto false")), form),
            ("auto both", answer(auto=("auto true", "auto false")), form),
        ):
            with self.subTest(label=label):
                self._reset()
                self._object(text)
                output = self._force([BY_NAME])
                self.assertIn(
                    "UNVERIFIED: boxa-app is not verified as the Container of the Project app: "
                    f"{reason}", output,
                )
                self.assertIn(f"No stop was sent.\n{CHECK}boxa-app\n", output)
                self.assertNotIn(INTRO, output)

    def test_unverified_target_is_not_offered(self) -> None:
        name = "BOXA_PROJECT_NAME=app"
        path = f"BOXA_PROJECT_HOST_PATH={PATH}"
        data = "boxa-app-docker:/home/node/.local/share/docker"
        bind = f"{PATH}:{PATH}"
        for label, text in {
            "hostname": answer(hostname="other"),
            "hostname missing": answer(hostname=""),
            "other name": answer(name="/boxa-app2"),
            "project missing": answer(env=(path,)),
            "project different": answer(env=("BOXA_PROJECT_NAME=other", path)),
            "project doubled": answer(env=(name, name, path)),
            "path missing": answer(env=(name,)),
            "path relative": answer(
                env=(name, "BOXA_PROJECT_HOST_PATH=app"), binds=(data, "app:app")
            ),
            "path empty": answer(env=(name, "BOXA_PROJECT_HOST_PATH="), binds=(data, ":")),
            "path doubled": answer(env=(name, path, path)),
            "newline in the path": answer(
                env=(name, f"{path}\nx"), binds=(data, f"{PATH}\nx:{PATH}\nx")
            ),
            "bind missing": answer(binds=(data,)),
            "bind elsewhere": answer(binds=(data, f"{PATH}:/workspace")),
            "volume missing": answer(binds=(bind,)),
            "volume of another": answer(
                binds=("boxa-other-docker:/home/node/.local/share/docker", bind)
            ),
            "no binds": answer(binds=()),
            "short ID": answer(ident="a1b2"),
            "bad start": answer(started="2026-02-30T10:00:00Z"),
            "no start": answer(started=""),
            "odd state": answer(state="sleeping"),
            "extra line": answer() + "id x\n",
            "extra line inside": answer().replace("hostname", "note x\nhostname"),
            "no end": answer().replace("end\n", ""),
            "look of ours before it": f"look direct\n{answer()}",
            "empty": "",
        }.items():
            with self.subTest(label=label):
                self._reset()
                self._object(text)
                # The stand-in finds it by name also where the name is what is wrong.
                if "name /boxa-app\n" not in text:
                    self._write("inspect-1", f"cat objects/{ID}; exit 0\n")
                output = self._force([BY_NAME])
                self.assertIn("UNVERIFIED: boxa-app is not verified", output)
                self.assertIn(f"No stop was sent.\n{CHECK}boxa-app\n", output)
                self.assertNotIn(INTRO, output)

    def test_no_such_container_and_docker_errors(self) -> None:
        for hook in ("", FAILS):
            with self.subTest(hook=hook):
                self._reset()
                self._remove()
                if hook:
                    self._write("inspect-1", hook)
                output = self._force([BY_NAME])
                self.assertIn("ERROR: Docker answered with an error about boxa-app.", output)
                self.assertIn("boom" if hook else "No such container: boxa-app", output)
                self.assertIn(f"No stop was sent.\n{CHECK}boxa-app\n", output)

    def test_silent_docker_at_the_first_query(self) -> None:
        self._write("inspect-1", SILENT)
        output = self._force([BY_NAME], cli=self.short)
        self.assertIn("UNKNOWN: Docker did not answer in time about boxa-app.", output)
        self.assertIn(f"No stop was sent.\n{CHECK}boxa-app\n", output)

    def test_only_a_running_container(self) -> None:
        for state in ("exited", "dead", "paused", "restarting", "created", "removing"):
            with self.subTest(state=state):
                self._reset()
                self._object(answer(state=state))
                output = self._force([BY_NAME])
                ended = state in ("exited", "dead")
                self.assertIn(
                    f"has already ended, its state is {state}." if ended
                    else f"is not running, its state is {state}.",
                    output,
                )
                self.assertIn(f"{CHECK}{ID}\n", output)
                self.assertNotIn(INTRO, output)

    # --- At the prompt -------------------------------------------------------

    def test_anything_but_the_exact_name_cancels(self) -> None:
        for typed in (
            b"other\n", b"\n", b"app \n", b"App\n", b"boxa-app\n", b"y\n",
            b"\x04", b"\x03", b"app\x03", b"\napp\n",
        ):
            with self.subTest(typed=typed):
                self._reset()
                output = self._force([BY_NAME], steps=((PROMPT, typed),))
                self.assertIn(f"{CANCELLED}{CHECK}{ID}\n", output)
                self.assertEqual(output.count(PROMPT), 1)
                self.assertNotIn(SENDING, output)

    def test_signals_at_the_prompt(self) -> None:
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number):
                self._reset()

                def send(pid: int, number: signal.Signals = number) -> None:
                    os.kill(pid, number)

                self._force([BY_NAME], -number, steps=((PROMPT, send),))

    def test_target_changed_at_the_prompt(self) -> None:
        def replaced() -> None:
            self._remove()
            self._object(answer(ident=NEW_ID), NEW_ID)

        for label, change, reason in (
            ("replaced", replaced, "It may be gone."),
            ("gone", self._remove, "It may be gone."),
            ("restarted", lambda: self._object(answer(started=LATER)), "not as shown above"),
            ("renamed", lambda: self._object(answer(name="/old")), "not as shown above"),
            ("mark", lambda: self._object(answer(hostname="x")), "not as shown above"),
            ("auto", lambda: self._object(answer(auto=("auto true",))), "not as shown above"),
            ("empty", lambda: self._object(""), "not as shown above"),
            ("ended", lambda: self._object(answer(state="exited")),
             "has ended meanwhile, its state is exited.\n  Nothing was done."),
            ("paused", lambda: self._object(answer(state="paused")),
             "is not running any more, its state is paused."),
        ):
            with self.subTest(label=label):
                self._reset()
                output = self._confirm([BY_NAME, BY_ID], change=change)
                self.assertIn(reason, output)
                self.assertIn(f"No stop was sent.\n{CHECK}{ID}\n", output)
                self.assertNotIn(SENDING, output)

    def test_silent_docker_at_the_second_query(self) -> None:
        self._write("inspect-2", SILENT)
        output = self._confirm([BY_NAME, BY_ID], cli=self.short)
        self.assertIn("UNKNOWN: Docker did not answer in time whether boxa-app is still", output)
        self.assertIn(f"No stop was sent.\n{CHECK}{ID}\n", output)

    def test_used_up_total_sends_no_stop(self) -> None:
        # Each query alone fits into its own limit, both do not fit the total.
        self._write("inspect-1", "sleep 0.8\n")
        self._write("inspect-2", "sleep 0.8\n")
        output = self._confirm([BY_NAME, BY_ID], cli=self.tight)
        self.assertIn(f"No stop was sent.\n{CHECK}{ID}\n", output)

    # --- Outcomes of the stop ------------------------------------------------

    def _stopped(self, code: int = 1, cli: str = "") -> str:
        output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], code, cli=cli)
        if code:
            self.assertIn(
                "No second stop and no kill was sent. The Container was not removed.\n"
                f"{CHECK}{ID}\n",
                output,
            )
        return output

    def test_docker_refuses_the_stop(self) -> None:
        self._write("stop", FAILS)
        output = self._stopped()
        self.assertIn("ERROR: Docker refused the stop of boxa-app.", output)
        self.assertIn("boom", output)
        self.assertIn("The state is still running.", output)

    def test_error_of_the_stop_and_an_ended_container(self) -> None:
        self._write("stop", f"set_state exited; {FAILS}")
        self.assertIn(
            "boxa-app has ended, but Docker answered its stop with an error.", self._stopped()
        )

    def test_silent_stop_of_a_running_container(self) -> None:
        self._write("stop", SILENT)
        output = self._stopped(cli=self.short)
        self.assertIn("UNKNOWN: Docker did not confirm in time that boxa-app stopped.", output)
        self.assertIn("Its state is still running. It may still stop later.", output)

    def test_late_success(self) -> None:
        self._write("stop", f"set_state exited; {SILENT}")
        output = self._stopped(0, cli=self.short)
        self.assertIn(
            "Docker did not confirm the stop in time, but the Container has ended.", output
        )

    def test_answered_stop_without_an_effect(self) -> None:
        self._write("stop", "exit 0\n")
        self.assertIn("without an error, but its state is still running.", self._stopped())

    def test_last_query_without_an_answer(self) -> None:
        for stop, reason in (
            ("set_state exited\n", "did not say in time whether it has ended"),
            (SILENT, "it does not say its state. It may still stop later."),
        ):
            with self.subTest(stop=stop):
                self._reset()
                self._write("stop", stop)
                self._write("inspect-3", SILENT)
                self.assertIn(reason, self._stopped(cli=self.short))

    def test_last_query_sees_something_else(self) -> None:
        later = answer(started=LATER, state="exited")
        for label, stop in (
            ("another start", f"cat later > objects/{ID}\n"),
            ("gone", f"rm objects/{ID}\n"),
            ("unusable", f": > objects/{ID}\n"),
        ):
            with self.subTest(label=label):
                self._reset()
                self._write("later", later)
                self._write("stop", stop)
                self.assertIn("The end of boxa-app is not verified.", self._stopped())

    def test_interrupt_after_the_stop_was_sent(self) -> None:
        self._write("stop", f"set_state exited; {SILENT}")

        def interrupt(_pid: int) -> bytes:
            deadline = time.monotonic() + 10
            while STOP not in self._calls() and time.monotonic() < deadline:
                time.sleep(0.02)
            return b"\x03"

        output = self._force(
            [BY_NAME, BY_ID, STOP],
            -signal.SIGINT,
            steps=((PROMPT, b"app\n"), (SENDING, interrupt)),
        )
        self.assertIn(
            f"  Check after an interrupt: {CHECK.partition(': ')[2]}{ID}\n", output
        )

    def test_interrupt_of_a_hanging_query(self) -> None:
        typed = ((PROMPT, b"app\n"),)
        for number, steps, calls in (
            (1, (), [BY_NAME]),
            (2, typed, [BY_NAME, BY_ID]),
            (3, typed, [BY_NAME, BY_ID, STOP, BY_ID]),
        ):
            with self.subTest(number=number):
                self._reset()
                self._write(f"inspect-{number}", HANGS)
                output = self._force(
                    calls, -signal.SIGINT, steps=(*steps, ("hanging", b"\x03"))
                )
                self.assertNotIn("Stopped by force", output)

    # --- Other commands ------------------------------------------------------

    def test_other_commands_do_not_come_here(self) -> None:
        for args in (["stop", "app"], ["forge", "remove", "x", "--force"]):
            with self.subTest(args=args):
                self._reset()
                _, output = self._run(args, redirect="</dev/null")
                self.assertNotIn("mergency stop", output)
                calls = self._calls()
                self.assertNotIn(STOP, calls)
                # The sweep shows that the stand-in sees what the gate must skip.
                self.assertTrue([c for c in calls if c.startswith("detached ")], calls)
                if args[0] == "stop":
                    self.assertTrue([c for c in calls if c.startswith("ps ")], calls)


if __name__ == "__main__":
    unittest.main()
