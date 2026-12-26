#!/usr/bin/env python3
"""A guarded Git command that waits for a decision (ADR 0040, issue 18).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_approval   # repo root

The real wrapper runs without a terminal, as an editor starts it. Decisions
go over real HTTP with a real session, or through the real ``boxa review``
on a real terminal. Only the freezer behind ``docker pause`` is a stand-in,
see ``tests/guard_support.py``.

What is load-bearing here:

  * a plain rebase of a measured form is the real Git: no question, no Docker;
  * nothing runs before Agree, and nothing runs when any state Git reads is
    not the state that was shown, whoever changed it and whenever;
  * the Containers run while the request waits and are paused before the
    comparison;
  * a request has one outcome; one whose command is gone cannot be agreed to;
  * a Container can neither reach the requests nor decide one;
  * everything works with a terminal alone;
  * standard error begins with the outcome, because an editor shows one line
    of it; before the outcome the command speaks on standard output (issue 22).
"""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import guard_support as gd  # noqa: E402
import review_support as rs  # noqa: E402
from review import approval, guard, lifecycle  # noqa: E402

REVIEW = os.path.join(gs.SCRIPTS, "review.sh")


class Base(unittest.TestCase):
    wait = 40.0

    def setUp(self):
        self.fx = gd.GuardFixture()
        self.addCleanup(self.fx.cleanup)
        self.fx.install(wait=self.wait)
        self.procs = []
        self.addCleanup(self.stop)

    def stop(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()

    def start(self, *args, **kw):
        proc = self.fx.background(*(args or ("rebase", "--continue")), **kw)
        self.procs.append(proc)
        return proc

    def streams(self, proc, code):
        out, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, code, err)
        return out, err

    def ends(self, proc, code):
        return "".join(self.streams(proc, code))

    def browser(self, doc):
        user = rs.Browser(self.fx.server)
        rs.login(self.fx.server, user, f"/g/{doc['id']}")
        return user

    def fields(self, user, doc, action):
        status, _, html = user.get(f"/g/{doc['id']}")
        self.assertEqual(status, 200)
        return dict(rs.form_fields(html, f"/g/{doc['id']}/decide"), action=action)

    def click(self, doc, action, user=None):
        """Open the page and press a button: ``(status, page)``."""
        user = user or self.browser(doc)
        status, _, html = user.post(f"/g/{doc['id']}/decide", self.fields(user, doc, action))
        return status, html

    def in_progress(self, name="rebase-merge"):
        return os.path.exists(os.path.join(self.fx.gitdir, name))

    def conflict(self, picks=3):
        """A host rebase that made one commit and stopped on a conflict."""
        fx = self.fx
        fx.git("switch", "-qc", "topic")
        fx.write("made.txt", "made by the rebase\n")
        fx.git("add", "-A")
        fx.git("commit", "-qm", "first pick")
        for i in range(picks - 1):
            fx.write("README.md", f"topic {i}\n")
            fx.git("commit", "-qam", f"topic {i}")
        fx.git("switch", "-q", "main")
        fx.write("README.md", "main\n")
        fx.git("commit", "-qam", "main")
        fx.git("switch", "-q", "topic")
        return fx.guard("rebase", "main")

    def add_line(self, name="planted"):
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "git-rebase-todo"), "a") as fh:
            fh.write(self.fx.fires(name))


# --- a plain rebase ---------------------------------------------------------------------

# Each allowed form and the row of tests/running-rebase.sh that measured it.
PLAIN = {
    ("main",): "rebase",
    ("--autostash", "main"): "rebase --autostash",
    ("--no-autostash", "main"): "rebase --no-autostash",
    (): "rebase, the branch's own upstream",
    ("main", "topic"): "rebase UPSTREAM BRANCH",
    ("--onto", "main", "main~2", "topic"): "rebase --onto NEW UPSTREAM BRANCH",
    ("--onto=main", "main~2", "topic"): "rebase --onto NEW UPSTREAM BRANCH",
}


class PlainRebase(Base):
    def kind(self, args, *settings):
        return guard.classify(["rebase", *args], lambda: list(settings))[0]

    def test_each_allowed_form_has_a_measured_row(self):
        with open(os.path.join(gs.REPO_ROOT, "docs", "protected-git.md")) as fh:
            rows = dict(re.findall(r"^\| `([^`]+)` \| ([a-z-]+) \|", fh.read(), re.M))
        for args, row in PLAIN.items():
            self.assertEqual(self.kind(args), "pass", args)
            self.assertEqual(rows.get(row), "ignored", row)
        for row in ("rebase with rebase.autoStash=true", "rebase with the rebase settings off",
                    "rebase, planted before it starts", "rebase, planted after its first check",
                    "rebase --autostash, planted after its first check"):
            self.assertEqual(rows.get(row), "ignored", row)

    def test_every_other_form_holds(self):
        for text in ("-i main", "--interactive main", "--inter main", "-x make main",
                     "--exec=make main", "main --exec make", "--edit-todo=x main", "-q main",
                     "--root", "--apply main", "--rebase-merges main", "--autosquash main",
                     "--autost main", "--auto main", "--update-refs main", "--keep-base main",
                     "--strategy=x/run main", "-s x/run main", "-Xours main", "--onto", "-",
                     "--signoff main", "a b c", "--new-option main", "-- main", "--no-ff main",
                     "--reset-author-date main", "--onto main -i main"):
            self.assertEqual(self.kind(text.split()), "hold", text)
        self.assertEqual(self.kind(["", "main"]), "hold")

    def test_settings_that_can_make_it_interactive_hold(self):
        for key, value in (("rebase.autosquash", "true"), ("rebase.updaterefs", "true"),
                           ("rebase.rebasemerges", "true"), ("rebase.backend", "apply"),
                           ("rebase.instructionformat", "%s"),
                           ("rebase.missingcommitscheck", "warn"), ("rebase.newsetting", "false"),
                           ("rebase.autosquash", ""),
                           ("includeif.onbranch:topic.path", "/x")):
            self.assertEqual(self.kind(("main",), (key, value)), "hold", key)
        for key, value in (("rebase.autosquash", "false"), ("rebase.autostash", "True"),
                           ("rebase.backend", "merge"), ("pull.rebase", "interactive"),
                           ("alias.x", "rebase -i")):
            self.assertEqual(self.kind(("main",), (key, value)), "pass", key)

    def test_it_is_the_real_git_without_docker_and_continue_stays_guarded(self):
        self.fx.switch("down")
        proc = self.conflict()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("CONFLICT", proc.stdout)
        self.assertNotIn("boxa:", proc.stderr)
        self.assertEqual(self.fx.calls(), [])
        self.assertFalse(os.path.exists(self.fx.state))
        self.fx.switch("down", False)
        self.fx.install(wait=0.3)
        self.add_line()
        self.assertIn("runs only after you agree", self.fx.guard("rebase", "--continue").stdout)
        self.assertFalse(self.fx.fired("planted"))

    def test_the_settings_are_read_as_git_reads_them(self):
        self.fx.switch("down")
        for args, env, held in ((("-c", "rebase.autoSquash=true"), {}, True),
                                (("-c", "rebase.autoSquash=true", "-c", "rebase.autoSquash=0"), {},
                                 True),
                                ((), {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0":
                                      "rebase.updateRefs", "GIT_CONFIG_VALUE_0": "true"}, True),
                                (("-c", "rebase.autoStash=true"), {}, False)):
            proc = self.fx.guard(*args, "rebase", "main", env=self.fx.env(**env))
            self.assertEqual("Docker does not answer" in proc.stderr, held, (args, env))

    def test_planted_state_is_not_picked_up(self):
        self.fx.plant()
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "strategy"), "w") as fh:
            fh.write("x/run\n")
        proc = self.fx.guard("rebase", "main")
        self.assertIn("already a rebase-merge directory", proc.stderr)
        self.assertFalse(self.fx.fired("planted"))


