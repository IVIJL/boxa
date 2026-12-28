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

ID = "a1" * 32
NEW_ID = "b2" * 32
OTHER_ID = "c3" * 32
STARTED = "2026-12-28T10:00:00.123456789Z"
LATER = "2026-12-28T11:00:00.5Z"
PATH = "/home/u/app"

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
CANCELLED = "Cancelled. No stop was sent.\n"
# What only the picker or the ordinary stop prints.
ORDINARY = ("q) Cancel", "Nothing is stopped before you choose", "Stopping container")

SILENT = "exec sleep 30\n"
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
            "end\n",
        ]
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

    @classmethod
    def _copy(cls, name: str, limits: dict[str, int]) -> str:
        """The CLI with other limits and a sweep script that does nothing."""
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
        self.other = answer(
            ident=OTHER_ID,
            name="/boxa-other",
            hostname="other",
            env=("BOXA_PROJECT_NAME=other", "BOXA_PROJECT_HOST_PATH=/home/u/other"),
            binds=(
                "boxa-other-docker:/home/node/.local/share/docker",
                "/home/u/other:/home/u/other",
            ),
        )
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
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail(f"boxa {args} timed out:\n{output.decode(errors='replace')}")
        finally:
            os.close(fd)
            _, status = os.waitpid(pid, 0)
        text = output.decode(errors="replace").replace("\r\n", "\n")
        self.assertEqual(waiting, [], text)
        return os.waitstatus_to_exitcode(status), text

    def _force(self, calls: list[str], code: int = 1, **options: object) -> str:
        """Run the emergency stop and compare all calls from the entry on."""
        before = self._home()
        args = options.pop("args", ["stop", "app", "--force"])
        got, output = self._run(args, **options)  # type: ignore[arg-type]
        self.assertEqual(self._calls(), calls, output)
        self.assertEqual(got, code, output)
        self.assertEqual(self._home(), before, output)
        for text in ORDINARY:
            self.assertNotIn(text, output)
        self.assertEqual(SUCCESS in output, code == 0, output)
        with open(os.path.join(self.fake, "objects", OTHER_ID), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), self.other)
        return output

    def _confirm(
        self, calls: list[str], code: int = 1, change: Callable[[], object] | None = None,
        **options: object,
    ) -> str:
        """The same with the right name typed, after <change> at the prompt."""

        def step(_pid: int) -> bytes:
            self.assertEqual(self._calls(), [BY_NAME])
            if change:
                change()
            return b"app\n"

        return self._force(calls, code, steps=((PROMPT, step),), **options)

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
                    f"docker inspect --type container {ID}\n",
                    f"docker logs --tail 200 {ID}\n",
                    "  - boxa app\n",
                    "  - boxa stop app\n",
                    "The Inner containers were not shut down cleanly.",
                ):
                    self.assertIn(text, after)
                self.assertNotIn("did not confirm", output)
                # The Container is still there, only ended.
                with open(os.path.join(self.fake, "objects", ID), encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), answer(state="exited"))

    def test_path_with_special_characters(self) -> None:
        path = '/home/u/My "app" \\old & [x]'
        self._object(
            answer(
                env=("BOXA_PROJECT_NAME=app", f"BOXA_PROJECT_HOST_PATH={path}"),
                binds=("boxa-app-docker:/home/node/.local/share/docker", f"{path}:{path}"),
            )
        )
        output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0)
        self.assertIn(f"  Project path: {path}\n", output)

    def test_dead_container_is_an_end_without_a_restart(self) -> None:
        self._write("stop", "set_state dead\n")
        output = self._confirm([BY_NAME, BY_ID, STOP, BY_ID], 0)
        self.assertIn("boxa app cannot start it again, because its state is dead.", output)

    def test_time_at_the_prompt_does_not_count(self) -> None:
        self._confirm(
            [BY_NAME, BY_ID, STOP, BY_ID],
            0,
            change=lambda: time.sleep(TIGHT["BOXA_STOP_FORCE_TOTAL_MS"] / 1000 + 0.4),
            cli=self.tight,
        )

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
            ["a_b", "--force"],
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
