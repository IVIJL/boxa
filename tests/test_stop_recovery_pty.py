"""The recovery window of an interactive `boxa stop`, on a real pty.

`boxa` is typed at the prompt of an interactive shell, as an owner does. The whole
CLI runs from a copy of the repo with shorter limits for a Docker that does not
answer, and with the clock of the countdown in a file. Only the copy has that clock,
the real code reads /proc/uptime and nothing else. No case waits for the countdown.
"""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from boxa_pty_support import ROOT, BoxaPtyTestCase  # noqa: E402

# A Container is $S/box/<name> with "<ID> <start time> <state>". $S/hook.<word> is
# sourced before the answer to that call: ps, inspect, marks (the query of the
# emergency stop), stop, rm, or a step inside: probe, helper, cleanup, late.
DOCKER = r"""#!/bin/bash
S="$RECOVERY_STATE"
find_box() {
    local file
    for file in "$S"/box/*; do
        [ -f "$file" ] || continue
        read -r id started state < "$file"
        name="${file##*/}"
        [ "$1" != "$name" ] && [ "$1" != "$id" ] || return 0
    done
    name='' id='' state=''
    return 1
}
box() { printf '%s\n' "$*" > "$S/new.$$"; mv "$S/new.$$" "$S/box/$name"; }
ack() { printf '\nboxa-stop-ack %s %s %s end\n' "$nonce" "$step" "$1" >&2; exit 0; }
hook() { [ ! -f "$S/hook.$1" ] || . "$S/hook.$1"; }
log() { printf '%s\n' "$*" >> "$S/log"; }
cmd="$1"
find_box "${@: -1}"
case "$cmd" in
    ps)
        hook ps
        all='' pattern=. only=''
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -a) all=1 ;;
                --format) format="$2"; shift ;;
                --filter) case "$2" in name=*) pattern="${2#name=}" ;; id=*) only="${2#id=}" ;; esac; shift ;;
            esac
            shift
        done
        for file in "$S"/box/*; do
            [ -f "$file" ] || continue
            read -r id started state < "$file"
            name="${file##*/}"
            [[ "$name" =~ $pattern ]] && [ "${only:-$id}" = "$id" ] || continue
            [ -n "$all" ] || [ "$state" = running ] || continue
            row="${format//'{{.Names}}'/$name}"
            printf '%b\n' "${row//'{{.ID}}'/$id}"
        done ;;
    inspect)
        case "$*" in
            *StopTimeout*)
                hook inspect
                find_box "${@: -1}" || exit 1
                echo "$id /$name $started $state 45" ;;
            *'{{println "id" .Id}}'*)
                hook marks
                find_box "${@: -1}" || exit 1
                project="${name#boxa-}"
                printf '%s\n' "id $id" "name /$name" "started $started" "state $state" \
                    "hostname \"$project\"" "env \"BOXA_PROJECT_NAME=$project\"" \
                    "env \"BOXA_PROJECT_HOST_PATH=/work/$project\"" \
                    "bind \"$(cat "$S/source" 2>/dev/null || echo "/work/$project"):/work/$project\"" \
                    "bind \"boxa-$project-docker:/home/node/.local/share/docker\"" "auto false" end ;;
        esac ;;
    exec)
        [[ "$*" == *" boxa-stop "* ]] || exit 1
        for word in "$@"; do ! find_box "$word" || break; done
        while [ "$1" != boxa-stop ]; do shift; done
        nonce="$2" step="$3"
        shift 3
        [ "$step" != cleanup ] || log "cleanup $name ${*: -1}"
        hook "$step"
        [ "$state" = running ] || exit 1
        case "$step" in
            probe) ack "grace-$(cat "$S/grace" 2>/dev/null || echo 0)" ;;
            helper) ack present ;;
            cleanup) ack 0 ;;
            late) log "late $1"; ack "$(cat "$S/late" 2>/dev/null || echo none)" ;;
        esac ;;
    stop)
        shift
        log "stop $*"
        hook stop
        box "$id $started exited"
        echo "$id" ;;
    rm)
        log "rm $2"
        hook rm
        rm "$S/box/$name" ;;
    *) log "$*" ;;
esac
exit 0
"""

ID, ID2, ID3 = "a1" * 32, "b2" * 32, "c3" * 32
STARTED, LATER = "2026-12-29T10:00:00.5Z", "2026-12-29T11:00:00.5Z"
FORCE, FORCE2 = f"stop -t 10 {ID}", f"stop -t 10 {ID2}"
CLEANUP = "cleanup boxa-app /usr/local/bin/boxa-shutdown-inner"
CLEANUP2 = CLEANUP.replace("app", "beta")
KEYS = "[r] check again  [s] stop now  [c] cancel"
FORCED = "Stopped by force: boxa-app. The Container and all volumes were kept."
LOST = "exit 137\n"  # the client is gone, without a word from inside
SILENT = "exec sleep 20\n"
SHARED = "wsl/docker-desktop-bind-mounts"