# --- decisions in the browser --------------------------------------------------------------

class Page(Base):
    def test_agree_runs_it_in_the_waiting_command(self):
        self.fx.plant(line=f"exec env > {self.fx.marker('env')}\nexec exit 7\n")
        env = self.fx.env(GIT_EDITOR="code --wait", GIT_ASKPASS="/x/askpass.sh",
                          VSCODE_GIT_IPC_HANDLE="/x/y", MINE="1", LC_ALL="C.UTF-8")
        proc = self.start(env=env)
        doc = self.fx.request()
        time.sleep(0.5)
        self.assertFalse(self.fx.fired("env"))
        status, html = self.click(doc, "agree")
        self.assertEqual(status, 200)
        self.assertIn("ended with exit code 1", html)
        text = self.ends(proc, 1)
        self.assertIn("exec exit 7", text)
        self.assertIn("git rebase --continue", text)  # Git's own words reach the caller
        got = dict(row.split("=", 1) for row in self.fx.read_marker("env").split("\n") if "=" in row)
        for key in ("GIT_ASKPASS", "VSCODE_GIT_IPC_HANDLE", "MINE", "LC_ALL", "HOME", "GIT_EDITOR"):
            self.assertEqual(got[key], env[key])

    def test_the_page_shows_everything_as_plain_text(self):
        self.conflict()
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "git-rebase-todo"), "a") as fh:
            fh.write("exec true '</pre><script>alert(1)</script>\x1b[2J' \u202e\n"
                     + "".join(f"exec echo line-{i}\n" for i in range(60)))
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "strategy"), "w") as fh:
            fh.write("x/run\n")
        proc = self.start()
        doc = self.fx.request()
        self.assertEqual((doc["op"], doc["projects"]), ("rebase", [self.fx.project]))
        _, _, html = self.browser(doc).get(f"/g/{doc['id']}")
        for part in ("git rebase --continue", self.fx.project, "git-merge-x/run", "line-0",
                     "line-59", "&lt;/pre&gt;&lt;script&gt;alert(1)", "?[2J", "first pick",
                     "+made by the rebase", "Agree and run", ">Reject<", "Abort the rebase"):
            self.assertIn(part, html)
        for part in ("<script", "\x1b", "\u202e", "topic 0"):
            self.assertNotIn(part, html)
        self.click(doc, "reject")
        self.ends(proc, 1)

    def test_reject_runs_nothing_and_leaves_the_rebase(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        status, html = self.click(doc, "reject")
        self.assertEqual(status, 200)
        self.assertIn("Rejected", html)
        text = self.ends(proc, 1)
        self.assertIn("rejected, nothing was run. The rebase is still in progress.", text)
        self.assertTrue(self.in_progress())
        self.assertFalse(self.fx.fired("planted"))

    def test_abort_goes_back_and_runs_none_of_the_programs(self):
        self.conflict()
        self.add_line()
        before = self.fx.out("rev-parse", "topic")
        # Through -C, so that the abort needs the global options as well.
        proc = self.start("-C", self.fx.project, "rebase", "--skip", cwd="/")
        status, html = self.click(self.fx.request(), "abort")
        self.assertEqual(status, 200)
        self.assertIn("Aborted", html)
        self.assertIn("aborted as you decided", self.ends(proc, 1))
        self.assertFalse(self.in_progress())
        self.assertFalse(self.fx.fired("planted"))
        self.assertEqual(self.fx.out("symbolic-ref", "--short", "HEAD"), "topic")
        self.assertEqual(self.fx.out("rev-parse", "HEAD"), before)

    def test_abort_of_a_cherry_pick(self):
        fx = self.fx
        fx.git("switch", "-qc", "topic")
        for i in range(2):
            fx.write("README.md", f"topic {i}\n")
            fx.git("commit", "-qam", f"topic {i}")
        fx.git("switch", "-q", "main")
        fx.write("README.md", "main\n")
        fx.git("commit", "-qam", "main")
        head = fx.out("rev-parse", "HEAD")
        fx.git("cherry-pick", "topic~1", "topic", check=False)
        with open(os.path.join(fx.gitdir, "sequencer", "opts"), "w") as fh:
            fh.write("[options]\n\tstrategy = x/run\n")
        proc = self.start("cherry-pick", "--continue")
        doc = fx.request()
        self.assertEqual(doc["op"], "cherry-pick")
        self.click(doc, "abort")
        self.ends(proc, 1)
        self.assertFalse(self.in_progress("sequencer"))
        self.assertEqual(fx.out("rev-parse", "HEAD"), head)

    def test_a_shell_command_offers_no_abort(self):
        self.fx.plant()
        proc = self.start("-c", "alias.z=!git rebase --continue", "z")
        doc = self.fx.request()
        user = self.browser(doc)
        self.assertNotIn("Abort the", user.get(f"/g/{doc['id']}")[2])
        self.assertEqual(self.click(doc, "abort", user)[0], 409)
        self.click(doc, "reject", user)
        self.ends(proc, 1)

    def test_a_state_without_programs_runs_at_once(self):
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.fx.state, "requests")))

    def test_a_state_that_cannot_be_shown_in_full_files_no_request(self):
        todo = self.fx.plant()
        with open(todo, "a") as fh:
            fh.write("exec true " + "x" * 5000 + "\n")
        self.assertIn("cannot be shown in full", self.fx.guard("rebase", "--continue").stderr)
        shutil.rmtree(os.path.dirname(todo))
        os.symlink("/etc/passwd", os.path.join(os.path.dirname(self.fx.plant()), "message"))
        proc = self.fx.guard("rebase", "--continue")
        self.assertIn("something Git does not write", proc.stderr)
        self.assertEqual(approval.records(self.fx.state), [])
        self.assertFalse(self.fx.fired("planted"))

    def test_showing_the_commits_runs_no_program(self):
        """A repository nested in the Project has a configuration the
        Container can write."""
        self.conflict()
        spy = os.path.join(self.fx.root, "spy")
        with open(spy, "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker('spy'))}\ncat \"$1\" 2>/dev/null\n")
        os.chmod(spy, 0o755)
        info = os.path.join(self.fx.gitdir, "info")
        if os.path.islink(info):  # the protected store; a nested repository has none
            os.unlink(info)
        os.makedirs(info, exist_ok=True)
        with open(os.path.join(info, "attributes"), "w") as fh:
            fh.write("* diff=spy\n")
        for key in ("diff.spy.textconv", "diff.external", "core.fsmonitor", "core.pager",
                    "gpg.program"):
            self.fx.git("config", "-f", os.path.join(self.fx.gitdir, "config"), key, spy)
        self.fx.git("config", "-f", os.path.join(self.fx.gitdir, "config"), "log.showSignature",
                    "true")
        self.fx.clear_markers()
        self.add_line()
        self.fx.install(wait=1)
        env = self.fx.env(GIT_EXTERNAL_DIFF=spy, GIT_PAGER=spy)
        self.assertIn("nobody decided", self.fx.guard("rebase", "--continue", env=env).stderr)
        self.assertIn("made by the rebase", approval.records(self.fx.state)[0]["commits"])
        self.assertFalse(self.fx.fired("spy"))

    def test_an_editor_started_from_a_shell_gets_a_request_and_no_question(self):
        """A foreground program keeps the terminal of its shell, but its Git
        has none of its own: the question would appear where nobody looks."""
        self.fx.plant()
        term = gd.Terminal(["/bin/sh", "-c", f"{gs.sq(self.fx.layout.bin)} rebase --continue "
                            "</dev/null 2>&1 | cat"], self.fx.project, self.fx.env())
        doc = self.fx.request()
        self.click(doc, "reject")
        term.finish()
        self.assertNotIn("Type yes", term.text)


