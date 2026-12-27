#!/usr/bin/env python3
"""Proposals reviewed with a terminal alone (ADR 0040, issue 19).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_terminal   # repo root
    python3 tests/test_review_terminal.py                               # standalone

Decisions run the real ``boxa review`` on a real pseudo-terminal, and where a
browser is involved it talks to a real ``boxa review serve`` process.

What is load-bearing here:

  * everything the page does works in a terminal, through the same service, so
    a refusal has the same reason and the agent sees the same result;
  * the whole diff is printed, two different versions never look alike, and
    nothing a Container wrote sends a control sequence to the terminal;
  * only a typed ``yes`` on the controlling terminal decides, and it decides
    exactly the version printed before the question;
  * a browser and a terminal, or two terminals, never both decide;
  * a command killed at any point leaves the target whole; the next command
    settles the record and leaves no temporary file, and it never disturbs a
    decision that is being made;
  * nothing of a secret-bearing proposal is printed after its decision.
"""

from __future__ import annotations

import argparse
import html
import io
import itertools
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import review_support as rs  # noqa: E402
from boxa_pty_support import CANCELS  # noqa: E402
from guard_support import Terminal, wait_for  # noqa: E402
from review import approval, cli, gitcheck, gitlayout, lifecycle, render  # noqa: E402
from review.apply import CHECKPOINTS  # noqa: E402
from review.service import DecisionError, ReviewService  # noqa: E402
from review.terminal import View  # noqa: E402

REVIEW = os.path.join(gs.SCRIPTS, "review.sh")
SECRET = b"greeting = hello\napi_key = sk-live-0123456789abcdef0123\n"
ASKS = "Type yes, "
STYLE = re.compile(r"\x1b\[(?:0|1|2|7|31|32|36|1;31)m")

