"""Real-PTY coverage of `boxa stop`: named boxes and Containers that have ended."""

from __future__ import annotations

import json
import os
import pty
import select
import signal
import tempfile
import time
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "docker-run.sh")

# Knows two running Containers and one that has ended. A file in
# $STOP_NAME_STATES changes that: NAME holds the state, NAME.ends-at a part of
# the `docker exec` call during which the Container ends, NAME.inner what the
# inner Docker check prints before it fails, and NAME.warning what the helper
# prints when it succeeds.
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$STOP_NAME_DOCKER_LOG"
state_of() {
    if [ -f "$STOP_NAME_STATES/$1" ]; then
        cat "$STOP_NAME_STATES/$1"
    elif [ "$1" = boxa-ended ]; then
        echo exited
    else
        echo running
    fi
}
case "${1:-}" in
    inspect)
        [[ "$*" != *.State.Status* ]] || state_of "${@: -1}"
        exit 0 ;;
    exec)
        for name in "$@"; do [[ "$name" != boxa-* ]] || break; done
        ends_at="$STOP_NAME_STATES/$name.ends-at"
        if [ -f "$ends_at" ] && [[ "$*" == *"$(cat "$ends_at")"* ]]; then
            echo exited > "$STOP_NAME_STATES/$name"
        fi
        state=$(state_of "$name")
        case "$state" in
            running) ;;
            paused) echo "Error response from daemon: Container $name is paused" >&2; exit 1 ;;
            restarting) echo "Error response from daemon: Container $name is restarting" >&2; exit 1 ;;
            *) echo "Error response from daemon: container $name is not running" >&2; exit 1 ;;
        esac
        if [[ "$*" == *"docker info"* ]] && [ -f "$STOP_NAME_STATES/$name.inner" ]; then
            cat "$STOP_NAME_STATES/$name.inner" >&2
            exit 1
        fi
        if [[ "$*" == *" $name /usr/local/bin/boxa-shutdown-inner" ]]; then
            echo "Stopping Compose project: demo"
            cat "$STOP_NAME_STATES/$name.warning" >&2 2>/dev/null
        fi
        exit 0 ;;
    ps) ;;
    *) exit 0 ;;
esac
names='boxa-alpha boxa-beta'
filter=.
for arg in "$@"; do
    case "$arg" in
        -a) names+=' boxa-ended' ;;
        name=*) filter="${arg#name=}" ;;
    esac
done
for name in $names; do
    [[ ! "$name" =~ $filter ]] || printf '%s\n' "$name"
