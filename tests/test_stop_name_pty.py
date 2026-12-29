"""Real-PTY coverage of `boxa stop`: named boxes, deleted data, ended Containers."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import signal
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from boxa_pty_support import CANCELS, ROOT, BoxaPtyTestCase  # noqa: E402

# Knows two running Containers and one that has ended. A file in
# $STOP_NAME_STATES changes that: NAME holds the state, NAME.ends-at a part of
# the `docker exec` call during which the Container ends, NAME.inner what the
# inner Docker check prints before it fails, and NAME.warning what the helper
# prints when it succeeds. The steps of the inner cleanup are the calls
# `exec ... bash -c <script> boxa-stop <nonce> <step> [command]`, and each one
# that runs acknowledges its end. $STOP_NAME_ONLY replaces all the Containers, and
# the ones in $STOP_NAME_MARKED have all marks of a Boxa with exactly their name.
# A `stop` or `rm` in the log of this run, by name or by full ID, counts too.
DOCKER = r"""#!/bin/bash
log="$BOXA_PTY_DOCKER_LOG"
printf '%s\n' "$*" >> "$log"
# The full ID of a name is `d` and the name in hex, filled up with zeros.
id_of() {
    local hex='' i
    for ((i = 0; i < ${#1}; i++)); do printf -v hex '%s%x' "$hex" "'${1:i:1}"; done
    printf 'd%s%0*d' "$hex" "$((63 - ${#hex}))" 0
}
# Set name and id of the Container that an argument names.
find_target() {
    local arg known
    name='' id=''
    for arg in "$@"; do
        for known in ${STOP_NAME_ONLY:-boxa-alpha boxa-beta boxa-ended}; do
            [ "$arg" = "$known" ] \
                || { [ "${#arg}" -eq 64 ] && [ "$arg" = "$(id_of "$known")" ]; } || continue
            name="$known" id="$(id_of "$known")"
            return
        done
    done
}
logged() { grep -qx -e "$1 $2" -e "$1 $(id_of "$2")" "$log"; }
state_of() {
    if logged stop "$1"; then
        echo exited
    elif [ -f "$STOP_NAME_STATES/$1" ]; then
        cat "$STOP_NAME_STATES/$1"
    elif [ "$1" = boxa-ended ]; then
        echo exited
    else
        echo running
    fi
}
case "${1:-}" in
    inspect)
        find_target "${@: -1}"
        [ -n "$name" ] && ! logged rm "$name" || exit 1
        case "$*" in
            *.State.StartedAt*'{{json (index .Config "StopTimeout")}}'*)
                echo "$id /$name 2026-12-28T10:00:00.123456789Z $(state_of "$name") 45" ;;
            *'{{println "id" .Id}}'*)
                printf '%s\n' "id $id" "name /$name" "started 2026-12-28T10:00:00.123456789Z" \
                    "state $(state_of "$name")"
                project="${name#boxa-}"
                [[ " ${STOP_NAME_MARKED:-} " == *" $name "* ]] || project=foreign
                printf '%s\n' "hostname \"$project\"" "env \"BOXA_PROJECT_NAME=$project\"" \
                    "env \"BOXA_PROJECT_HOST_PATH=/work/$project\"" "bind \"/work/$project:/work/$project\"" \
                    "bind \"boxa-$project-docker:/home/node/.local/share/docker\"" "auto false" end ;;
            *.State.Status*) state_of "$name" ;;
        esac
        exit 0 ;;
    exec)
        find_target "$@"
        ends_at="$STOP_NAME_STATES/$name.ends-at"
        command="$*"
        command="${command//"$id"/$name}"
        if [ -f "$ends_at" ] && [[ "$command" == *"$(cat "$ends_at")"* ]]; then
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
            result=no-daemon
        fi
        while [ "$#" -gt 0 ] && [ "$1" != boxa-stop ]; do shift; done
        case "${3:-}" in
            probe) : "${result:=grace-0}" ;;
            helper) result=present ;;
            cleanup)
                echo "Stopping Compose project: demo"
                cat "$STOP_NAME_STATES/$name.warning" >&2 2>/dev/null
                result=0 ;;
        esac
        [ -z "${3:-}" ] || printf '\nboxa-stop-ack %s %s %s end\n' "$2" "$3" "$result" >&2
        exit 0 ;;
    ps) ;;
    volume)
        if [ "$2" = ls ]; then
            for name in boxa-alpha boxa-beta boxa-ended; do
                printf "$name-%s\n" history docker gh glab jobs t3
            done
        fi
        exit 0 ;;
    *) exit 0 ;;
esac
names="${STOP_NAME_ONLY:-boxa-alpha boxa-beta}"
filter=.
with_id=''
for arg in "$@"; do
    case "$arg" in
        -a) [ -n "${STOP_NAME_ONLY:-}" ] || names+=' boxa-ended' ;;
        name=*|id=*) filter="${arg#*=}" ;;
        '{{.Names}}\t{{.ID}}') with_id=1 ;;
    esac