LIMITS = {
    "BOXA_DOCKER_QUERY_LIMIT_MS": 2000,
    "BOXA_DOCKER_PROBE_LIMIT_MS": 2000,
    "BOXA_BOUNDED_GRACE_MS": 200,
    "BOXA_STOP_READY_LIMIT_MS": 300,
    "BOXA_STOP_CLEANUP_MIN_MS": 300,
    "BOXA_STOP_CLEANUP_MARGIN_MS": 0,
    "BOXA_STOP_FORCE_LIMIT_MS": 300,
    # tests/stop-recovery.sh has the cases for the gap.
    "BOXA_STOP_RECOVERY_GAP_MS": 9000000,
    "BOXA_STOP_RECOVERY_TICK_MS": 20,
}
# The clock in ms from a file. With `gate` it holds the controller right before a
# value that ends the countdown, so that something else can happen at that moment.
CLOCK = r"""
_boxa::recover_clock() {
    local raw=''
    { read -r raw < "$RECOVERY_STATE/clock"; } 2>/dev/null || return 1
    if [ "$raw" -ge 1120000 ] && [ -e "$RECOVERY_STATE/gate" ]; then
        : > "$RECOVERY_STATE/at-gate"
        while [ -e "$RECOVERY_STATE/gate" ]; do sleep 0.02 || true; done
    fi
    recover_now="$raw"
}
"""
BASE = 1000000