REJECTED = "boxa: rejected, nothing was run. The rebase is still in progress.\n"
ABORTED = "boxa: aborted as you decided: git rebase --abort ran, none of the programs did.\n"


class Editor(Base):
    """What an editor can show. VS Code takes the first line of standard error,
    or the last one when there was standard output, so the outcome is both."""

    def test_while_it_waits_the_output_says_how_to_decide(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        text = ""
        while "exec touch" not in text:
            ready, _, _ = select.select([proc.stdout, proc.stderr], [], [], 10)
            self.assertEqual(ready, [proc.stdout], "nothing, or something on standard error")
            text += os.read(proc.stdout.fileno(), 65536).decode()
        self.assertTrue(text.startswith("boxa: `git rebase --continue` runs only after you agree"))
        self.assertIn(f"boxa review show {doc['id'][:8]}\n", text)
        self.click(doc, "reject")
        self.assertEqual(self.streams(proc, 1)[1], REJECTED)

    def test_the_outcome_is_all_there_is_on_standard_error(self):
        for how, code, want in (("reject", 1, REJECTED), ("abort", 1, ABORTED),
                                (signal.SIGINT, 130, "boxa: interrupted; nothing was run.\n"),
                                (signal.SIGTERM, 143, "boxa: interrupted; nothing was run.\n")):
            with self.subTest(how):
                self.fx.plant()
                proc = self.start(env=self.fx.env(LC_ALL="xx_XX.UTF-8"))
                doc = self.fx.request()
                if isinstance(how, str):
                    self.click(doc, how)
                else:
                    proc.send_signal(how)
                self.assertEqual(self.streams(proc, code)[1], want)

    def test_after_a_changed_state(self):
        todo = self.fx.plant()
        proc = self.start()
        first = self.fx.request()
        with open(todo, "a") as fh:
            fh.write("exec true\n")
        second = self.fx.request(other_than=(first["id"],))
        self.click(second, "reject")
        out, err = self.streams(proc, 1)
        self.assertIn("the state changed after it was shown, so nothing was run", out)
        self.assertIn(f"boxa review show {second['id'][:8]}\n", out)
        self.assertEqual(err, REJECTED)
        with self.subTest("the rebase is gone"):
            proc = self.start()
            self.fx.request()
            self.fx.guard("rebase", "--abort")
            self.assertEqual(self.streams(proc, 1)[1], "boxa: REFUSED: nothing was run: no rebase "
                                                       "is in progress any more\n")

    def test_what_git_says_during_an_abort_comes_after_the_outcome(self):
        self.fx.git("config", "--global", "rebase.autoStash", "true")
        for fails in (False, True):
            with self.subTest(fails=fails):
                self.conflict() if not fails else self.fx.plant()
                if not fails:
                    path = os.path.join(self.fx.gitdir, "rebase-merge", "autostash")
                    with open(path, "w") as fh:
                        fh.write(self.stash() + "\n")
                    self.add_line()
                proc = self.start()
                doc = self.fx.request()
                if fails:
                    open(os.path.join(self.fx.gitdir, "index.lock"), "w").close()
                self.click(doc, "abort")
                out, err = self.streams(proc, 128 if fails else 1)
                if fails:
                    self.assertTrue(err.startswith("boxa: git rebase --abort failed. None of the "
                                                   "programs ran.\n"), err)
                    self.assertIn("index.lock", err)
                else:
                    self.assertEqual(err, ABORTED)
                    self.assertIn("Applied autostash.", out)

    def stash(self):
        """A stash commit that applies to the branch the abort goes back to."""
        work = os.path.join(self.fx.tmp, "stash")
        self.fx.git("worktree", "add", "-q", "--detach", work, "topic")
        with open(os.path.join(work, "made.txt"), "a") as fh:
            fh.write("not committed\n")
        return self.fx.out("stash", "create", cwd=work)

    def test_an_agreed_command_speaks_with_gits_words_only(self):
        for line, code in (("exec true\n", 0), ("exec exit 7\n", 1)):
            with self.subTest(line):
                self.fx.plant(line=line)
                want = subprocess.run([gd.REAL_GIT, "rebase", "--continue"], text=True,
                                      cwd=self.fx.project, env=self.fx.env(),
                                      stdin=subprocess.DEVNULL, capture_output=True)
                self.fx.plant(line=line)
                proc = self.start()
                self.click(self.fx.request(), "agree")
                out, err = self.streams(proc, code)
                self.assertEqual((want.returncode, want.stderr), (code, err))
                self.assertTrue(out.endswith(want.stdout))

    def test_a_closed_standard_output_does_no_harm(self):
        self.fx.plant()
        proc = subprocess.Popen(["/bin/sh", "-c", 'exec "$@" >&-', "-", self.fx.layout.bin,
                                 "rebase", "--continue"], cwd=self.fx.project, env=self.fx.env(),
                                stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                start_new_session=True)
        self.procs.append(proc)
        doc = self.fx.request()
        time.sleep(0.5)
        # The number belongs to the next file the guard opened.
        folder = os.path.join(self.fx.state, "requests")
        self.assertEqual(os.path.getsize(os.path.join(folder, doc["id"] + ".lock")), 0)
        self.click(doc, "reject")
        self.assertEqual(self.streams(proc, 1)[1], REJECTED)


class Session(Base):
    """The rules of the existing pages hold for the new one."""

    def setUp(self):
        super().setUp()
        self.fx.plant()
        self.proc = self.start()
        self.doc = self.fx.request()
        self.user = self.browser(self.doc)
        self.good = self.fields(self.user, self.doc, "agree")
        self.path = f"/g/{self.doc['id']}/decide"

    def assert_waits(self):
        self.assertTrue(approval.is_waiting(approval.load(self.fx.state, self.doc["id"])))
        self.assertFalse(self.fx.fired("planted"))

    def test_without_a_session_there_is_no_content_and_no_decision(self):
        """What a Container or the Agent-browser could send to host loopback."""
        agent = rs.Browser(self.fx.server)
        for path in ("/", f"/g/{self.doc['id']}"):
            status, _, html = agent.get(path)
            self.assertEqual(status, 401)
            self.assertNotIn("exec touch", html)
            self.assertNotIn(self.doc["id"], html)
        self.assertEqual(agent.post(self.path, self.good)[0], 401)
        self.assertEqual(agent.post(self.path, self.good, cookie="t3_session=x")[0], 401)
        self.assertEqual(agent.get(f"/g/{self.doc['id']}", raw_path=True)[0], 401)
        self.assert_waits()

    def test_host_origin_token_and_method_are_checked(self):
        post = self.user.post
        self.assertEqual(post(self.path, self.good, host="localhost:1")[0], 421)
        for origin in (None, "null", "http://evil.example", "http://127.0.0.1:1"):
            self.assertEqual(post(self.path, self.good, origin=origin)[0], 403, origin)
        for change in ({"csrf": "0" * 64}, {"csrf": ""}, {"digest": "0" * 64}):
            self.assertEqual(post(self.path, dict(self.good, **change))[0], 403, change)
        other = rs.Browser(self.fx.server)
        rs.login(self.fx.server, other)
        self.assertEqual(other.post(self.path, self.good)[0], 403)  # another session's token
        self.assertEqual(self.user.get(self.path)[0], 404)
        self.assertEqual(post(self.path, dict(self.good, action="run"))[0], 409)
        self.assert_waits()

    def test_the_overview_lists_it(self):
        html = self.user.get("/")[2]
        self.assertIn(f'/g/{self.doc["id"]}"', html)
        self.assertIn("git rebase --continue", html)
        self.click(self.doc, "reject", self.user)
        self.assertNotIn(self.doc["id"], self.user.get("/")[2])

    def test_the_notification_opens_the_page_without_a_terminal(self):
        desktop, server = rs.Recorder(), self.fx.server
        svc = self.fx.review
        self.assertEqual(svc.notify_requests(desktop, server.instance, server.base_url), 1)
        self.assertEqual(svc.notify_requests(desktop, server.instance, server.base_url), 0)
        note = desktop.notifications[0]
        words = json.dumps([note["title"], note["body"], note["hint"]])
        self.assertIn("Click, or run: boxa review show\\n", words)
        self.assertIn("proj", words)
        self.assertNotIn("touch", words)  # nothing the agent wrote
        from review.platform import safe_review_url
        self.assertTrue(safe_review_url(note["url"]))
        # A browser that has no session: the link starts one for this page.
        person, path = rs.Browser(server), note["url"][len(server.base_url):]
        status, headers, _ = person.get(path)
        self.assertEqual((status, headers["location"]),
                         (303, server.root + f"/g/{self.doc['id']}"))
        self.assertIn("exec touch", person.get(f"/g/{self.doc['id']}")[2])
        self.assertEqual(rs.Browser(server).get(path)[0], 403)  # once
        self.assertNotIn(path.split("/")[-1], json.dumps(self.fx.log))

    def test_boxa_review_open_reaches_it_too(self):
        """The click of a notification on Linux."""
        from review import cli
        desktop, env = rs.Recorder(), {"HOME": self.fx.home}
        self.assertEqual(cli.main(["open", self.doc["id"]], platform=desktop, env=env), 0)
        path = desktop.opened[0][len(self.fx.server.base_url):]
        self.assertEqual(rs.Browser(self.fx.server).get(path)[1]["location"],
                         self.fx.server.root + f"/g/{self.doc['id']}")
        self.assertEqual(cli.main(["open", "f" * 32], platform=desktop, env=env), 1)

    def notify(self, desktop):
        server = self.fx.server
        return self.fx.review.notify_requests(desktop, server.instance, server.base_url,
                                              server.has_session)

    def test_the_link_lives_as_long_as_the_command_waits(self):
        store, now = self.fx.review.store, [time.time()]
        store.clock = self.fx.server.clock = lambda: now[0]
        desktop, server = rs.Recorder(), self.fx.server
        self.assertEqual(self.notify(desktop), 1)
        path = desktop.notifications[0]["url"][len(server.base_url):]
        now[0] += 3 * 24 * 3600
        store.gc()
        self.assertEqual(self.notify(desktop), 0)
        with self.subTest("after three days it still opens the page"):
            self.assertEqual(rs.Browser(server).get(path)[0], 303)
        with self.subTest("a used link and a session that ended bring a new one"):
            now[0] += 60
            self.assertEqual(self.notify(desktop), 0)  # the session can still decide
            now[0] += 31 * 60
            self.assertEqual(self.notify(desktop), 1)
            self.assertEqual(self.notify(desktop), 0)
            path = desktop.notifications[1]["url"][len(server.base_url):]
        with self.subTest("it is void once the command waits no more"):
            approval.decide(self.fx.state, self.doc["id"], "reject", self.doc["digest"])
            self.assertEqual(self.notify(desktop), 0)
            self.assertEqual(rs.Browser(server).get(path)[0], 403)


# --- the state that was shown ----------------------------------------------------------------

class Fingerprint(Base):
    def setUp(self):
        super().setUp()
        self.conflict()
        self.cfg = guard.read_config(os.path.join(self.fx.layout.lib, "config"))

    def value(self):
        return guard.fingerprint(self.cfg, [(".git", self.fx.gitdir)])

    def test_every_file_of_the_state_counts(self):
        """Append to, remove and add each file Git left there, one at a time."""
        state = os.path.join(self.fx.gitdir, "rebase-merge")
        names = sorted(os.listdir(state))
        for wanted in ("git-rebase-todo", "done", "onto", "orig-head", "head-name", "message",
                       "author-script", "stopped-sha", "end", "msgnum", "interactive"):
            self.assertIn(wanted, names)
        # Files that this rebase does not have, but Git would read.
        extra = ["strategy", "strategy_opts", "amend", "gpg_sign_opt", "signoff", "autostash",
                 "fixups", "squash-onto", "update-refs", "current-fixups", "message-squash",
                 "allow_rerere_autoupdate", "keep_redundant_commits", "rewritten-list"]
        paths = [os.path.join("rebase-merge", n) for n in names + extra]
        paths += [os.path.join(d, n) for d in ("sequencer", "rebase-apply")
                  for n in ("opts", "todo", "head", "author-script", "0001")]
        paths += list(guard.STATE_FILES[1:]) + ["rebase-merge/deep/er"]
        first = self.value()
        self.assertEqual(self.value(), first)
        for name in paths:
            with self.subTest(name):
                path = os.path.join(self.fx.gitdir, name)
                old = None
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        old = fh.read()
                made = not os.path.isdir(os.path.dirname(path))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "ab") as fh:
                    fh.write(b"x")
                self.assertNotEqual(self.value(), first)
                os.unlink(path)
                if old is not None:
                    self.assertNotEqual(self.value(), first)
                    with open(path, "wb") as fh:
                        fh.write(old)
                elif made:
                    os.rmdir(os.path.dirname(path))
                self.assertEqual(self.value(), first)

    def test_staged_content_head_and_labels_count(self):
        first = self.value()
        blob = self.fx.out("hash-object", "-w", "made.txt")
        self.fx.git("update-index", "--add", "--cacheinfo", f"100644,{blob},planted")
        self.assertNotEqual(self.value(), first)
        self.fx.git("update-index", "--force-remove", "planted")
        self.assertEqual(self.value(), first)
        self.fx.git("update-index", "--assume-unchanged", "made.txt")
        self.assertNotEqual(self.value(), first)
        self.fx.git("update-index", "--no-assume-unchanged", "made.txt")
        self.fx.git("update-ref", "refs/rewritten/onto", "HEAD")
        self.assertNotEqual(self.value(), first)
        self.fx.git("update-ref", "-d", "refs/rewritten/onto")
        self.assertEqual(self.value(), first)
        # On a branch, as during a cherry-pick, the file HEAD stays the same.
        self.fx.git("symbolic-ref", "HEAD", "refs/heads/topic")
        first = self.value()
        self.fx.git("update-ref", "refs/heads/topic", "main")
        self.assertNotEqual(self.value(), first)

    def test_an_empty_file_only_announced_differs_from_a_staged_one(self):
        self.fx.write("empty", "")
        self.fx.git("add", "-N", "empty")
        first = self.value()
        self.fx.git("add", "empty")
        self.assertNotEqual(self.value(), first)

    def test_a_status_that_refreshes_the_index_is_no_change(self):
        first = self.value()
        index = os.path.join(self.fx.gitdir, "index")
        with open(index, "rb") as fh:
            before = fh.read()
        os.utime(os.path.join(self.fx.project, "made.txt"), (1, 1))
        self.fx.git("status")
        with open(index, "rb") as fh:
            self.assertNotEqual(fh.read(), before)
        self.assertEqual(self.value(), first)