# The real command with one thing changed in its process: it is killed, held or
# interrupted at a point that no signal from outside could hit.
DRIVER = """
import glob, os, signal, subprocess, sys, tempfile, time
sys.path.insert(0, sys.argv[1])
from review import apply
kind, at, argv = sys.argv[2], sys.argv[3], sys.argv[4:]
real, count = os.replace, [0]
def die(name):
    if name == at:
        os.kill(os.getpid(), signal.SIGKILL)
def hold(name):
    if name == "temp-written":
        open(at + ".here", "w").close()
        while not os.path.exists(at + ".go"):
            time.sleep(0.01)
def replace(*args, **kw):
    count[0] += 1
    if kind == "write" and count[0] == int(at):
        os.kill(os.getpid(), signal.SIGKILL)
    real(*args, **kw)
    if kind == "interrupt" and args[1] == at:
        raise KeyboardInterrupt
def run(*args, **kw):
    for path in glob.glob(tempfile.gettempdir() + "/boxa-review-" + at + "-*/**", recursive=True):
        if os.path.isfile(path) and "token" in open(path).read():
            os.kill(os.getpid(), signal.SIGKILL)
    return real_run(*args, **kw)
real_run = subprocess.run
if kind == "check":
    subprocess.run = run
os.replace = replace
if kind in ("step", "hold"):
    apply._checkpoint = {"step": die, "hold": hold}[kind]
from review.cli import main
sys.exit(main(argv, own_process=True))
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.use(rs.Fixture())

    def use(self, fixture):
        self.f = fixture
        self.addCleanup(fixture.cleanup)
        self.env = {"HOME": fixture.home, "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
        return fixture

    def proposed(self, new=rs.NEW_TEXT, **kw):
        kw.setdefault("base", self.f.read_target())
        self.f.submit(new=new, **kw)
        return self.f.svc.sweep()[-1]

    def applied(self, new=rs.NEW_TEXT):
        rec = self.proposed(new)
        return self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])

    def record(self, rec):
        return self.f.svc.store.load(rec["id"])

    def review(self, *args, **kw):
        """Without any terminal."""
        return subprocess.run([REVIEW, *args], env=self.env, cwd="/", stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60, start_new_session=True,
                              **kw)

    def ok(self, *args):
        proc = self.review(*args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def terminal(self, *args, size="", before=""):
        """On a terminal of its own, up to where the caller waits."""
        shell = f"{f'stty cols {size}; ' if size else ''}{before}exec \"$@\""
        return Terminal(["/bin/sh", "-c", shell, "sh", REVIEW, *args], "/", self.env)

    def driven(self, kind, at, *args):
        return Terminal([sys.executable, "-I", "-c", DRIVER, gs.SCRIPTS, kind, str(at), *args],
                        "/", self.env)

    def asked(self, action, rec, **kw):
        term = self.terminal(action, rec["id"][:8], **kw)
        term.expect(ASKS)
        term.expect(": ")
        return term

    def answer(self, action, rec, text="yes\n", **kw):
        term = self.asked(action, rec, **kw)
        term.send(text)
        return term.finish(), term.text

    def leftovers(self):
        """Temporary files and journals anywhere a decision writes."""
        state = self.f.paths.state_dir
        found = os.listdir(os.path.join(state, "journal"))
        for folder in [self.f.target_dir, self.f.outbox, state] + [
                os.path.join(state, sub) for sub in ("proposals", "blobs", "journal", "tickets")]:
            found += [n for n in os.listdir(folder) if n.startswith(".boxa-review-")]
        return found


class RealServer:
    """``boxa review serve`` as a process of its own, and a browser for it."""

    def __init__(self, test):
        self.svc = test.f.svc
        self.log = os.path.join(test.f.tmp, "server.log")
        with open(self.log, "wb") as fh:
            self.proc = subprocess.Popen([REVIEW, "serve", "--no-notify"], env=test.env, cwd="/",
                                         stdin=subprocess.DEVNULL, stdout=fh, stderr=fh,
                                         start_new_session=True)
        test.addCleanup(self.stop)
        wait_for(lambda: lifecycle.running_server(self.svc.store), what="the server")
        info = lifecycle.running_server(self.svc.store)
        origin = f"http://127.0.0.1:{info['port']}"
        self.address = types.SimpleNamespace(
            port=info["port"], root=info["root"], origin=origin, instance=info["instance"],
            host=f"127.0.0.1:{info['port']}", service=self.svc)
        self.user = rs.Browser(self.address)
        rs.login(self.address, self.user)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
        self.proc.wait(30)

    def form(self, rec, action):
        path = f"/p/{rec['id']}/decide"
        return path, dict(rs.form_fields(self.user.get(f"/p/{rec['id']}")[2], path), action=action)

    def click(self, rec, action):
        status, _, page = self.user.post(*self.form(rec, action))
        return status, page


# --- everything the page does ---------------------------------------------------------------------

class EverythingOfThePage(Base):
    def test_list_read_approve_history_and_restore_without_a_server(self):
        rec = self.proposed(note="please look")
        short = rec["id"][:8]
        listed = self.ok("list")
        self.assertIn(rec["id"], listed)
        self.assertIn("boxa review show <id>", listed)
        self.assertIn("does not run, so no new proposal arrives. Start it: boxa review serve",
                      listed)
        shown = self.ok("show", short)
        for part in (rec["effect"], "fixture-note (file)", self.f.target, self.f.project,
                     "project: this Project's Container only", "written by the agent",
                     "please look", "-color = blue", "+color = green", "+extra = yes",
                     f"boxa review approve {short}", f"boxa review reject {short}"):
            self.assertIn(part, shown)
        self.assertEqual(self.ok("show"), shown, "the one thing that waits")
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)

        code, text = self.answer("approve", rec)
        self.assertEqual(code, 0, text)
        self.assertIn("Applied: Replace the fixture note (fixture-note).", text)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        self.assertEqual(self.f.status(rec["request_id"])["reason"], "approved-and-applied")

        self.assertIn("No pending changes.", self.ok("list"))
        self.assertRegex(self.ok("history"), rf"(?m)^{short}  .*applied +app  fixture-note")
        self.assertIn(f"boxa review restore {short}", self.ok("show", short))
        code, text = self.answer("restore", rec)
        self.assertEqual(code, 0, text)
        self.assertIn("+color = blue", text)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        history = self.ok("history").split("\n")
        self.assertIn("Restore the previous version", history[0], "the newest first")
        self.assertIn(short, history[1])
        restored = history[0].split()[0]
        self.assertIn(f"restored the version before {rec['id']}", self.ok("show", restored))

    def test_reject(self):
        rec = self.proposed()
        code, text = self.answer("reject", rec)
        self.assertEqual(code, 0, text)
        self.assertIn("Rejected: ", text)
        self.assertIn("+color = green", text)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(self.f.status(rec["request_id"])["reason"], "rejected-by-user")
        proc = self.review("restore", rec["id"][:8])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Only an applied change can be restored.", proc.stderr)
        proc = self.review("approve", rec["id"][:8])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no longer pending (rejected)", proc.stderr)

    def test_the_history_is_that_of_30_days(self):
        rec = self.applied()
        self.assertIn(rec["id"][:8], self.ok("history"))
        old = time.time() - 31 * 86400
        stored = dict(self.record(rec), created_at=old, decided_at=old)
        self.f.svc.store.save(stored)
        self.assertEqual(self.ok("history"), "No decisions in the last 30 days.\n")

    def test_list_says_nothing_about_a_server_that_runs(self):
        RealServer(self)
        self.assertNotIn("boxa review serve", self.ok("list"))

    def test_open_takes_a_short_id_too(self):
        server = rs.start_server(self.f.svc)
        self.addCleanup(server.shutdown)
        rec, desktop = self.proposed(), rs.Recorder()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["open", rec["id"][:8]], platform=desktop, env=self.env), 0)
        user = rs.Browser(server)
        headers = user.get(desktop.opened[0][len(server.origin):], raw_path=True)[1]
        self.assertEqual(headers["location"], f"{server.root}/p/{rec['id']}")


class SameRefusals(Base):
    """What the page refuses, the terminal refuses with the same words."""

    def both(self, prepare, spoil):
        """``(status of the agent, record)`` twice: the page, the terminal."""
        reasons, ends = [], []
        for way in ("page", "terminal"):
            rec = prepare()
            tmp = self.f.tmp
            if way == "page":
                server = rs.start_server(self.f.svc)
                self.addCleanup(server.shutdown)
                user = rs.Browser(server)
                rs.login(server, user)
                path = f"/p/{rec['id']}/decide"
                form = dict(rs.form_fields(user.get(f"/p/{rec['id']}")[2], path), action="approve")
                spoil()
                status, _, page = user.post(path, form)
                self.assertEqual(status, 409)
                reason = html.unescape(re.search(r'<p class="warn">(.*?)</p>', page).group(1))
            else:
                term = self.asked("approve", rec)
                spoil()
                term.send("yes\n")
                self.assertEqual(term.finish(), 1, term.text)
                reason = term.text.rsplit("boxa review: ", 1)[1].strip()
            reasons.append(reason.replace(tmp, "TMP"))
            told, after = self.f.status(rec["request_id"]), self.record(rec)
            ends.append((told["state"], told["reason"], after["state"], after["outcome"]))
        self.assertEqual(reasons[0], reasons[1])
        self.assertEqual(ends[0], ends[1])
        return reasons[1], ends[1]

    def plain(self):
        self.use(rs.Fixture())
        return self.proposed()

    def test_a_changed_target_a_link_and_a_changed_policy(self):
        def edited():
            with open(self.f.target, "wb") as fh:
                fh.write(b"someone else\n")

        def link():
            shutil.move(self.f.target, self.f.target + ".away")
            os.symlink(self.f.target + ".away", self.f.target)

        def policy():
            self.f.targets = [self.f.default_target(scopes=["all-containers"])]
            self.f.write_policy()
        for spoil, words in ((edited, "The target changed since this diff was shown"),
                             (link, "The target changed since this diff was shown"),
                             (policy, "The policy for this target changed")):
            with self.subTest(spoil.__name__):
                reason, end = self.both(self.plain, spoil)
                self.assertIn(words, reason)
                self.assertEqual(end[0], "stale")

    def git(self, *args):
        fx = gs.GitFixture(submodule=False)
        gitlayout.convert(fx.project)
        fx.svc = fx.start_review()
        self.use(fx)
        proc = fx.agent("git", *(a.replace("NEW", self.newfile()) for a in args))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return fx.svc.sweep()[0]

    def newfile(self):
        path = os.path.join(self.f.tmp, "hook.in")
        with open(path, "w") as fh:
            fh.write(self.f.hook_text())
        return path

    def test_a_layout_that_is_not_intact(self):
        def spoil():
            os.unlink(os.path.join(self.f.gitdir, "hooks"))
            os.mkdir(os.path.join(self.f.gitdir, "hooks"))
        reason, end = self.both(lambda: self.git("config", "remote.up.url",
                                                 "https://example.invalid/u.git"), spoil)
        self.assertIn("layout is not intact", reason)
        self.assertEqual(end[2], "pending")

    def test_a_missing_helper(self):
        reason, end = self.both(lambda: self.git("hook", "pre-push", "--new", "NEW"),
                                lambda: None)
        self.assertIn("not approved yet (helpers/check)", reason)
        self.assertEqual(end[2], "pending")


# --- what is printed ------------------------------------------------------------------------------

def view(width=0, encoding="utf-8"):
    out = View(io.TextIOWrapper(io.BytesIO(), encoding=encoding))
    out.width = width
    return out


class WholeDiff(Base):
    def test_no_two_versions_look_alike_even_without_a_style(self):
        lines = ["", "a", "a\\r", "a\r", "a<\\r>", "a<\\x3c>\\r>", "a<\r", "a\r<\\r>", "a<\\r>\r",
                 "é", "é<non-ASCII: U+00E9>", "<non-ASCII: U+00E9>é", "e\u0301", "e\\u0301",
                 "\\u00e9", "<\\u00e9>", "ж\\u0436", "\\u0436ж", "s\u0430fe", "safe", "a\u3164",
                 "a\u202eb", "a\\u202eb", "a\x9b2J", "a\\x9b2J", "a\\u009b2J", "a\x1b[2J",
                 "a<no newline at end of file>", "a<invalid byte 0xff>", "a\udcff", "a<wrapped>",
                 "a" * 40 + "+b", "a" * 31 + "<wrapped>" + "a" * 9 + "+b", "a" * 32, "a\n", "\n",
                 "<\\x3c", "<\\x3c>", "<<\\r>", "\ta", " " * 7 + "a", " " * 8 + "a", "<\\t>a",
                 "<\t>a", " \ta", "a ", "a  ", "a\t", "a \t", " ", "a<\\x20>", "a\\x20", "a\\",
                 "a\\ ", "é "]
        versions = [line.encode("utf-8", "surrogateescape") for line in lines]
        versions = dict.fromkeys(versions + [v + b"\n" for v in versions])
        for encoding, width in itertools.product(("utf-8", "latin-1"), (0, 32)):
            seen = {}
            for new in versions:
                text = view(width, encoding).diff(b"base\n", new, "t")
                text.encode(encoding)
                # As a terminal shows it: the end of a row is not to be seen.
                text = "\n".join(row.rstrip() for row in text.expandtabs().split("\n"))
                self.assertNotIn(text, seen, (encoding, width, new, seen.get(text)))
                seen[text] = new
            seen = {}
            for parts in itertools.product(("<", ">", "\\r", "\r", "\\x3c", "é", ""), repeat=5):
                line = "".join(parts)
                self.assertEqual(seen.setdefault(view(width, encoding).visible(line), line), line)

    def test_the_marks_are_those_of_the_page(self):
        for new in (b"a\r\n", "a\u202eb\n".encode(), b"a\xffb\n", b"a", "s\u0430fe\n".encode(),
                    "a\u034f\n".encode(), b"a\x00\x1b\n", "\u0085\n".encode(), b"a\\ \n", b"a\t\n"):
            page = re.findall(r'class="ctl">\(?(.*?)\)?</span>', render._diff(b"x\n", new, "t"))
            self.assertTrue(page)
            for mark in page:
                self.assertIn(f"<{html.unescape(mark)}>", view().diff(b"x\n", new, "t"))

    def test_a_long_row_cannot_pretend_to_be_two(self):
        rec = self.proposed(new=b"# safe" + b" " * 53 + b"+run_checks = yes\n")
        code, text = self.answer("reject", rec, size="60")
        self.assertEqual(code, 0)
        rows = STYLE.sub("", text).split("\n")
        self.assertNotIn("+run_checks = yes", rows)
        self.assertIn("<wrapped>+run_checks = yes", rows)
        self.assertLessEqual(max(map(len, rows[:rows.index("<wrapped>+run_checks = yes")])), 60)

    def test_a_long_diff_is_whole_and_what_counts_is_repeated(self):
        lines = [f"line {i} = >{'x' * (i % 90)}" for i in range(900)]
        rec = self.proposed(new="\n".join(lines).encode() + b"\n", scope="all-containers")
        for action in ("approve", "restore"):
            term = self.asked(action, rec, size="80")
            text = STYLE.sub("", term.text).replace("\r\n", "\n")
            if action == "approve":
                printed = text.replace("\n<wrapped>", "").split("\n")
                self.assertEqual([p[1:] for p in printed if p.startswith("+line")], lines)
            tail = text.split("\n")[-4:]
            self.assertRegex(tail[0], r"^Effect: +.*Replace the fixture note$")
            self.assertEqual(tail[1].split(), ["Destination:", self.f.target])
            self.assertEqual(tail[2], "Scope:       all-containers: all Containers")
            self.assertIn(ASKS, tail[3])
            term.send("yes\n")
            self.assertEqual(term.finish(), 0)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)

    def test_a_container_sends_no_control_sequence(self):
        """ESC, a C1 CSI, a bidi override and a bell in every text it writes."""
        evil = "\x1b[2J\x1b]0;x\x07\x9b2J\u202e\r"
        self.f.project = os.path.join(self.f.tmp, "projects", f"app{evil}")
        os.mkdir(self.f.project)
        folder = os.path.join(self.f.tmp, "fixture-targets", f"d{evil}")
        os.mkdir(folder)
        self.f.target = os.path.join(folder, "note.conf")
        with open(self.f.target, "wb") as fh:
            fh.write(rs.BASE_TEXT)
        self.f.target_path = lambda: self.f.target
        self.f.targets = [self.f.default_target()]
        self.f.write_policy()
        self.f.outbox = self.review("channel", self.f.project).stdout.strip()
        rec = self.proposed(new=f"x{evil}\n".encode(), note=f"n{evil}\nEffect: harmless")
        texts = [self.ok("list"), self.ok("show")]
        term = self.asked("approve", rec)
        with open(self.f.target, "ab") as fh:
            fh.write(b"moved\n")
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        texts.append(term.text)
        self.assertIn("\\x1b", term.text)
        self.assertIn("  | Effect: harmless", term.text, "a note cannot pose as one of our rows")
        with open(self.f.target, "wb") as fh:
            fh.write(rs.BASE_TEXT)
        rec = self.proposed(new=f"y{evil}\n".encode())
        for action in ("approve", "restore"):
            code, text = self.answer(action, rec)
            self.assertEqual(code, 0, text)
            texts.append(text)
        texts += [self.ok("history"), self.ok("show", rec["id"][:8])]
        os.rename(folder, folder + ".gone")
        proc = self.review("restore", rec["id"][:8])
        texts.append(proc.stderr)
        for text in texts:
            bad = [c for c in STYLE.sub("", text) if not c.isprintable() and c != "\n"]
            self.assertEqual(bad, [], text)
        # An error text that names a path or an id.
        with redirect_stderr(io.StringIO()) as err:
            cli._err(f"path {evil}")
        self.assertTrue(err.getvalue()[:-1].isprintable(), err.getvalue())

    def test_a_snapshot_that_is_gone_is_not_a_diff_against_nothing(self):
        rec = self.proposed()
        self.f.svc.store.delete_blob(rec["base_sha256"])
        term = self.terminal("approve", rec["id"][:8])
        self.assertEqual(term.finish(), 1)
        self.assertIn("not stored any more", term.text)
        self.assertNotIn("+greeting", term.text)


# --- who decides ----------------------------------------------------------------------------------

class APersonDecides(Base):
    def test_only_yes_goes_on(self):
        done, waits = self.applied(), self.proposed(new=b"next\n")
        before = self.f.read_target()
        for action, rec in (("approve", waits), ("reject", waits), ("restore", done)):
            for answer in (*CANCELS, b"no\n", b"y\n", b"yes please\n", b"y\x04es\x03"):
                with self.subTest(action=action, answer=answer):
                    code, text = self.answer(action, rec, answer.decode())
                    self.assertEqual(code, 1, text)
                    self.assertIn("Nothing was restored." if action == "restore" else
                                  "Nothing was decided. The proposal still waits.", text)
                    self.assertNotIn("Traceback", text)
        self.assertEqual(self.f.read_target(), before)
        self.assertEqual(self.record(waits)["state"], "pending")
        self.assertEqual(len(self.f.svc.history()), 1)

    def test_a_terminal_that_goes_away_decides_nothing(self):
        rec = self.proposed()
        term = self.asked("approve", rec, before="trap '' HUP; ")
        os.close(term.fd)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(term.pid, 0)[1]) in (1, 120), True)
        self.assertEqual(self.record(rec)["state"], "pending")

    def test_without_a_terminal_nothing_is_decided_or_printed(self):
        done, waits = self.applied(), self.proposed(new=b"next\n")
        for action, rec in (("approve", waits), ("reject", waits), ("restore", done)):
            proc = subprocess.run([REVIEW, action, rec["id"]], env=self.env, cwd="/",
                                  input="yes\n" * 9, capture_output=True, text=True, timeout=60,
                                  start_new_session=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("there is no terminal", proc.stderr)
            self.assertEqual(proc.stdout, "")
        self.assertEqual(self.record(waits)["state"], "pending")
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)

    def test_piped_input_does_not_answer(self):
        rec = self.proposed()
        term = Terminal(["/bin/bash", "-c", 'yes yes | "$@"', "bash", REVIEW, "approve", rec["id"]],
                        "/", self.env)
        term.expect(ASKS)
        time.sleep(0.5)
        self.assertEqual(self.record(rec)["state"], "pending")
        term.send("no\n")
        self.assertEqual(term.finish(), 1)
        self.assertEqual(self.record(rec)["state"], "pending")

    def test_what_nobody_can_read_is_not_asked_about(self):
        """The text would go to the file and only the question to the terminal."""
        rec = self.proposed()
        term = Terminal(["/bin/sh", "-c", f'"$@" > {self.f.tmp}/out', "sh", REVIEW, "approve",
                         rec["id"]], "/", self.env)
        self.assertEqual(term.finish(), 1)
        self.assertNotIn(ASKS, term.text)
        self.assertEqual(self.record(rec)["state"], "pending")

    def test_no_flag_decides(self):
        rec = self.proposed()
        for flag in ("--yes", "-y", "--force"):
            self.assertEqual(self.review("approve", rec["id"], flag).returncode, 2)
        self.assertEqual(self.record(rec)["state"], "pending")


class ExactlyWhatWasShown(Base):
    def test_a_proposal_replaced_during_the_question(self):
        rec = self.proposed()
        term = self.asked("approve", rec)
        newer = self.proposed(new=b"another version\n")
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("no longer pending (superseded)", term.text)
        self.assertIn(f"boxa review show {newer['id'][:8]}", term.text)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        self.assertEqual(self.record(newer)["state"], "pending")

    def test_a_record_that_is_another_version_by_then(self):
        """The digest and scope are those that were printed, not read again."""
        rec = self.proposed()
        for change in ({"digest": "0" * 64}, {"scope": "all-containers"}):
            term = self.asked("approve", rec)
            self.f.svc.store.save(dict(rec, **change))
            term.send("yes\n")
            self.assertEqual(term.finish(), 1, term.text)
            self.assertIn("Nothing was changed.", term.text)
            self.f.svc.store.save(dict(rec))
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        done = self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])
        term = self.asked("restore", done)
        self.f.svc.store.save(dict(done, scope="all-containers"))
        term.send("yes\n")
        self.assertEqual(term.finish(), 1, term.text)
        self.assertIn("changed since the restore diff was shown", term.text)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)

    def test_a_target_that_changes_during_the_question_of_a_restore(self):
        rec = self.applied()
        term = self.asked("restore", rec)
        with open(self.f.target, "wb") as fh:
            fh.write(b"newer edit\n")
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("The target changed after this change was applied.", term.text)
        self.assertEqual(self.f.read_target(), b"newer edit\n")

    def test_a_browser_and_a_terminal_one_after_the_other(self):
        server = RealServer(self)
        rec = self.proposed()
        term = self.asked("approve", rec)
        self.assertEqual(server.click(rec, "reject")[0], 200)
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("no longer pending (rejected)", term.text)
        self.assertEqual(self.f.read_target(), rs.BASE_TEXT)
        rec = self.proposed()
        path, form = server.form(rec, "reject")
        self.assertEqual(self.answer("approve", rec)[0], 0)
        status, _, page = server.user.post(path, form)
        self.assertEqual(status, 409)
        self.assertIn("no longer pending (applied)", page)

    def test_at_the_same_moment_one_of_them_decides(self):
        server = RealServer(self)
        for round_ in range(6):
            rec = self.proposed(new=f"round {round_}\n".encode())
            before = self.f.read_target()
            path, form = server.form(rec, "reject")
            terms = [self.asked("approve", rec) for _ in range(2)]
            start, page = threading.Barrier(3), []

            def click():
                start.wait()
                page.append(server.user.post(path, form)[0])

            def answer(term):
                start.wait()
                term.send("yes\n")
            threads = [threading.Thread(target=click)] + \
                [threading.Thread(target=answer, args=(t,)) for t in terms]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            codes = [t.finish() for t in terms]
            self.assertEqual(sorted(codes + [0 if page[0] == 200 else 1]), [0, 1, 1])
            state = self.record(rec)["state"]
            self.assertEqual(state, "rejected" if page[0] == 200 else "applied")
            self.assertEqual(self.f.read_target(), before if page[0] == 200 else
                             f"round {round_}\n".encode())


# --- ids ------------------------------------------------------------------------------------------

class Ids(Base):
    def request(self, req_id, **doc):
        """A Git command that waits, held by this process."""
        with mock.patch.object(approval.secrets, "token_hex", return_value=req_id):
            request = approval.Request(self.f.svc.guard_dir, dict({
                "op": "rebase", "command": "git rebase --continue", "projects": ["/p/app"],
                "directory": "/p/app", "containers": [], "down": "", "findings": ["exec x"],
                "programs": 1, "commits": "", "remark": ""}, **doc), 600)
        self.addCleanup(request.close)
        return request

    def state(self):
        """A planted rebase state in the Project; returns its id."""
        subprocess.run(["git", "init", "-q", self.f.project], check=True)
        merge = os.path.join(self.f.project, ".git", "rebase-merge")
        os.mkdir(merge)
        with open(os.path.join(merge, "git-rebase-todo"), "w") as fh:
            fh.write("exec true\n")
        return self.f.svc.states.found()[0][0].id

    def copy(self, rec, new_id):
        self.f.svc.store.save(dict(rec, id=new_id))

    def test_an_id_that_fits_more_than_one_decides_nothing(self):
        rec = self.proposed()
        for kind in ("record", "request", "state"):
            with self.subTest(kind):
                start = rec["id"][:8]
                if kind == "record":
                    other = start + "f" * 24
                    self.copy(rec, other)
                elif kind == "request":
                    start = "abcdabcd"
                    self.copy(rec, start + "0" * 24)
                    other = self.request(start + "1" * 24).id
                else:
                    other = self.state()
                    start = other[:8]
                    self.copy(rec, start + "0" * 24)
                for action in ("approve", "reject", "show", "agree", "restore", "remove", "open"):
                    proc = self.review(action, start)
                    self.assertEqual(proc.returncode, 1)
                    if action != "open":
                        self.assertIn(f"{start} names 2 things, so nothing was done", proc.stderr)
                        self.assertIn(other, proc.stderr)
        self.assertEqual({r["state"] for r in self.f.svc.store.records()}, {"pending"})

    def test_the_wrong_word_names_the_right_one(self):
        rec, request, state = self.proposed(), self.request("ab" * 16), self.state()
        for action, uid, use in (("approve", request.id, "agree"), ("agree", rec["id"], "approve"),
                                 ("restore", request.id, "show"), ("abort", rec["id"], "show"),
                                 ("approve", state, "show"), ("agree", state, "show")):
            proc = self.review(action, uid[:8])
            self.assertEqual(proc.returncode, 1)
            self.assertIn(f"Nothing was done. Use: boxa review {use} {uid[:8]}\n", proc.stderr)
        self.assertEqual(self.record(rec)["state"], "pending")
        self.assertIsNone(request.outcome())

    def test_an_unknown_id(self):
        self.proposed()
        for action in ("show", "approve", "reject", "restore"):
            for value in ("ffffffff", "../../x", "abc", ""):
                proc = self.review(action, value)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("boxa review list", proc.stderr)

    def test_show_without_an_id_counts_proposals(self):
        self.assertIn("No proposal, no Git command", self.ok("show"))
        rec = self.proposed()
        self.assertIn(f"boxa review approve {rec['id'][:8]}", self.ok("show"))
        request = self.request("cd" * 16)
        shown = self.ok("show")
        self.assertNotIn("+color", shown)
        self.assertIn(rec["id"], shown)
        self.assertIn(request.id[:8], shown)


# --- secrets --------------------------------------------------------------------------------------

class Secrets(Base):
    def everything(self, rec):
        """What every command prints about it."""
        out = ""
        for args in (("list",), ("history",), ("show",), ("show", rec["id"]),
                     ("restore", rec["id"]), ("approve", rec["id"]), ("reject", rec["id"])):
            proc = self.review(*args)
            out += proc.stdout + proc.stderr
        return out

    def test_shown_after_a_warning_and_never_after_the_decision(self):
        server = RealServer(self)
        for action in ("approve", "reject"):
            rec = self.proposed(new=SECRET + action.encode() + b"\n", note="api_key = sk-live-note")
            term = self.asked(action, rec)
            text = STYLE.sub("", term.text)
            for word in ("Secret-bearing change: ", "stays in the scrollback of this terminal"):
                self.assertLess(text.index(word), text.index("sk-live"))
            with open(f"/proc/{term.pid}/cmdline", "rb") as fh:
                self.assertNotIn(b"sk-live", fh.read())
            asked = len(term.text)
            term.send("yes\n")
            self.assertEqual(term.finish(), 0, term.text)
            self.assertNotIn("sk-live", term.text[asked:])
            out = self.everything(rec)
            self.assertNotIn("sk-live", out)
            self.assertIn("Content withheld", out)
            self.assertIn("(secret-bearing, not stored)", out)
            self.assertIn("so it cannot be restored here", out)
            kept = {self.record(rec)["base_sha256"], self.record(rec)["new_sha256"]}
            self.assertFalse(kept & set(os.listdir(os.path.join(self.f.paths.state_dir, "blobs"))))
            with open(self.f.target, "wb") as fh:
                fh.write(rs.BASE_TEXT)
        with open(server.log) as fh:
            self.assertNotIn("sk-live", fh.read())

    def git_config(self, key, value):
        fx = gs.GitFixture(submodule=False)
        gitlayout.convert(fx.project)
        fx.svc = fx.start_review()
        self.use(fx)
        proc = fx.agent("git", "config", key, value)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return fx.svc.sweep()[0]

    def test_a_host_check_that_names_it_is_not_kept(self):
        for action in ("approve", "reject"):
            with self.subTest(action):
                rec = self.git_config("credential.https://me:sk-live@example.invalid.helper",
                                      "/usr/bin/true")
                self.assertTrue(rec["secret"])
                self.assertIn("sk-live", rec["host_notes"][0])
                self.assertIn("sk-live", self.ok("show", rec["id"]))
                self.assertEqual(self.answer(action, rec)[0], 0)
                self.assertNotIn("sk-live", self.everything(rec))
                self.assertNotIn("sk-live", str(self.record(rec)))

    def test_no_process_gets_it_as_an_argument(self):
        for key in ("submodule.lib.url", "branch.topic.remote", "branch.topic.pushRemote",
                    "remote.pushDefault"):
            with self.subTest(key), mock.patch("subprocess.run", wraps=subprocess.run) as run:
                rec = self.git_config(key, "https://me:sk-live@example.invalid/x.git")
                run.reset_mock()  # up to here it was also the agent's own command
                self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])
                calls = [str(call.args[0]) for call in run.call_args_list]
                self.assertTrue(any("get-url" in call for call in calls))
                self.assertFalse([call for call in calls if "sk-live" in call])

    def test_a_check_that_fails_does_not_quote_it(self):
        rec = self.git_config("remote.up.url", "https://me:sk-live@example.invalid/x.git")
        bad = gitcheck.Check()
        bad.refuse("project-remote", "resolves to https://me:sk-live@example.invalid/x.git")
        with mock.patch("review.service.check_member", return_value=bad):
            with self.assertRaises(DecisionError) as caught:
                self.f.svc.decide(rec["id"], "approve", rec["digest"], rec["scope"])
        self.assertIn("host checks: project-remote.", str(caught.exception))
        self.assertNotIn("sk-live", str(caught.exception))

    def test_its_content_goes_with_every_end(self):
        blobs = os.path.join(self.f.paths.state_dir, "blobs")
        self.proposed(new=SECRET)
        last = self.proposed(new=b"plain\n")
        self.assertNotIn(rs.sha(SECRET), os.listdir(blobs), "replaced")
        rec = self.proposed(new=SECRET)
        with mock.patch.object(self.f.svc, "publish_status", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.f.svc.decide(rec["id"], "reject", rec["digest"], rec["scope"])
        self.assertIn(rs.sha(SECRET), os.listdir(blobs))
        with self.assertRaises(DecisionError):  # another decision, as the page makes it
            self.f.svc.decide(last["id"], "reject", last["digest"], last["scope"])
        self.assertNotIn(rs.sha(SECRET), os.listdir(blobs), "interrupted")

    def test_a_replaced_one_is_decided_too(self):
        """Its snapshot is still there until the server cleans up."""
        rec = self.proposed(new=SECRET)
        self.proposed(new=b"plain\n")
        self.f.svc.store.put_blob(SECRET)
        shown = self.ok("show", rec["id"])
        self.assertIn("Content withheld", shown)
        self.assertNotIn("sk-live", shown)
        self.assertEqual(self.f.svc.displayed(rec["id"])[1:], (None, None))

    def test_a_refusal_does_not_print_it(self):
        rec = self.proposed(new=SECRET)
        term = self.asked("approve", rec)
        asked = len(term.text)
        with open(self.f.target, "ab") as fh:
            fh.write(b"moved\n")
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertNotIn("sk-live", term.text[asked:])
        self.assertNotIn("sk-live", self.everything(rec))


# --- interrupted decisions ------------------------------------------------------------------------

class Interrupted(Base):
    def killed(self, kind, at, action, rec):
        """True when the process was killed there, False when it finished."""
        term = self.driven(kind, at, action, rec["id"])
        term.expect(ASKS)
        term.send("yes\n")
        code = term.finish()
        self.assertIn(code, (0, 128 + signal.SIGKILL), term.text)
        return code != 0

    def check(self, action, rec, command, was, wanted):
        """The next command settled it."""
        now = self.f.read_target()
        self.assertIn(now, (was, wanted), "whole, old or new")
        proc = self.review(*command(rec))
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.f.read_target(), now)
        self.assertEqual(self.leftovers(), [])
        restores = [r for r in self.f.svc.store.records() if r["kind"] == "restore"]
        if action == "restore":
            self.assertEqual(len(restores), now == wanted)
        else:
            state = "applied" if now == wanted else "pending"
            self.assertEqual(self.record(rec)["state"], state)
            self.assertEqual(self.f.status(rec["request_id"])["state"], state)
        return now

    def each(self, points):
        """Kill ``approve`` and ``restore`` at each point, also while a server
        runs, and let another command be the next one each time."""
        commands = itertools.cycle([
            lambda rec: ("list",), lambda rec: ("show", rec["id"]), lambda rec: ("history",),
            lambda rec: ("show",), lambda rec: ("approve", rec["id"]),
            lambda rec: ("restore", rec["id"])])
        for action in ("approve", "restore"):
            hits = 0
            for kind, at in points:
                with self.subTest(action=action, at=at):
                    self.use(rs.Fixture())
                    server = RealServer(self)
                    rec = self.proposed() if action == "approve" else self.applied()
                    was, wanted = (rs.BASE_TEXT, rs.NEW_TEXT) if action == "approve" else \
                        (rs.NEW_TEXT, rs.BASE_TEXT)
                    killed = self.killed(kind, at, action, rec)
                    now = self.check(action, rec, next(commands), was, wanted)
                    self.assertIsNone(server.proc.poll())
                    server.stop()
                    if not killed:
                        self.assertEqual(now, wanted)
                        break
                    hits += 1
                    if now == was:  # and it can still be decided
                        self.assertEqual(self.answer(action, rec)[0], 0)
                        self.assertEqual(self.f.read_target(), wanted)
            yield action, hits

    def test_killed_at_each_step(self):
        for _, hits in self.each([("step", name) for name in CHECKPOINTS]):
            self.assertEqual(hits, len(CHECKPOINTS))

    def test_killed_before_each_file_is_put_in_place(self):
        """The journal, the target, the record and the agent's status, each with
        its temporary file complete."""
        hits = dict(self.each([("write", n) for n in range(1, 12)]))
        self.assertEqual(hits, {"approve": 4, "restore": 3})

    def test_killed_before_the_agent_is_told(self):
        """A rejection, and an approval that is refused: neither has a journal."""
        def policy_changed():
            self.f.write_policy(dict(self.f.policy_doc(), projects=[]))

        def target_changed():
            with open(self.f.target, "wb") as fh:
                fh.write(b"other\n")
        for action, change, state in (("reject", lambda: None, "rejected"),
                                      ("approve", target_changed, "stale"),
                                      ("approve", policy_changed, "stale")):
            for at in (1, 2, 3):
                with self.subTest(state=state, change=change, at=at):
                    self.use(rs.Fixture())
                    policy = self.f.policy_doc()
                    rec = self.proposed()
                    term = self.driven("write", at, action, rec["id"])
                    term.expect(ASKS)
                    change()
                    term.send("yes\n")
                    self.assertEqual(term.finish(), 128 + signal.SIGKILL, term.text)
                    self.f.write_policy(policy)
                    self.ok("list")
                    wanted = "pending" if at == 1 else state
                    self.assertEqual(self.record(rec)["state"], wanted)
                    self.assertEqual(self.f.status(rec["request_id"])["state"], wanted)
                    self.assertNotIn("untold", self.record(rec))
                    self.assertEqual(self.leftovers(), [])

    def test_a_replaced_proposal_is_told_too(self):
        old = self.proposed()
        with mock.patch.object(self.f.svc, "publish_status", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.proposed(new=b"newer\n")
        self.assertEqual(self.f.status(old["request_id"])["state"], "pending")
        self.ok("list")
        self.assertEqual(self.f.status(old["request_id"])["state"], "superseded")

    def test_the_cleanup_leaves_an_interrupted_approval_to_the_next_command(self):
        """The server's own cleanup runs after the 30 days, before any command."""
        rec = self.proposed()
        self.assertTrue(self.killed("step", "renamed", "approve", rec))
        later = ReviewService(self.f.paths, log=lambda m: None,
                              clock=lambda: time.time() + 31 * 86400)
        self.assertEqual(later.store.gc(), [])
        self.ok("list")
        self.assertEqual(self.record(rec)["state"], "applied")
        self.assertEqual(self.f.status(rec["request_id"])["state"], "applied")

    def test_killed_while_the_version_is_checked(self):
        """Git reads a copy of the content from a temporary file."""
        for at in ("cfg", "dest"):
            with self.subTest(at=at):
                fx = gs.GitFixture(submodule=False)
                gitlayout.convert(fx.project)
                fx.svc = fx.start_review()
                self.use(fx)
                proc = fx.agent("git", "config", "remote.up.url",
                                "https://me:token@example.invalid/u.git")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                rec = fx.svc.sweep()[0]
                system = os.path.join(fx.tmp, "system-tmp")
                os.mkdir(system)
                self.env["TMPDIR"] = system
                self.assertTrue(self.killed("check", at, "approve", rec))
                own = os.path.join(fx.paths.state_dir, "temp")
                left = [os.path.join(root, name) for top in (own, system)
                        for root, _, names in os.walk(top) for name in names]
                self.assertTrue(left)
                self.ok("list")
                self.assertEqual(os.listdir(system) + os.listdir(own), [])
                self.assertEqual(self.record(rec)["state"], "pending")

    def test_the_temporary_files_of_a_running_command_stay(self):
        server, own = RealServer(self), os.path.join(self.f.paths.state_dir, "temp")
        used = os.listdir(own)
        self.assertEqual(len(used), 1)
        self.ok("list")
        self.assertEqual(os.listdir(own), used)
        server.stop()
        self.assertEqual(os.listdir(own), [])

    def test_everybody_who_asked_for_the_change_is_told(self):
        """The same content twice is one proposal with two requests."""
        for action, state in (("approve", "applied"), ("reject", "rejected")):
            with self.subTest(action=action):
                self.use(rs.Fixture())
                rec = self.proposed()
                again = self.f.submit()
                self.assertEqual(self.f.svc.sweep(), [])
                self.assertEqual(self.f.status(again)["reason"], "coalesced")
                self.assertEqual(self.answer(action, rec)[0], 0)
                for rid in (rec["request_id"], again):
                    status = self.f.status(rid)
                    self.assertEqual((status["request_id"], status["state"], status["proposal"]),
                                     (rid, state, rec["id"]))

    def test_the_same_change_is_not_asked_for_without_end(self):
        rec = self.proposed()
        with mock.patch("review.service.MAX_COALESCED", 1):
            first, second = self.f.submit(), self.f.submit()
            self.f.svc.sweep()
        states = {self.f.status(rid)["reason"] for rid in (first, second)}
        self.assertEqual(states, {"coalesced", "too-many-pending"})
        self.assertEqual(len(self.record(rec)["also_requested"]), 1)

    def test_a_decision_right_after_the_arrival_is_not_overwritten(self):
        """Between the record and the server's first status for the agent."""
        svc, real = self.f.svc, self.f.svc._ingest_one

        def decided_at_once(*args):
            status, created = real(*args)
            rec = svc.store.load(status["proposal"])
            ReviewService(self.f.paths, log=lambda m: None).decide(
                rec["id"], "reject", rec["digest"], rec["scope"])
            return status, created
        with mock.patch.object(svc, "_ingest_one", decided_at_once):
            rec = self.proposed()
        self.assertEqual(self.f.status(rec["request_id"])["state"], "rejected")
        rec = self.proposed()
        with mock.patch.object(svc, "_ingest_one", decided_at_once):
            again = self.f.submit()
            self.assertEqual(svc.sweep(), [])
        self.assertEqual(self.f.status(again)["state"], "rejected")

    def test_a_secret_does_not_outlive_a_killed_decision(self):
        rec = self.proposed(new=SECRET)
        self.assertTrue(self.killed("step", "recorded", "approve", rec))
        self.ok("list")
        self.assertEqual(os.listdir(os.path.join(self.f.paths.state_dir, "blobs")), [])

    def test_the_page_settles_it_before_it_decides(self):
        """Approve again in the browser: the first temporary file goes too."""
        rec = self.proposed()
        server = RealServer(self)
        self.assertTrue(self.killed("step", "temp-written", "approve", rec))
        self.assertEqual(server.click(rec, "approve")[0], 200)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        self.assertEqual(self.leftovers(), [])

    def test_a_ctrl_c_right_after_the_rename(self):
        rec = self.proposed()
        term = self.driven("interrupt", "note.conf", "approve", rec["id"])
        term.expect(ASKS)
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn(f"boxa review show {rec['id'][:8]}", term.text)
        self.assertNotIn("Traceback", term.text)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        self.ok("list")
        self.assertEqual(self.record(rec)["state"], "applied")
        self.assertEqual(self.leftovers(), [])

    def test_a_decision_that_is_being_made_is_not_disturbed(self):
        """It has a journal and a temporary file, as a killed one has."""
        rec, flag = self.proposed(), os.path.join(self.f.tmp, "hold")
        live = self.driven("hold", flag, "approve", rec["id"])
        live.expect(ASKS)
        live.send("yes\n")
        wait_for(lambda: os.path.exists(flag + ".here"), what="the decision")
        others = [subprocess.Popen([REVIEW, *args], env=self.env, cwd="/",
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                                   stderr=subprocess.STDOUT, start_new_session=True)
                  for args in (("list",), ("show", rec["id"]), ("history",))]
        time.sleep(1.5)
        self.assertEqual(len(self.leftovers()), 2, "its journal and its temporary file")
        open(flag + ".go", "w").close()
        self.assertEqual(live.finish(), 0, live.text)
        out = [p.communicate(timeout=60)[0] for p in others]
        self.assertEqual([p.returncode for p in others], [0, 0, 0], out)
        self.assertEqual(self.f.read_target(), rs.NEW_TEXT)
        self.assertEqual(self.record(rec)["outcome"], "applied", "not settled by another one")
        self.assertEqual(self.leftovers(), [])

    def test_the_servers_own_status_file_is_not_taken_for_a_left_one(self):
        """The sweep answers a request it refuses without a decision."""
        order, svc = [], self.f.svc

        def note(*args):
            order.append(svc.store._depth)
        with mock.patch.object(svc, "_write_status_at", note):
            self.f.submit(base=b"other\n")
            svc.sweep()
        self.assertEqual(order, [1])


