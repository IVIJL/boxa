"""Real-PTY coverage of `boxa remove`: the picker and the question after it."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from boxa_pty_support import CANCELS, ROOT, BoxaPtyTestCase  # noqa: E402

# Keeps the names of the volumes in the file $REMOVE_VOLUMES, and the Containers
# in $REMOVE_CONTAINERS as lines of "name state". A Container holds its volumes.
# A call that matches the regular expression $REMOVE_FAILS gets no answer, after the
# number of matching ones in $REMOVE_ANSWERS.
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$BOXA_PTY_DOCKER_LOG"
if [ -n "${REMOVE_FAILS:-}" ] && [[ "$*" =~ $REMOVE_FAILS ]] \
        && [ "$(grep -cE -- "$REMOVE_FAILS" "$BOXA_PTY_DOCKER_LOG")" -gt "${REMOVE_ANSWERS:-0}" ]; then
    echo "Cannot connect to the Docker daemon" >&2
    exit 1
fi
case "${1:-}" in
    ps)
        while read -r name state; do
            [[ " $* " == *" name=^$name$ "* ]] || continue
            [[ "$state" != exited || " $* " == *" -a "* ]] || continue
            printf '%s\n' "$name"
        done < "$REMOVE_CONTAINERS"
        exit 0 ;;
    rm)
        if [ "$2" = "${REMOVE_KEEPS:-}" ]; then
            echo "Error response from daemon: driver failed" >&2
            exit 1
        fi
        grep -v -- "^$2 " "$REMOVE_CONTAINERS" > "$REMOVE_CONTAINERS.tmp"
        mv "$REMOVE_CONTAINERS.tmp" "$REMOVE_CONTAINERS"
        exit 0 ;;
    volume) ;;
    *) exit 0 ;;
esac
case "${2:-}" in
    ls) cat "$REMOVE_VOLUMES" ;;
    inspect) grep -qxF -- "${3:-}" "$REMOVE_VOLUMES" ;;
    rm)
        while read -r name _; do
            [[ "$3" != "$name"-* ]] || held=true
        done < "$REMOVE_CONTAINERS"
        if [ "${held:-}" = true ] || [ "$3" = "${REMOVE_KEEPS:-}" ]; then
            echo "Error response from daemon: remove $3: volume is in use - [c0ffee]" >&2
            exit 1
        fi
        grep -vxF -- "${3:-}" "$REMOVE_VOLUMES" > "$REMOVE_VOLUMES.tmp"
        mv "$REMOVE_VOLUMES.tmp" "$REMOVE_VOLUMES" ;;
esac
"""

SUFFIXES = ("history", "docker", "gh", "glab", "jobs", "t3")
STORES = ("projects.json", "forge.conf", "ssh.conf", "ssh-key-registry")
ORPHAN = "/work/my orphan"
PATHS = {"alpha": "/work/alpha", "beta": "/work/beta", "orphan": ORPHAN}
CHOICES = [f"1) {ORPHAN}", "2) alpha", "3) beta", "a) * Remove all", "q) Cancel"]
REFUSED = "Nothing was deleted."
ALL_QUESTION = 'Type "remove all" to go on: '
DATA = (
    "  - shell history",
    "  - the inner Docker: images and volumes, also databases in them",
    "  - the gh login",
    "  - the glab login",
    "  - Jobs",
    "  - T3 data: threads, settings, worktrees",
    "  - routes and HTTPS files",
)
START_AGENT = (
    'source "$1/lib/ssh.sh"; _boxa::ssh_ensure_project_agent "$2" >&2'
    ' && echo "$SSH_AGENT_PID"'
)