done
for name in $names; do
    id="$(id_of "$name")"
    [[ "$name" =~ $filter || "$id" = "$filter" ]] || continue
    ! logged rm "$name" || continue
    printf '%s\n' "$name${with_id:+$'\t'$id}"
done
"""


def container_id(name: str) -> str:
    """The full ID that the stand-in gives the Container."""
    return f"d{name.encode().hex()}".ljust(64, "0")

CHOICES = ["1) boxa-alpha", "2) boxa-beta", "3) boxa-ended", "a) * Stop all"]
NO_CONTAINER = "There is no Container boxa-nosuch. Nothing is stopped before you choose."
CLEAN_WARNING = (
    "--clean: the data of the Project you choose is deleted too, "
    "after you type its name."
)
QUESTION = "Type the name of the Project (beta) to go on: "
REFUSED = "Nothing was stopped or deleted."
SUFFIXES = ("history", "docker", "gh", "glab", "jobs", "t3")


class StopNamePtyTest(BoxaPtyTestCase):
    docker = DOCKER

    def setUp(self) -> None:
        super().setUp()
        self.sessions = os.path.join(
            self.home, ".local", "state", "boxa", "agent-browser", "sessions"
        )
        self.states = os.path.join(self.home, "states")
        for path in (self.sessions, self.states):
            os.makedirs(path)
        self.env["STOP_NAME_STATES"] = self.states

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

    def test_ctrl_c_right_after_the_question_is_not_lost(self) -> None:
        # A Ctrl-C between the prompt and the read must not wait for an Enter.
        # It hits that moment in a few of a hundred tries.
        picker = os.path.join(ROOT, "lib", "picker.sh")
        script = (
            "trap 'exit 1' INT; . \"$0\"; "
            "picker::confirm --prompt Type: --expect beta --refusal REFUSED || exit 1"
        )
        for attempt in range(150):
            pid, fd = pty.fork()
            if pid == 0:
                signal.signal(signal.SIGINT, signal.SIG_DFL)
                os.execvp("bash", ["bash", "-c", script, picker])
            output = b""
            sent = False
            deadline = time.monotonic() + 10
            try:
                while select.select([fd], [], [], deadline - time.monotonic())[0]:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                    if not sent and b"Type:" in output:
                        os.write(fd, b"\x03")
                        sent = True
                else:
                    os.kill(pid, signal.SIGKILL)
                    self.fail(f"Ctrl-C was lost in attempt {attempt}: {output!r}")
            finally:
                os.close(fd)
                _, status = os.waitpid(pid, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 1, output)
            self.assertIn(b"REFUSED", output)

    def test_the_answer_can_take_its_time(self) -> None:
        # The read wakes up every second; what was typed so far must stay.
        for first in (b"be", b"be\x04"):
            with self.subTest(first=first):
                script = (
                    '. "$0"; picker::confirm --prompt Type: --expect beta --refusal REFUSED'
                )
                pid, fd = pty.fork()
                if pid == 0:
                    os.execvp(
                        "bash",
                        ["bash", "-c", script, os.path.join(ROOT, "lib", "picker.sh")],
                    )
                output = b""
                while b"Type:" not in output:
                    output += os.read(fd, 4096)
                os.write(fd, first)
                time.sleep(2.3)
                os.write(fd, b"ta\n")
                _, status = os.waitpid(pid, 0)
                os.close(fd)
                self.assertEqual(os.waitstatus_to_exitcode(status), 0)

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
        self.assertEqual(self._destructive_calls(), ["stop #boxa-alpha", "rm #boxa-alpha"])

    def _similar_names(self) -> None:
        self.env["STOP_NAME_ONLY"] = "boxa-a-b boxa-a_b boxa-foo.bar"
        self.env["STOP_NAME_MARKED"] = "boxa-a_b"

    def test_picker_offers_exact_names_and_a_choice_is_no_bulk_stop(self) -> None:
        self._similar_names()
        for answer, stopped in (
            (b"q\n", None), (b"\x03", None), (b"1\n", "boxa-a-b"), (b"2\n", "boxa-a_b"),
        ):
            with self.subTest(answer=answer):
                code, output = self._boxa(["stop"], answer)
                above = output.partition("  1) ")[0]
                self.assertIn("LEFT ALONE: boxa-foo.bar, its state is running.", above)
                self.assertIn("because its hostname is not foo.bar.", above)
                self.assertEqual(
                    re.findall(r"^  [a-z0-9]\) .*$", output, re.M),
                    ["  1) boxa-a-b", "  2) boxa-a_b", "  a) * Stop all", "  q) Cancel"],
                )
                self.assertNotIn("INCOMPLETE", output)
                self.assertEqual(code, 0 if stopped else 1, output)
                self.assertEqual(
                    self._destructive_calls(),
                    [f"stop #{stopped}", f"rm #{stopped}"] if stopped else [],
                )

    def test_name_that_fits_two_containers_opens_no_picker(self) -> None:
        self._similar_names()
        for args, untouched in (
            (["stop", "a_b"], "Nothing was stopped."),
            (["stop", "a_b", "--clean"], REFUSED),
        ):
            with self.subTest(args=args):
                code, output = self._boxa(args, b"1\n")
                self.assertEqual(code, 1, output)
                self.assertEqual(self._destructive_calls(), [])
                self.assertIn(
                    f"The name a_b fits two Containers, boxa-a_b and boxa-a-b. {untouched}\n",
                    output,
                )
                self.assertNotIn("1) ", output)
                self.assertNotIn("boxa-foo.bar", output)
                # The refusal is the same without a terminal.
                self.assertEqual((code, output), self._boxa_without_terminal(args))

    def test_exact_name_without_the_project_still_opens_the_picker(self) -> None:
        self.env["STOP_NAME_ONLY"] = self.env["STOP_NAME_MARKED"] = "boxa-a_b"
        code, output = self._boxa(["stop", "a_b"], b"1\n")
        self.assertEqual(code, 0, output)
        self.assertIn(
            "There is no Container boxa-a-b. Nothing is stopped before you choose.",
            output.partition("  1) boxa-a_b")[0],
        )
        self.assertEqual(self._destructive_calls(), ["stop #boxa-a_b", "rm #boxa-a_b"])

    def test_stop_all_of_the_picker_is_partial_with_an_unproven_name(self) -> None:
        self._similar_names()
        code, output = self._boxa(["stop"], b"a\n")
        self.assertEqual(code, 1, output)
        self._assert_removed(["a-b", "a_b"])
        self.assertEqual(output.count("LEFT ALONE: "), 1, output)
        self.assertIn("INCOMPLETE: left alone and not stopped, see above: boxa-foo.bar\n", output)

    def test_clean_offers_no_name_that_is_not_one_of_a_project(self) -> None:
        self._similar_names()
        code, output = self._boxa(["stop", "--clean"], b"q\n")
        self._assert_nothing_done(code, output)
        self.assertEqual(
            re.findall(r"^  [a-z0-9]\) .*$", output, re.M), ["  1) boxa-a-b", "  q) Cancel"]
        )
        self.assertEqual(output.count("and --clean finds the data by that name."), 2, output)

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
        for moment in (" probe", " helper /", " cleanup /"):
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

    def test_browser_closeout_works_in_the_verified_container(self) -> None:
        # The closeout script and the broker are the real ones. `boxa stop` has
        # verified a full ID, the direct command knows only the name.
        for args, target in (
            (["stop", "alpha"], "#boxa-alpha"),
            (["agent-browser", "stop", "alpha"], "boxa-alpha"),
        ):
            with self.subTest(args=args):
                state = self._write_session(
                    "boxa-alpha",
                    bridge_pid_in_container=4242,
                    host_allow_ip="192.0.2.1",
                    cdp_port_host=9333,
                )
                code, output = self._boxa(args)
                self.assertEqual(code, 0, output)
                self.assertFalse(os.path.exists(state), output)
                calls = self._exec_calls()
                self.assertIn(f"exec {target} kill 4242", calls)
                self.assertIn(
                    f"exec -u root {target} /usr/local/bin/"
                    "stop-agent-browser-host-allow 192.0.2.1 9333",
                    calls,
                )
                other = "#boxa-alpha" if target == "boxa-alpha" else "boxa-alpha"
                self.assertEqual([c for c in calls if f" {other} " in c], [])

    def _calls(self) -> list[str]:
        """The calls, with a full ID shown as `#<name>`."""
        calls = super()._calls()
        for name in self.env.get("STOP_NAME_ONLY", "boxa-alpha boxa-beta boxa-ended").split():
            calls = [c.replace(container_id(name), f"#{name}") for c in calls]
        return calls

    def _set(self, name: str, value: str) -> None:
        with open(os.path.join(self.states, name), "w", encoding="utf-8") as fh:
            fh.write(f"{value}\n")

    def _assert_removed(self, names: list[str]) -> None:
        # The all-Container path stops in parallel, so in any order.
        self.assertEqual(
            sorted(c for c in self._destructive_calls() if "boxa-" in c),
            sorted(f"{verb} #boxa-{name}" for verb in ("stop", "rm") for name in names),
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
            [f"stop #boxa-{name}", f"rm #boxa-{name}"]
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

    def _exec_calls(self) -> list[str]:
        return [call for call in self._calls() if call.startswith("exec ")]

    def _write_session(self, container: str, **values: object) -> str:
        path = os.path.join(self.sessions, f"{container}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(
                {"container": container, "active_network_window": None, **values},
                fh,
                indent=2,
            )
        return path


if __name__ == "__main__":
    unittest.main()
