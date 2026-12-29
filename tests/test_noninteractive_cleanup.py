"""`boxa stop` and `boxa remove` never ask for a password for browser leftovers.

The whole CLI and the real Agent-browser broker run from a copy of the repo on a
terminal of their own. `docker`, `sudo`, `ufw` and `xhost` are stand-ins: `sudo`
records every call, permits what the test says and asks on the terminal like the
real one when it is not told `-n`. The processes of a session are `sleep`s.
"""

from __future__ import annotations

import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_stop_expected import DOCKER, ID, OTHER, ROOT, START, stopping, t3  # noqa: E402

STAMP = "20261229T080000Z"
LOGS = ("netlog.json", "proxy.log", "summary.md")

# `permit` and `reject` are patterns for the command, `closed` lists the
# directories that only the other user may enter, `password` stands for a person
# who types it.
SUDO = r"""#!/bin/bash
S="$STOP_STATE"
printf '%s\n' "$*" >> "$S/sudo"
if [ "$1" = -n ]; then
    shift
    permit="$(cat "$S/permit" 2>/dev/null)" || { echo "sudo: a password is required" >&2; exit 1; }
elif [ -e "$S/password" ]; then
    permit=.
else
    printf '[sudo] password: ' > /dev/tty
    read -r -t .1 _ < /dev/tty
    exit 1
fi
[ "$1" != -u ] || shift 2
[[ "$*" =~ $permit ]] || exit 1
[ ! -e "$S/reject" ] || [[ ! "$*" =~ $(cat "$S/reject") ]] || { echo "sudo: not allowed" >&2; exit 1; }
closed=()
[ ! -e "$S/closed" ] || mapfile -t closed < "$S/closed"
[ "${#closed[@]}" -eq 0 ] || chmod 700 "${closed[@]}"
"$@"
rc=$?
[ "${#closed[@]}" -eq 0 ] || chmod 0 "${closed[@]}"
exit "$rc"
"""
UFW = r"""#!/bin/bash
[ "$1 $2" != "delete allow" ] || rm "$STOP_STATE/ufw-rule"
"""
XHOST = r"""#!/bin/bash
[ "$1" = -SI:localuser:boxa-agent ] || exit 0
[ ! -e "$STOP_STATE/xhost-fails" ] || exit 1
rm "$STOP_STATE/x-grant"
"""
# The interface of the summary generator that the broker uses.
SUMMARIZE = "import sys\nopen(sys.argv[sys.argv.index('--output') + 1], 'w').write(' '.join(sys.argv[1:]))\n"