class RemovePtyTest(BoxaPtyTestCase):
    """Projects alpha and beta, and a path that only the settings know."""

    docker = DOCKER

    def setUp(self) -> None:
        super().setUp()
        self.config = os.path.join(self.home, ".config", "boxa")
        self.volumes = os.path.join(self.home, "volumes")
        # A known order of the picker.
        self.containers = os.path.join(self.home, "containers")
        self.env.update(
            LC_ALL="C",
            REMOVE_VOLUMES=self.volumes,
            REMOVE_CONTAINERS=self.containers,
        )
        self.agents: dict[str, int] = {}
        self.untouched: dict[str, object] | None = None
        self.addCleanup(self._kill_agents)
        self._fill()

    # --- One Project ---------------------------------------------------------

    def test_exact_name_removes_only_that_project_like_remove_name(self) -> None:
        code, by_name = self._boxa(["remove", "beta"])
        self.assertEqual(code, 0, by_name)
        self.assertNotIn(" to go on: ", by_name)
        expected = self._contents()
        calls = self._destructive_calls()
        self.assertEqual(calls, [f"volume rm boxa-beta-{s}" for s in SUFFIXES])

        self._fill()
        code, output = self._boxa(["remove"], b"3\n", confirm=b"beta\n")
        self.assertEqual(code, 0, output)
        self.assertNotIn(REFUSED, output)
        self.assertEqual(self._destructive_calls(), calls)
        self.assertEqual(self._contents(), expected)
        # What is printed after the question is the output of `remove beta`.
        self.assertEqual(output.partition("(beta) to go on: beta\n")[2], by_name)
        self._assert_left("alpha", "orphan")

    def test_a_path_without_a_name_asks_for_that_path(self) -> None:
        code, output = self._boxa(
            ["remove"], b"1\n", confirm=ORPHAN.encode() + b"\n"
        )
        self.assertEqual(code, 0, output)
        self.assertIn(f"Type the path of the Project ({ORPHAN}) to go on: ", output)
        self.assertEqual(self._destructive_calls(), [])
        self._assert_left("alpha", "beta")

    def test_a_project_with_only_settings_is_offered(self) -> None:
        self._write(self.volumes, "")
        code, output = self._boxa(["remove"], b"2\n", confirm=b"alpha\n")
        self.assertEqual(code, 0, output)
        self.assertIn("  2) alpha\n", output)
        self._assert_left("beta", "orphan")

    def test_a_name_with_several_paths_still_opens_the_path_picker(self) -> None:
        both = {"/work/beta": "beta", "/other/beta": "beta"}
        for then, left in (
            (b"1\n", ["/other/beta"]),
            (b"a\n", []),
            (b"q\n", ["/other/beta", "/work/beta"]),
            (b"\x03", ["/other/beta", "/work/beta"]),
        ):
            with self.subTest(then=then):
                self._fill()
                self._write_projects(both)
                code, output = self._boxa(
                    ["remove"], b"4\n", confirm=b"beta\n", then=then
                )
                cancelled = len(left) == 2
                self.assertEqual(code != 0, cancelled, output)
                above, _, below = output.partition("(beta) to go on: ")
                self.assertIn("      /work/beta\n      /other/beta\n", above)
                self.assertIn("a) * Purge all paths", below)
                self.assertEqual(below.count(" to go on: "), 0, output)
                self.assertEqual(self._registered(), left)
                self.assertNotEqual(bool(self._destructive_calls()), cancelled)

    def test_a_stopped_container_goes_with_the_data(self) -> None:
        self._write(self.containers, "boxa-beta exited\nboxa-alpha exited\n")
        code, output = self._boxa(["remove"], b"3\n", confirm=b"beta\n")
        self.assertEqual(code, 0, output)
        above, _, below = output.partition("(beta) to go on: ")
        self.assertIn("\n  - the stopped Container boxa-beta\n", above)
        self.assertNotIn("boxa-alpha", above)
        self.assertIn("\n  Removed Container: boxa-beta\n", below)
        self.assertNotIn("rror", output)
        self.assertEqual(
            self._destructive_calls(),
            ["rm boxa-beta", *(f"volume rm boxa-beta-{s}" for s in SUFFIXES)],
        )
        self.assertEqual(self._containers(), ["boxa-alpha exited"])
        self._assert_left("alpha", "orphan")

    def test_a_running_container_is_refused_after_the_question(self) -> None:
        for state in ("running", "paused"):
            with self.subTest(state=state):
                self._write(self.containers, f"boxa-beta {state}\n")
                code, output = self._boxa(["remove"], b"3\n", confirm=b"beta\n")
                self._assert_nothing_done(code, output)
                # The question must not promise what is refused.
                self.assertNotIn("the stopped Container", output)
                self.assertTrue(
                    output.endswith(
                        "\nContainer boxa-beta is running — stop it first.\n"
                    ),
                    output,
                )

    def test_a_stopped_container_stays_without_the_exact_answer(self) -> None:
        self._write(self.containers, "boxa-beta exited\n")
        for choice in (b"3\n", b"a\n"):
            for answer in (b"\n", b"y\n", b"\x03"):
                with self.subTest(choice=choice, answer=answer):
                    code, output = self._boxa(["remove"], choice, confirm=answer)
                    self._assert_nothing_done(code, output)
                    self.assertEqual(self._containers(), ["boxa-beta exited"])

    def test_a_volume_that_stays_is_an_error_and_keeps_the_settings(self) -> None:
        self.env["REMOVE_KEEPS"] = "boxa-beta-docker"
        code, output = self._boxa(["remove"], b"3\n", confirm=b"beta\n")
        self.assertEqual(code, 1, output)
        self.assertIn("ERROR: volume boxa-beta-docker could not be deleted: ", output)
        self.assertNotIn("Removed volume: boxa-beta-docker", output)
        self._assert_settings_untouched()
        self.assertIn("boxa-beta-docker", self._volumes())

    # --- What the question says ----------------------------------------------

    def test_question_says_what_is_deleted_for_a_name(self) -> None:
        self.assertEqual(
            self._header(b"3\n"),
            [
                "This data of the Project beta is deleted:",
                *DATA,
                "  - agent-browser logs of boxa-beta",
                "  - the registered path /work/beta",
                "  - its forge and SSH settings",
                "  - its ssh-agent",
                "The files of the Project stay.",
            ],
        )

    def test_question_names_no_settings_when_the_name_has_no_path(self) -> None:
        self._write_projects({"/work/alpha": "alpha"})
        for store in STORES[1:]:
            os.unlink(os.path.join(self.config, store))
        self.assertEqual(
            self._header(b"2\n"),
            [
                "This data of the Project beta is deleted:",
                *DATA,
                "  - agent-browser logs of boxa-beta",
                "The files of the Project stay.",
            ],
        )

    def test_question_for_a_path_names_only_what_it_has(self) -> None:
        settings = [
            "  - agent-browser logs of boxa-my-orphan",
            "  - its forge and SSH settings",
            "  - its ssh-agent",
            "The files of the Project stay.",
        ]
        self.assertEqual(
            self._header(b"1\n"), [f"This is deleted for {ORPHAN}:", *settings]
        )
        # The volumes belong to the name of the directory, and go too.
        self._write(self.volumes, "boxa-my-orphan-gh\n")
        self.assertEqual(
            self._header(b"1\n"),
            [
                f"This is deleted for {ORPHAN}, with the data of the Project my-orphan:",
                *DATA,
                *settings,
            ],
        )
        self._write(self.containers, "boxa-my-orphan exited\n")
        self.assertIn("  - the stopped Container boxa-my-orphan", self._header(b"1\n"))

    # --- Remove all ----------------------------------------------------------

    def test_remove_all_deletes_the_listed_projects(self) -> None:
        # delta is known only by its registered path, gamma only by its volume.
        self._write_projects(
            {f"/work/{name}": name for name in ("alpha", "beta", "delta")}
        )
        with open(self.volumes, "a", encoding="utf-8") as fh:
            fh.write("boxa-gamma-history\n")
        code, output = self._boxa(["remove"], b"a\n", confirm=b"remove all\n")
        self.assertEqual(code, 0, output)
        above, _, below = output.partition(ALL_QUESTION)
        listed = re.search(
            r"^These Projects are removed:\n(.*?)^For each of them this is deleted:\n"
            r"(.*?)^The files of the Projects stay\.$",
            above,
            re.M | re.S,
        )
        self.assertIsNotNone(listed, output)
        names = [ORPHAN, "alpha", "beta", "delta", "gamma"]
        self.assertEqual(listed[1].splitlines(), [f"  {name}" for name in names])
        self.assertEqual(
            listed[2].splitlines(),
            [
                "  - its Container, when it is stopped",
                *DATA,
                "  - agent-browser logs",
                "  - its registered paths, forge and SSH settings",
                "  - its ssh-agent",
            ],
        )
        self.assertEqual(
            re.findall(r"^Removing data for project: (.*)$", below, re.M),
            ["my-orphan", "alpha", "beta", "delta", "gamma"],
        )
        self.assertEqual(
            self._destructive_calls(),
            [f"volume rm boxa-{n}-{s}" for n in ("alpha", "beta") for s in SUFFIXES]
            + ["volume rm boxa-gamma-history"],
        )
        self._assert_left()
        self.assertEqual(os.listdir(os.path.join(self.config, "ssh-agents")), [])

    def test_remove_all_goes_on_after_an_error_and_names_the_failed(self) -> None:
        for containers, keeps, reason in (
            (
                "boxa-alpha running\nboxa-zeta exited\n",
                "",
                "Container boxa-alpha is running",
            ),
            (
                "boxa-alpha exited\nboxa-zeta exited\n",
                "boxa-alpha",
                "ERROR: Container boxa-alpha could not be removed: driver failed\n"
                "  No data of the Project was deleted.",
            ),
            (
                "boxa-zeta exited\n",
                "boxa-alpha-history",
                "ERROR: volume boxa-alpha-history could not be deleted: ",
            ),
        ):
            with self.subTest(reason=reason):
                self._fill()
                with open(self.volumes, "a", encoding="utf-8") as fh:
                    fh.write("boxa-zeta-history\n")
                self._write(self.containers, containers)
                self.env["REMOVE_KEEPS"] = keeps
                code, output = self._boxa(["remove"], b"a\n", confirm=b"remove all\n")
                self.assertEqual(code, 1, output)
                self.assertIn(reason, output)
                self.assertTrue(
                    output.endswith(
                        "\nERROR: these Projects were not removed, or only in part:\n"
                        "  alpha\n"
                    ),
                    output,
                )
                self.assertIn("  Removed Container: boxa-zeta\n", output)
                self.assertNotIn("Removed volume: boxa-alpha-history", output)
                self._assert_settings("alpha")
                left = {line.split("-")[1] for line in self._volumes()}
                self.assertEqual(left, {"alpha"})
                self.assertIn("boxa-alpha-history", self._volumes())

    def test_remove_all_is_no_error_when_an_entry_took_the_data_of_another(self) -> None:
        # The path and the name share the volumes; the path goes first.
        self._write(self.volumes, "boxa-my-orphan-history\n")
        self._write_projects({})
        code, output = self._boxa(["remove"], b"a\n", confirm=b"remove all\n")
        self.assertIn("nothing to remove for my-orphan\n", output)
        self.assertEqual(code, 0, output)
        self.assertNotIn("ERROR", output)

    # --- Two similar names ---------------------------------------------------

    def test_an_entry_is_exactly_its_name(self) -> None:
        for choice, name, other in ((b"1\n", "a-b", "a_b"), (b"2\n", "a_b", "a-b")):
            with self.subTest(name=name):
                self._fill_two_names()
                code, output = self._boxa(
                    ["remove"], choice, confirm=name.encode() + b"\n"
                )
                self.assertEqual(code, 0, output)
                self.assertIn("  1) a-b\n  2) a_b\n  a) * Remove all\n", output)
                above, _, below = output.partition(f"\nType the name of the Project ({name})")
                above = above.partition("/q): ")[2].partition("\n\n")[2]
                self.assertEqual(
                    above.strip("\n").splitlines(),
                    [
                        f"This data of the Project {name} is deleted:",
                        *DATA,
                        f"  - the stopped Container boxa-{name}",
                        f"  - agent-browser logs of boxa-{name}",
                        f"  - the registered path /work/{name}",
                        "  - its forge and SSH settings",
                        "  - its ssh-agent",
                        "The files of the Project stay.",
                    ],
                )
                self.assertNotIn(other, below)
                self.assertEqual(
                    self._destructive_calls(),
                    [f"rm boxa-{name}", f"volume rm boxa-{name}-history"],
                )
                self.assertEqual(self._containers(), [f"boxa-{other} exited"])
                self.assertEqual(self._volumes(), [f"boxa-{other}-history"])
                self.assertEqual(self._registered(), [f"/work/{other}"])
                with open(os.path.join(self.config, "forge.conf"), encoding="utf-8") as fh:
                    self.assertEqual(re.findall(r"^\[.*", fh.read(), re.M), [f"[/work/{other}]"])
                self.assertFalse(os.path.exists(self._route(name)))
                self.assertTrue(os.path.exists(self._route(other)))

    def test_remove_all_removes_two_similar_names_separately(self) -> None:
        self._fill_two_names()
        code, output = self._boxa(["remove"], b"a\n", confirm=b"remove all\n")
        self.assertEqual(code, 0, output)
        self.assertEqual(
            re.findall(r"^Removing data for project: (.*)$", output, re.M),
            ["a-b", "a_b"],
        )
        self.assertEqual(
            self._destructive_calls(),
            [
                call
                for name in ("a-b", "a_b")
                for call in (f"rm boxa-{name}", f"volume rm boxa-{name}-history")
            ],
        )
        self.assertEqual((self._volumes(), self._registered()), ([], []))

    def test_an_entry_does_not_take_the_row_of_the_converted_name(self) -> None:
        # The typed name `a_b` takes both, because the folder of the row is a_b.
        self._fill_two_names()
        self._write(self.containers, "")
        self._write(self.volumes, "boxa-a_b-history\n")
        self._write_projects({"/work/a_b": "a-b"})
        self._write(os.path.join(self.config, "forge.conf"), "")
        code, output = self._boxa(["remove"], b"2\n", confirm=b"a_b\n")
        self.assertEqual(code, 0, output)
        self.assertNotIn("registered path", output)
        self.assertEqual(self._destructive_calls(), ["volume rm boxa-a_b-history"])
        self.assertEqual(self._registered(), ["/work/a_b"])

    def test_a_typed_name_that_fits_two_opens_no_picker(self) -> None:
        self._fill_two_names()
        # Two paths for each name would open the picker of the paths.
        self._write_projects(
            {f"/{top}/{n}": n for top in ("one", "two") for n in ("a-b", "a_b")}
        )
        for run in (self._boxa, self._boxa_without_terminal):
            with self.subTest(run=run.__name__):
                code, output = run(["remove", "a_b"])
                self._assert_nothing_done(code, output)
                self.assertTrue(
                    output.startswith("ERROR: The name a_b fits two names, a_b and a-b, "),
                    output,
                )
                self.assertNotIn("/q): ", output)
                self.assertNotIn(" to go on: ", output)
                self.assertEqual(len(self._containers()), 2)

    def test_an_entry_of_the_settings_can_have_any_name(self) -> None:
        # No Container, volume or file can have it, and none of `my-app` goes.
        self._fill_two_names()
        self._write_projects({"/work/my app": "my app"})
        self._write(self.volumes, "boxa-my-app-history\n")
        code, output = self._boxa(["remove"], b"3\n", confirm=b"my app\n")
        self.assertEqual(code, 0, output)
        self.assertIn("Removed projects.json entry: /work/my app\n", output)
        self.assertEqual(self._destructive_calls(), [])
        self.assertEqual(self._registered(), [])

    def test_no_answer_from_docker_ends_before_a_deletion(self) -> None:
        missing = "Nothing was deleted."
        kept = "No data of the Project was deleted."
        for choice, fails, answers, asked, error in (
            # The list.
            (b"2\n", "^volume ls", "0", False,
             f"ERROR: Docker did not list the volumes, so it is not known which Projects there are. {missing}"),
            (b"2\n", "^ps ", "0", False,
             f"ERROR: Docker did not list the running Containers, so it is not known which Projects there are. {missing}"),
            # The question, for a name, a path and all.
            (b"2\n", "^ps -a", "0", False,
             f"ERROR: Docker did not say whether Container boxa-a_b is running. {kept}"),
            (b"a\n", "^ps -a", "1", False,
             f"ERROR: Docker did not say whether Container boxa-a_b is running. {kept}"),
            (b"1\n", "^volume ls", "1", False,
             f"ERROR: Docker did not list the volumes, so it is not known what is deleted for {ORPHAN}. {missing}"),
            # After the answer.
            (b"2\n", "^volume ls", "1", True,
             f"  ERROR: Docker did not list the volumes. {kept}"),
        ):
            with self.subTest(fails=fails, choice=choice, answers=answers):
                self._fill_two_names()
                if ORPHAN in error:
                    self._write(
                        os.path.join(self.config, "forge.conf"), f"[{ORPHAN}]\nforge = on\n"
                    )
                self.env.update(REMOVE_FAILS=fails, REMOVE_ANSWERS=answers)
                code, output = self._boxa(["remove"], choice, confirm=b"a_b\n")
                self._assert_untouched()
                self.assertEqual(code, 1, output)
                self.assertIn(f"\n{error}\n", f"\n{output}")
                self.assertEqual(" to go on: " in output, asked, output)
                self.assertEqual(len(self._containers()), 2)

    # --- Nothing is deleted --------------------------------------------------

    def test_a_cancelled_picker_deletes_nothing(self) -> None:
        for answer in CANCELS:
            with self.subTest(answer=answer):
                code, output = self._boxa(["remove"], answer)
                self._assert_nothing_done(code, output)
                self.assertEqual(
                    re.findall(r"^  [a-z0-9]\) .*$", output, re.M),
                    [f"  {choice}" for choice in CHOICES],
                )
                self.assertNotIn(" to go on: ", output)

    def test_anything_but_the_exact_answer_deletes_nothing(self) -> None:
        for choice, question, wrong in (
            (
                b"3\n",
                "Type the name of the Project (beta) to go on: ",
                (b"alpha", b"boxa-beta", b"Beta", b"bet", b"beta ", b"/work/beta",
                 b"3", b"y", b"remove all"),
            ),
            (
                b"1\n",
                f"Type the path of the Project ({ORPHAN}) to go on: ",
                (b"my orphan", b"my-orphan", b"/work/my", b"/work/my orphan/", b"y"),
            ),
            (
                b"a\n",
                ALL_QUESTION,
                (b"y", b"yes", b"all", b"beta", b"a", b"Remove all", b"* Remove all",
                 b"remove  all"),
            ),
        ):
            right = {b"3\n": b"beta", b"1\n": ORPHAN.encode(), b"a\n": b"remove all"}[
                choice
            ]
            for answer in (
                *(text + b"\n" for text in wrong),
                b"\n",
                # Ctrl-C and the end of input, also after the text without Enter.
                b"\x03",
                right + b"\x03",
                b"\x04",
                right + b"\x04\x04",
                # There is no second try.
                b"\n" + right + b"\n",
                b"\x03" + right + b"\n",
            ):
                with self.subTest(choice=choice, answer=answer):
                    self._fill()
                    code, output = self._boxa(["remove"], choice, confirm=answer)
                    self._assert_nothing_done(code, output)
                    self.assertEqual(output.count(question), 1, output)
                    self.assertEqual(output.splitlines()[-1], REFUSED, output)

    def test_no_variable_answers_the_question(self) -> None:
        # The hook of the numbered picker chooses, and still a person must type.
        for choice in ("3", "a"):
            self.env["BOXA_PICKER_TEST_CHOICE"] = choice
            for answer in (b"\n", b"\x03"):
                with self.subTest(choice=choice, answer=answer):
                    self._fill()
                    code, output = self._boxa(["remove"], confirm=answer)
                    self._assert_nothing_done(code, output)
                    self.assertIn(REFUSED, output)
            # Without a terminal the hook does not even open the picker.
            self._fill()
            self._assert_name_needed(*self._boxa_without_terminal(["remove"]))

    # --- Without a terminal, and with a name ---------------------------------

    def test_without_a_terminal_a_name_is_needed(self) -> None:
        self._assert_name_needed(*self._boxa_without_terminal(["remove"]))
        # A terminal is there, but the input or the messages go elsewhere.
        for redirect in ("</dev/null", "2>errors"):
            with self.subTest(redirect=redirect):
                code, output = self._boxa(["remove"], b"3\n", redirect)
                if redirect == "2>errors":
                    with open(os.path.join(self.cwd, "errors"), encoding="utf-8") as fh:
                        output += fh.read()
                self._assert_name_needed(code, output)

    def test_nothing_to_remove_is_no_error(self) -> None:
        self._kill_agents()
        self._write(self.volumes, "")
        for store in STORES:
            os.unlink(os.path.join(self.config, store))
        for run in (self._boxa, self._boxa_without_terminal):
            with self.subTest(run=run.__name__):
                self.assertEqual(run(["remove"]), (0, "No boxa project data.\n"))

    def test_a_given_name_or_path_is_not_asked_for(self) -> None:
        for target, left in (
            ("beta", ("alpha", "orphan")),
            ("/work/beta", ("alpha", "orphan")),
            (ORPHAN, ("alpha", "beta")),
        ):
            for run in (self._boxa, self._boxa_without_terminal):
                with self.subTest(target=target, run=run.__name__):
                    self._fill()
                    code, output = run(["remove", target])
                    self.assertEqual(code, 0, output)
                    self.assertNotIn(" to go on: ", output)
                    self.assertNotIn("Cancel", output)
                    self._assert_left(*left)

    # --- Helpers -------------------------------------------------------------

    def _fill(self) -> None:
        """Write everything Boxa keeps and start the ssh-agents."""
        self._write(self.containers, "")
        self._write(
            self.volumes,
            "".join(f"boxa-{n}-{s}\n" for n in ("alpha", "beta") for s in SUFFIXES),
        )
        self._write_projects({PATHS[name]: name for name in ("alpha", "beta")})
        for store, line in (
            ("forge.conf", "forge = on"),
            ("ssh.conf", "gate = on"),
            ("ssh-key-registry", "key = /keys/one"),
        ):
            self._write(
                os.path.join(self.config, store),
                "\n".join(f"[{path}]\n{line}\n" for path in PATHS.values()),
            )
        for name in ("alpha", "beta"):
            self._write(self._route(name), "")
        for name, path in PATHS.items():
            if name not in self.agents or not self._alive(name):
                started = subprocess.run(
                    ["bash", "-c", START_AGENT, "_", ROOT, path],
                    env=self.env,
                    stdout=subprocess.PIPE,
                    text=True,
                    check=True,
                )
                self.agents[name] = int(started.stdout)
        self.untouched = self._state()

    def _fill_two_names(self) -> None:
        """Only `a-b` and `a_b`, each with a Container, a volume and settings."""
        names = ("a-b", "a_b")
        self._write(self.containers, "".join(f"boxa-{n} exited\n" for n in names))
        self._write(self.volumes, "".join(f"boxa-{n}-history\n" for n in names))
        self._write_projects({f"/work/{name}": name for name in names})
        for store in STORES[1:]:
            path = os.path.join(self.config, store)
            if os.path.exists(path):
                os.unlink(path)
        self._write(
            os.path.join(self.config, "forge.conf"),
            "\n".join(f"[/work/{name}]\nforge = on\n" for name in names),
        )
        for name in names:
            self._write(self._route(name), "")

    def _route(self, name: str) -> str:
        return os.path.join(self.config, "traefik", "dynamic", f"boxa-{name}-3000.yml")

    @staticmethod
    def _write(path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _write_projects(self, projects: dict[str, str]) -> None:
        self._write(
            os.path.join(self.config, "projects.json"),
            json.dumps(
                {
                    "version": 1,
                    "projects": {
                        path: {"name": name, "lastSeen": "now"}
                        for path, name in projects.items()
                    },
                }
            ),
        )

    def _containers(self) -> list[str]:
        with open(self.containers, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def _volumes(self) -> list[str]:
        with open(self.volumes, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def _registered(self) -> list[str]:
        with open(os.path.join(self.config, "projects.json"), encoding="utf-8") as fh:
            return sorted(json.load(fh)["projects"])

    def _alive(self, name: str) -> bool:
        try:
            os.kill(self.agents[name], 0)
        except ProcessLookupError:
            return False
        return True

    def _kill_agents(self) -> None:
        for name in self.agents:
            if self._alive(name):
                os.kill(self.agents[name], signal.SIGKILL)

    def _contents(self) -> dict[str, bytes]:
        """The settings, the route files and the volumes, as far as they exist."""
        contents = {}
        for path in (
            *(os.path.join(self.config, store) for store in STORES),
            *(self._route(name) for name in ("alpha", "beta")),
            self.volumes,
        ):
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    contents[path] = fh.read()
        return contents

    def _state(self) -> dict[str, object]:
        """The contents, whether a file was written at all, and the agents."""
        state: dict[str, object] = dict(self._contents())
        for store in STORES:
            path = os.path.join(self.config, store)
            if os.path.exists(path):
                info = os.stat(path)
                state[f"{store} written"] = (info.st_ino, info.st_mtime_ns)
        state["agents"] = {name: self._alive(name) for name in self.agents}
        return state

    def _header(self, choice: bytes) -> list[str]:
        """What stands between the picker and the question."""
        _, output = self._boxa(["remove"], choice, confirm=b"\n")
        self.assertIn(" to go on: ", output)
        above = output.partition("/q): ")[2].partition("\nType the ")[0]
        return above.partition("\n\n")[2].strip("\n").splitlines()

    def _boxa(self, *args: object, **kwargs: object) -> tuple[int, str]:
        # A test may have changed the files since _fill.
        self.untouched = self._state()
        return super()._boxa(*args, **kwargs)  # type: ignore[arg-type]

    def _boxa_without_terminal(self, args: list[str]) -> tuple[int, str]:
        self.untouched = self._state()
        return super()._boxa_without_terminal(args)

    def _assert_untouched(self) -> None:
        super()._assert_untouched()
        self.assertEqual(self._state(), self.untouched)

    def _assert_nothing_done(self, code: int, output: str) -> None:
        self.assertEqual(code, 1, output)
        self._assert_untouched()
        self.assertTrue(all(self._alive(name) for name in self.agents))

    def _assert_name_needed(self, code: int, output: str) -> None:
        self._assert_nothing_done(code, output)
        self.assertIn(
            "ERROR: boxa remove needs the name or the path of the Project without a"
            f" terminal.\n{REFUSED}\n",
            output,
        )
        self.assertNotIn("Cancel", output)

    def _assert_settings_untouched(self) -> None:
        """Everything but the volumes is as before."""
        state = self._state()
        assert self.untouched is not None
        for key in state.keys() | self.untouched.keys():
            if key != self.volumes:
                self.assertEqual(state.get(key), self.untouched.get(key), key)

    def _assert_settings(self, *names: str) -> None:
        """Only these Projects keep their settings, routes and ssh-agent."""
        named = sorted(set(names) - {"orphan"})
        self.assertEqual(self._registered(), [PATHS[name] for name in named])
        for store in STORES[1:]:
            with open(os.path.join(self.config, store), encoding="utf-8") as fh:
                sections = re.findall(r"^\[(.*)\]$", fh.read(), re.M)
            self.assertEqual(sorted(sections), sorted(PATHS[name] for name in names))
        self.assertEqual({n for n in self.agents if self._alive(n)}, set(names))
        self.assertEqual(
            [n for n in ("alpha", "beta") if os.path.exists(self._route(n))], named
        )

    def _assert_left(self, *names: str) -> None:
        """Only these Projects keep their data, settings and ssh-agent."""
        self._assert_settings(*names)
        owners = {line.split("-")[1] for line in self._volumes()}
        self.assertLessEqual(owners, set(names) - {"orphan"})


if __name__ == "__main__":
    unittest.main()