class Changed(Base):
    def test_a_change_while_it_waits_ends_the_request_and_shows_a_new_one(self):
        """The first change is in a file that is not displayed."""
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        user = self.browser(doc)
        fields = self.fields(user, doc, "agree")
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "author-script"), "w") as fh:
            fh.write("GIT_AUTHOR_NAME='x'\n")
        second = self.fx.request(other_than=(doc["id"],))
        self.assertEqual(second["findings"], doc["findings"])
        status, _, html = user.post(f"/g/{doc['id']}/decide", fields)
        self.assertEqual(status, 409)
        self.assertIn("This request has ended", html)
        self.assertIn(second["id"], user.get(f"/g/{doc['id']}")[2])
        self.assertFalse(self.fx.fired("planted"))
        # Going back to the first state does not bring the first request back.
        os.unlink(os.path.join(self.fx.gitdir, "rebase-merge", "author-script"))
        third = self.fx.request(other_than=(doc["id"], second["id"]))
        self.click(third, "agree")
        self.assertIn("the state changed after it was shown", self.ends(proc, 0))
        self.assertTrue(self.fx.fired("planted"))

    def test_the_index_the_caller_chose_is_the_one_compared(self):
        """Git takes a relative one from the top of the work tree."""
        sub = os.path.join(self.fx.project, "sub")
        os.makedirs(sub, exist_ok=True)
        alternate = os.path.join(self.fx.project, "other-index")
        for name, value in (("relative", "other-index"), ("absolute", alternate)):
            with self.subTest(name):
                shutil.copy(os.path.join(self.fx.gitdir, "index"), alternate)
                self.fx.plant()
                proc = self.start(cwd=sub, env=self.fx.env(GIT_INDEX_FILE=value))
                doc = self.fx.request()
                subprocess.run([gd.REAL_GIT, "update-index", "--force-remove", "README.md"],
                               cwd=self.fx.project, check=True,
                               env=self.fx.env(GIT_INDEX_FILE=alternate))
                second = self.fx.request(other_than=(doc["id"],))
                self.click(second, "reject")
                self.ends(proc, 1)

    def test_a_program_line_that_was_removed_still_needs_a_new_decision(self):
        todo = self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        with open(todo, "w") as fh:
            fh.write("noop\n")
        second = self.fx.request(other_than=(doc["id"],))
        self.assertEqual(second["findings"], [])
        self.assertIn(approval.NO_PROGRAMS, self.browser(second).get(f"/g/{second['id']}")[2])
        self.assertIsNone(proc.poll())
        self.click(second, "agree")
        self.ends(proc, 0)

    def test_a_rebase_that_is_gone_ends_the_command(self):
        self.fx.plant()
        proc = self.start()
        self.fx.request()
        self.fx.guard("rebase", "--abort")
        self.assertIn("no rebase is in progress any more", self.ends(proc, 1))
        self.assertEqual(approval.waiting(self.fx.state), [])

    def test_changes_far_apart_are_never_given_up(self):
        path = os.path.join(self.fx.layout.lib, "review", "guard.py")
        with open(path) as fh:
            text = fh.read()
        self.assertIn("\nRESTED = 60.0", text)
        with open(path, "w") as fh:
            fh.write(text.replace("\nRESTED = 60.0", "\nRESTED = 0.0"))
        todo = self.fx.plant()
        proc = self.start()
        seen = [self.fx.request()["id"]]
        for _ in range(guard.MAX_CHANGES + 2):
            with open(todo, "a") as fh:
                fh.write("exec true\n")
            seen.append(self.fx.request(other_than=tuple(seen))["id"])
        self.assertIsNone(proc.poll())
        self.click(approval.load(self.fx.state, seen[-1]), "reject")
        self.ends(proc, 1)

    def test_a_state_that_never_rests_is_given_up(self):
        todo = self.fx.plant()
        proc = self.start()
        end = time.monotonic() + 25
        while proc.poll() is None and time.monotonic() < end:
            with open(todo, "a") as fh:
                fh.write("exec true\n")
            time.sleep(0.2)
        self.assertIsNotNone(proc.poll(), "it still asks")
        self.assertIn("changes again and again", self.ends(proc, 1))
        self.assertEqual(len(approval.records(self.fx.state)), guard.MAX_CHANGES + 1)
        self.assertFalse(self.fx.fired("planted"))


