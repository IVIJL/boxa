"""Real-PTY coverage of `boxa stop`: named boxes, deleted data, ended Containers."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "docker-run.sh")

# Knows two running Containers and one that has ended. A file in
# $STOP_NAME_STATES changes that: NAME holds the state, NAME.ends-at a part of
# the `docker exec` call during which the Container ends, NAME.inner what the
# inner Docker check prints before it fails, and NAME.warning what the helper
# prints when it succeeds. $STOP_NAME_ONLY replaces all the Containers.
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
names="${STOP_NAME_ONLY:-boxa-alpha boxa-beta}"
filter=.
for arg in "$@"; do
    case "$arg" in
        -a) [ -n "${STOP_NAME_ONLY:-}" ] || names+=' boxa-ended' ;;
        name=*) filter="${arg#name=}" ;;
    esac
done
for name in $names; do
    [[ ! "$name" =~ $filter ]] || printf '%s\n' "$name"
done
"""

DESTRUCTIVE = ("stop ", "rm ", "volume rm ", "kill ")

# "q", an empty answer, Esc, Ctrl-C and the end of input.
CANCELS = (b"q\n", b"\n", b"\x1b\n", b"\x03", b"\x04")
CHOICES = ["1) boxa-alpha", "2) boxa-beta", "3) boxa-ended", "a) * Stop all"]
NO_CONTAINER = "There is no Container boxa-nosuch. Nothing is stopped before you choose."
CLEAN_WARNING = (
    "--clean: the data of the Project you choose is deleted too, "
    "after you type its name."
)
QUESTION = "Type the name of the Project (beta) to go on: "
REFUSED = "Nothing was stopped or deleted."
SUFFIXES = ("history", "docker", "gh", "glab", "jobs", "t3")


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

    def test_picker_says_why_and_a_cancel_stops_nothing(self) -> None:
        for args in (
            ["stop"],
            ["stop", "--clean"],
            ["stop", "nosuch"],
        ):
            for answer in CANCELS:
                with self.subTest(args=args, answer=answer):
                    code, output = self._boxa(args, answer)
                    self.assertEqual(code, 1, output)
                    self.assertEqual(self._destructive_calls(), [])
                    above = output.partition("  1) ")[0]
                    # "* Stop all" never deletes data, so --clean has none.
                    choices = CHOICES[:3] if "--clean" in args else CHOICES
                    self.assertEqual(
                        re.findall(r"^  [a-z0-9]\) .*$", output, re.M),
                        [f"  {choice}" for choice in [*choices, "q) Cancel"]],
                    )
                    self.assertEqual(NO_CONTAINER in above, "nosuch" in args, output)
                    self.assertEqual(CLEAN_WARNING in above, "--clean" in args, output)

    def test_only_the_chosen_container_is_stopped(self) -> None:
        for args in (["stop"], ["stop", "nosuch"]):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"2\n")
                self._assert_clean(code, output, ["beta"])
                self.assertFalse([c for c in self._calls() if c.startswith("volume rm")])
        code, output = self._boxa(["stop", "nosuch"], b"a\n")
        self._assert_clean(code, output, ["alpha", "beta", "ended"])

    def test_clean_deletes_the_chosen_project_after_its_exact_name(self) -> None:
        kept = self._write_artifacts("alpha")
        gone = self._write_artifacts("beta")
        code, output = self._boxa(["stop", "--clean"], b"2\n", confirm=b"beta\n")
        self.assertEqual(code, 0, output)
        self.assertIn(QUESTION, output)
        self.assertIn("Stopped + data removed: boxa-beta", output)
        self.assertNotIn(REFUSED, output)
        self._assert_only_deleted("beta")
        self.assertEqual([p for p in kept if not os.path.exists(p)], [])
        self.assertEqual([p for p in gone if os.path.exists(p)], [])

    def test_clean_says_before_the_question_what_is_deleted(self) -> None:
        _, output = self._boxa(["stop", "--clean"], b"2\n", confirm=b"\n")
        above = output.partition(QUESTION)[0].partition("/q): ")[2]
        for text in (
            "boxa-beta is stopped and this data of the Project beta is deleted:",
            "shell history",
            "the inner Docker: images and volumes, also databases in them",
            "the gh login",
            "the glab login",
            "Jobs",
            "T3 data",
            "routes and HTTPS files",
            "The files of the Project stay.",
        ):
            self.assertIn(text, above)

    def test_clean_with_anything_but_the_exact_name_does_nothing(self) -> None:
        artifacts = self._write_artifacts("alpha") + self._write_artifacts("beta")
        for answer in (
            b"nosuch\n",
            b"alpha\n",
            b"boxa-beta\n",
            b"Beta\n",
            b"bet\n",
            b"beta \n",
            b"y\n",
            b"\n",
            # Ctrl-C and the end of input, also after the name without Enter.
            b"\x03",
            b"beta\x03",
            b"\x04",
            b"beta\x04\x04",
            # There is no second try.
            b"\nbeta\n",
            b"\x03beta\n",
        ):
            with self.subTest(answer=answer):
                code, output = self._boxa(["stop", "--clean"], b"2\n", confirm=answer)
                self._assert_nothing_done(code, output)
                self.assertEqual(output.count(QUESTION), 1, output)
                self.assertEqual(output.splitlines()[-1], REFUSED, output)
                self.assertEqual([p for p in artifacts if not os.path.exists(p)], [])

    def test_no_variable_answers_the_question(self) -> None:
        # The hook of the numbered picker chooses, and still a person must type.
        self.env["BOXA_PICKER_TEST_CHOICE"] = "2"
        for answer in (b"\n", b"2\n", b"\x03"):
            with self.subTest(answer=answer):
                code, output = self._boxa(["stop", "--clean"], confirm=answer)
                self._assert_nothing_done(code, output)
                self.assertIn(QUESTION, output)
                self.assertIn(REFUSED, output)
        code, output = self._boxa(["stop", "--clean"], confirm=b"beta\n")
        self.assertEqual(code, 0, output)
        self._assert_only_deleted("beta")
        # Without a terminal the hook does not even open the picker.
        self._assert_name_needed(*self._boxa_without_terminal(["stop", "--clean"]))

    def test_clean_with_a_name_asks_nothing(self) -> None:
        for args in (["stop", "--clean", "alpha"], ["stop", "alpha", "--clean"]):
            for run in (self._boxa, self._boxa_without_terminal):
                with self.subTest(args=args, run=run.__name__):
                    kept = self._write_artifacts("beta")
                    gone = self._write_artifacts("alpha")
                    code, output = run(args)
                    self.assertEqual(code, 0, output)
                    self.assertIn("Stopped + data removed:boxa-alpha", output)
                    self.assertNotIn("Type the name", output)
                    self._assert_only_deleted("alpha")
                    self.assertEqual([p for p in kept if not os.path.exists(p)], [])
                    self.assertEqual([p for p in gone if os.path.exists(p)], [])

    def test_clean_with_an_unknown_name_is_an_error_without_a_picker(self) -> None:
        for args in (["stop", "nosuch", "--clean"], ["stop", "--clean", "nosuch"]):
            for run in (self._boxa, self._boxa_without_terminal):
                with self.subTest(args=args, run=run.__name__):
                    # On a terminal an open picker would take this answer.
                    answer = (b"1\n",) if run == self._boxa else ()
                    code, output = run(args, *answer)
                    self._assert_nothing_done(code, output)
                    self.assertEqual(
                        output,
                        "ERROR: There is no Container boxa-nosuch."
                        " Nothing was stopped or deleted.\n"
                        "Existing Containers:\n"
                        "  boxa-alpha\n  boxa-beta\n  boxa-ended\n"
                        "For a Project without a Container: boxa remove nosuch\n"
                        "(deletes its data, and its forge and SSH settings too)\n",
                    )

    def test_clean_without_a_name_needs_a_terminal(self) -> None:
        self._assert_name_needed(*self._boxa_without_terminal(["stop", "--clean"]))
        for redirect in ("</dev/null", "2>errors"):
            with self.subTest(redirect=redirect):
                code, output = self._boxa(["stop", "--clean"], b"2\n", redirect)
                if redirect == "2>errors":
                    output += self._read_errors()
                self._assert_name_needed(code, output)

    def test_stop_without_clean_asks_no_second_question(self) -> None:
        for answer, names in ((b"2\n", ["beta"]), (b"a\n", ["alpha", "beta", "ended"])):
            with self.subTest(answer=answer):
                artifacts = self._write_artifacts("alpha") + self._write_artifacts("beta")
                code, output = self._boxa(["stop"], answer)
                self._assert_clean(code, output, names)
                self.assertNotIn("Type the name", output)
                self.assertFalse([c for c in self._calls() if c.startswith("volume rm")])
                self.assertEqual([p for p in artifacts if not os.path.exists(p)], [])

    def test_single_container_is_still_a_question(self) -> None:
        self.env["STOP_NAME_ONLY"] = "boxa-alpha"
        for args in (["stop", "nosuch"], ["stop", "--clean"]):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"q\n")
                self.assertEqual(code, 1, output)
                self.assertIn("  1) boxa-alpha", output)
                self.assertEqual(self._destructive_calls(), [])
        code, output = self._boxa(["stop", "nosuch"], b"1\n")
        self._assert_clean(code, output, ["alpha"])

    def test_without_a_terminal_an_unknown_name_is_an_error(self) -> None:
        self._assert_refused(*self._boxa_without_terminal(["stop", "nosuch"]))
        # A terminal is there, but the input or the messages go elsewhere.
        for redirect in ("</dev/null", "2>errors"):
            with self.subTest(redirect=redirect):
                code, output = self._boxa(["stop", "nosuch"], b"a\n", redirect)
                if redirect == "2>errors":
                    output += self._read_errors()
                self._assert_refused(code, output)

    def test_known_name_still_stops_that_container(self) -> None:
        code, output = self._boxa(["stop", "alpha"])
        self.assertEqual(code, 0, output)
        self.assertEqual(self._destructive_calls(), ["stop boxa-alpha", "rm boxa-alpha"])

    def test_allow_for_stop_closes_only_a_chosen_window(self) -> None:
        for args, reason in (
            (["allow-for", "--stop"], ""),
            (["allow-for", "--stop", "nosuch"], "Container boxa-nosuch is not running."),
            (["allow-for", "--stop", "ended"], "Container boxa-ended is not running."),
        ):
            for answer in CANCELS:
                with self.subTest(args=args, answer=answer):
                    code, output = self._boxa(args, answer)
                    self.assertNotEqual(code, 0, output)
                    self.assertIn(reason, output)
                    self.assertIn("  1) boxa-alpha\n  2) boxa-beta\n  q) Cancel", output)
                    self.assertEqual(self._exec_calls(), [])
            with self.subTest(args=args, answer="2"):
                _, output = self._boxa(args, b"2\n")
                calls = self._exec_calls()
                self.assertTrue(calls, output)
                self.assertFalse([c for c in calls if "boxa-beta" not in c], calls)

    def test_allow_for_with_minutes_keeps_its_picker(self) -> None:
        code, output = self._boxa(["allow-for", "5", "nosuch"], b"q\n")
        self.assertEqual(code, 1, output)
        self.assertIn("Pick a container for allow-for:", output)

    def test_agent_browser_stop_ends_only_a_chosen_session(self) -> None:
        state = self._write_session("boxa-beta")
        for args in (["stop"], ["allow-for", "--stop"]):
            # Without a name, without such a Container, without a session.
            for name in ([], ["nosuch"], ["alpha"]):
                for answer in CANCELS:
                    with self.subTest(args=args, name=name, answer=answer):
                        _, output = self._boxa(["agent-browser", *args, *name], answer)
                        token = name[0] if name else "nowhere"
                        self.assertIn(
                            f"no session for boxa-{token}. Pick another", output
                        )
                        self.assertIn("  1) boxa-beta\n  q) Cancel", output)
                        self.assertTrue(os.path.exists(state), output)
                        self.assertNotIn("for boxa-beta", output)
        code, output = self._boxa(["agent-browser", "stop", "nosuch"], b"q\n")
        self.assertEqual(code, 0, output)
        self.assertIn("No Agent-browser session for boxa-nosuch", output)

        code, output = self._boxa(
            ["agent-browser", "allow-for", "--stop", "nosuch"], b"1\n"
        )
        self.assertIn("for boxa-beta", output)
        other = self._write_session("boxa-alpha")
        code, output = self._boxa(["agent-browser", "stop", "nosuch"], b"2\n")
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(state), output)
        self.assertTrue(os.path.exists(other), output)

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

    def _assert_nothing_done(self, code: int, output: str) -> None:
        self.assertEqual(code, 1, output)
        self.assertEqual(self._destructive_calls(), [], output)
        self.assertEqual(self._exec_calls(), [], output)

    def _assert_name_needed(self, code: int, output: str) -> None:
        self._assert_nothing_done(code, output)
        self.assertIn(
            "ERROR: boxa stop --clean needs the name of the Project without a"
            f" terminal.\n{REFUSED}\n",
            output,
        )
        self.assertNotIn("Cancel", output)

    def _assert_only_deleted(self, name: str) -> None:
        self.assertEqual(
            self._destructive_calls(),
            [f"stop boxa-{name}", f"rm boxa-{name}"]
            + [f"volume rm boxa-{name}-{suffix}" for suffix in SUFFIXES],
        )

    def _write_artifacts(self, project: str) -> list[str]:
        """Write the route and HTTPS files of a Project."""
        config = os.path.join(self.home, ".config", "boxa")
        paths = [
            os.path.join(config, "traefik", "dynamic", f"boxa-{project}-3000.yml"),
            os.path.join(config, "traefik", "dynamic", f"{project}-tls.yml"),
            os.path.join(config, "certs", f"{project}.pem"),
        ]
        for path in paths:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8"):
                pass
        return paths

    def _read_errors(self) -> str:
        with open(os.path.join(self.cwd, "errors"), encoding="utf-8") as fh:
            return fh.read()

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

    def _clear_calls(self) -> None:
        with open(self.docker_log, "w", encoding="utf-8"):
            pass

    def _exec_calls(self) -> list[str]:
        return [call for call in self._calls() if call.startswith("exec ")]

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

    def _boxa_without_terminal(self, args: list[str]) -> tuple[int, str]:
        self._clear_calls()
        result = subprocess.run(
            ["bash", CLI, *args],
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            text=True,
            timeout=60,
        )
        return result.returncode, result.stdout

    def _boxa(
        self,
        args: list[str],
        answer: bytes | None = None,
        redirect: str = "",
        confirm: bytes | None = None,
    ) -> tuple[int, str]:
        """Run boxa on its own terminal; answer the picker if one opens.

        `confirm` answers the question for the name of the Project.
        """
        self._clear_calls()
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            command = f'exec bash "$0" "$@" {redirect}'
            os.execvpe("bash", ["bash", "-c", command, CLI, *args], self.env)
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
                    self.assertEqual(self._destructive_calls(), [])
                    os.write(fd, answer)
                if confirm and b") to go on: " in output:
                    # Nothing may happen before the question is answered.
                    self.assertEqual(self._destructive_calls(), [])
                    os.write(fd, confirm)
                    confirm = None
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