done
"""

DESTRUCTIVE = ("stop ", "rm ", "volume rm ", "kill ")


class StopNamePtyTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.docker_log = os.path.join(self.home, "docker.log")
        self.sessions = os.path.join(
            self.home, ".local", "state", "boxa", "agent-browser", "sessions"
        )
        # The working directory names a Project without a Container.
        self.cwd = os.path.join(self.home, "nowhere")
        fake_bin = os.path.join(self.home, "bin")
        self.states = os.path.join(self.home, "states")
        for path in (self.sessions, self.cwd, fake_bin, self.states):
            os.makedirs(path)
        self._write_bin(fake_bin, "docker", DOCKER)
        for name in ("curl", "sudo", "setsid", "ss", "xhost", "notify-send"):
            self._write_bin(fake_bin, name, "#!/bin/sh\nexit 0\n")

        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("BOXA_", "XDG_"))
        }
        # The numbered picker, so that the test needs no fzf.
        self.env.update(
            HOME=self.home,
            PATH=f"{fake_bin}:{self.env['PATH']}",
            BOXA_PICKER_FZF="0",
            STOP_NAME_DOCKER_LOG=self.docker_log,
            STOP_NAME_STATES=self.states,
        )

    def test_unknown_name_stops_nothing(self) -> None:
        # "a" is "* Stop all": the wrong key, should a picker open.
        code, output = self._boxa(["stop", "nosuch"], b"a\n")
        self._assert_refused(code, output)
        self.assertNotIn("boxa remove", output)

    def test_unknown_name_with_clean_points_to_remove(self) -> None:
        for args in (["stop", "nosuch", "--clean"], ["stop", "--clean", "nosuch"]):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"a\n")
                self._assert_refused(code, output)
                self.assertIn(
                    "Remove the data of a Project without a Container: "
                    "boxa remove nosuch",
                    output,
                )

    def test_known_name_still_stops_that_container(self) -> None:
        code, output = self._boxa(["stop", "alpha"])
        self.assertEqual(code, 0, output)
        self.assertEqual(self._destructive_calls(), ["stop boxa-alpha", "rm boxa-alpha"])

    def test_without_name_the_picker_opens(self) -> None:
        for args in (["stop"], ["stop", "--clean"]):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"q\n")
                self.assertEqual(code, 1, output)
                self.assertIn("a) * Stop all", output)
                self.assertIn("3) boxa-ended", output)
                self.assertEqual(self._destructive_calls(), [])

        code, output = self._boxa(["stop", "--clean"], b"2\n")
        self.assertEqual(code, 0, output)
        self.assertIn("Stopped + data removed: boxa-beta", output)
        calls = self._destructive_calls()
        self.assertIn("volume rm boxa-beta-docker", calls)
        self.assertFalse([call for call in calls if "alpha" in call], calls)

    def test_allow_for_stop_with_a_name_closes_no_other_window(self) -> None:
        code, output = self._boxa(["allow-for", "--stop", "nosuch"], b"1\n")
        self._assert_refused(code, output)
        code, output = self._boxa(["allow-for", "--stop", "ended"], b"1\n")
        self.assertEqual(code, 1, output)
        self.assertIn("Container boxa-ended is not running.", output)
        self.assertNotIn("Cancel", output)
        self.assertFalse([c for c in self._calls() if c.startswith("exec ")])

    def test_allow_for_keeps_the_picker_otherwise(self) -> None:
        for args in (["allow-for", "--stop"], ["allow-for", "5", "nosuch"]):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"q\n")
                self.assertEqual(code, 1, output)
                self.assertIn("Pick a container for allow-for:", output)

    def test_agent_browser_stop_with_a_name_offers_no_other_session(self) -> None:
        state = self._write_session("boxa-beta")
        for args in (["stop"], ["allow-for", "--stop"]):
            with self.subTest(args=args):
                code, output = self._boxa(["agent-browser", *args, "nosuch"], b"q\n")
                self._assert_refused(code, output)
                # A Container without a session stays a no-op.
                code, output = self._boxa(["agent-browser", *args, "alpha"], b"q\n")
                self.assertEqual(code, 0, output)
                self.assertIn("No Agent-browser session for boxa-alpha", output)
                self.assertNotIn("Cancel", output)
        self.assertTrue(os.path.exists(state))

    def test_agent_browser_stop_without_a_name_keeps_the_picker(self) -> None:
        self._write_session("boxa-beta")
        for args in (["stop"], ["allow-for", "--stop"]):
            with self.subTest(args=args):
                code, output = self._boxa(["agent-browser", *args], b"q\n")
                self.assertEqual(code, 0, output)
                self.assertIn("1) boxa-beta", output)
                self.assertIn("No Agent-browser session for boxa-nowhere", output)

    def test_ended_container_is_removed_without_an_error(self) -> None:
        for state in ("exited", "created", "dead"):
            with self.subTest(state=state):
                self._set("boxa-ended", state)
                code, output = self._boxa(["stop", "ended"])
                self._assert_clean(code, output, ["ended"])

    def test_ended_container_among_running_ones(self) -> None:
        everyone = ["alpha", "beta", "ended"]
        for args, answer, names in (
            (["stop", "--all"], None, everyone),
            (["stop"], b"a\n", everyone),
            (["stop"], b"3\n", ["ended"]),
        ):
            with self.subTest(args=args, answer=answer):
                code, output = self._boxa(args, answer)
                self._assert_clean(code, output, names)

    def test_container_that_ends_during_the_cleanup(self) -> None:
        # The first check, the look for the helper, and the helper itself.
        for moment in ("docker info", "test -x", "alpha /usr/local/bin/boxa-shutdown"):
            for args in (["stop", "alpha"], ["stop", "--all"]):
                with self.subTest(moment=moment, args=args):
                    self._set("boxa-alpha", "running")
                    self._set("boxa-alpha.ends-at", moment)
                    code, output = self._boxa(args)
                    names = ["alpha"] if "alpha" in args else ["alpha", "beta", "ended"]
                    self._assert_clean(code, output, names)

    def test_running_container_without_inner_docker_stays_an_error(self) -> None:
        reason = "ERROR: inner Docker daemon is unreachable; cleanup cannot be verified."
        self._set("boxa-alpha.inner", reason)
        self._assert_cleanup_error(reason)

    def test_paused_and_restarting_containers_stay_an_error(self) -> None:
        for state in ("paused", "restarting"):
            with self.subTest(state=state):
                self._set("boxa-alpha", state)
                self._assert_cleanup_error(f"Container boxa-alpha is {state}")

    def test_warnings_of_a_successful_cleanup_are_shown(self) -> None:
        self._set("boxa-alpha.warning", "WARNING: Compose project 'demo' is odd")
        code, output = self._boxa(["stop", "alpha"])
        self.assertEqual(code, 0, output)
        self.assertIn("Stopping Compose project: demo", output)
        self.assertIn("WARNING: Compose project 'demo' is odd", output)

    def test_browser_session_of_an_ended_container_is_closed(self) -> None:
        for args in (["stop", "ended"], ["stop", "--all"]):
            with self.subTest(args=args):
                state = self._write_session("boxa-ended")
                code, output = self._boxa(args)
                self.assertEqual(code, 0, output)
                self.assertNotIn("ERROR", output)
                self.assertFalse(os.path.exists(state), output)

    def _set(self, name: str, value: str) -> None:
        with open(os.path.join(self.states, name), "w", encoding="utf-8") as fh:
            fh.write(f"{value}\n")

    def _assert_removed(self, names: list[str]) -> None:
        # The all-Container path stops in parallel, so in any order.
        self.assertEqual(
            sorted(c for c in self._destructive_calls() if " boxa-" in c),
            sorted(f"{verb} boxa-{name}" for verb in ("stop", "rm") for name in names),
        )

    def _assert_clean(self, code: int, output: str, names: list[str]) -> None:
        self.assertEqual(code, 0, output)
        self.assertNotIn("error", output.lower())
        for name in names:
            self.assertRegex(output, f"Stopped: ?boxa-{name}\n")
        self._assert_removed(names)

    def _assert_cleanup_error(self, reason: str) -> None:
        """boxa-alpha fails: named, with --all and through both picker choices."""
        everyone = ["alpha", "beta", "ended"]
        one = "ERROR: boxa-alpha had shutdown or inner cleanup errors."
        many = "ERROR: one or more Containers had shutdown or inner cleanup errors."
        for args, answer, names, last in (
            (["stop", "alpha"], None, ["alpha"], one),
            (["stop"], b"1\n", ["alpha"], one),
            (["stop", "--all"], None, everyone, many),
            (["stop"], b"a\n", everyone, many),
        ):
            with self.subTest(args=args, answer=answer):
                code, output = self._boxa(args, answer)
                self.assertEqual(code, 1, output)
                self.assertIn(reason, output)
                self.assertEqual(output.count("inner Docker cleanup failed for"), 1)
                self.assertIn("inner Docker cleanup failed for boxa-alpha;", output)
                self.assertIn(last, output)
                self._assert_removed(names)

    def _assert_refused(self, code: int, output: str) -> None:
        self.assertEqual(code, 1, output)
        self.assertIn(
            "There is no Container boxa-nosuch. Nothing was stopped.", output
        )
        self.assertIn(
            "boxa ls (running), docker ps -a --filter name=boxa- (all)", output
        )
        self.assertNotIn("Cancel", output)
        self.assertEqual(self._destructive_calls(), [])

    def _calls(self) -> list[str]:
        with open(self.docker_log, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def _destructive_calls(self) -> list[str]:
        return [call for call in self._calls() if call.startswith(DESTRUCTIVE)]

    def _write_session(self, container: str) -> str:
        path = os.path.join(self.sessions, f"{container}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"container": container, "active_network_window": None}, fh)
        return path

    @staticmethod
    def _write_bin(directory: str, name: str, body: str) -> None:
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(path, 0o755)

    def _boxa(self, args: list[str], answer: bytes | None = None) -> tuple[int, str]:
        """Run boxa on its own terminal; answer the picker if one opens."""
        with open(self.docker_log, "w", encoding="utf-8"):
            pass
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            os.execvpe("bash", ["bash", CLI, *args], self.env)
        output = b""
        answered = False
        deadline = time.monotonic() + 60
        try:
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], 0.2)[0]:
                    continue
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
                if answer and not answered and b"/q): " in output:
                    answered = True
                    os.write(fd, answer)
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail(f"boxa {args} timed out:\n{output.decode(errors='replace')}")
        finally:
            os.close(fd)
            _, status = os.waitpid(pid, 0)
        return (
            os.waitstatus_to_exitcode(status),
            output.decode(errors="replace").replace("\r\n", "\n"),
        )


if __name__ == "__main__":
    unittest.main()
