"""The verified stop of T3 Lab: one Container, by full ID and start time.

The whole CLI runs from a copy of the repo against a stand-in `docker`, on its
own and through the Lab's runner. No Docker, no shared services, no terminal.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts/t3-host-lab"), str(ROOT / "scripts")]

import stopping  # noqa: E402
import t3  # noqa: E402

ID, OTHER = "a" * 64, "b" * 64
START = "2026-12-29T08:00:00.123456789Z"
LATER = "2026-12-29T09:00:00.123456789Z"
CHANGES = ("stop", "rm", "exec", "update", "kill", "volume", "run", "create", "start", "network")

# A Container is the file containers/NAME with "ID START STATE STOPTIMEOUT".
# `hook` has a pattern in its first line: the first call that matches runs the
# rest of the file instead of or before its own work.
DOCKER = r"""#!/bin/bash
S="$STOP_STATE"
call="$*"
printf '%s\n' "${call//$'\n'/ }" >> "$S/log"
if { read -r pattern < "$S/hook"; } 2>/dev/null && [[ "$call" =~ $pattern ]] \
        && mv "$S/hook" "$S/hook.used" 2>/dev/null; then
    source <(tail -n +2 "$S/hook.used")
fi
find_target() {
    local file
    for file in "$S"/containers/*; do
        [ -f "$file" ] || continue
        read -r id started state grace < "$file"
        name="${file##*/}"
        [ "$1" != "$name" ] && [ "$1" != "$id" ] || return 0
    done
    return 1
}
case "$1" in
    ps)
        all='' format='{{.ID}}' pattern=.
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -a|-aq) all=1 ;;
                --format) format="$2"; shift ;;
                --filter) case "$2" in name=*) pattern="${2#name=}" ;; id=*) only="${2#id=}" ;; esac; shift ;;
            esac
            shift
        done
        for file in "$S"/containers/*; do
            [ -f "$file" ] || continue
            read -r id started state grace < "$file"
            name="${file##*/}"
            [[ "$name" =~ ${pattern//\//} ]] && [ "${only:-$id}" = "$id" ] || continue
            [ -n "$all" ] || [ "$state" = running ] || continue
            row="${format//'{{.Names}}'/$name}"
            row="${row//'{{.State}}'/$state}"
            printf '%b\n' "${row//'{{.ID}}'/$id}"
        done ;;
    inspect)
        find_target "${@: -1}" || { echo "Error: No such object" >&2; exit 1; }
        case "$call" in
            *StartedAt*StopTimeout*) echo "$id /$name $started $state $grace" ;;
            *StartedAt*) echo "$id $started" ;;
            *State.Status*) echo "$state" ;;
        esac ;;
    stop) find_target "${@: -1}" && echo "$id $started exited $grace" > "$S/containers/$name" ;;
    rm)
        find_target "${@: -1}" || exit 1
        [ "$state" != running ] || exit 1
        rm "$S/containers/$name" ;;
    exec)
        [[ "$call" == *" boxa-stop "* ]] || exit 0
        while [ "$1" != boxa-stop ]; do shift; done
        result=''
        case "$3" in
            probe) result="grace-$(cat "$S/grace" 2>/dev/null || echo 0)" ;;
            helper) result=present ;;
            cleanup) result="$(cat "$S/cleanup" 2>/dev/null || echo 0)" ;;
        esac
        printf '\nboxa-stop-ack %s %s %s end\n' "$2" "$3" "$result" >&2 ;;
esac
"""

# Stands in for docker-run.sh: says that it is inside its work, waits until the
# test releases its Project, and only then removes the Container and reports.
# `out` is its last act, so the log never has fewer runs open than there are.
HELD_CLI = r"""#!/bin/bash
S="$STOP_STATE"
shift
if [ "$*" = --shared-if-idle ]; then
    echo shared >> "$S/runs"
    echo "boxa-stop 1 shared ok"
    exit 0