class Session:
    """One interactive shell with one command line typed into it."""

    def __init__(self, case: StopRecoveryTest, line: str) -> None:
        self.case, self.output = case, ""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.chdir(case.cwd)
            argv = ["bash", "--norc", "--noprofile", "-i", "-c", f"{line}; printf 'exit=%s\\n' \"$?\""]
            os.execvpe("bash", argv, case.env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
        self.status: int | None = None

    def read(self, limit: float) -> bool:
        """One chunk. False at the end of the output."""
        if not select.select([self.fd], [], [], limit)[0]:
            return True
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            return False
        self.output += chunk.decode(errors="replace").replace("\r\n", "\n")
        return bool(chunk)

    def wait_for(self, text: str) -> None:
        limit = time.monotonic() + 8
        while text not in self.output:
            if time.monotonic() > limit or not self.read(0.05):
                self.close()
                self.case.fail(f"no {text!r} in:\n{self.output}")

    def pause(self, seconds: float = 0.12) -> None:
        """Several rounds of the controller."""
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            self.read(0.02)

    def type(self, keys: bytes) -> None:
        os.write(self.fd, keys)

    def close(self) -> None:
        if self.status is None:
            os.close(self.fd)
            with_kill = time.monotonic() + 3
            while os.waitpid(self.pid, os.WNOHANG) == (0, 0):
                if time.monotonic() > with_kill:
                    os.kill(self.pid, signal.SIGKILL)
                time.sleep(0.01)
            self.status = 0

    def finish(self) -> int:
        """Read to the end. Returns the exit status of the command."""
        limit = time.monotonic() + 8
        while self.read(0.05):
            if time.monotonic() > limit:
                self.close()
                self.case.fail(f"no end:\n{self.output}")
        self.close()
        found = re.findall(r"exit=(\d+)", self.output)
        self.case.assertEqual(len(found), 1, self.output)
        return int(found[0])


class StopRecoveryTest(BoxaPtyTestCase):
    docker = DOCKER

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = os.path.join(tmp.name, "boxa")
        os.makedirs(os.path.join(cls.root, "scripts"))
        shutil.copy(os.path.join(ROOT, "docker-run.sh"), cls.root)
        for name in ("lib", "config"):
            shutil.copytree(os.path.join(ROOT, name), os.path.join(cls.root, name))
        cls._write_bin(os.path.join(cls.root, "scripts"), "sweep-oom-events.sh", "#!/bin/sh\nexit 0\n")
        # The look at a translated Project path, which tests/test_stop_force_pty.py
        # proves. Here only its answer matters.
        cls._write_bin(
            os.path.join(cls.root, "lib"), "stop-force-proof.sh", 'cat "$RECOVERY_STATE/proof"\n'
        )
        path = os.path.join(cls.root, "lib", "deadline.sh")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for key, value in LIMITS.items():
            text, count = re.subn(rf"^( *{key})=(\$\(\(.*?\)\)|\d+)", rf"\g<1>={value}", text, flags=re.M)
            assert count == 1, key
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(os.path.join(cls.root, "lib", "stop-recovery.sh"), "a", encoding="utf-8") as fh:
            fh.write(CLOCK)
        cls.cli = os.path.join(cls.root, "docker-run.sh")

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = tmp.name
        self.env.update(RECOVERY_STATE=self.state, TERM="dumb")
        self.reset()

    def reset(self) -> None:
        for name in os.listdir(self.state):
            path = os.path.join(self.state, name)
            shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
        os.makedirs(os.path.join(self.state, "box"))
        self.box("boxa-app", ID)
        self.clock(0)
        self.write("log", "")

    def write(self, name: str, text: str) -> None:
        path = os.path.join(self.state, name)
        with open(f"{path}.new", "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(f"{path}.new", path)

    def box(self, name: str, ident: str, started: str = STARTED, state: str = "running") -> None:
        self.write(os.path.join("box", name), f"{ident} {started} {state}\n")

    def clock(self, elapsed: int) -> None:
        self.write("clock", f"{BASE + elapsed}\n")

    def exists(self, name: str) -> bool:
        return os.path.exists(os.path.join(self.state, name))

    def text(self, name: str) -> str:
        with open(os.path.join(self.state, name), encoding="utf-8") as fh:
            return fh.read()

    def trace(self) -> list[str]:
        """Every call that changes something, in order."""
        return [line for line in self.text("log").splitlines() if not line.startswith("late ")]

    def start(self, args: str = "stop app", line: str = "{cli} {args}") -> Session:
        session = Session(self, line.format(cli=f"bash {self.cli}", args=args))
        self.addCleanup(session.close)
        return session

    def window(self, args: str = "stop app", shown: str = "boxa-app 120 s") -> Session:
        """A command whose recovery window is open. Nothing was stopped by force."""
        session = self.start(args)
        session.wait_for(f"Emergency stop in: {shown}  ")
        self.assertFalse([call for call in self.trace() if call.startswith("stop -t")])
        return session

    # --- The ordinary stop ----------------------------------------------------

    def test_healthy_stops_have_no_window(self) -> None:
        for args in ("stop app", "stop --all"):
            with self.subTest(args):
                self.reset()
                session = self.start(args)
                self.assertEqual(session.finish(), 0, session.output)
                self.assertEqual(self.trace(), [CLEANUP, f"stop {ID}", f"rm {ID}"])
                self.assertNotIn("STALLED", session.output)
                self.assertNotIn("Emergency", session.output)
                self.assertIn("Stopped:boxa-app", session.output)

    def test_a_confirmed_failure_and_a_longer_grace_have_no_window(self) -> None:
        self.write("hook.cleanup", "ack 1\n")
        session = self.start()
        self.assertEqual(session.finish(), 1)
        self.assertEqual(self.trace(), [CLEANUP, f"stop {ID}", f"rm {ID}"])
        self.assertIn("inner Docker cleanup failed for boxa-app; continuing", session.output)
        self.assertNotIn("STALLED", session.output)
        # A service with 2 s of grace may need longer than the shortest limit here.
        self.reset()
        self.write("grace", "2")
        self.write("hook.cleanup", "sleep 0.7\n")
        session = self.start()
        self.assertEqual(session.finish(), 0)
        self.assertEqual(self.trace(), [CLEANUP, f"stop {ID}", f"rm {ID}"])
        self.assertNotIn("STALLED", session.output)

    # --- The end of the countdown and the choices -------------------------------

    def test_the_countdown_ends_with_one_verified_emergency_stop(self) -> None:
        self.write("hook.probe", LOST)
        session = self.window()
        for text in (
            "STALLED: The result of the check of the inner Docker of boxa-app was lost.",
            f"  Full ID:      {ID}\n",
            f"  Started:      {STARTED}\n",
            "  Project path: /work/app\n",
            "nothing inside was started. No outer stop was sent.",
            "Without an answer in 120 s it stops this Container by force",
            "Writes in\nprogress and unsaved work can be lost.",
            KEYS,
        ):
            self.assertIn(text, session.output)
        self.clock(119999)
        session.wait_for("boxa-app 1 s")
        session.pause()
        self.assertEqual(self.trace(), [])
        self.clock(120000)
        self.assertEqual(session.finish(), 0, session.output)
        self.assertEqual(self.trace(), [FORCE])
        self.assertEqual(self.text("box/boxa-app"), f"{ID} {STARTED} exited\n")
        self.assertIn(FORCED, session.output)
        self.assertIn("Not done or not confirmed: the inner cleanup.", session.output)

    def test_a_choice_acts_at_once_and_older_input_does_not_count(self) -> None:
        self.write("hook.probe", f"sleep 0.2\n{LOST}")
        session = self.start()
        session.type(b"s")
        session.wait_for(KEYS)
        session.pause()
        self.assertEqual(self.trace(), [])
        # A paste and an arrow key are no choice.
        for keys in (b"ss", b"\x1b[1s"):
            session.type(keys)
            session.pause()
        self.assertEqual(self.trace(), [])
        session.type(b"s")
        self.assertEqual(session.finish(), 0, session.output)
        self.assertEqual(self.trace(), [FORCE])

    def test_a_cancel_wins_also_at_the_last_moment(self) -> None:
        for keys, gate in ((b"c", False), (b"\x03", False), (b"c", True), (b"\x03", True)):
            with self.subTest(keys=keys, gate=gate):
                self.reset()
                self.write("hook.probe", LOST)
                session = self.window()
                if gate:
                    self.write("gate", "")
                    self.clock(120000)
                    while not self.exists("at-gate"):
                        session.read(0.02)
                session.type(keys)
                if gate:
                    session.pause(0.05)
                    os.unlink(os.path.join(self.state, "gate"))
                self.assertEqual(session.finish(), 1, session.output)
                self.assertEqual(self.trace(), [])
                self.assertIn("Cancelled. Nothing more is stopped, and nothing is started again.", session.output)
                self.assertIn("boxa-app: no outer stop was sent.", session.output)
                self.assertNotIn("Stopped by force", session.output)

    # --- A trustworthy end ------------------------------------------------------

    def test_a_late_end_of_the_cleanup_goes_on_without_a_repeat(self) -> None:
        for word, code in (("done-0", 0), ("done-1", 1)):
            with self.subTest(word):
                self.reset()
                self.write("hook.cleanup", SILENT)
                session = self.window()
                self.assertIn("STALLED: The inner cleanup of boxa-app did not finish", session.output)
                # The Container answers, but that proves nothing about the cleanup.
                session.type(b"r")
                session.wait_for("no change. Its inner cleanup has not reported an end.")
                self.assertEqual(self.trace(), [CLEANUP])
                self.write("late", word)
                self.clock(15000)
                self.assertEqual(session.finish(), code, session.output)
                self.assertEqual(self.trace(), [CLEANUP, f"stop {ID}", f"rm {ID}"])
                self.assertIn("The inner cleanup of boxa-app has finished.", session.output)
                self.assertEqual("inner Docker cleanup failed" in session.output, code == 1)
                self.assertRegex(self.text("log"), r"late /tmp/\.boxa-stop-[0-9]+\n")

    def test_a_lost_client_does_not_cut_a_configured_grace(self) -> None:
        self.write("grace", "300")
        self.write("hook.cleanup", LOST)
        session = self.window(shown="boxa-app 420 s")
        self.assertIn("(300 s of it are left of the time limit of the cleanup)", session.output)
        self.clock(419999)
        session.wait_for("boxa-app 1 s")
        self.assertEqual(self.trace(), [CLEANUP])
        self.clock(420000)
        self.assertEqual(session.finish(), 0, session.output)
        self.assertEqual(self.trace(), [CLEANUP, FORCE])

    def test_a_look_that_answers_goes_on_with_the_ordinary_stop(self) -> None:
        for step, answer, reason in (
            ("probe", SILENT, "boxa-app did not answer within 0 s about its inner Docker."),
            ("probe", "ack grace-unreadable\n", "The configured stop grace of the Inner containers"),
            ("helper", "ack absent\n", "boxa-app has no shutdown helper of its own"),
        ):
            with self.subTest(reason):
                self.reset()
                self.write(f"hook.{step}", answer)
                session = self.window()
                self.assertIn(f"STALLED: {reason}", session.output)
                self.assertEqual(self.trace(), [])
                os.unlink(os.path.join(self.state, f"hook.{step}"))
                session.type(b"r")
                self.assertEqual(session.finish(), 0, session.output)
                self.assertEqual(self.trace(), [CLEANUP, f"stop {ID}", f"rm {ID}"])
                self.assertIn("boxa-app answers again. The ordinary stop goes on.", session.output)

    def test_no_helper_and_an_unknown_grace_end_with_the_emergency_stop(self) -> None:
        for step, answer in (("probe", "ack grace-unreadable\n"), ("helper", "ack absent\n")):
            with self.subTest(step):
                self.reset()
                self.write(f"hook.{step}", answer)
                session = self.window()
                self.clock(120000)
                self.assertEqual(session.finish(), 0, session.output)
                self.assertEqual(self.trace(), [FORCE])

    def test_a_target_that_stalls_again_does_not_get_its_time_again(self) -> None:
        # The helper is there only for the one look after 60 s.
        self.write(
            "hook.helper",
            'n=$(($(cat "$S/n" 2>/dev/null || echo 0) + 1)); echo "$n" > "$S/n"; [ "$n" = 2 ] || ack absent\n',
        )
        session = self.window()
        self.clock(60000)
        session.wait_for("Without an answer in 60 s it stops")
        session.wait_for("lost. The Container and all volumes are kept.")
        while not re.search(r"in 60 s it stops.*Emergency stop in: boxa-app 60 s", session.output, re.S):
            self.assertTrue(session.read(0.5), session.output)
        self.assertEqual(self.trace(), [])
        self.clock(120000)
        self.assertEqual(session.finish(), 0, session.output)
        self.assertEqual(self.trace(), [FORCE])

    # --- Another run, another directory, no answer --------------------------------

    def test_a_changed_target_gets_no_stop(self) -> None:
        source = f"/run/desktop/mnt/host/{SHARED}/Ubuntu/{'0f' * 32}"
        for label in ("replaced", "started again", "mount", "engine"):
            with self.subTest(label):
                self.reset()
                self.write("hook.probe", LOST)
                if label == "mount":
                    self.write("source", source)
                    self.write("proof", "same 8:48 77\n")
                session = self.window()
                if label == "replaced":
                    self.box("boxa-app", ID3)
                elif label == "started again":
                    self.box("boxa-app", ID, LATER)
                elif label == "mount":
                    self.write("proof", "same 8:48 78\n")
                else:
                    for name in ("ps", "inspect", "marks"):
                        self.write(f"hook.{name}", "exit 1\n")
                self.clock(120000)
                self.assertEqual(session.finish(), 1, session.output)
                self.assertEqual(self.trace(), [])
                self.assertNotIn("Stopped", session.output)
                text = {
                    "replaced": "was replaced by another Container meanwhile",
                    "started again": "was started again meanwhile",
                    "mount": "is not the directory of the first look any more",
                    "engine": "Docker answered with an error about boxa-app",
                }[label]
                self.assertIn(text, session.output)

    def test_one_that_ends_by_itself_gets_the_ordinary_rest(self) -> None:
        # At the next look, and at the end of the countdown.
        for elapsed in (15000, 120000):
            with self.subTest(elapsed):
                self.reset()
                self.write("hook.probe", LOST)
                session = self.window()
                self.box("boxa-app", ID, state="exited")
                self.clock(elapsed)
                self.assertEqual(session.finish(), 0, session.output)
                self.assertEqual(self.trace(), [f"stop {ID}", f"rm {ID}"])
                self.assertIn("boxa-app has ended by itself. The ordinary stop goes on.", session.output)

    def test_without_the_evidence_there_is_no_window(self) -> None:
        down = "".join(f'echo "exit 1" > "$S/hook.{name}"\n' for name in ("ps", "inspect", "marks"))
        for label, setup, text in (
            ("engine", {"hook.probe": down + SILENT}, "UNVERIFIED: Docker answered with an error"),
            ("ownership", {"hook.probe": LOST, "source": "/other"}, "the Project path is not mounted"),
            ("mount", {"hook.probe": LOST, "proof": "no other\n",
                       "source": f"/run/desktop/mnt/host/{SHARED}/Ubuntu/{'0f' * 32}"},
             "is a mount of something else"),
        ):
            with self.subTest(label):
                self.reset()
                for name, value in setup.items():
                    self.write(name, value)
                session = self.start()
                self.assertEqual(session.finish(), 1, session.output)
                self.assertEqual(self.trace(), [])
                self.assertIn(text, session.output)
                self.assertIn("No emergency stop is offered for it", session.output)
                self.assertNotIn("Emergency stop in:", session.output)

    def test_a_lost_answer_to_the_emergency_stop_is_not_repeated(self) -> None:
        for label, hook, code, text in (
            ("pending", SILENT, 1, "Its state is still running. It may still stop later."),
            ("ended", f'box "$id $started exited"\n{SILENT}', 0, "Docker did not confirm the stop in time"),
            ("unknown", f'echo "exit 1" > "$S/hook.marks"\n{SILENT}', 1, "it is gone, started again or changed"),
        ):
            with self.subTest(label):
                self.reset()
                self.write("hook.probe", LOST)
                self.write("hook.stop", hook)
                session = self.window()
                session.type(b"s")
                self.assertEqual(session.finish(), code, session.output)
                self.assertEqual(self.trace(), [FORCE])
                self.assertIn(text, session.output)

    def test_an_emergency_stop_keeps_traefik_and_dns_however_it_ended(self) -> None:
        for label, end, code, text in (
            ("error", "exit 1", 1, "it is not confirmed that this stop ended it"),
            ("confirmed", "exit 0", 0, FORCED),
        ):
            with self.subTest(label):
                self.reset()
                self.box("boxa_traefik", ID2)
                self.box("boxa_dns", ID3)
                self.write("hook.probe", LOST)
                self.write("hook.stop", f'[ "$name" != boxa-app ] || {{ box "$id $started exited"; {end}; }}\n')
                session = self.window()
                session.type(b"s")
                self.assertEqual(session.finish(), code, session.output)
                self.assertIn(text, session.output)
                self.assertEqual(self.trace(), [FORCE])

    def test_a_cancel_after_the_emergency_stop_was_sent_only_watches(self) -> None:
        self.write("hook.probe", LOST)
        self.write("hook.stop", 'sleep 0.2\n')
        session = self.window()
        session.type(b"s")
        while not self.trace():
            session.read(0.01)
        session.type(b"\x03")
        self.assertEqual(session.finish(), 1, session.output)
        self.assertEqual(self.trace(), [FORCE])
        self.assertIn(FORCED, session.output)
        self.assertIn("Cancelled.", session.output)

    def test_a_clock_that_cannot_be_trusted_stops_nothing(self) -> None:
        for label in ("unreadable", "back"):
            with self.subTest(label):
                self.reset()
                self.write("hook.probe", LOST)
                session = self.window()
                if label == "back":
                    self.clock(-1)
                else:
                    os.unlink(os.path.join(self.state, "clock"))
                self.assertEqual(session.finish(), 1, session.output)
                self.assertEqual(self.trace(), [])
                self.assertIn("The monotonic clock of this host cannot be read or went back", session.output)
                self.assertIn("  Then run again: boxa stop app", session.output)

    # --- Several Projects -------------------------------------------------------

    def test_the_healthy_ones_go_on_while_others_wait(self) -> None:
        self.box("boxa-beta", ID2)
        self.box("boxa-healthy", ID3)
        self.write("hook.probe", f'[ "$name" = boxa-healthy ] || {LOST}')
        session = self.start("stop --all")
        session.wait_for("Stopped:boxa-healthy")
        session.wait_for("[1-9] stop one now  [c] cancel all")
        order = re.findall(r"in: 1\) boxa-(\w+) 120 s, 2\) boxa-(\w+) 120 s", session.output)[0]
        self.assertEqual(sorted(order), ["app", "beta"])
        session.type(b"s")
        session.wait_for("Press the number of the one to stop by force now.")
        rest = [CLEANUP.replace("app", "healthy"), f"stop {ID3}", f"rm {ID3}"]
        self.assertEqual(self.trace(), rest)
        session.type(str(order.index("beta") + 1).encode())
        session.wait_for("Stopped by force: boxa-beta.")
        self.assertEqual(self.trace(), [*rest, FORCE2])
        session.type(b"c")
        self.assertEqual(session.finish(), 1, session.output)
        self.assertEqual(self.trace(), [*rest, FORCE2])
        self.assertIn("  boxa-app: no outer stop was sent.", session.output)
        self.assertIn("  boxa-healthy: its stop had finished before.", session.output)
        self.assertNotIn("  boxa-beta:", session.output)

    def test_a_cancel_says_what_was_already_sent(self) -> None:
        self.box("boxa-beta", ID2)
        self.write("hook.probe", f'[ "$name" = boxa-beta ] || {LOST}')
        self.write("hook.stop", SILENT)
        session = self.window("stop --all")
        while f"stop {ID2}" not in self.trace():
            session.read(0.01)
        session.type(b"c")
        self.assertEqual(session.finish(), 1, session.output)
        self.assertEqual(self.trace(), [CLEANUP2, f"stop {ID2}"])
        self.assertIn("  boxa-app: no outer stop was sent.", session.output)
        self.assertRegex(
            session.output, r"boxa-beta: one outer stop was already sent.*its state is running\. The stop can still be"
        )

    def test_the_picker_has_the_window_too(self) -> None:
        self.write("hook.probe", LOST)
        session = self.start("stop")
        session.wait_for("/q): ")
        session.type(b"1\n")
        session.wait_for(KEYS)
        session.type(b"s")
        self.assertEqual(session.finish(), 0, session.output)
        self.assertEqual(self.trace(), [FORCE])

    # --- Who gets a window -------------------------------------------------------

    def test_a_terminal_alone_is_no_owner(self) -> None:
        verified = f"stop app --expect-id {ID} --expect-started {STARTED}"
        for label, args, line in (
            ("a script", "stop app", "bash -c '{cli} {args}; exit $?'"),
            ("a script with job control", "stop app", "bash -m -c '{cli} {args}; exit $?'"),
            ("a program with its own terminal", "stop app",
             "SHELL=/bin/bash script -qec '{cli} {args}' /dev/null"),
            ("in the background", "stop app", "{cli} {args} & wait $!"),
            ("a pipe", "stop app", "{cli} {args} | cat; (exit ${{PIPESTATUS[0]}})"),
            ("input from a file", "stop app", "{cli} {args} </dev/null"),
            ("in a Box", "stop app", "BOXA_PROJECT_NAME=x {cli} {args}"),
            ("deletion of data", "stop app --clean", "{cli} {args}"),
            ("closeout", "stop --all --reason presleep", "{cli} {args}"),
            ("verified", verified, "{cli} {args}"),
        ):
            with self.subTest(label):
                self.reset()
                self.write("hook.probe", LOST)
                self.clock(0)
                session = self.start(args, line)
                self.assertEqual(session.finish(), 1, session.output)
                self.assertEqual(self.trace(), [])
                self.assertNotIn("STALLED", session.output)
                self.assertNotIn("Emergency", session.output)
                self.assertIn("UNKNOWN: The result of the check of the inner Docker", session.output)

    def test_nothing_happens_after_the_command_or_its_terminal_is_gone(self) -> None:
        for how in ("kill", "terminal"):
            with self.subTest(how):
                self.reset()
                self.write("hook.probe", LOST)
                session = self.window()
                # The command leads the group that has the terminal.
                command = os.tcgetpgrp(session.fd)
                self.assertNotEqual(command, session.pid)
                if how == "kill":
                    os.kill(command, signal.SIGKILL)
                else:
                    os.close(session.fd)
                    session.fd = os.open(os.devnull, os.O_RDWR)
                self.clock(120000)
                limit = time.monotonic() + 3
                while os.path.exists(f"/proc/{command}") and time.monotonic() < limit:
                    time.sleep(0.01)
                self.assertFalse(os.path.exists(f"/proc/{command}"))
                time.sleep(0.15)
                self.assertEqual(self.trace(), [])
                session.close()

    # --- The report ----------------------------------------------------------------

    def test_a_verified_stop_reports_a_stall_only_when_asked(self) -> None:
        verified = ["stop", "app", "--expect-id", ID, "--expect-started", STARTED]
        for hook, answer, stall, word in (
            ("probe", LOST, r"probe-lost 0 0 \d+", "unknown"),
            ("probe", "ack grace-unreadable\n", r"grace-unreadable 0 0 \d+", "no-grace"),
            ("helper", "ack unusable\n", r"helper-unusable 0 0 \d+", "no-helper"),
        ):
            for more in ([], ["--report-stalls"]):
                with self.subTest(stall=stall, more=more):
                    self.reset()
                    self.write(f"hook.{hook}", answer)
                    code, report = self.verified([*verified, *more])
                    self.assertEqual(code, 1)
                    self.assertEqual(report[-1], f"boxa-stop 1 {ID} result {word}")
                    found = [line for line in report if " stalled " in line]
                    self.assertEqual(len(found), len(more), report)
                    for line in found:
                        self.assertRegex(line, rf"^boxa-stop 1 {ID} stalled {stall}$")
                    self.assertEqual(self.trace(), [])
        for args in ([*verified[:4], "--report-stalls"], ["stop", "app", "--report-stalls"],
                     [*verified, "--report-stalls", "--force"], [*verified, "--report-stalls=1"]):
            code, report = self.verified(args)
            self.assertNotEqual(code, 0)
            self.assertEqual((report, self.trace()), ([], []))

    def test_the_steps_for_t3_lab(self) -> None:
        verified = ["stop", "app", "--expect-id", ID, "--expect-started", STARTED]
        mount = {"source": f"/run/desktop/mnt/host/{SHARED}/Ubuntu/{'0f' * 32}", "proof": "same 8:48 77\n"}
        down = {f"hook.{name}": "exit 1\n" for name in ("ps", "inspect", "marks")}
        ended, other, later = (ID, STARTED, "exited"), (ID3, STARTED, "running"), (ID, LATER, "running")
        done, force = [f"stop {ID}", f"rm {ID}"], ["emergency sent", "emergency stopped"]
        late = ("--recovery-look", "cleanup-silent", "123")
        # The step, what is there, and then the status, the end of the report and each change.
        for args, files, box, code, report, trace in (
            (["--recovery-check"], {}, None, 0, ["eligible direct"], []),
            (["--recovery-check"], mount, None, 0, ["eligible 8:48/77"], []),
            (["--recovery-check"], {}, (ID, STARTED, "paused"), 1, ["blocked state"], []),
            (["--recovery-check"], {"source": "/other"}, None, 1, ["blocked owner"], []),
            (["--recovery-check"], down, None, 1, ["blocked docker"], []),
            (["--recovery-check"], {}, ended, 0, ["recheck ended"], []),
            (["--recovery-check"], {}, other, 1, ["result changed"], []),
            (["--recovery-check"], {}, (), 1, ["result gone"], []),
            ([*late, "false"], {}, None, 0, ["recheck same"], []),
            ([*late, "false"], {"late": "done-1"}, None, 0, ["recheck done-1"], []),
            (["--recovery-look", "helper-failed", "1", "false"], {}, None, 0, ["recheck same"], []),
            (["--recovery-look", "helper-failed", "1", "true"], {}, None, 0, ["recheck ready"], []),
            (["--recovery-look", "probe-lost", "1", "false"], {}, later, 1, ["result changed"], []),
            (["--recovery-resume", "ready"], {}, None, 0, ["result stopped"], [CLEANUP, *done]),
            (["--recovery-resume", "ended"], {}, ended, 0, ["result stopped"], done),
            (["--recovery-resume", "done-1"], {}, None, 1, ["result stopped-errors"], done),
            (["--recovery-resume", "ready"], {}, later, 1, ["result changed"], []),
            (["--recovery-emergency", "direct"], {}, None, 0, force, [FORCE]),
            (["--recovery-emergency", "8:48/77"], mount, None, 0, force, [FORCE]),
            (["--recovery-emergency", "direct"], {"hook.stop": SILENT}, None, 1,
             ["emergency sent", "emergency pending"], [FORCE]),
            (["--recovery-emergency", "8:48/78"], mount, None, 1, [], []),
            (["--recovery-emergency", "direct"], {}, later, 1, ["result changed"], []),
            (["--recovery-emergency", "direct"], down, None, 1, ["blocked docker"], []),
            (["--recovery-emergency", "direct"], {}, ended, 0, ["recheck ended"], []),
        ):
            with self.subTest(args=args, files=list(files), box=box):
                self.reset()
                for name, text in files.items():
                    self.write(name, text)
                if box:
                    self.box("boxa-app", *box)
                elif box == ():
                    os.unlink(os.path.join(self.state, "box", "boxa-app"))
                status, lines = self.verified([*verified, *args])
                lines = [line.removeprefix(f"boxa-stop 1 {ID} ") for line in lines]
                lines = [line for line in lines if not line.startswith(("step ", "long "))]
                self.assertEqual((status, lines, self.trace()), (code, report, trace))
        # One that stalls again says so, as the first run does.
        self.reset()
        self.write("hook.probe", LOST)
        status, lines = self.verified([*verified, "--recovery-resume", "ready"])
        self.assertEqual((status, lines[-1], self.trace()), (1, f"boxa-stop 1 {ID} result unknown", []))
        self.assertRegex(lines[-2], rf"^boxa-stop 1 {ID} stalled probe-lost 0 0 \d+$")

    def test_no_other_shape_is_a_step_of_the_recovery(self) -> None:
        verified = ["stop", "app", "--expect-id", ID, "--expect-started", STARTED]
        force = [*verified, "--recovery-emergency", "direct"]
        for args in (
            ["stop", "app", "--recovery-emergency", "direct"], [*verified[:4], "--recovery-emergency", "direct"],
            ["stop", "--all", "--recovery-emergency", "direct"], [*verified, "--recovery-emergency"],
            [*verified, "--recovery-emergency", "/work/app"], [*verified, "--recovery-emergency=direct"],
            [*force, "--force"], [*verified, "--report-stalls", *force[-2:]], [*verified, "--recovery-resume", "done-1000"],
            [*verified, "--recovery-look", "other", "1", "true"], [*verified, "--recovery-now"],
        ):
            with self.subTest(args):
                status, lines = self.verified(args)
                self.assertNotEqual(status, 0)
                self.assertEqual((lines, self.trace()), ([], []))
        # Only the host has the Docker of the Containers.
        self.env["BOXA_PROJECT_NAME"] = "x"
        for args in (force, [*verified, "--recovery-check"]):
            status, lines = self.verified(args)
            self.assertNotEqual(status, 0)
            self.assertEqual((lines, self.trace()), ([], []))

    def verified(self, args: list[str]) -> tuple[int, list[str]]:
        done = subprocess.run(
            ["bash", self.cli, *args], cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=20, start_new_session=True,
        )
        return done.returncode, done.stdout.splitlines()


if __name__ == "__main__":
    unittest.main()