# --- how a request ends ------------------------------------------------------------------------

class Ends(Base):
    def assert_over(self, doc, words):
        """Neither way can decide it any more, and nothing runs."""
        gd.wait_for(lambda: not approval.is_waiting(approval.load(self.fx.state, doc["id"])))
        user = self.browser(doc)
        token = self.fx.server.csrf(self.fx.server.session_for("; ".join(
            f"{k}={v}" for k, v in user.cookies.items())), "git-command", doc["id"], doc["digest"])
        html = user.get(f"/g/{doc['id']}")[2]
        self.assertNotIn("Agree and run", html)
        self.assertIn(words, html)
        status, _, html = user.post(f"/g/{doc['id']}/decide", {
            "csrf": token, "digest": doc["digest"], "action": "agree"})
        self.assertEqual(status, 409)
        self.assertIn("your decision did nothing", html)
        time.sleep(0.4)
        self.assertFalse(self.fx.fired("planted"))
        self.assertTrue(self.in_progress())

    def test_a_killed_or_interrupted_command(self):
        for signum, code in ((signal.SIGKILL, -9), (signal.SIGTERM, 143), (signal.SIGINT, 130),
                             (signal.SIGHUP, 129)):
            with self.subTest(signum):
                self.fx.plant()
                proc = self.start()
                doc = self.fx.request()
                proc.send_signal(signum)
                self.ends(proc, code)
                self.assert_over(doc, "is gone. Nothing was run.")

    def test_a_closed_editor(self):
        """The editor's process is gone; its Git would go on alone."""
        self.fx.plant()
        with self.subTest("its pipes are closed"):
            proc = self.start()
            doc = self.fx.request()
            proc.stdout.close()
            proc.stderr.close()
            self.assertEqual(proc.wait(timeout=10), 1)
            self.procs.remove(proc)
            self.assert_over(doc, "is gone. Nothing was run.")
        with self.subTest("only the process is gone"):
            log = open(os.path.join(self.fx.tmp, "log"), "w")
            self.addCleanup(log.close)
            editor = subprocess.Popen(
                [sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])",
                 self.fx.layout.bin, "rebase", "--continue"], cwd=self.fx.project,
                env=self.fx.env(), stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            doc = self.fx.request()
            editor.kill()
            editor.wait()
            self.assert_over(doc, "is gone. Nothing was run.")

    def edit_guard(self, **values):
        """Constants of the installed copy, so that no test waits for minutes."""
        path = os.path.join(self.fx.layout.lib, "review", "guard.py")
        with open(path) as fh:
            text = fh.read()
        for name, value in values.items():
            text, count = re.subn(rf"^{name} = [0-9.]+", f"{name} = {value}", text, flags=re.M)
            self.assertEqual(count, 1, name)
        with open(path, "w") as fh:
            fh.write(text)

    def test_without_a_limit_it_waits_until_the_owner_decides(self):
        self.fx.install(wait="inf")
        self.edit_guard(CALM_AFTER="0.0", CALM_LOOK="0.5")
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        self.assertIsNone(doc["expires"])
        with mock.patch.object(approval.time, "time", return_value=time.time() + 5 * 86400):
            approval.prune(self.fx.state)
            self.assertEqual([d["id"] for d in approval.waiting(self.fx.state)], [doc["id"]])
        self.assertNotIn("Waits until", self.browser(doc).get(f"/g/{doc['id']}")[2])
        self.add_to(doc)
        second = self.fx.request(other_than=(doc["id"],))
        self.click(second, "agree")
        self.assertIn("It waits until you decide", self.ends(proc, 0))
        self.assertTrue(self.fx.fired("planted"))

    def add_to(self, doc):
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "git-rebase-todo"), "a") as fh:
            fh.write("exec true\n")

    def test_a_server_that_crashed_while_it_waits_comes_back(self):
        self.fx.stop_server()
        self.edit_guard(SERVER_EVERY="1.0")
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        store = self.fx.review.store
        gd.wait_for(lambda: lifecycle.running_server(store), what="a review server")
        first = lifecycle.running_server(store)["pid"]
        os.kill(first, signal.SIGKILL)
        gd.wait_for(lambda: (lifecycle.running_server(store) or {"pid": first})["pid"] != first,
                    what="a new review server")
        approval.decide(self.fx.state, doc["id"], "reject", doc["digest"])
        self.ends(proc, 1)

    def test_a_crashed_server_comes_back_while_the_state_keeps_changing(self):
        """Each change files a new request; that must not put the start off."""
        self.fx.stop_server()
        self.edit_guard(SERVER_EVERY="3.0", RESTED="0.0")
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        store = self.fx.review.store
        gd.wait_for(lambda: lifecycle.running_server(store), what="a review server")
        first = lifecycle.running_server(store)["pid"]
        os.kill(first, signal.SIGKILL)
        end, back = time.monotonic() + 15, False
        while not back and time.monotonic() < end:
            self.add_to(doc)
            time.sleep(1.2)
            back = (lifecycle.running_server(store) or {"pid": first})["pid"] != first
        self.assertTrue(back, "no new review server")
        proc.terminate()
        proc.communicate()

    def test_a_time_limit_counts_as_reject(self):
        """The installation sets none; the configuration can."""
        self.fx.install(wait=1.5)
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        text = self.ends(proc, 1)
        self.assertIn("nobody decided within 1.5 seconds, so nothing was run", text)
        self.assert_over(doc, "which counts as Reject. Nothing was run.")

    def test_a_time_limit_does_not_follow_a_step_of_the_clock(self):
        request = approval.Request(self.fx.state, {"op": "rebase"}, 60)
        self.addCleanup(request.close)
        now, boot = time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)
        for step in (3600, -3600):
            with mock.patch.object(approval.time, "time", return_value=now + step):
                self.assertFalse(request.expired())
                with mock.patch.object(approval.time, "clock_gettime", return_value=boot + 61):
                    self.assertTrue(request.expired())

    def test_the_installation_sets_no_limit(self):
        from review import guardhost
        with mock.patch.object(guardhost.shutil, "which", return_value="/usr/bin/docker"):
            text = guardhost._config_text({"HOME": "/home/me"}).decode()
        cfg = guard.parse_config(text, "x")
        self.assertEqual(cfg.wait, float("inf"))
        self.assertEqual(cfg.scripts, gs.SCRIPTS)
        self.assertEqual(cfg.review_state, "/home/me/.local/state/boxa/review")

    def test_one_decision_counts_between_two_windows_and_a_terminal(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        users = [self.browser(doc) for _ in range(2)]
        fields = [self.fields(u, doc, "reject") for u in users]
        term = gd.Terminal([REVIEW, "reject", doc["id"][:8]], "/", self.fx.env())
        term.expect("decides nothing: ")
        found, start = [], threading.Barrier(3)

        def post(user, form):
            start.wait()
            found.append(user.post(f"/g/{doc['id']}/decide", form)[0])
        threads = [threading.Thread(target=post, args=pair) for pair in zip(users, fields)]
        for thread in threads:
            thread.start()
        start.wait()
        term.send("yes\n")
        for thread in threads:
            thread.join()
        code = term.finish()
        self.assertEqual(sorted(found + [200 if code == 0 else 409]), [200, 409, 409], term.text)
        self.ends(proc, 1)

    def test_the_first_of_many_simultaneous_decisions_wins(self):
        for _ in range(20):
            request = approval.Request(self.fx.state, {"op": "rebase"}, 60)
            won, start = [], threading.Barrier(6)

            def decide(action):
                start.wait()
                try:
                    approval.decide(self.fx.state, request.id, action, request.doc["digest"])
                    won.append(action)
                except approval.Ended:
                    pass
            threads = [threading.Thread(target=decide, args=(a,))
                       for a in ("agree", "reject", "abort") * 2]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(won, [request.outcome()])
            self.assertEqual(request.end("timeout"), won[0])
            request.close()

    def test_requests_are_forgotten_after_a_day(self):
        self.fx.plant()
        self.fx.install(wait=0.3)
        self.fx.guard("rebase", "--continue")
        folder = os.path.join(self.fx.state, "requests")
        self.assertEqual(len(os.listdir(folder)), 4)
        approval.prune(self.fx.state)
        self.assertEqual(len(os.listdir(folder)), 4)
        approval.prune(self.fx.state, time.time() + approval.RETENTION + 5)
        self.assertEqual(os.listdir(folder), [])

    def test_a_directory_others_can_use_is_refused(self):
        self.fx.plant()
        folder = os.path.join(self.fx.state, "requests")
        os.makedirs(folder, mode=0o700)
        for path in (folder, self.fx.state):
            os.chmod(path, 0o777)
            proc = self.fx.guard("rebase", "--continue")
            self.assertRegex(proc.stderr, "a directory only you can (use|write)")
            os.chmod(path, 0o700)
        os.rmdir(folder)
        os.symlink(self.fx.project, folder)
        self.assertIn("REFUSED", self.fx.guard("rebase", "--continue").stderr)
        self.assertFalse(self.fx.fired("planted"))


class WithoutDocker(Base):
    def test_the_request_says_so_and_still_needs_the_same_state(self):
        self.fx.switch("down")
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        self.assertIn("nothing can be paused", self.browser(doc).get(f"/g/{doc['id']}")[2])
        proc.send_signal(signal.SIGSTOP)  # the change falls between the display and Agree
        self.add_line("second")
        approval.decide(self.fx.state, doc["id"], "agree", doc["digest"])
        proc.send_signal(signal.SIGCONT)
        second = self.fx.request(other_than=(doc["id"],))
        self.assertFalse(self.fx.fired("planted"))
        self.click(second, "agree")
        text = self.ends(proc, 0)
        self.assertIn("no Container could be paused", text)
        self.assertTrue(self.fx.fired("second"))

    def test_a_harmless_state_is_asked_about_too(self):
        self.fx.switch("down")
        self.fx.plant(line="noop\n")
        proc = self.start()
        doc = self.fx.request()
        self.assertEqual((doc["programs"], doc["findings"]), (0, []))
        desktop, server = rs.Recorder(), self.fx.server
        self.fx.review.notify_requests(desktop, server.instance, server.base_url)
        self.assertIn("Docker does not answer", desktop.notifications[0]["body"])
        html = self.browser(doc).get(f"/g/{doc['id']}")[2]
        self.assertIn(approval.NO_PROGRAMS, html)
        self.assertIn("nothing can be paused", html)
        self.click(doc, "agree")
        self.assertIn("because Docker does not answer", self.ends(proc, 0))
        self.assertFalse(self.in_progress())

    def test_without_a_rebase_there_is_nothing_to_ask(self):
        self.fx.switch("down")
        text = self.fx.guard("rebase", "--continue").stderr
        self.assertIn("no rebase is in progress", text)
        self.assertEqual(approval.records(self.fx.state), [])

    def test_an_engine_that_goes_away_after_the_display_needs_a_new_decision(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        self.assertEqual(doc["down"], "")
        self.fx.switch("down")
        self.click(doc, "agree")
        second = self.fx.request(other_than=(doc["id"],))
        self.assertIn("Cannot connect", second["down"])
        self.assertFalse(self.fx.fired("planted"))
        self.click(second, "reject")
        self.ends(proc, 1)


# --- a terminal alone ----------------------------------------------------------------------------

class TerminalOnly(Base):
    """No review server, no browser, no notification program, no display."""

    def setUp(self):
        super().setUp()
        self.conflict()
        self.add_line()
        self.proc = self.start()
        self.doc = self.fx.request()
        self.fx.stop_server()
        self.id = self.doc["id"][:8]
        self.env = {"HOME": self.fx.home, "PATH": "/usr/bin:/bin", "LC_ALL": "C"}

    def review(self, *args):
        return subprocess.run([REVIEW, *args], env=self.env, cwd="/", stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60, start_new_session=True)

    def answer(self, action, text):
        term = gd.Terminal([REVIEW, action, self.id], "/", self.env)
        term.expect("decides nothing: ")
        term.send(text)
        return term.finish(), term.text

    def test_show_without_an_id(self):
        """The state of the rebase is found too, but the command stands for it."""
        self.assertIn("rebase in .git  1 program(s)", self.review("list").stdout)
        self.assertEqual(self.review("show").stdout, self.review("show", self.id).stdout)
        self.assertIn("boxa review agree " + self.id, self.review("show").stdout)
        for action in approval.ACTIONS:  # nothing is decided without naming it
            self.assertEqual(self.review(action).returncode, 2)

    def test_list_show_and_agree(self):
        listed = self.review("list").stdout
        self.assertIn(self.id, listed)
        self.assertIn("git rebase --continue", listed)
        self.assertIn("Waiting Git commands: 1", self.review("status").stdout)
        shown = self.review("show", self.id)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        for part in ("exec touch", self.fx.project, "first pick", "+made by the rebase",
                     f"boxa review agree {self.id}", f"boxa review reject {self.id}",
                     f"boxa review abort {self.id}"):
            self.assertIn(part, shown.stdout)
        for text in ("no\n", "y\n", "\n", "\x04"):
            code, out = self.answer("agree", text)
            self.assertEqual(code, 1)
            self.assertIn("Nothing was decided. The command still waits.", out)
        self.assertFalse(self.fx.fired("planted"))
        self.fx.write("README.md", "resolved\n")
        self.fx.git("add", "-A")
        self.doc = self.fx.request(other_than=(self.doc["id"],))  # the owner changed the state
        self.id = self.doc["id"][:8]
        code, out = self.answer("agree", "yes\n")
        self.assertIn("exec touch", out)
        self.assertIn("Git ran and ended with exit code 1", out)  # the next conflict
        self.assertIn("CONFLICT", self.ends(self.proc, 1))
        code, out = self.review("agree", self.id).returncode, self.review("show", self.id).stdout
        self.assertEqual(code, 1)
        self.assertIn("ended with exit code", out)

    def test_reject(self):
        code, out = self.answer("reject", "yes\n")
        self.assertEqual(code, 0, out)
        self.assertIn("Rejected. Nothing was run", out)
        self.assertIn("rejected, nothing was run", self.ends(self.proc, 1))
        self.assertTrue(self.in_progress())

    def test_abort(self):
        code, out = self.answer("abort", "yes\n")
        self.assertEqual(code, 0, out)
        self.assertIn("Aborted", out)
        self.ends(self.proc, 1)
        self.assertFalse(self.in_progress())
        self.assertFalse(self.fx.fired("planted"))

    def test_nothing_is_decided_without_a_terminal(self):
        for action in approval.ACTIONS:
            proc = subprocess.run([REVIEW, action, self.id], env=self.env, cwd="/", input="yes\n",
                                  capture_output=True, text=True, timeout=60,
                                  start_new_session=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("no terminal to confirm on", proc.stderr)
        self.assertTrue(approval.is_waiting(approval.load(self.fx.state, self.doc["id"])))

    def test_a_request_that_ends_during_the_question_is_not_decided(self):
        term = gd.Terminal([REVIEW, "agree", self.id], "/", self.env)
        term.expect("decides nothing: ")
        self.proc.kill()
        self.proc.wait()
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("your decision did nothing", term.text)
        self.assertFalse(self.fx.fired("planted"))

    def test_an_unknown_id_is_refused(self):
        for value in ("ffffffff", "../../x", "ab", ""):
            proc = self.review("show", value)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("boxa review list", proc.stderr)


# --- the review server ------------------------------------------------------------------------------

class Server(Base):
    def test_the_guard_starts_one_and_it_stays_while_the_command_waits(self):
        fx = self.fx
        fx.stop_server()
        fx.plant()
        proc = self.start()
        doc = fx.request()
        store = fx.review.store
        gd.wait_for(lambda: lifecycle.running_server(store), what="a review server")
        info = lifecycle.running_server(store)
        # It sees no protected Container (the stand-in hides those of the
        # machine), so only the request keeps it alive.
        time.sleep(lifecycle.IDLE_INTERVAL + 1.5)
        self.assertEqual(lifecycle.running_server(store), info)

        class Real:  # the address of the real process, for the test's browser
            port, root = info["port"], info["root"]
            origin = f"http://127.0.0.1:{info['port']}"
            host = f"127.0.0.1:{info['port']}"
        user = rs.Browser(Real)
        secret = store.create_ticket(info["instance"], f"/g/{doc['id']}")
        self.assertEqual(user.get(f"/auth/{secret}")[0], 303)
        self.assertEqual(self.click(doc, "agree", user)[0], 200)
        self.ends(proc, 0)
        self.assertTrue(fx.fired("planted"))
        with open(os.path.join(store.root, "server.log")) as fh:
            log = fh.read()
        self.assertIn("boxa review show " + doc["id"][:8], log)
        gd.wait_for(lambda: not rs.review_servers(fx.home), what="the end of the server")

    def test_it_says_why_none_can_be_started(self):
        fx = self.fx
        fx.stop_server()
        fx.plant()
        inside = os.path.join(fx.project, "scripts")
        for change, words in (({"scripts": inside}, "which a Container can write"),
                              ({"scripts": fx.tmp + "/gone"}, "there is no page")):
            fx.install(wait=2, **change)
            text = fx.guard("rebase", "--continue").stdout
            self.assertIn("the review server cannot be started", text)
            self.assertIn(words, text)
            self.assertIn("boxa review show", text)
        self.assertEqual(rs.review_servers(fx.home), [])

    def test_only_the_desktop_variables_of_the_caller_reach_it(self):
        fx = self.fx
        fx.stop_server()
        fx.plant()
        self.start(env=fx.env(DISPLAY=":7", BOXA_REVIEW_STATE_DIR="/evil", PYTHONPATH="/evil",
                              BOXA_REVIEW_POLICY="/evil", DOCKER_HOST="unix:///evil", MINE="1"))
        gd.wait_for(lambda: rs.review_servers(fx.home), what="a review server")
        with open(f"/proc/{rs.review_servers(fx.home)[0]}/environ") as fh:
            env = dict(v.split("=", 1) for v in fh.read().split("\0") if v)
        self.assertEqual(env["DISPLAY"], ":7")
        self.assertEqual(env["BOXA_REVIEW_STATE_DIR"], fx.paths.state_dir)
        self.assertEqual({k for k, v in env.items() if v == "/evil" or k == "MINE"
                          or "evil" in v}, set())


# --- with a real container -----------------------------------------------------------------------------

@unittest.skipUnless(gs.docker_ready(), "needs Docker and the local golang:1.22 image")
class WithContainer(Base):
    def setUp(self):
        super().setUp()
        self.box = self.container()
        self.name = self.box.name

    def container(self, mounts=None):
        p = self.fx.project
        box = gs.Container(self.fx, mounts or ["-v", f"{p}:{p}"], "guard18", boxa=False)
        self.addCleanup(box.close)
        self.addCleanup(subprocess.run, [self.fx.docker, "unpause", box.name],
                        capture_output=True)
        return box

    def agent_line(self, name):
        self.box.sh(f"echo 'exec touch {self.fx.marker(name)}' >> "
                    f"{self.fx.gitdir}/rebase-merge/git-rebase-todo")

    def assert_free(self):
        self.assertFalse(self.fx.paused(self.name))
        calls = self.fx.pauses(self.name)
        self.assertEqual(calls, ["pause", "unpause"] * (len(calls) // 2))

    def test_the_server_sees_no_protected_container_of_the_machine(self):
        """The owner's own box would keep the server of ``Server`` alive."""
        label = ["--label", f"{lifecycle.PROTECTION_LABEL}=1"]
        name = self.name + "-foreign"
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "run", "-d", "--name", name, "--network", "none", "--label",
                        "boxa-test=guard18", *label, gs.IMAGE, "sleep", "infinity"],
                       check=True, capture_output=True)
        path = os.path.dirname(self.fx.docker) + os.pathsep + os.environ["PATH"]
        with mock.patch.dict(os.environ, PATH=path):
            self.assertEqual(lifecycle.protected_containers(), [])
            self.container(label)
            self.assertEqual(len(lifecycle.protected_containers()), 1)

    def test_it_runs_while_the_request_waits_and_is_paused_while_git_runs(self):
        self.fx.plant(line=f"exec touch {self.fx.marker('open')}; "
                           f"while [ ! -e {self.fx.marker('go')} ]; do sleep 0.05; done\n")
        proc = self.start()
        doc = self.fx.request()
        self.assertEqual(doc["containers"], [self.name])
        self.assert_free()
        self.assertEqual(self.box.sh("echo alive").stdout.strip(), "alive")
        status, html = self.click(doc, "agree")
        self.assertIn("Git runs now", html)
        self.assertTrue(self.fx.fired("open"))
        self.assertTrue(self.fx.paused(self.name))
        open(self.fx.marker("go"), "w").close()
        out, err = self.streams(proc, 0)
        self.assertIn(f"paused while Git runs: {self.name}", out)
        self.assertNotIn("boxa:", err)
        self.assert_free()

    def test_without_a_question_the_output_is_gits_own(self):
        """An editor would show a line about the pause as the reason of the failure."""
        self.conflict()
        proc = self.fx.guard("rebase", "--continue")  # nothing is resolved
        self.assertEqual(self.fx.pauses(self.name), ["pause", "unpause"])
        real = subprocess.run([gd.REAL_GIT, "rebase", "--continue"], cwd=self.fx.project,
                              env=self.fx.env(), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True)
        self.assertEqual(real.returncode, 1)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (real.returncode, real.stdout, real.stderr))

    def test_a_line_written_between_the_display_and_agree_does_not_run(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        user = self.browser(doc)
        fields = self.fields(user, doc, "agree")
        proc.send_signal(signal.SIGSTOP)  # so that the waiting command does not see it first
        self.agent_line("late")
        threading.Timer(0.5, proc.send_signal, (signal.SIGCONT,)).start()
        status, _, html = user.post(f"/g/{doc['id']}/decide", fields)
        self.assertIn("The state changed after it was shown, so nothing was run", html)
        second = self.fx.request(other_than=(doc["id"],))
        self.assertIn(second["id"], html)
        self.assertIn("/late", second["findings"][0])
        self.assertEqual(os.listdir(self.fx.markers), [])
        self.assert_free()
        self.click(second, "agree")
        self.ends(proc, 0)
        self.assertTrue(self.fx.fired("late"))

    def test_a_line_written_between_agree_and_the_pause_does_not_run(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        self.fx.switch("slow-pause")  # 1.5 seconds before the pause takes hold
        approval.decide(self.fx.state, doc["id"], "agree", doc["digest"])
        time.sleep(0.6)
        self.assertEqual(approval.load(self.fx.state, doc["id"])["outcome"], "agree")
        self.agent_line("late")
        self.fx.switch("slow-pause", False)
        second = self.fx.request(other_than=(doc["id"],))
        self.assertIn("/late", second["findings"][0])
        self.assertEqual(os.listdir(self.fx.markers), [])
        self.click(second, "abort")
        out, err = self.streams(proc, 1)
        self.assertIn(f"paused while Git runs: {self.name}", out)
        self.assertEqual(err, ABORTED)
        self.assertEqual(os.listdir(self.fx.markers), [])
        self.assert_free()

    def test_no_way_out_leaves_it_paused(self):
        for how in ("reject", "abort", "timeout", signal.SIGKILL, signal.SIGTERM):
            with self.subTest(how):
                self.fx.install(wait=1 if how == "timeout" else 40)
                self.fx.plant()
                proc = self.start()
                doc = self.fx.request()
                if isinstance(how, str):
                    if how != "timeout":
                        self.click(doc, how)
                else:
                    proc.send_signal(how)
                proc.communicate(timeout=30)
                gd.wait_for(lambda: not self.fx.paused(self.name))
                self.assert_free()
                self.assertEqual(approval.waiting(self.fx.state), [])
        with self.subTest("killed between Agree and the comparison"):
            self.fx.plant()
            proc = self.start()
            doc = self.fx.request()
            self.fx.switch("slow-pause")
            approval.decide(self.fx.state, doc["id"], "agree", doc["digest"])
            time.sleep(0.6)
            proc.kill()
            proc.communicate()
            good, text = approval.describe(approval.follow(self.fx.state, doc["id"]))
            self.assertFalse(good)
            self.assertIn("Nothing was run", text)
            gd.wait_for(lambda: not self.fx.paused(self.name))
        self.assertEqual(os.listdir(self.fx.markers), [])

    def test_a_container_cannot_see_file_or_decide_a_request(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        folder = os.path.join(self.fx.state, "requests")
        # The same path in the container is another directory.
        done = self.box.sh(f"ls {folder} 2>&1; mkdir -p {folder} && echo '{{\"outcome\": \"agree\"}}'"
                           f" > {folder}/{doc['id']}.outcome; cp {folder}/{doc['id']}.outcome "
                           f"{self.fx.project}/{doc['id']}.outcome; ls {folder}")
        self.assertIn("No such file", done.stdout)
        time.sleep(1.5)
        self.assertTrue(approval.is_waiting(approval.load(self.fx.state, doc["id"])))
        self.assertEqual([d["id"] for d in approval.records(self.fx.state)], [doc["id"]])
        self.click(doc, "reject")
        self.ends(proc, 1)

    def test_a_container_that_can_write_the_decisions_gets_none(self):
        """Not the launcher's mounts: a container started by hand."""
        self.container(["-v", f"{self.fx.project}:{self.fx.project}", "-v",
                        f"{self.fx.home}:/h"])
        self.fx.plant()
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"the guard's state directory {self.fx.state} lies in {self.fx.home}",
                      proc.stderr)
        self.assertEqual(approval.records(self.fx.state), [])
        # With a terminal nothing goes through that directory.
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        term.send("no\n")
        self.assertEqual(term.finish(), 1)

    def test_a_container_that_appears_while_it_waits_gets_none_either(self):
        self.fx.plant()
        proc = self.start()
        doc = self.fx.request()
        self.container(["-v", f"{self.fx.project}:{self.fx.project}", "-v",
                        f"{self.fx.paths.state_dir}:/r"])
        self.assertIn("Nothing was run", self.click(doc, "agree")[1])
        self.assertIn("the review state directory", self.ends(proc, 1))
        self.assertFalse(self.fx.fired("planted"))


if __name__ == "__main__":
    unittest.main()