# --- notifications and texts ----------------------------------------------------------------------

class Texts(Base):
    def test_the_notification_names_the_command_and_goes_after_the_decision(self):
        desktop, stop, ready = rs.Recorder(), threading.Event(), threading.Event()
        self.addCleanup(setattr, cli, "SWEEP_INTERVAL", cli.SWEEP_INTERVAL)
        cli.SWEEP_INTERVAL = 0.05
        served = ReviewService(self.f.paths, log=lambda m: None)

        def serve():
            with redirect_stderr(io.StringIO()):
                cli.cmd_serve(served, argparse.Namespace(port=0, no_notify=False), desktop,
                              stop=stop, ready=ready)
        thread = threading.Thread(target=serve)
        thread.start()
        self.addCleanup(thread.join, 60)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(20))
        self.f.submit()
        wait_for(lambda: desktop.notifications, what="the notification")
        note, rec = desktop.notifications[0], self.f.svc.store.pending()[0]
        self.assertEqual(note["body"].split("\n")[0], "Click, or run: boxa review show")
        self.assertEqual(note["hint"], "")
        self.assertEqual(self.answer("approve", rec)[0], 0)
        wait_for(lambda: any(rec["id"] in tags for tags in desktop.cleared), what="its end")
        # The server learns of a decision of another process at its next look.
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(note["url"], timeout=10)
        with caught.exception as answer:
            self.assertEqual(answer.code, 403)
            self.assertIn("This link has ended", answer.read().decode())

    def test_a_long_text_leaves_the_command_and_the_target_visible(self):
        self.f.targets = [self.f.default_target(effect="Replace " + "very " * 36 + "much")]
        self.f.write_policy()
        self.proposed()
        desktop = rs.Recorder()
        self.f.svc.notify(desktop, "1" * 32, "http://127.0.0.1:1")
        lines = desktop.notifications[0]["body"].split("\n")
        self.assertEqual([len(lines), len(lines[1])], [3, 60])
        self.assertEqual(lines[2], "Target: fixture-note (Project app)")

    def test_several_name_the_list(self):
        for i in range(3):
            self.f.targets.append(self.f.default_target(
                id=f"t{i}", path=os.path.join(self.f.target_dir, f"t{i}.conf")))
        self.f.write_policy()
        for i in range(3):
            self.f.submit(target=f"t{i}", base=None, new=b"v\n")
        self.f.svc.sweep()
        desktop = rs.Recorder()
        self.f.svc.notify(desktop, "1" * 32, "http://127.0.0.1:1")
        self.assertTrue(desktop.notifications[0]["body"].startswith(
            "Click, or run: boxa review list\n"))

    def test_the_page_without_a_session_and_the_help(self):
        server = rs.start_server(self.f.svc)
        self.addCleanup(server.shutdown)
        status, _, page = rs.Browser(server).get("/")
        self.assertEqual(status, 401)
        self.assertIn("<pre>boxa review show</pre>", page)
        self.assertIn("<pre>boxa review open</pre>", page)
        out = " ".join(self.ok("--help").split())
        self.assertIn("in this terminal alone", out)
        for command in ("approve", "reject", "history", "restore", "show", "open"):
            self.assertRegex(out, rf"\b{command}\b")


if __name__ == "__main__":
    unittest.main()