class NoninteractiveCleanup(unittest.TestCase):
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
        broker = "scripts/agent-browser-broker.sh"
        cls._replace(broker, 'AGENT_PROFILES_DIR="/var/lib/boxa-agent/', 'AGENT_PROFILES_DIR="$STOP_STATE/')
        cls._replace(broker, 'AGENT_DOWNLOADS_DIR="/var/lib/boxa-agent/', 'AGENT_DOWNLOADS_DIR="$STOP_STATE/')
        cls._replace(broker, 'AGENT_NETLOG_ARCHIVE_DIR="/var/log/boxa/', 'AGENT_NETLOG_ARCHIVE_DIR="$STOP_STATE/logs/')
        cls._replace("docker-run.sh", 'local archive_dir="/var/log/boxa/', 'local archive_dir="$STOP_STATE/logs/')
        # The X display is granted only on native Linux.
        with (cls.boxa / "lib/host-platform.sh").open("a") as file:
            file.write("\nhost_platform::detect() { echo linux; }\n")
        cls._script(cls.boxa / "scripts/sweep-oom-events.sh", "#!/bin/sh\nexit 0\n")
        (cls.boxa / "summarize.py").write_text(SUMMARIZE)

    @classmethod
    def _replace(cls, name: str, old: str, new: str) -> None:
        text = (cls.boxa / name).read_text()
        assert text.count(old) == 1, (name, old)
        (cls.boxa / name).write_text(text.replace(old, new))

    @staticmethod
    def _script(path: Path, text: str) -> None:
        path.write_text(text)
        path.chmod(0o755)

    def setUp(self) -> None:
        self.fresh()

    def fresh(self) -> None:
        """A new host: no session, no archive, no permission for sudo."""
        tmp = tempfile.TemporaryDirectory()
        self.home = Path(tmp.name)
        self.state = self.home / "state"
        self.sessions = self.home / ".local/state/boxa/agent-browser/sessions"
        self.logs = self.state / "logs/agent-browser"
        self.bin = self.home / "bin"
        for path in (self.state / "containers", self.state / "profiles", self.state / "downloads",
                     self.logs, self.sessions, self.bin):
            path.mkdir(parents=True)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.open_directories, self.state)  # runs before the cleanup of tmp
        for name, text in (("docker", DOCKER), ("sudo", SUDO), ("ufw", UFW), ("xhost", XHOST)):
            self._script(self.bin / name, text)
        for name in ("curl", "ss", "setsid", "notify-send"):
            self._script(self.bin / name, "#!/bin/sh\nexit 0\n")
        path = os.environ["PATH"].split(os.pathsep)
        path = [part for part in path if not part.startswith(tempfile.gettempdir() + "/tmp")]
        env = {key: value for key, value in os.environ.items() if not key.startswith(("BOXA_", "XDG_"))}
        env.update(HOME=str(self.home), PATH=os.pathsep.join([str(self.bin), *path]), STOP_STATE=str(self.state),
                   LC_ALL="C.UTF-8", BOXA_AGENT_SUMMARIZE_BIN=str(self.boxa / "summarize.py"))
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(t3, "ROOT", self.boxa))
        self.container("boxa-app")

    # --- The host --------------------------------------------------------------

    def without(self, tool: str) -> None:
        """Take the stand-in away. A real one must never be reached instead."""
        (self.bin / tool).unlink()
        if shutil.which(tool):
            self.skipTest(f"this host has a real {tool}")

    def container(self, name: str, cid: str = ID) -> None:
        (self.state / "containers" / name).write_text(f"{cid} {START} running 45\n")

    def stopped(self, name: str = "boxa-app") -> bool:
        return not (self.state / "containers" / name).exists()

    def permit(self, pattern: str = ".", reject: str = "") -> None:
        (self.state / "permit").write_text(pattern)
        (self.state / "reject").unlink(missing_ok=True)
        if reject:
            (self.state / "reject").write_text(reject)

    @staticmethod
    def open_directories(state: Path) -> None:
        for path in (state / "profiles", state / "downloads", state / "logs/agent-browser"):
            if path.exists():
                path.chmod(0o700)

    def close_directories(self, *closed: Path) -> None:
        """Only the other user may enter these now. Without any all are open."""
        self.open_directories(self.state)
        for path in closed:
            path.chmod(0)
        (self.state / "closed").write_text("".join(f"{path}\n" for path in closed))

    def process(self, title: str) -> subprocess.Popen:
        proc = subprocess.Popen(["bash", "-c", 'exec -a "$0" sleep 60', title], start_new_session=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def session(self, container: str = "boxa-app", alive: bool = True, port: int = 39222) -> list[subprocess.Popen]:
        """The state that a start leaves, with closed directories of the agent."""
        self.close_directories()
        name = f"{container}-{STAMP}"
        profile, download = self.state / "profiles" / name, self.state / "downloads" / name
        for path in (profile, download):
            path.mkdir()
        (profile / "netlog.json").write_text("{}")
        (profile / "proxy.log").write_text("log\n")
        procs = [self.process(title) for title in (
            f"chrome --user-data-dir={profile}", f"socat TCP-LISTEN:{port}",
            f"proxy --listen 127.0.0.1:{port + 1}")] if alive else []
        pids = [proc.pid for proc in procs] or [2 ** 22 + 1, 2 ** 22 + 2, 2 ** 22 + 3]
        (self.sessions / f"{container}.json").write_text(json.dumps({
            "container": container, "created_at": "2026-12-29T08:00:00Z", "chrome_pid": pids[0],
            "relay_pid_host": pids[1], "proxy_pid": pids[2], "bridge_pid_in_container": 7, "watchdog_pid": None,
            "profile_dir": str(profile), "download_dir": str(download), "netlog_path": str(profile / "netlog.json"),
            "proxy_log_path": str(profile / "proxy.log"), "cdp_port_host": port, "proxy_port_host": port + 1,
            "host_allow_ip": "192.0.2.1", "ufw_slot_subnet": "172.20.0.0/16", "granted_display": ":7",
            "active_network_window": None}, indent=2))
        (self.state / "ufw-rule").touch()
        (self.state / "x-grant").touch()
        marker = subprocess.run(
            ["bash", "-c", 'source <(sed "\\$d" "$0"); _xhost_ownership_marker_path :7',
             self.boxa / "scripts/agent-browser-broker.sh"], capture_output=True, text=True, check=True).stdout.strip()
        Path(marker).touch()
        self.close_directories(self.state / "profiles", self.state / "downloads")
        return procs

    def record(self, container: str = "boxa-app") -> dict | None:
        file = self.sessions / f"{container}.json"
        return json.loads(file.read_text()) if file.exists() else None

    def left(self) -> set[str]:
        """What is really still there, whatever the CLI says."""
        self.close_directories()
        found = {name for name in ("ufw-rule", "x-grant") if (self.state / name).exists()}
        return found | {name for name in ("profiles", "downloads") if any((self.state / name).iterdir())}

    def archived(self, project: str = "app") -> list[str]:
        self.close_directories()
        return sorted(path.name.removeprefix(f"boxa-{project}-{STAMP}.")
                      for path in self.logs.glob(f"boxa-{project}-{STAMP}.*"))

    # --- Runs ------------------------------------------------------------------

    def sudo_calls(self) -> list[str]:
        file = self.state / "sudo"
        calls = file.read_text().splitlines() if file.exists() else []
        file.unlink(missing_ok=True)
        return calls

    def on_terminal(self, *argv: object) -> tuple[int, str]:
        self.sudo_calls()
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.home)
            os.execvp("bash", ["bash", *map(str, argv)])
        output, deadline = b"", time.monotonic() + 20
        try:
            while time.monotonic() < deadline:
                if select.select([fd], [], [], .2)[0]:
                    try:
                        output += (chunk := os.read(fd, 4096))
                    except OSError:
                        break
                    if not chunk:
                        break
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail(f"{argv} hangs:\n{output.decode(errors='replace')}")
        finally:
            os.close(fd)
            status = os.waitpid(pid, 0)[1]
        return os.waitstatus_to_exitcode(status), output.decode(errors="replace").replace("\r\n", "\n")

    def cli(self, *args: str) -> tuple[int, str]:
        return self.on_terminal(self.boxa / "docker-run.sh", *args)

    def quiet_cli(self, *args: str) -> tuple[int, str, list[str]]:
        """A stop or a removal: with a terminal, but it may never ask there."""
        code, output = self.cli(*args)
        calls = self.sudo_calls()
        self.assertNotIn("[sudo] password", output)
        self.assert_never_asked(calls)
        return code, output, calls

    def assert_never_asked(self, calls: list[str]) -> None:
        for call in calls:
            self.assertRegex(call, "^-n ")
            # Only actions that do something, no probe for a ticket.
            self.assertNotRegex(call, r"^-n (-v|(-u \S+ )?true)$")

    def lab_stop(self) -> tuple[tuple[str | None, int | None], list[str]]:
        """The same stop through the runner of T3 Lab, with its typed warnings."""
        self.sudo_calls()
        with patch.object(stopping, "RECORD", stopping.Record()) as record:
            gate = stopping.Gate(lambda *_: True, False)
            record.begin("stop", [(Path("/p/app"), ("boxa-app", ID, START))], None, gate)
            result = stopping.run_cli("boxa-app", ID, START, stopping.LIMIT, nullcontext,
                                      stopping.Report("boxa-app", ID, gate))
            self.assert_never_asked(self.sudo_calls())
            return result, record.view()["operation"]["rows"][0]["warnings"]

    # --- boxa stop -------------------------------------------------------------

    def test_without_a_session_nothing_is_asked_or_said(self) -> None:
        code, output, calls = self.quiet_cli("stop", "app")
        self.assertEqual((code, calls, self.stopped()), (0, [], True), output)
        self.assertTrue(output.endswith("Stopping container boxa-app...\nStopped:boxa-app\n"), output)
        self.assertNotIn("Agent-browser", output)

    def test_a_live_session_is_closed_with_the_permission_at_hand(self) -> None:
        procs = self.session()
        self.permit()
        code, output, calls = self.quiet_cli("stop", "app")
        self.assertEqual((code, self.stopped()), (0, True), output)
        for proc in procs:
            self.assertEqual(proc.wait(5), -signal.SIGTERM)
        self.assertEqual((self.left(), self.record()), (set(), None), output)
        self.assertEqual(self.archived(), list(LOGS))
        self.assertIn("--netlog", (self.logs / f"boxa-app-{STAMP}.summary.md").read_text())
        for text in ("Removed profile dir", "Removed download dir", "Removed state file", "Stopped:boxa-app\n"):
            self.assertIn(text, output)
        self.assertNotIn("NOTE", output)
        self.assertTrue(calls)

        # The notification of the closed session looks for its log without asking too.
        pending = list((self.sessions.parent / "pending").glob(".pending-ab-session-*"))
        self.assertEqual(len(pending), 1)
        (self.state / "permit").unlink()
        self.close_directories(self.logs)
        with patch.dict(os.environ, BOXA_AGENT_BROWSER_ARCHIVE_DIR=str(self.logs)):
            self.on_terminal(self.boxa / "scripts/deliver-allow-for-notification.sh", pending[0])
        calls = self.sudo_calls()
        self.assertTrue(calls)
        self.assert_never_asked(calls)

    def test_a_live_session_without_a_ticket_does_not_hold_up_the_stop(self) -> None:
        procs = self.session()
        before = self.record()
        start = time.monotonic()
        code, output, _ = self.quiet_cli("stop", "app")
        self.assertLess(time.monotonic() - start, 6)
        self.assertEqual((code, self.stopped()), (0, True), output)
        self.assertEqual([proc.poll() for proc in procs], [None] * 3)
        # The X display needs no sudo.
        self.assertEqual(self.left(), {"ufw-rule", "profiles", "downloads"})
        self.assertEqual({**before, "cleanup_left": "processes, firewall rule, log and profile files not checked"},
                         self.record())
        for text in ("is not fully cleaned up on this host. The stop goes on.", "Still running: a process",
                     "Still open: the host firewall rule", "Not checked without a password: log and profile files",
                     "Finish it: boxa agent-browser stop app"):
            self.assertIn(text, output)
        for text in ("X display.", "Removed", "Not known"):
            self.assertNotIn(text, output)
        self.assertIn("\nStopped:boxa-app\nNOTE: boxa-app is stopped, but the cleanup of its Agent-browser session",
                      output)

        self.assertIn("not complete after boxa stop (processes, firewall rule,", self.cli("agent-browser", "status", "app")[1])
        # The next action that was named: it may ask, and finishes the work.
        self.close_directories(self.state / "profiles", self.state / "downloads")
        (self.state / "password").touch()
        code, output = self.cli("agent-browser", "stop", "app")
        self.assertEqual(code, 0, output)
        calls = self.sudo_calls()
        self.assertTrue(calls)
        self.assertFalse([call for call in calls if call.startswith("-n")])
        for proc in procs:
            self.assertEqual(proc.wait(5), -signal.SIGTERM)
        self.assertEqual((self.left(), self.record(), self.archived()), (set(), None, list(LOGS)), output)

    def test_an_explicit_stop_still_asks(self) -> None:
        self.session(alive=False)
        self.assertIn("[sudo] password: ", self.cli("agent-browser", "stop", "app")[1])

    def test_a_stale_session(self) -> None:
        self.session(alive=False)
        self.assertEqual(self.lab_stop(), (("stopped", 0), ["firewall-rule", "files-unknown"]))
        self.assertEqual((self.left(), self.stopped()), ({"ufw-rule", "profiles", "downloads"}, True))
        # A later stop of the same Project tries it again.
        self.container("boxa-app")
        self.close_directories(self.state / "profiles", self.state / "downloads")
        self.permit()
        self.assertEqual(self.lab_stop(), (("stopped", 0), []))
        self.assertEqual((self.left(), self.record(), self.archived()), (set(), None, list(LOGS)))

    def test_a_host_without_sudo(self) -> None:
        procs = self.session()
        self.without("sudo")
        code, output = self.cli("stop", "app")
        self.assertEqual((code, self.stopped()), (0, True), output)
        self.assertEqual([proc.poll() for proc in procs], [None] * 3)
        for text in ("Still running: a process", "Still open: the host firewall rule", "Not checked"):
            self.assertIn(text, output)

    def test_a_rejected_action_is_named_alone(self) -> None:
        for reject, warnings, left, kept in (
                ("^ufw", ["firewall-rule"], {"ufw-rule"}, ("chrome_pid", None)),
                ("^rm", ["files"], {"profiles", "downloads"}, ("ufw_slot_subnet", None)),
                ("^kill", ["processes", "files"], {"profiles", "downloads"}, ("ufw_slot_subnet", None)),
                ("xhost", ["display-grant"], {"x-grant"}, ("granted_display", ":7"))):
            with self.subTest(reject):
                self.fresh()
                procs = self.session()
                self.permit(reject=reject)
                if reject == "xhost":
                    (self.state / "xhost-fails").touch()
                self.assertEqual(self.lab_stop(), (("stopped", 0), warnings))
                self.assertEqual((self.left(), self.stopped()), (left, True))
                self.assertEqual(self.record()[kept[0]], kept[1])
                if reject == "^kill":
                    self.assertEqual(self.record()["chrome_pid"], procs[0].pid)
                    self.assertEqual(self.archived(), [])
                else:
                    self.assertEqual(self.archived(), list(LOGS))
                if reject == "^ufw":
                    # The retry finds no logs any more and keeps the good summary.
                    summary = self.logs / f"boxa-app-{STAMP}.summary.md"
                    good = summary.read_text()
                    self.container("boxa-app")
                    self.permit()
                    self.assertEqual(self.lab_stop(), (("stopped", 0), []))
                    self.assertEqual((self.left(), self.record(), summary.read_text()), (set(), None, good))

    def test_ufw_out_of_reach_is_no_closed_rule(self) -> None:
        self.session(alive=False)
        self.permit()
        self.without("ufw")
        self.assertEqual(self.lab_stop(), (("stopped", 0), ["firewall-rule"]))
        self.assertEqual(self.record()["ufw_slot_subnet"], "172.20.0.0/16")

    def test_a_start_in_progress_is_not_reported_as_cleaned(self) -> None:
        proc = self.process("agent-browser-broker.sh start boxa-app")
        claim = json.dumps({"container": "boxa-app", "status": "starting", "starting_pid": proc.pid})
        (self.sessions / "boxa-app.json").write_text(claim)
        self.assertEqual(self.lab_stop(), (("stopped", 0), ["unknown"]))
        self.assertEqual((self.sessions / "boxa-app.json").read_text(), claim)

    def test_a_broken_closeout_still_lets_the_container_stop(self) -> None:
        closeout = self.boxa / "scripts/closeout-agent-browser-on-stop.sh"
        self.addCleanup(self._script, closeout, closeout.read_text())
        for status, text in ((1, "is not fully cleaned up on this host"), (124, "did not finish within 20 s"),
                             (137, "is not fully cleaned up on this host")):
            with self.subTest(status):
                self.fresh()
                self.session(alive=False)
                self._script(closeout, f"#!/bin/sh\nexit {status}\n")
                code, output, _ = self.quiet_cli("stop", "app")
                self.assertEqual((code, self.stopped()), (0, True), output)
                for part in (text, "Not known: what is left", "Stopped:boxa-app\nNOTE: boxa-app is stopped"):
                    self.assertIn(part, output)
        self.container("boxa-app")
        self.assertEqual(self.lab_stop(), (("stopped", 0), ["unknown"]))

    def test_all_goes_on_and_names_each_session(self) -> None:
        self.container("boxa-beta", OTHER)
        self.container("boxa-gamma", "c" * 64)
        self.session()
        self.session("boxa-beta", port=39322)
        code, output, calls = self.quiet_cli("stop", "--all")
        self.assertEqual((code, [self.stopped(f"boxa-{name}") for name in ("app", "beta", "gamma")]), (0, [True] * 3),
                         output)
        self.assertTrue(calls)
        for name, count in (("app", 1), ("beta", 1), ("gamma", 0)):
            self.assertEqual(output.count(f"NOTE: boxa-{name} is stopped, but"), count, output)
            self.assertIn(f"Stopped:boxa-{name}\n", output)

    def test_macos_needs_no_sudo(self) -> None:
        procs = self.session()
        self.close_directories()
        self._script(self.bin / "uname", "#!/bin/sh\necho Darwin\n")
        self._script(self.bin / "stat", f"""#!/bin/sh
if [ "$1 $2" = "-f %Su" ]; then shift 3; exec {shutil.which('stat')} -c %U "$@"; fi
exec {shutil.which('stat')} "$@"
""")
        code, output, calls = self.quiet_cli("stop", "app")
        self.assertEqual((code, self.stopped()), (0, True), output)
        # The firewall of macOS is not ufw; this host has one only in the fixture.
        self.assertFalse([call for call in calls if " ufw " not in call], calls)
        for proc in procs:
            self.assertEqual(proc.wait(5), -signal.SIGTERM)
        # Without the tools of Apple there is no Python for the summary.
        self.assertEqual(self.archived(), list(LOGS[:2]))
        self.assertFalse({"profiles", "downloads"} & self.left())

    # --- boxa remove -----------------------------------------------------------

    NO_LOGS = "Note: no agent-browser archives."
    REMAIN = "WARN: agent-browser logs of boxa-app remain in"
    UNKNOWN = "so it is not known whether agent-browser logs of boxa-app remain there"
    AGAIN = "sudo -v && boxa remove app"

    def removal(self, *names: str, closed: bool = False, permit: bool = False, known: bool = True):
        """Remove the Project with these files in the archive."""
        self.fresh()
        (self.state / "containers/boxa-app").unlink()
        config = self.home / ".config/boxa"
        config.mkdir(parents=True)
        projects = {"/work/app": {"name": "app", "lastSeen": "now"}} if known else {}
        (config / "projects.json").write_text(json.dumps({"version": 1, "projects": projects}))
        for name in names:
            (self.logs / name).touch()
        if permit:
            self.permit()
        if closed:
            self.close_directories(self.logs)

    OWN = tuple(f"boxa-app-{STAMP}.{ext}" for ext in LOGS)
    FOREIGN = (f"boxa-app-other-{STAMP}.proxy.log", "boxa-app-notes.proxy.log", f"boxa-other-{STAMP}.proxy.log")

    def files(self) -> list[str]:
        self.close_directories()
        return sorted(path.name for path in self.logs.iterdir())

    def test_remove_needs_no_sudo_without_own_logs(self) -> None:
        for label, names in (("missing", ()), ("empty", ()), ("unrelated", self.FOREIGN)):
            with self.subTest(label):
                self.removal(*names)
                if label == "missing":
                    self.logs.rmdir()
                code, output, calls = self.quiet_cli("remove", "app")
                self.assertEqual((code, calls), (0, []), output)
                self.assertIn(self.NO_LOGS, output)
                self.assertNotIn("WARN", output)
                if label != "missing":
                    self.assertEqual(self.files(), sorted(names))

    def test_remove_deletes_own_logs_with_one_permitted_call(self) -> None:
        for closed in (False, True):
            with self.subTest(closed=closed):
                self.removal(*self.OWN, *self.FOREIGN, closed=closed, permit=True)
                code, output, calls = self.quiet_cli("remove", "app")
                self.assertEqual(code, 0, output)
                self.assertIn("  Removed 3 agent-browser archive file(s)\n", output)
                self.assertNotIn(self.NO_LOGS, output)
                self.assertEqual(self.files(), sorted(self.FOREIGN))
                self.assertEqual([call.split()[3] for call in calls], ["find"] * closed + ["rm"])

    def test_remove_says_which_logs_it_could_not_delete(self) -> None:
        for label in ("no ticket", "no sudo", "rejected"):
            with self.subTest(label):
                self.removal(*self.OWN, *self.FOREIGN)
                if label == "no sudo":
                    self.without("sudo")
                elif label == "rejected":
                    self.permit(reject="^rm")
                code, output, calls = self.quiet_cli("remove", "app")
                self.assertEqual(code, 0, output)
                self.assertIn(self.REMAIN, output)
                self.assertIn(self.AGAIN, output)
                self.assertNotIn(self.NO_LOGS, output)
                self.assertNotIn("Removed 3", output)
                self.assertEqual(self.files(), sorted(self.OWN + self.FOREIGN))
                # One attempt, no retry of a deletion.
                self.assertEqual(len(calls), 0 if label == "no sudo" else 1)

    def test_remove_does_not_take_an_unreadable_archive_for_an_empty_one(self) -> None:
        for label, known in (("no ticket", True), ("no sudo", True), ("nothing else", False)):
            with self.subTest(label):
                self.removal(*self.OWN, closed=True, known=known)
                if label == "no sudo":
                    self.without("sudo")
                code, output, _ = self.quiet_cli("remove", "app")
                self.assertIn(self.UNKNOWN, output)
                self.assertIn(self.AGAIN, output)
                self.assertNotIn(self.NO_LOGS, output)
                self.assertEqual(code, 0 if known else 1, output)
                self.assertEqual("except agent-browser logs that could not be checked" in output, not known)
                self.assertEqual(self.files(), sorted(self.OWN))
        with self.subTest("permitted and empty"):
            self.removal(closed=True, permit=True)
            code, output, calls = self.quiet_cli("remove", "app")
            self.assertEqual((code, len(calls)), (0, 1), output)
            self.assertIn(self.NO_LOGS, output)


if __name__ == "__main__":
    unittest.main()