fi
echo "in $$ $*" >> "$S/runs"
for ((i = 0; i < 500; i++)); do
    [ ! -e "$S/go-$1" ] || break
    sleep .01
done
[ -e "$S/go-$1" ] || exit 1
rm "$S/containers/boxa-$1"
echo "boxa-stop 1 $3 result stopped"
echo "out $$ $1" >> "$S/runs"
"""


class VerifiedStop(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.boxa = Path(tmp.name) / "boxa"
        cls.boxa.mkdir()
        shutil.copy2(ROOT / "docker-run.sh", cls.boxa)
        for name in ("lib", "config", "scripts"):
            shutil.copytree(ROOT / name, cls.boxa / name, symlinks=True,
                            ignore=shutil.ignore_patterns("t3-client", "__pycache__"))
        cls._script(cls.boxa / "scripts/sweep-oom-events.sh", '#!/bin/sh\necho SWEEP >> "$STOP_STATE/log"\n')

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        (self.state / "containers").mkdir(parents=True)
        fake = Path(tmp.name) / "bin"
        fake.mkdir()
        self._script(fake / "docker", DOCKER)
        for name in ("curl", "sudo", "ss", "xhost", "notify-send"):
            self._script(fake / name, "#!/bin/sh\nexit 0\n")
        env = {key: value for key, value in os.environ.items() if not key.startswith(("BOXA_", "XDG_"))}
        env.update(HOME=tmp.name, PATH=f"{fake}:{env['PATH']}", STOP_STATE=str(self.state), LC_ALL="C.UTF-8")
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(t3, "ROOT", self.boxa))
        self.container("boxa-app")
        self.container("boxa-other", OTHER)
        self.container("boxa_traefik", "c" * 64)
        self.container("boxa_dns", "d" * 64)

    @staticmethod
    def _script(path: Path, text: str) -> None:
        path.write_text(text)
        path.chmod(0o755)

    def container(self, name: str, cid: str = ID, started: str = START, state: str = "running", grace: str = "45"):
        (self.state / "containers" / name).write_text(f"{cid} {started} {state} {grace}\n")

    def exists(self, name: str) -> bool:
        return (self.state / "containers" / name).exists()

    def hook(self, pattern: str, script: str) -> None:
        (self.state / "hook").write_text(f"{pattern}\n{script}\n")

    def calls(self) -> list[str]:
        log = self.state / "log"
        return log.read_text().splitlines() if log.exists() else []

    def changes(self) -> list[str]:
        return [call for call in self.calls() if call.split()[0] in CHANGES]

    def boxa_cli(self, *args: str) -> tuple[int, list[str], str]:
        (self.state / "log").unlink(missing_ok=True)
        done = subprocess.run(["bash", self.boxa / "docker-run.sh", "stop", *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30, start_new_session=True)
        return done.returncode, done.stdout.splitlines(), done.stderr

    def verified(self, cid: str = ID, started: str = START, name: str = "app"):
        return self.boxa_cli(name, "--expect-id", cid, "--expect-started", started)

    # --- The CLI ----------------------------------------------------------------

    def test_stops_only_the_expected_container(self) -> None:
        code, report, err = self.verified()
        self.assertEqual((code, report), (0, [f"boxa-stop 1 {ID} {line}" for line in (
            "step check", "step prepare", "step inner", "step outer", "step remove", "result stopped")]), err)
        self.assertIn("Stopped:boxa-app", err)
        self.assertFalse(self.exists("boxa-app"))
        for name in ("boxa-other", "boxa_traefik", "boxa_dns"):
            self.assertTrue(self.exists(name))
        calls = self.calls()
        self.assertRegex(calls[0], r"^inspect --type container .* boxa-app$")
        self.assertFalse([call for call in calls if OTHER in call or "boxa-other" in call or "boxa_" in call], calls)
        self.assertTrue(all(ID in call for call in self.changes()), calls)
        # An OOM record of this Container is archived while it still exists.
        self.assertEqual(calls.count("SWEEP"), 1)
        self.assertLess(calls.index("SWEEP"), calls.index(f"rm {ID}"))

    def test_another_id_or_start_is_left_alone(self) -> None:
        for label, cid, started, word in (("other ID", OTHER, START, "changed"),
                                          ("other start", ID, LATER, "changed"),
                                          ("other fraction", ID, START.replace("789Z", "788Z"), "changed")):
            with self.subTest(label):
                code, report, err = self.verified(cid, started)
                self.assertNotEqual(code, 0)
                self.assertEqual(report[-1], f"boxa-stop 1 {cid} result {word}", err)
                self.assertEqual((self.changes(), self.calls().count("SWEEP")), ([], 0))
                self.assertTrue(self.exists("boxa-app"))
        # The ID has another name now, then a Container that nobody has any more.
        for cid, result in ((ID, (1, "unverified")), ("e" * 64, (0, "gone"))):
            code, report, _ = self.verified(cid, name="missing")
            self.assertEqual((code, report[-1]), (result[0], f"boxa-stop 1 {cid} result {result[1]}"))
            self.assertEqual(self.changes(), [])

    def test_a_new_start_or_container_during_the_stop_is_left_alone(self) -> None:
        for label, change in (("started again", f"{ID} {LATER}"), ("replaced", f"{OTHER} {LATER}")):
            with self.subTest(label):
                self.container("boxa-app")
                self.hook(r"^exec .* cleanup ", f'echo "{change} running 45" > "$S/containers/boxa-app"')
                code, report, err = self.verified()
                self.assertEqual((code, report[-1]), (1, f"boxa-stop 1 {ID} result changed"), err)
                self.assertFalse([call for call in self.calls() if call.split()[0] in ("stop", "rm")])
                self.assertTrue(self.exists("boxa-app"))

    def test_only_the_exact_shapes_are_taken(self) -> None:
        good = ["app", "--expect-id", ID, "--expect-started", START]
        for args in (good[:3], good[1:], good[:4], [*good, "--clean"], [*good, "--all"], [*good, "app"],
                     ["--all", *good[1:]], [*good, "--reason", "x"], [*good, "--shared-if-idle"],
                     ["app", f"--expect-id={ID}", "--expect-started", START], ["app", *good[3:], *good[1:3]],
                     ["app", "--expect-id", ID[:12], *good[3:]], ["app", "--expect-id", ID.upper(), *good[3:]],
                     [*good[:4], ""], [*good[:4], "now"], [*good[:4], "0001-01-01T00:00:00Z"],
                     ["../app", *good[1:]], ["", *good[1:]], ["boxa app", *good[1:]], [*good, "--force"],
                     ["--shared-if-idle", "app"], ["--shared-if-idle", "--all"], ["--shared-if-idle=1"]):
            with self.subTest(args):
                code, report, _ = self.boxa_cli(*args)
                self.assertNotEqual(code, 0)
                self.assertEqual((report, self.calls()), ([], []))

    def test_problems_have_their_own_result(self) -> None:
        (self.state / "cleanup").write_text("1")
        code, report, _ = self.verified()
        self.assertEqual((code, report[-1]), (1, f"boxa-stop 1 {ID} result stopped-errors"))
        self.assertFalse(self.exists("boxa-app"))
        self.container("boxa-app", grace="-1")
        code, report, _ = self.verified()
        self.assertEqual((code, report[-1], self.changes()), (1, f"boxa-stop 1 {ID} result no-grace", []))
        self.container("boxa-app", grace="broken")
        code, report, _ = self.verified()
        self.assertEqual((code, report[-1], self.changes()), (1, f"boxa-stop 1 {ID} result unverified", []))

    def test_a_long_grace_is_reported_without_the_shared_services(self) -> None:
        (self.state / "grace").write_text("500")
        _, report, err = self.verified()
        lab = next(line for line in report if " long " in line).split()
        self.assertEqual(lab[-1], "500")
        self.assertIn(f"can take up to {lab[-2]} s", err)
        self.container("boxa-app")
        code, out, err = self.boxa_cli("app")
        self.assertEqual(code, 0, err)
        usual = int(err.partition("can take up to ")[2].split()[0])
        # 25 s and 10 s for each of two services, six queries and ten graces less.
        self.assertGreater(usual - int(lab[-2]), 70)

    def test_the_shared_services_stop_only_when_no_project_runs(self) -> None:
        code, report, _ = self.boxa_cli("--shared-if-idle")
        self.assertEqual((code, report, self.changes()), (0, ["boxa-stop 1 shared ok"], []))
        for name in ("boxa-app", "boxa-other"):
            (self.state / "containers" / name).unlink()
        self.hook(r"^stop boxa_traefik", "exit 1")
        code, report, _ = self.boxa_cli("--shared-if-idle")
        self.assertEqual((code, report), (1, ["boxa-stop 1 shared unclear"]))
        code, report, _ = self.boxa_cli("--shared-if-idle")
        self.assertEqual((code, report), (0, ["boxa-stop 1 shared ok"]))
        self.assertEqual(self.changes(), ["stop boxa_traefik", "rm boxa_traefik", "stop boxa_dns", "rm boxa_dns"])
        self.assertNotIn("SWEEP", self.calls())
        self.hook(r"^ps ", "exit 1")
        self.assertEqual(self.boxa_cli("--shared-if-idle")[:2], (1, ["boxa-stop 1 shared unclear"]))

    def test_the_usual_stop_has_no_report_and_the_help_no_new_flag(self) -> None:
        with patch.dict(os.environ, STOP_VERIFIED="true", STOP_SHARED_ONLY="true", _BOXA_BOUNDED_REPORT_FD="1",
                        STOP_EXPECT_NAME="other", STOP_EXPECT_ID=OTHER, STOP_EXPECT_STARTED=START):
            code, out, err = self.boxa_cli("app")
        self.assertEqual((code, out), (0, ["Stopping container boxa-app...", "Stopped:boxa-app"]), err)
        self.assertTrue(self.exists("boxa-other"))
        # The next command sweeps the OOM events, whatever a verified stop left out.
        self.assertIn("SWEEP", self.calls())
        _, out, _ = self.boxa_cli("--help")
        self.assertTrue(out)
        self.assertNotRegex("\n".join(out), "expect|shared-if")

    # --- The runner of the Lab against the real CLI -------------------------------

    def test_the_lab_reads_the_result_of_the_real_cli(self) -> None:
        target = "boxa-app", ID, START
        turn = stopping.Turn(stopping.Gate(lambda *_: True, False), Path("/p/app"), target, False)
        self.assertEqual(stopping.stop(*target, turn=turn)[0], stopping.STOPPED)
        self.assertEqual(stopping.stop(*target, turn=turn)[0], stopping.GONE)
        self.container("boxa-app", started=LATER)
        self.assertEqual(stopping.stop(*target, turn=turn)[0], stopping.CHANGED)
        self.container("boxa-app", grace="-1")
        self.assertEqual(stopping.stop(*target, turn=turn)[0], stopping.RUNNING)
        self.assertTrue(stopping.shared())
        self.assertTrue(self.exists("boxa_traefik"))

    def test_three_cli_processes_are_inside_their_work_at_once(self) -> None:
        import controls

        cli = self.state / "cli"
        cli.mkdir()
        self._script(cli / "docker-run.sh", HELD_CLI)
        targets = [(Path(f"/p/p{n}"), (f"boxa-p{n}", str(n) * 64, START.replace("00.1", f"0{n}.1")))
                   for n in range(5)]
        for _, (name, cid, started) in targets:
            self.container(name, cid, started)
        results: list[object] = []

        def runs() -> list[list[str]]:
            log = self.state / "runs"
            return [line.split() for line in log.read_text().splitlines()] if log.exists() else []

        def wait_for(check, what: str) -> None:
            limit = time.monotonic() + 3
            while not check():
                self.assertLess(time.monotonic(), limit, f"{what}: {runs()} {rows()} {results}")
                time.sleep(.01)

        def release(*projects: str) -> None:
            for project in projects:
                (self.state / f"go-{project}").touch()

        def rows() -> dict[str, str]:
            return {row["name"]: row["state"] for row in record.view()["operation"]["rows"]}

        def work() -> None:
            try:
                results.append(stopping.stop_many(
                    "stopAll", targets, controls.stop_box, lambda *_: True))
            except Exception as exc:  # noqa: BLE001 - shown by the assertion below
                results.append(exc)

        # The fake `docker` has no mounts and no identity file, so that check is out.
        with patch.object(t3, "ROOT", cli), patch.object(t3, "STATE", self.state / "locks"), \
                patch.object(controls, "current"), \
                patch.object(stopping, "RECORD", stopping.Record()) as record:
            lab = threading.Thread(target=work)
            lab.start()
            try:
                wait_for(lambda: len(runs()) >= 3, "three inside")
                time.sleep(.3)  # room for a fourth one, which must not come
                inside = runs()
                self.assertEqual(sorted(run[2] for run in inside), ["p0", "p1", "p2"])
                self.assertEqual([run[0] for run in inside], ["in"] * 3)
                pids = {int(run[1]) for run in inside}
                self.assertEqual(len(pids), 3)
                # Three live processes, each the leader of its own session.
                self.assertEqual({os.getsid(pid) for pid in pids}, pids)
                self.assertEqual(rows(), {"p0": "working", "p1": "working", "p2": "working",
                                          "p3": "queued", "p4": "queued"})

                release("p1")
                wait_for(lambda: rows()["p1"] == stopping.STOPPED, "the second one is final")
                self.assertEqual((rows()["p0"], rows()["p2"]), ("working", "working"))
                first = next(int(run[1]) for run in inside if run[2] == "p0")
                self.assertEqual(os.getsid(first), first)
                self.assertEqual(results, [])
                wait_for(lambda: any(run[2:3] == ["p3"] for run in runs()), "the next one starts")
                self.assertNotIn(["shared"], runs())
                release("p0", "p2", "p3", "p4")
                lab.join(5)
            finally:
                release("p0", "p1", "p2", "p3", "p4")
                lab.join(8)
        self.assertEqual(results, [{root: stopping.STOPPED for root, _ in targets}])

        log = runs()
        self.assertCountEqual([run[2:] for run in log if run[0] == "in"],
                              [[root.name, "--expect-id", cid, "--expect-started", started]
                               for root, (_, cid, started) in targets])
        now = most = 0
        for run in log:
            now += {"in": 1, "out": -1}.get(run[0], 0)
            most = max(most, now)
        self.assertEqual((now, most), (0, 3))
        self.assertEqual((log.count(["shared"]), log[-1]), (1, ["shared"]))

    def test_the_limit_of_the_lab_ends_its_own_run_only(self) -> None:
        self.hook(r"^exec .* cleanup ", "trap '' TERM HUP INT; echo \"$BASHPID\" > \"$S/client\"; "
                                        "while :; do sleep .1; done")
        other = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        runs = []
        with patch.object(stopping, "LIMIT", 1.5), patch.object(stopping, "GRACE", .4), \
                patch.object(stopping, "_end", side_effect=lambda proc, end=stopping._end: (
                    end(proc), runs.append(list(stopping._session(proc.pid))))):
            start = time.monotonic()
            target = "boxa-app", ID, START
            turn = stopping.Turn(stopping.Gate(lambda *_: True, False), Path("/p/app"), target, False)
            state, text = stopping.stop(*target, turn=turn)
            self.assertLess(time.monotonic() - start, 6)
        self.assertEqual(state, stopping.UNVERIFIED)
        self.assertIn("přestal", text)
        self.assertEqual(runs, [[]])
        self.assertTrue((self.state / "client").exists())
        self.assertIsNone(other.poll())
        self.assertTrue(self.exists("boxa-app"))


if __name__ == "__main__":
    unittest.main()
