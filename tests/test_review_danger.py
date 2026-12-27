#!/usr/bin/env python3
"""Rebase or cherry-pick state that would run a program: announced, shown and
resolved before anybody continues it (ADR 0040, issue 20).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_danger   # repo root

The states are those of real host Git, or written the way an agent writes
them. Decisions go over real HTTP with a real session, or through the real
``boxa review`` on a real terminal, and Git goes on afterwards for real. The
guard is not needed: only the tests with a waiting command use it. The desktop
is a recorder, and the freezer behind ``docker pause`` is a stand-in, see
``tests/guard_support.py``.

What is load-bearing here:

  * Remove takes out what would run and no other byte, and Git goes on;
  * nothing changes when the state is not the one that was shown, or cannot be
    read, or when a Git works with it;
  * no kill leaves a Container paused;
  * one state is announced once, whoever finds it first; a kept one again only
    after a change; a notification that failed is due again;
  * what to do is in the part of a notification that Windows shows;
  * a click opens the page without a terminal, and an old one explains itself.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import json
import multiprocessing
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import guard_support as gd  # noqa: E402
import review_support as rs  # noqa: E402
from review import approval, cli, danger, gitlayout, guard, launch  # noqa: E402
from review.service import ReviewService  # noqa: E402

REVIEW = os.path.join(gs.SCRIPTS, "review.sh")
HOSTILE = "exec touch /tmp/<script>alert(1)</script>\x1b[2J\u202e"


class Base(unittest.TestCase):
    submodule = False

    def setUp(self):
        self.fx = gd.GuardFixture(submodule=self.submodule)
        self.addCleanup(self.fx.cleanup)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "BOXA_REVIEW"))}
        env.update(HOME=self.fx.home, GIT_CONFIG_NOSYSTEM="1",
                   PATH=self.fx.root + ":" + env.get("PATH", "/usr/bin:/bin"))
        env.pop("DOCKER_HOST", None)  # the stand-in has the address
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.svc = self.fx.review
        self.desktop = rs.Recorder()
        self.todo = os.path.join(self.fx.gitdir, "rebase-merge", "git-rebase-todo")

    # --- states ------------------------------------------------------------------

    def conflict(self, op="rebase", subject="", branch="topic"):
        """A host rebase or cherry-pick that made one commit and stopped on a
        conflict, with one more commit to pick."""
        fx = self.fx
        fx.git("switch", "-qc", branch)
        for name, text in (("made.txt", "made"), ("README.md", "topic\n"), ("last.txt", "last")):
            fx.write(name, text)
            fx.git("add", "-A")
            fx.git("commit", "-qm", f"pick {name}{subject}")
        fx.git("switch", "-q", "main")
        fx.write("README.md", "main\n")
        fx.git("commit", "-qam", "main moved")
        if op == "rebase":
            fx.git("switch", "-q", branch)
            fx.git("rebase", "main", check=False)
        else:
            fx.git("cherry-pick", "main~1..topic", check=False)
        self.assertTrue(os.path.exists(os.path.join(
            fx.gitdir, "rebase-merge" if op == "rebase" else "sequencer")))

    def resolve(self):
        self.fx.write("README.md", "resolved\n")
        self.fx.git("add", "README.md")

    def add(self, text):
        with open(self.todo, "a") as fh:
            fh.write(text)

    def read(self, path=None):
        with open(path or self.todo, "rb") as fh:
            return fh.read()

    def one(self):
        states, unread = self.svc.states.found()
        self.assertEqual((len(states), unread), (1, []), states)
        return states[0]

    def decide(self, action, state=None, **kw):
        state = state or self.one()
        return self.svc.states.decide(state, action, self.svc.states.view(state)["digest"], **kw)

    def subjects(self, *refs):
        return self.fx.out("log", "--format=%s", *refs).split("\n")

    # --- notifications and pages ----------------------------------------------------

    def notify(self, desktop=None, server=None):
        server = server or self.fx.server
        return self.svc.notify_rebase(desktop or self.desktop, server.instance, server.base_url,
                                      server.has_session)

    def user(self):
        user = rs.Browser(self.fx.server)
        rs.login(self.fx.server, user)
        return user

    def page(self, user, state=None):
        state = state or self.one()
        status, _, html = user.get(f"/s/{state.id}")
        self.assertEqual(status, 200)
        return html

    def fields(self, html, state, action):
        return dict(rs.form_fields(html, f"/s/{state.id}/decide"), action=action)

    def click(self, action, user=None):
        user, state = user or self.user(), self.one()
        status, _, html = user.post(f"/s/{state.id}/decide",
                                    self.fields(self.page(user, state), state, action))
        return status, html


# --- what is shown --------------------------------------------------------------------------

class Show(Base):
    submodule = True

    def test_the_page_shows_everything_as_plain_text(self):
        self.conflict(subject=" <script>two()</script>\x1b[2J\u202e", branch="<script>three")
        self.add(HOSTILE + "\nx second\n")
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "strategy"), "w") as fh:
            fh.write("x/<b>run\n")
        html = self.page(self.user())
        for text in ("<td>rebase</td>", self.fx.project, ".git/rebase-merge/git-rebase-todo",
                     "2 program line(s)", "x second", "git-merge-x/&lt;b&gt;run",
                     ".git/rebase-merge/strategy", "pick made.txt", "&lt;script&gt;alert(1)",
                     "pick made.txt &lt;script&gt;two()", "the branch &lt;script&gt;three"):
            self.assertIn(text, html)
        for text in ("<script", "<b>run", "\x1b", "\u202e"):
            self.assertNotIn(text, html)
        for action in danger.ACTIONS:
            self.assertIn(f'name="action" value="{action}"', html)

    def test_what_abort_would_lose_is_said_before(self):
        self.conflict()
        self.add("exec true\n")
        html = self.page(self.user())
        lost = html[html.index("What Abort would lose"):html.index("Commits already made")]
        self.assertIn("pick last.txt, and the branch topic with it.", lost)
        self.assertIn("not committed are lost", lost)
        self.assertIn("pick made.txt", lost)  # the rebase made it, no branch has it
        self.assertNotIn("main moved", lost)  # main keeps it

    def test_a_planted_start_shows_the_owners_commits_as_lost(self):
        self.fx.git("switch", "-qc", "work")
        self.fx.git("commit", "-q", "--allow-empty", "-m", "the owner's work")
        self.fx.plant()
        for name, text in (("orig-head", self.fx.out("rev-parse", "main")),
                           ("head-name", "refs/heads/work")):
            with open(os.path.join(self.fx.gitdir, "rebase-merge", name), "w") as fh:
                fh.write(text + "\n")
        state = self.one()
        rows = danger.loss_text(self.svc.states.view(state))
        self.assertIn("the owner's work", "\n".join(rows))
        # The branch moves on: what Abort loses is another thing than was shown.
        digest = self.svc.states.view(state)["digest"]
        new = self.fx.out("commit-tree", "-p", "work", "-m", "more", "work^{tree}")
        self.fx.git("checkout", "-q", "--detach")
        shown = self.svc.states.view(state)["digest"]
        self.assertNotEqual(shown, digest)
        self.fx.git("update-ref", "refs/heads/work", new)
        self.assertEqual(self.svc.states.decide(state, "abort", shown)["phase"], "changed")

    def saved_branch(self, name, commit):
        """A planted rebase of a detached HEAD that would reset ``name`` to
        ``main``; returns what was shown and a way to move the branch."""
        self.fx.git("checkout", "-q", "--detach")
        ref = os.fsencode("refs/heads/") + name

        def move(to):
            subprocess.run(["git", "update-ref", ref, to], cwd=self.fx.project,
                           env=self.fx.env(), check=True)
        move(commit)
        self.fx.plant()
        for path, data in (("orig-head", os.fsencode(self.fx.out("rev-parse", "main"))),
                           ("head-name", ref)):
            with open(os.path.join(self.fx.gitdir, "rebase-merge", path), "wb") as fh:
                fh.write(data + b"\n")
        return self.svc.states.view(self.one()), move

    def test_a_nul_byte_in_the_state_is_a_reason_not_a_crash(self):
        for name in ("head-name", "orig-head"):
            with self.subTest(name):
                self.fx.plant()
                path = os.path.join(self.fx.gitdir, "rebase-merge", name)
                with open(path, "wb") as fh:
                    fh.write(b"refs/heads/main\0x\n")
                state = self.one()
                shown = self.svc.states.view(state)
                self.assertIn(f"{name} contains a NUL byte", shown["problem"])
                self.assertEqual(danger.possible(shown), [])
                self.assertIn("NUL byte", self.page(self.user()))
                self.assertFalse(self.svc.states.decide(state, "abort", "x")["good"])
                shutil.rmtree(os.path.dirname(path))

    def chain(self, start, *subjects, date="2020-01-01T00:00:00Z"):
        made = [start]
        for subject in subjects:
            made.append(self.fx.out("commit-tree", "-p", made[-1], "-m", subject, "main^{tree}",
                                    env=self.fx.env(GIT_COMMITTER_DATE=date)))
        return made[1:]

    def refused(self, state, shown, ref, now):
        answer = self.svc.states.decide(state, "abort", shown["digest"])
        self.assertEqual(answer["phase"], "changed", answer)
        self.assertEqual(self.fx.out("for-each-ref", "--format=%(objectname)", ref), now)

    def test_a_decision_binds_the_commits_that_are_not_listed(self):
        """The listing ends after 50, and the branch is behind them."""
        older, newer = self.chain("main", "private one", "private two")
        self.fx.git("checkout", "-q", "--detach", self.chain(
            "main", *map(str, range(60)), date="2030-01-01T00:00:00Z")[-1])
        shown, move = self.saved_branch(b"work", newer)
        self.assertNotIn("private", shown["loss"]["commits"])
        self.assertEqual(shown["loss"]["remark"], "Only the last 50 are listed.")
        move(older)
        self.assertEqual(self.svc.states.view(self.one())["loss"]["commits"],
                         shown["loss"]["commits"])
        self.refused(self.one(), shown, "refs/heads/work", older)

    def test_a_decision_binds_where_the_branch_stands(self):
        """Another branch has its commits, so none is lost, but Abort moves it."""
        older, newer = self.chain("main", "one", "two")
        self.fx.git("branch", "other", newer)
        shown, move = self.saved_branch(b"work", newer)
        self.assertEqual(shown["loss"]["commits"], "")
        move(older)
        self.refused(self.one(), shown, "refs/heads/work", older)

    def test_a_branch_whose_name_is_not_utf8_counts_too(self):
        older, newer = self.chain("main", "private one", "private two")
        for name in (b"caf\xe9", "nbsp\u00a0".encode()):
            with self.subTest(name):
                shown, move = self.saved_branch(name, older)
                self.assertIn("private one", shown["loss"]["commits"])
                self.assertIn(name.decode("utf-8", "replace"), shown["loss"]["branch"])
                self.page(self.user())
                move(newer)
                self.refused(self.one(), shown, "refs/heads/" + name.decode(
                    "utf-8", "replace").replace("\ufffd", "*"), newer)
                move(self.fx.out("rev-parse", "main"))

    def test_every_gitdir_the_check_reports_has_its_own_state(self):
        self.fx.plant()
        self.fx.plant(os.path.join(self.fx.gitdir, "modules", "libs", "sub"))
        tree = os.path.join(self.fx.project, ".worktrees", "w")
        self.fx.git("worktree", "add", "-q", "--detach", tree)
        self.fx.plant(os.path.join(self.fx.gitdir, "worktrees", "w"))
        states = {s.where: s for s in self.svc.states.found()[0]}
        self.assertEqual(sorted(states), [".git", ".git/modules/libs/sub", ".git/worktrees/w"])
        self.assertEqual(len({s.id for s in states.values()}), 3)
        for where, abort in ((".git", True), (".git/modules/libs/sub", True),
                             (".git/worktrees/w", False)):
            doc = self.svc.states.view(states[where])
            self.assertEqual("abort" in danger.possible(doc), abort, doc["no_abort"])
            self.assertIn("remove", danger.possible(doc))
        # The pointers of a linked worktree are the Container's: no Git there.
        refused = self.decide("abort", states[".git/worktrees/w"])
        self.assertIn("can write the Git pointers", refused["text"])
        self.assertTrue(self.decide("remove", states[".git/worktrees/w"])["good"])
        done = self.decide("abort", states[".git/modules/libs/sub"])
        self.assertTrue(done["good"], done)
        self.assertEqual(self.one().where, ".git")

    def test_no_abort_where_the_git_configuration_is_not_protected(self):
        self.fx.plant()
        gitlayout.revert(self.fx.project)
        doc = self.svc.states.view(self.one())
        self.assertNotIn("abort", danger.possible(doc))
        self.assertIn("not intact", self.decide("abort")["text"])
        self.assertTrue(os.path.exists(self.todo))


# --- remove --------------------------------------------------------------------------------

class Remove(Base):
    def test_every_other_byte_stays_and_git_goes_on(self):
        """A to-do with every command, in the spellings Git takes."""
        fx = self.fx
        fx.git("switch", "-qc", "topic")
        fx.git("commit", "-q", "--allow-empty", "-m", "start")
        for branch in ("side", "topic"):
            fx.git("switch", "-qC" if branch == "side" else "-q", branch)
            for i in range(2):
                fx.write(f"{branch}{i}.txt", branch)
                fx.git("add", "-A")
                fx.git("commit", "-qm", f"{branch} {i}")
        fx.git("merge", "-q", "--no-ff", "-m", "the merge", "side")
        for text in ("one", "fixup! one"):
            fx.write("one.txt", text)
            fx.git("add", "-A")
            fx.git("commit", "-qm", text)
        fx.git("switch", "-q", "main")
        fx.git("commit", "-q", "--allow-empty", "-m", "main moved")
        fx.git("switch", "-q", "topic")
        fx.git("rebase", "-i", "--rebase-merges", "--autosquash", "main",
               env=fx.env(GIT_SEQUENCE_EDITOR="sed -i 1ibreak"))
        clean = self.read()
        for word in (b"merge -C", b"label", b"reset", b"fixup", b"\n\n", b"# "):
            self.assertIn(word, clean)
        clean = clean.replace(b"\nlabel onto", b"\r\nlabel onto", 1) + b"\nbreak\n  # exec no\n"
        planted, bad = b"", [b"exec touch %s\n", b"  x touch %s\n", b"\tx\ttouch %s\r\n",
                             b"exec true \\\n"]
        mark = os.fsencode(fx.marker("ran"))
        for i, line in enumerate(clean.splitlines(keepends=True)):
            planted += line + (bad[i % 4] % mark if b"%s" in bad[i % 4] else bad[i % 4])
        with open(self.todo, "wb") as fh:
            fh.write(planted + b"exec no newline at the end")
        os.chmod(self.todo, 0o640)
        before = os.stat(self.todo)
        answer = self.decide("remove")
        self.assertTrue(answer["good"], answer)
        self.assertEqual(self.read(), clean)
        after = os.stat(self.todo)
        self.assertEqual((after.st_mode, after.st_uid, after.st_gid),
                         (before.st_mode, before.st_uid, before.st_gid))
        self.assertNotEqual(after.st_ino, before.st_ino, "an open descriptor writes elsewhere")
        self.assertEqual(self.svc.states.found()[0], [])
        fx.git("rebase", "--continue")  # to the `break`
        fx.git("rebase", "--continue")
        self.assertFalse(os.path.exists(self.todo))
        self.assertFalse(fx.fired("ran"))
        self.assertEqual(sorted(self.subjects("main..topic")),
                         ["one", "side 0", "side 1", "start", "the merge", "topic 0", "topic 1"])
        self.assertEqual(fx.out("status", "--porcelain"), "")

    def test_a_foreign_strategy_goes_and_the_rebase_goes_on(self):
        self.conflict()
        state = os.path.join(self.fx.gitdir, "rebase-merge")
        for name, text in (("strategy", "x/run\n"), ("strategy_opts", " '--unknown'\n")):
            with open(os.path.join(state, name), "w") as fh:
                fh.write(text)
        todo = self.read()
        self.assertTrue(self.decide("remove")["good"])
        self.assertFalse(os.path.exists(os.path.join(state, "strategy")))
        self.assertEqual(self.read(), todo)
        self.resolve()
        self.fx.git("rebase", "--continue", env=self.fx.env(GIT_EDITOR="true"))
        self.assertEqual(self.subjects("main..topic"),
                         ["pick last.txt", "pick README.md", "pick made.txt"])

    def test_a_foreign_strategy_in_sequencer_opts(self):
        self.conflict("cherry-pick")
        opts = os.path.join(self.fx.gitdir, "sequencer", "opts")
        with open(opts, "w") as fh:
            fh.write("[options]\n\tsignoff = true\n\tstrategy = ort\n[Options]\n\tStrategy = "
                     "\"a b\"\n\tstrategy = x/run\n\tstrategy-option = nothing\n")
        answer = self.decide("remove")
        self.assertTrue(answer["good"], answer)
        left = self.fx.out("config", "--file", opts, "--list").split("\n")
        self.assertEqual(left, ["options.signoff=true", "options.strategy=ort",
                                "options.strategy-option=nothing"])
        self.resolve()
        self.fx.git("cherry-pick", "--continue", env=self.fx.env(GIT_EDITOR="true"))
        self.assertEqual(self.subjects("-3"), ["pick last.txt", "pick README.md", "pick made.txt"])
        self.assertIn("Signed-off-by", self.fx.out("log", "-1", "--format=%b"))

    def test_a_list_of_program_lines_only(self):
        """Without `done` Git refuses an empty list."""
        self.fx.plant()
        os.unlink(os.path.join(self.fx.gitdir, "rebase-merge", "done"))
        self.assertTrue(self.decide("remove")["good"])
        self.assertEqual(self.read(), b"noop\n")
        self.fx.git("rebase", "--continue")
        self.assertFalse(os.path.exists(self.todo))
        self.assertFalse(self.fx.fired("planted"))

    def test_a_state_that_cannot_be_read_is_not_touched(self):
        self.conflict()
        clean = self.read()
        elsewhere = self.fx.write(".pc-elsewhere", "exec true\n")

        def link():
            os.unlink(self.todo)
            os.symlink(elsewhere, self.todo)

        def pipe():
            os.unlink(self.todo)
            os.mkfifo(self.todo)

        def large():
            os.unlink(self.todo)
            with open(self.todo, "wb") as fh:
                fh.write(b"exec true\n" * 500000)
        for change in (link, pipe, large):
            with self.subTest(change.__name__):
                change()
                state = self.one()
                doc = self.svc.states.view(state)
                self.assertEqual(danger.possible(doc), [])
                self.assertIn("cannot be read", self.page(self.user()))
                kind = os.lstat(self.todo)
                for action in danger.ACTIONS:
                    for digest in ("", "0" * 64):
                        self.assertFalse(self.svc.states.decide(state, action, digest)["good"])
                now = os.lstat(self.todo)
                self.assertEqual((now.st_ino, now.st_size), (kind.st_ino, kind.st_size))
        with open(elsewhere) as fh:
            self.assertEqual(fh.read(), "exec true\n")
        os.unlink(self.todo)
        with open(self.todo, "wb") as fh:
            fh.write(clean)
        self.fx.git("rebase", "--abort")
        self.fx.git("switch", "-q", "main")
        self.fx.git("cherry-pick", "main~1..topic", check=False)
        opts = os.path.join(self.fx.gitdir, "sequencer", "opts")
        with open(opts, "w") as fh:
            fh.write("[options\nstrategy = x/run\n")
        self.assertEqual(danger.possible(self.svc.states.view(self.one())), [])
        self.assertFalse(self.decide("remove")["good"])
        self.assertEqual(self.read(opts), b"[options\nstrategy = x/run\n")

    def test_a_link_to_the_folder_is_not_followed(self):
        """Without Docker nothing is paused, so it can appear at any time."""
        self.fx.plant()
        away = os.path.join(self.fx.tmp, "away")
        os.rename(os.path.dirname(self.todo), away)
        os.symlink(away, os.path.dirname(self.todo))
        before = self.read(os.path.join(away, "git-rebase-todo"))
        state = danger.State(self.fx.project, ".git", self.fx.gitdir, "rebase", [])
        with self.assertRaises(danger.fsops.FsError):
            danger._remove(self.svc.states.config, state)
        self.assertEqual(self.read(os.path.join(away, "git-rebase-todo")), before)

    def test_what_is_still_there_is_reported(self):
        self.fx.plant()
        state = self.one()
        config, digest = self.svc.states.config, self.svc.states.view(state)["digest"]
        hold = guard._Hold(config, [state.key], lambda _: None, alone=True)
        self.addCleanup(hold.drop)
        with mock.patch.object(danger, "_remove"):
            answer = danger._act(config, hold, state.key, ".git", "rebase", "remove", digest,
                                 False)
        self.assertFalse(answer["good"])
        self.assertIn("exec touch", answer["text"])

    def test_a_running_git_keeps_its_files(self):
        self.conflict()
        self.add("exec true\n")
        before = self.read()
        lock = os.path.join(self.fx.gitdir, "index.lock")
        open(lock, "w").close()
        self.assertIn("index.lock", self.decide("remove")["text"])
        os.unlink(lock)
        self.assertEqual(self.read(), before)
        self.fx.git("rebase", "--abort")
        waits = f"touch {self.fx.marker('open')}; while [ ! -e {self.fx.marker('go')} ]; do " \
                "sleep 0.05; done; true"
        self.fx.git("config", "alias.odd", "rebase -i main~1")
        proc = subprocess.Popen(["git", "odd"], cwd=self.fx.project, env=self.fx.env(
            GIT_SEQUENCE_EDITOR=f"sed -i '$aexec true' \"$1\"; {waits} #"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        gd.wait_for(lambda: self.fx.fired("open") or proc.poll() is not None)
        self.assertIsNone(proc.poll())
        before = self.read()
        for action in ("remove", "abort"):
            answer = self.decide(action)
            self.assertFalse(answer["good"])
            self.assertIn(f"process {proc.pid}", answer["text"])
        self.assertEqual(self.read(), before)
        open(self.fx.marker("go"), "w").close()
        self.assertEqual(proc.wait(30), 0)


# --- abort --------------------------------------------------------------------------------

class Abort(Base):
    def test_a_rebase_goes_back_and_runs_none_of_the_programs(self):
        tip = None
        self.conflict()
        tip = self.fx.out("rev-parse", "topic")
        self.add(self.fx.fires("ran"))
        status, html = self.click("abort")
        self.assertEqual(status, 200)
        self.assertIn("Aborted", html)
        self.assertFalse(os.path.exists(os.path.dirname(self.todo)))
        self.assertEqual(self.fx.out("rev-parse", "HEAD"), tip)
        self.assertEqual(self.fx.out("symbolic-ref", "HEAD"), "refs/heads/topic")
        self.assertEqual(os.listdir(self.fx.markers), [])

    def test_a_cherry_pick(self):
        self.conflict("cherry-pick")
        self.fx.git("config", "-f", os.path.join(self.fx.gitdir, "sequencer", "opts"),
                    "options.strategy", "x/run")
        rows = "\n".join(danger.loss_text(self.svc.states.view(self.one())))
        self.assertIn("main moved, and the branch main with it.", rows)
        self.assertIn("pick made.txt", rows)
        self.assertTrue(self.decide("abort")["good"])
        self.assertEqual(self.subjects("-1"), ["main moved"])
        self.assertFalse(os.path.exists(os.path.join(self.fx.gitdir, "sequencer")))

    def test_git_says_why_it_failed(self):
        self.fx.plant()
        os.unlink(os.path.join(self.fx.gitdir, "rebase-merge", "head-name"))
        answer = self.decide("abort")
        self.assertFalse(answer["good"])
        self.assertIn("failed with exit code", answer["text"])
        self.assertIn("head-name", answer["text"])

    def test_no_program_of_the_project_is_in_the_path_of_git(self):
        """Git runs in a directory the Container writes."""
        here = self.fx.project
        with mock.patch.dict(os.environ, {"PATH": f"/usr/bin::.:bin:{here}/bin:/bin"}):
            self.assertEqual(danger._git_env(self.svc.states.config)["PATH"], "/usr/bin:/bin")


# --- the state that was shown, and the pause ----------------------------------------------------

class Bound(Base):
    def test_a_change_after_the_display_changes_nothing_and_shows_the_new_state(self):
        for action in danger.ACTIONS:
            with self.subTest(action):
                self.fx.plant()
                user, state = self.user(), self.one()
                fields = self.fields(self.page(user, state), state, action)
                self.add("exec echo late\n")
                before = self.read()
                status, _, html = user.post(f"/s/{state.id}/decide", fields)
                self.assertEqual(status, 409)
                self.assertIn("The state changed after it was shown", html)
                self.assertIn("exec echo late", html)
                self.assertIn('value="remove"', html)
                self.assertEqual(self.read(), before)
                self.assertFalse(self.svc.states.is_kept(state))

    def test_any_file_of_the_state_counts(self):
        self.conflict()
        self.add("exec true\n")
        state = self.one()
        digest = self.svc.states.view(state)["digest"]
        self.resolve()
        self.assertEqual(self.svc.states.decide(state, "remove", digest)["phase"], "changed")

    def test_the_session_rules_of_the_other_pages(self):
        self.fx.plant()
        user, state = self.user(), self.one()
        path, before = f"/s/{state.id}/decide", self.read()
        good = self.fields(self.page(user, state), state, "remove")
        agent = rs.Browser(self.fx.server)
        for where in ("/", f"/s/{state.id}"):
            status, _, html = agent.get(where)
            self.assertEqual(status, 401)
            self.assertNotIn("exec touch", html)
        self.assertEqual(agent.post(path, good)[0], 401)
        for origin in (None, "null", "http://evil.example"):
            self.assertEqual(user.post(path, good, origin=origin)[0], 403)
        for change in ({"csrf": "0" * 64}, {"digest": "0" * 64}, {"nopause": "1"}):
            self.assertEqual(user.post(path, dict(good, **change))[0], 403, change)
        self.assertEqual(self.user().post(path, good)[0], 403)  # another session's token
        self.assertEqual(user.get(path)[0], 404)
        self.assertEqual(user.post(path, dict(good, action="agree"))[0], 409)
        self.assertEqual(self.read(), before)
        self.assertIn(f'/s/{state.id}"', user.get("/")[2])

    def test_without_docker_it_asks_again_first(self):
        self.fx.plant()
        self.fx.switch("down")
        before = self.read()
        user, state = self.user(), self.one()
        status, html = self.click("remove", user)
        self.assertEqual(status, 409)
        self.assertIn("Docker does not answer", html)
        self.assertNotIn('value="abort"', html)
        self.assertEqual(self.read(), before)
        fields = self.fields(html, state, "remove")
        self.assertEqual(fields["nopause"], "1")
        status, _, html = user.post(f"/s/{state.id}/decide", fields)
        self.assertEqual(status, 200)
        self.assertIn("Removed", html)
        self.assertEqual(self.svc.states.found()[0], [])


class Paused(Base):
    """With a real container that writes the Project."""

    def setUp(self):
        super().setUp()
        p = self.fx.project
        if not gs.docker_ready():
            self.skipTest("needs an engine and " + gs.IMAGE)
        with mock.patch.dict(os.environ, {"DOCKER_HOST": self.engine}):
            self.box = gs.Container(self.fx, ["-v", f"{p}:{p}"], "danger20", boxa=False)
        self.name = self.box.name
        self.addCleanup(self.close)

    def run(self, result=None):
        self.engine = os.environ.get("DOCKER_HOST", "")
        return super().run(result)

    def close(self):
        subprocess.run([self.fx.docker, "unpause", self.name], capture_output=True)
        with mock.patch.dict(os.environ, {"DOCKER_HOST": self.engine}):
            self.box.close()

    def sh(self, script):
        with mock.patch.dict(os.environ, {"DOCKER_HOST": self.engine}):
            return self.box.sh(script).stdout

    def assert_free(self):
        self.assertFalse(self.fx.paused(self.name))
        calls = self.fx.pauses(self.name)
        self.assertEqual(calls, ["pause", "unpause"] * (len(calls) // 2))
        self.assertEqual(self.sh("echo alive").strip(), "alive")

    def test_remove_and_abort_hold_it_and_let_it_go(self):
        self.fx.plant()
        answer = self.decide("remove")
        self.assertTrue(answer["good"])
        self.assertIn(self.name, answer["text"])
        self.assertEqual(self.fx.pauses(self.name), ["pause", "unpause"])
        self.fx.plant()
        self.assertTrue(self.decide("abort")["good"])
        self.assertEqual(self.fx.pauses(self.name), ["pause", "unpause"] * 2)
        self.assert_free()
        self.assertEqual(os.listdir(self.fx.markers), [])

    def test_a_line_written_before_the_pause_takes_hold_changes_nothing(self):
        self.fx.plant()
        state, answers = self.one(), []
        digest = self.svc.states.view(state)["digest"]
        self.fx.switch("slow-pause")
        thread = threading.Thread(target=lambda: answers.append(
            self.svc.states.decide(state, "remove", digest)))
        thread.start()
        time.sleep(0.8)
        self.sh(f"echo 'exec echo late' >> {self.todo}")
        thread.join(30)
        self.assertEqual(answers[0]["phase"], "changed")
        self.assertIn(b"late", self.read())
        self.assert_free()

    def workers(self):
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    if b"review.danger import worker" in fh.read() \
                            and os.readlink(f"/proc/{pid}/cwd"):
                        with open(f"/proc/{pid}/environ", "rb") as env:
                            if f"HOME={self.fx.home}".encode() in env.read().split(b"\0"):
                                found.append(int(pid))
        return found

    def hanging_abort(self):
        """Abort runs an approved hook that waits, so there is time to kill."""
        hook = os.path.join(self.fx.store, "hooks", "reference-transaction")
        with open(hook, "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {self.fx.marker('open')}\n"
                     f"while [ ! -e {self.fx.marker('go')} ]; do sleep 0.05; done\n")
        os.chmod(hook, 0o755)

    def test_a_kill_leaves_nothing_paused(self):
        self.conflict()
        self.add("exec true\n")
        self.hanging_abort()
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from review.service import *; "
                "from review.paths import default_paths; s = ReviewService(default_paths()); "
                "st = s.states.found()[0][0]; "
                "s.states.decide(st, 'abort', s.states.view(st)['digest'])")
        with self.subTest("the server or the command"):
            asker = subprocess.Popen([sys.executable, "-c", code, gs.SCRIPTS],
                                     stderr=subprocess.DEVNULL)
            gd.wait_for(lambda: self.fx.fired("open"))
            self.assertTrue(self.fx.paused(self.name))
            asker.kill()
            asker.wait()
            time.sleep(0.5)
            self.assertTrue(self.fx.paused(self.name), "Git still works")
        with self.subTest("and then the process that acts"):
            workers = self.workers()
            self.assertEqual(len(workers), 2, "it and its keeper")
            os.kill(min(workers), signal.SIGKILL)
            time.sleep(0.5)
            self.assertTrue(self.fx.paused(self.name), "Git still works")
            open(self.fx.marker("go"), "w").close()
            gd.wait_for(lambda: not self.fx.paused(self.name))
            self.assertFalse(os.path.exists(self.todo), "Git finished its work")
            self.assert_free()

    def test_when_everything_is_killed_the_server_lets_it_go(self):
        self.conflict()
        self.add("exec true\n")
        self.hanging_abort()
        state = self.one()
        digest = self.svc.states.view(state)["digest"]
        thread = threading.Thread(target=lambda: self.svc.states.decide(state, "abort", digest))
        thread.start()
        gd.wait_for(lambda: self.fx.fired("open"))
        for pid in reversed(self.workers()):
            os.kill(pid, signal.SIGKILL)
        open(self.fx.marker("go"), "w").close()
        thread.join(30)
        self.assertTrue(self.fx.paused(self.name))
        self.svc.states.release_left_paused()
        self.assertFalse(self.fx.paused(self.name))
        self.assert_free()

    def test_a_pause_of_the_owner_stays(self):
        self.fx.plant()
        subprocess.run([self.fx.docker, "pause", self.name], check=True)
        self.assertTrue(self.decide("remove")["good"])
        self.assertTrue(self.fx.paused(self.name))
        self.svc.states.release_left_paused()
        self.assertTrue(self.fx.paused(self.name))


# --- a guarded command for the same state -----------------------------------------------------

class Guarded(Base):
    def setUp(self):
        super().setUp()
        self.fx.install(wait=60)

    def waiting(self):
        proc = self.fx.background("rebase", "--continue")
        self.addCleanup(proc.communicate)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc, self.fx.request()

    def test_a_decision_here_ends_the_request_of_a_waiting_command(self):
        self.fx.plant()
        proc, doc = self.waiting()
        self.assertTrue(self.decide("remove")["good"])
        second = self.fx.request(other_than=(doc["id"],))
        self.assertEqual(second["findings"], [])
        with self.assertRaises(approval.Ended):
            approval.decide(self.fx.state, doc["id"], "agree", doc["digest"])
        self.fx.plant()
        third = self.fx.request(other_than=(doc["id"], second["id"]))
        self.assertTrue(self.decide("abort")["good"])
        self.assertEqual(proc.wait(30), 1)
        self.assertEqual(approval.load(self.fx.state, third["id"])["outcome"], "changed")
        self.assertEqual(os.listdir(self.fx.markers), [])

    def test_while_the_agreed_command_runs_nothing_is_decided_here(self):
        self.fx.plant(line=f"exec touch {self.fx.marker('open')}; "
                           f"while [ ! -e {self.fx.marker('go')} ]; do sleep 0.05; done\n"
                           "exec true\n")
        proc, doc = self.waiting()
        approval.decide(self.fx.state, doc["id"], "agree", doc["digest"])
        gd.wait_for(lambda: self.fx.fired("open"))
        before = self.read()
        with mock.patch.object(guard, "LOCK_WAIT", 0.3):
            state = self.one()
            config = self.svc.states.config
            hold = guard._Hold(config, [state.key], lambda _: None, alone=True)
            with self.assertRaisesRegex(guard.GuardError, "another guarded Git command"):
                danger._act(config, hold, state.key, ".git", "rebase", "remove",
                            self.svc.states.view(state)["digest"], False)
            hold.drop()
        self.assertEqual(self.read(), before)
        open(self.fx.marker("go"), "w").close()
        self.assertEqual(proc.wait(30), 0)

    def test_a_guarded_command_waits_until_a_decision_here_is_done(self):
        self.fx.plant()
        config = self.svc.states.config
        claim = guard._Claim(config, [self.fx.project], alone=True)
        proc = self.fx.background("rebase", "--continue")
        self.addCleanup(proc.communicate)
        time.sleep(1)
        self.assertEqual(approval.records(self.fx.state), [])
        shutil.rmtree(os.path.dirname(self.todo))
        claim.close()
        self.assertNotEqual(proc.wait(30), 0)
        self.assertFalse(self.fx.fired("planted"))

    def test_two_guarded_commands_still_share_a_project(self):
        config = self.svc.states.config
        first = guard._Claim(config, [self.fx.project], alone=False)
        guard._Claim(config, [self.fx.project], alone=False).close()
        first.close()


# --- keep ----------------------------------------------------------------------------------

class Keep(Base):
    def again(self):
        """Another server, as after a restart."""
        self.svc = ReviewService(self.fx.paths, log=self.fx.log.append)
        self.svc.start()

    def test_it_holds_for_exactly_this_state_also_after_a_restart(self):
        self.conflict()
        self.add("exec true\n")
        self.assertEqual(self.notify(), 1)
        before = self.read()
        status, html = self.click("keep")
        self.assertEqual((status, "Kept." in html), (200, True))
        self.assertEqual(self.read(), before)
        self.assertEqual(self.notify(), 0)
        self.assertEqual(self.desktop.cleared, [[self.one().id]])
        self.again()
        self.assertEqual(self.notify(), 0)
        self.assertIn("You keep this state", self.page(self.user()))
        self.assertIn("kept", self.user().get("/")[2])
        self.resolve()  # not a line of the to-do, but another state
        self.svc.states._look_at.clear()
        self.assertEqual(self.notify(), 1)
        self.assertFalse(self.desktop.notifications[-1]["quiet"])
        self.assertEqual(self.notify(), 0)
        self.assertNotIn("You keep this state", self.page(self.user()))

    def test_a_state_that_ended_and_came_back_is_new(self):
        self.fx.plant()
        self.assertTrue(self.decide("keep")["good"])
        self.assertEqual(self.notify(), 0)
        self.fx.git("rebase", "--abort")
        self.assertEqual(self.notify(), 0)
        with open(os.path.join(self.svc.store.root, "danger.json")) as fh:
            self.assertEqual(json.load(fh), {})
        self.fx.plant()
        self.assertEqual(self.notify(), 1)

    def test_the_launcher_is_silent_about_it(self):
        self.fx.plant()
        self.assertTrue(self.decide("keep")["good"])
        for terminal in (True, False):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(launch.rebase_warning(self.fx.project, self.desktop, terminal,
                                                       self.fx.paths), 0)
            self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.desktop.notifications + self.desktop.warnings, [])

    def test_a_list_that_is_not_shown_in_full_cannot_be_kept(self):
        self.fx.plant(line="exec true\n" * (gitlayout._SHOWN_LINES + 1))
        html = self.page(self.user())
        self.assertNotIn('value="keep"', html)
        self.assertIn("INCOMPLETE", html)
        self.assertFalse(self.decide("keep")["good"])
        self.assertTrue(self.decide("remove")["good"])


# --- one state, one notification ------------------------------------------------------------------

class WhatWindowsShows(Base):
    """Issue host-test-findings 07. Measured on Windows 10.0.26300, on a popup
    with an icon and a Dismiss button: the title and four lines of the body,
    the rest is cut. "DANGER: do NOT continue the rebase yet" (38 characters)
    just fits one line. Lines of the body held 40 to 45 characters, and 43
    were too many when they were wide. So 36 is the limit here, with a margin.
    Whether a title of two lines takes one from the body was not seen; here it
    does."""
    TITLE, LINE, LINES = 38, 36, 4

    LONG = "/home/u/projects/a-project-with-a-name-that-does-not-end-" + "x" * 60
    WORDS = "/home/u/projects/a b c d e f g h i j k l m n o p q r s t u v w x y z"

    def assert_fits(self, note, command):
        title = textwrap.wrap(note["title"], self.TITLE)
        paragraphs = (note["body"] + "\n" + note.get("hint", "")).rstrip("\n").split("\n")
        body = [line for p in paragraphs for line in textwrap.wrap(p, self.LINE)]
        self.assertLessEqual(len(title) + len(body), 1 + self.LINES, (title, body))
        self.assertLessEqual(len(body), self.LINES, body)
        self.assertTrue(body[0].endswith(command), body)

    def assert_way_in(self, note, page):
        """The owner did not take a bare command for one, and could not copy
        its id (issue host-test-findings 15)."""
        self.assertTrue(note["body"].startswith("Click, or run: boxa " if page else
                                                "In a terminal: boxa "), note["body"])

    def sent(self, states, page):
        """What the server, or the launcher without one, sends for ``states``."""
        desktop, server = rs.Recorder(), self.fx.server
        with mock.patch.object(self.svc.states, "found", return_value=(states, [])), \
                mock.patch.object(self.svc.states, "_load", return_value={}):
            self.svc.states.announce(desktop, *((server.instance, server.base_url) if page else ()))
        self.assertEqual((len(desktop.notifications), len(desktop.warnings)),
                         (1, 0) if page else (0, 1))
        return (desktop.notifications or desktop.warnings)[0]

    def state(self, key, op="rebase", programs=1, where=".git"):
        return danger.State(key, where, key + "/" + where, op, [
            {"op": op, "where": "AGENT-FILE", "lines": ["exec AGENT-LINE"] * programs}])

    def test_one_state(self):
        for op, title in (("rebase", "DANGER: do NOT continue the rebase yet"),
                          ("cherry-pick", "DANGER: do NOT continue cherry-pick")):
            for key, programs, page, guarded in itertools.product(
                    ("/p/app", self.LONG, self.WORDS), (1, 500), (True, False), (True, False)):
                with self.subTest(op=op, key=key, programs=programs, page=page, guarded=guarded), \
                        mock.patch.object(danger.guardhost, "guarded", return_value=guarded):
                    state = self.state(key, op, programs)
                    note = self.sent([state], page)
                    self.assertEqual(note["title"], title)
                    self.assert_fits(note, "boxa review show")
                    self.assertIn(os.path.basename(key)[:17], note["body"])
                    self.assertIn(f"{programs} program(s)", note["body"])
                    self.assertNotIn("AGENT", json.dumps(note))
                    self.assert_way_in(note, page)

    def test_several_states(self):
        for keys in (["/p/app"] * 3, [self.LONG + str(i) for i in range(12)],
                     [self.WORDS + str(i) for i in range(120)]):
            for page in (True, False):
                with self.subTest(keys=len(keys), page=page):
                    note = self.sent([self.state(k, where=f".git/worktrees/{i}")
                                      for i, k in enumerate(keys)], page)
                    self.assertIn("NOT continue a rebase or cherry-pick", note["title"])
                    self.assert_fits(note, "boxa review list")
                    self.assert_way_in(note, page)
                    self.assertIn(f"{len(keys)} states", note["body"])
                    self.assertNotIn("AGENT", json.dumps(note))

    def test_a_waiting_git_command(self):
        server = self.fx.server
        for op in ("rebase", "cherry-pick", "pull", ""):
            for projects in (["/p/app"], [self.LONG], [self.WORDS, self.LONG]):
                for programs, down in ((1, ""), (500, ""), (0, "no engine"), (0, "")):
                    with self.subTest(op=op, projects=projects, programs=programs, down=down):
                        request = approval.Request(self.svc.guard_dir, {
                            "command": "git AGENT", "op": op, "projects": projects,
                            "directory": projects[0], "programs": programs,
                            "findings": ["AGENT"], "commits": "", "remark": "",
                            "containers": [], "down": down, "fingerprint": ""}, 600)
                        try:
                            desktop = rs.Recorder()
                            self.svc.notify_requests(desktop, server.instance, server.base_url)
                        finally:
                            request.close()
                        note, = desktop.notifications
                        self.assert_fits(note, "boxa review show")
                        self.assert_way_in(note, True)
                        self.assertNotIn("AGENT", json.dumps(note))


class Announce(Base):
    def launcher(self, desktop, paths=None):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            launch.rebase_warning(self.fx.project, desktop, False, paths or self.fx.paths)
        return err.getvalue()

    def alerts(self, *desktops):
        """Everything that popped up."""
        return [n for d in desktops for n in d.notifications + d.warnings if not n["quiet"]]

    def test_the_click_opens_the_page_without_a_session(self):
        self.fx.plant()
        self.assertEqual(self.notify(), 1)
        note, server, state = self.desktop.notifications[0], self.fx.server, self.one()
        self.assertTrue(note["danger"])
        self.assertIn("DANGER", note["title"])
        self.assertEqual("Click, or run: boxa review show", note["body"].split("\n")[0])
        self.assertNotIn("touch", json.dumps(note))
        person, path = rs.Browser(server), note["url"][len(server.base_url):]
        status, headers, _ = person.get(path)
        self.assertEqual((status, headers["location"]), (303, server.root + f"/s/{state.id}"))
        self.assertIn("exec touch", person.get(f"/s/{state.id}")[2])
        self.assertNotIn(path.split("/")[-1], json.dumps(self.fx.log))

    def test_launcher_and_server_send_one_whoever_is_first(self):
        for order in ((self.launcher, self.notify), (self.notify, self.launcher)):
            with self.subTest(order[0].__name__):
                self.fx.plant()
                desktop = rs.Recorder()
                for send in order:
                    send(desktop)
                self.assertEqual(len(self.alerts(desktop)), 1)
                self.assertIn("/auth/", desktop.notifications[0]["url"])  # the launcher's, too
                shutil.rmtree(os.path.dirname(self.todo))
                self.notify(desktop)

    def test_racing_processes_send_one(self):
        self.fx.plant()
        log = os.path.join(self.fx.tmp, "sent")
        go = multiprocessing.get_context("fork").Event()

        class Slow(rs.Recorder):
            def notify(self, *args, **kw):
                time.sleep(0.2)
                with open(log, "a") as fh:
                    fh.write("one\n")
                return True

        def race():
            svc = ReviewService(self.fx.paths, log=lambda _: None)
            go.wait()
            for _ in range(5):
                svc.notify_rebase(Slow(), self.fx.server.instance, self.fx.server.base_url)
            os._exit(0)
        racers = [multiprocessing.get_context("fork").Process(target=race) for _ in range(6)]
        for r in racers:
            r.start()
        go.set()
        for r in racers:
            r.join(30)
        with open(log) as fh:
            self.assertEqual(fh.read(), "one\n")

    def test_without_a_server_the_launcher_names_the_command(self):
        self.fx.plant()
        self.fx.stop_server()
        self.launcher(self.desktop)
        self.assertEqual(self.desktop.notifications, [])
        self.assertEqual(self.desktop.warnings[0]["body"].split("\n")[0],
                         "In a terminal: boxa review show")
        # The server that starts later puts its link in the same notification.
        self.fx.server_lock = os.open(os.devnull, os.O_RDONLY)
        self.fx.server = rs.start_server(self.svc)
        self.assertEqual(self.notify(), 0)
        self.assertEqual([(n["quiet"], n["proposal"]) for n in self.desktop.notifications],
                         [(True, self.one().id)])
        self.assertEqual(len(self.alerts(self.desktop)), 1)

    def test_a_restarted_server_only_replaces_the_link(self):
        self.fx.plant()
        self.assertEqual(self.notify(), 1)
        other = rs.start_server(self.svc)
        self.addCleanup(other.shutdown)
        self.svc = ReviewService(self.fx.paths, log=self.fx.log.append)
        self.assertEqual(self.notify(server=other), 0)
        self.assertEqual(self.notify(server=other), 0)
        first, second = self.desktop.notifications
        self.assertEqual((first["proposal"], second["quiet"]), (second["proposal"], True))
        path = second["url"][len(other.base_url):]
        self.assertEqual(rs.Browser(other).get(path)[0], 303)

    def test_a_used_link_without_a_session_gets_a_new_one_that_alerts(self):
        now = [time.time()]
        self.svc.store.clock = self.fx.server.clock = lambda: now[0]
        self.fx.plant()
        self.notify()
        path = self.desktop.notifications[0]["url"][len(self.fx.server.base_url):]
        self.assertEqual(rs.Browser(self.fx.server).get(path)[0], 303)
        self.notify()
        self.assertEqual(len(self.desktop.notifications), 1, "the session still works")
        now[0] += 31 * 60
        self.assertEqual(self.notify(), 1)
        self.assertEqual(self.notify(), 0)
        self.assertEqual([n["quiet"] for n in self.desktop.notifications], [False, False])
        self.assertEqual(len([m for m in self.fx.log if "DANGER: rebase state" in m]), 1)
        # The next server only puts its own link there.
        path = self.desktop.notifications[1]["url"][len(self.fx.server.base_url):]
        self.assertEqual(rs.Browser(self.fx.server).get(path)[0], 303)
        now[0] += 31 * 60
        other = rs.start_server(self.svc)
        self.addCleanup(other.shutdown)
        self.svc = ReviewService(self.fx.paths, log=self.fx.log.append)
        self.assertEqual(self.notify(server=other), 0)
        self.assertTrue(self.desktop.notifications[2]["quiet"])

    def test_the_used_link_of_a_summary_gets_a_new_one_that_alerts(self):
        now = [time.time()]
        self.svc.store.clock = self.fx.server.clock = lambda: now[0]
        for name in ("a", "b", "c"):
            self.fx.git("worktree", "add", "-q", "--detach",
                        os.path.join(self.fx.project, ".worktrees", name))
            self.fx.plant(os.path.join(self.fx.gitdir, "worktrees", name))
        self.notify()
        path = self.desktop.notifications[0]["url"][len(self.fx.server.base_url):]
        self.assertEqual(rs.Browser(self.fx.server).get(path)[0], 303)
        now[0] += 31 * 60
        self.notify()
        self.notify()
        self.assertEqual([(n["proposal"], n["quiet"]) for n in self.desktop.notifications],
                         [(danger.SUMMARY_TAG, False)] * 2)

    def test_a_notification_that_failed_is_due_again(self):
        class Dead(rs.Recorder):
            def notify(self, *args, **kw):
                super().notify(*args, **kw)
                return False
        self.fx.plant()
        dead = Dead()
        self.assertEqual(self.notify(dead), 1)
        self.assertEqual(self.notify(dead), 0, "not every second")
        self.assertEqual(len([m for m in self.fx.log if "not delivered" in m]), 1)
        self.assertIn("not delivered", self.launcher(dead))
        self.svc.states._retry_at.clear()
        self.assertEqual(self.notify(), 1)
        self.assertEqual(len(self.alerts(self.desktop)), 1)
        tickets = os.listdir(os.path.join(self.svc.store.root, "tickets"))
        self.assertEqual(len([t for t in tickets if not t.endswith((".used", ".ended"))]), 1)

    def test_many_states_at_once_are_one_notification(self):
        for name in ("a", "b", "c", "d"):
            self.fx.git("worktree", "add", "-q", "--detach",
                        os.path.join(self.fx.project, ".worktrees", name))
            self.fx.plant(os.path.join(self.fx.gitdir, "worktrees", name))
        self.notify()
        self.assertEqual(len(self.desktop.notifications), 1)
        self.assertIn("4 states", self.desktop.notifications[0]["body"])
        states = self.svc.states.found()[0]
        for state in states[:3]:
            shutil.rmtree(os.path.join(state.gitdir, "rebase-merge"))
            self.notify()
        self.assertEqual(self.desktop.cleared, [], "one still needs it")
        shutil.rmtree(os.path.join(states[3].gitdir, "rebase-merge"))
        self.notify()
        self.assertEqual(self.desktop.cleared, [[danger.SUMMARY_TAG]])

    def test_a_project_that_cannot_be_read_for_a_moment_is_not_forgotten(self):
        self.fx.plant()
        self.assertEqual(self.notify(), 1)
        with mock.patch.object(danger, "states_of", side_effect=OSError):
            self.assertEqual(self.notify(), 0)
        self.assertEqual(self.notify(), 0)
        self.assertEqual(self.desktop.cleared, [])

    def serve(self, desktop, no_notify=False):
        """The real serve loop in a thread: ``stop()``."""
        if self.fx.server:
            self.fx.stop_server()
        stop, ready = threading.Event(), threading.Event()
        svc = ReviewService(self.fx.paths, log=self.fx.log.append)
        args = argparse.Namespace(port=0, no_notify=no_notify)
        thread = threading.Thread(target=lambda: cli.cmd_serve(svc, args, desktop, stop, ready))
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        with mock.patch.object(cli, "SWEEP_INTERVAL", 0.05):
            thread.start()
            self.assertTrue(ready.wait(10))

        def end():
            stop.set()
            thread.join(20)
        self.addCleanup(end)
        return end

    def test_the_end_of_the_server_leaves_no_link_behind(self):
        self.fx.plant()
        end = self.serve(self.desktop)
        gd.wait_for(lambda: self.desktop.notifications)
        end()
        self.assertEqual(self.desktop.cleared, [[]])  # everything
        last = self.desktop.warnings
        self.assertEqual([(w["quiet"], w["tag"]) for w in last], [(True, self.one().id)])
        self.assertIn("boxa review show", last[0]["body"])
        self.assertEqual(len(self.alerts(self.desktop)), 1)

    def test_slow_notifications_do_not_add_up_at_the_end_of_the_server(self):
        """The next server waits for the lock, but not without a limit."""
        self.fx.plant()
        self.fx.git("worktree", "add", "-q", "--detach", self.fx.project + "/second")
        where = os.path.join(self.fx.gitdir, "worktrees", "second", "rebase-merge")
        shutil.copytree(os.path.join(self.fx.gitdir, "rebase-merge"), where)
        self.assertEqual(len(self.svc.states.found()[0]), 2)
        desktop = self.desktop
        end = self.serve(desktop)
        gd.wait_for(lambda: len(self.alerts(desktop)) == 2)
        warn = desktop.warn

        def slow(*args, **kw):
            time.sleep(1.5)
            return warn(*args, **kw)
        with mock.patch.object(desktop, "warn", slow), mock.patch.object(cli, "SEND_WAIT", 1.0):
            end()
        self.assertEqual(len(desktop.warnings), 1)
        # The next server still tells about both, without a new alert.
        end = self.serve(desktop)
        gd.wait_for(lambda: len(desktop.notifications) == 4)
        end()
        self.assertEqual(len(self.alerts(desktop)), 2)

    def held_back(self):
        """A server whose notification for a waiting Git command does not come
        back, and a state that appears meanwhile: ``(desktop, end)``. The
        desktop has everything in ``order``."""
        class Slow(rs.Recorder):
            def __init__(self):
                super().__init__()
                self.order, self.entered, self.go = [], threading.Event(), threading.Event()

            def notify(self, title, body, url, *args, **kw):
                self.entered.set()
                self.go.wait(30)
                self.order.append(title)
                return super().notify(title, body, url, *args, **kw)

            def clear(self, tags):
                self.order.append(list(tags))
                super().clear(tags)
        desktop = Slow()
        self.addCleanup(desktop.go.set)
        request = approval.Request(self.svc.guard_dir, {
            "command": "git rebase --continue", "op": "rebase", "projects": [self.fx.project],
            "directory": self.fx.project, "programs": 1, "findings": ["x"], "commits": "",
            "remark": "", "containers": [], "down": "", "fingerprint": ""}, 600)
        self.addCleanup(request.close)
        end = self.serve(desktop)
        self.assertTrue(desktop.entered.wait(10))
        self.fx.plant()
        return desktop, end

    def announced_by_the_next_server(self):
        desktop = rs.Recorder()
        end = self.serve(desktop)
        gd.wait_for(lambda: len(desktop.notifications) == 2)
        end()
        self.assertEqual(sorted((n["title"], n["quiet"]) for n in desktop.notifications),
                         [("DANGER: do NOT continue the rebase yet", False),
                          ("Git waits for your decision", False)])

    def test_no_link_is_sent_after_the_end_of_the_server(self):
        desktop, end = self.held_back()
        timer = threading.Timer(6, desktop.go.set)
        timer.start()
        self.addCleanup(timer.join)
        end()
        time.sleep(0.5)  # the sweep would go on
        self.assertEqual(desktop.order, ["Git waits for your decision", []])
        self.assertFalse(any("not delivered" in m for m in self.fx.log))
        self.announced_by_the_next_server()

    def test_a_notification_that_never_comes_back_does_not_hold_the_end(self):
        desktop, end = self.held_back()
        with mock.patch.object(cli, "SEND_WAIT", 0.2):
            before = time.monotonic()
            end()
        self.assertLess(time.monotonic() - before, 10)
        self.assertEqual(desktop.order, [[]])
        desktop.go.set()
        time.sleep(0.5)
        self.assertEqual(desktop.order, [[], "Git waits for your decision"])  # no DANGER after it
        self.announced_by_the_next_server()

    def test_a_server_without_notifications_only_logs(self):
        self.fx.plant()
        end = self.serve(self.desktop, no_notify=True)
        gd.wait_for(lambda: any("DANGER: rebase state" in m for m in self.fx.log))
        end()
        self.assertEqual(self.desktop.notifications + self.desktop.warnings
                         + self.desktop.cleared, [])


class OldLinks(Base):
    def follow(self, note, user=None):
        server = self.fx.server
        return (user or rs.Browser(server)).get(note["url"][len(server.base_url):])

    def test_a_used_link_says_so_and_goes_on_where_there_is_a_session(self):
        self.fx.plant()
        self.notify()
        note, user, state = self.desktop.notifications[0], rs.Browser(self.fx.server), self.one()
        self.assertEqual(self.follow(note, user)[0], 303)
        status, headers, _ = self.follow(note, user)
        self.assertEqual((status, headers["location"]),
                         (303, self.fx.server.root + f"/s/{state.id}"))
        self.assertNotIn("set-cookie", headers)
        status, headers, html = self.follow(note)
        self.assertEqual(status, 403)
        self.assertIn("was used already", html)
        self.assertIn("is still there", html)
        self.assertNotIn("set-cookie", headers)
        self.assertNotIn("exec", html)

    def test_an_ended_state(self):
        self.fx.plant()
        self.notify()
        user = self.user()
        self.assertTrue(self.decide("remove")["good"])
        self.notify()
        self.assertEqual(self.desktop.cleared, [[self.desktop.notifications[0]["proposal"]]])
        status, _, html = self.follow(self.desktop.notifications[0])
        self.assertEqual(status, 403)
        self.assertIn("nothing to decide", html)
        self.assertIn("boxa review list", html)
        status, headers, _ = self.follow(self.desktop.notifications[0], user)
        self.assertEqual(status, 303)
        status, _, html = user.get(headers["location"], raw_path=True)
        self.assertEqual(status, 404)
        self.assertIn("nothing to decide", html)

    def test_a_request_that_ended(self):
        self.fx.install(wait=60)
        self.fx.plant()
        proc = self.fx.background("rebase", "--continue")
        self.addCleanup(proc.communicate)
        doc, server = self.fx.request(), self.fx.server
        self.svc.notify_requests(self.desktop, server.instance, server.base_url)
        note = self.desktop.notifications[0]
        self.assertEqual(self.follow(note)[0], 303)
        self.assertIn("The Git command still waits", self.follow(note)[2])
        approval.decide(self.fx.state, doc["id"], "reject", doc["digest"])
        proc.wait(30)
        self.svc.notify_requests(self.desktop, server.instance, server.base_url)
        self.assertEqual(self.desktop.cleared, [[doc["id"]]])
        status, _, html = self.follow(note)
        self.assertEqual(status, 403)
        self.assertIn("This request has ended", html)
        self.assertIn("See what waits now", html)

    def test_an_unknown_link(self):
        status, _, html = rs.Browser(self.fx.server).get("/auth/" + "x" * 43)
        self.assertEqual(status, 403)
        self.assertIn("earlier review server", html)


# --- a terminal alone -------------------------------------------------------------------------

class TerminalOnly(Base):
    """No review server, no browser, no notification program, no display."""

    def setUp(self):
        super().setUp()
        self.conflict(subject=" \x1b[2J\u202e")
        self.add("exec touch /tmp/\x1b[2Jrow\n")
        self.fx.stop_server()
        self.id = self.one().id[:8]
        self.env = {"HOME": self.fx.home, "PATH": self.fx.root + ":/usr/bin:/bin", "LC_ALL": "C",
                    "GIT_CONFIG_NOSYSTEM": "1"}

    def review(self, *args):
        return subprocess.run([REVIEW, *args], env=self.env, cwd="/", stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60, start_new_session=True)

    def answer(self, action, text):
        term = gd.Terminal([REVIEW, action, self.id], "/", self.env)
        term.expect("nothing: ")
        term.send(text)
        return term

    def test_list_and_show(self):
        out = self.review("list").stdout
        self.assertRegex(out, rf"{self.id}  proj  rebase in \.git  1 program\(s\)\n")
        out = self.review("show", self.id).stdout
        for text in ("rebase in .git", self.fx.project, "pick made.txt", "exec touch /tmp/?[2Jrow",
                     "and the branch topic with it.", f"boxa review remove {self.id}",
                     f"boxa review abort {self.id}", f"boxa review keep {self.id}"):
            self.assertIn(text, out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\u202e", out)

    def findings(self):
        return [f["message"] for f in self.one().findings]

    def test_show_without_an_id(self):
        shown = self.review("show")
        self.assertEqual((shown.returncode, shown.stdout),
                         (0, self.review("show", self.id).stdout), shown.stderr)
        self.assertIn(f"boxa review remove {self.id}", shown.stdout)
        for action in danger.ACTIONS:  # nothing is decided without naming it
            self.assertEqual(self.review(action).returncode, 2)
        with self.subTest("two"):
            head = os.path.join(self.fx.gitdir, "sequencer")
            os.mkdir(head)
            with open(os.path.join(head, "opts"), "w") as fh:
                fh.write("[options]\n\tstrategy = evil\n")
            with open(os.path.join(head, "todo"), "w") as fh:
                fh.write("pick " + self.fx.out("rev-parse", "HEAD") + "\n")
            self.assertEqual(len(self.svc.states.found()[0]), 2)
            self.assertEqual(self.review("show").stdout, self.review("list").stdout)
            shutil.rmtree(head)
        with self.subTest("a command that does not show this state"):
            for other in ({"projects": ["/p/other"], "findings": self.findings()},
                          {"projects": [self.fx.project], "findings": self.findings()[1:]}):
                with mock.patch.object(cli.approval, "waiting", return_value=[other]), \
                        mock.patch.object(cli, "cmd_list", return_value=7):
                    self.assertEqual(cli.main(["show"], env={"HOME": self.fx.home}), 7)
        with self.subTest("kept"):
            self.answer("keep", "yes\n").finish()
            out = self.review("show").stdout
            self.assertIn("no new rebase or cherry-pick state waits", out)
            self.assertIn("  kept\n", out)
        with self.subTest("a Project that cannot be read"), \
                mock.patch.object(danger, "states_of", side_effect=OSError), \
                contextlib.redirect_stderr(io.StringIO()) as err, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["show"], env={"HOME": self.fx.home}), 0)
            self.assertIn("cannot be read", err.getvalue())

    def test_remove(self):
        term = self.answer("remove", "no\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("Nothing was changed", term.text)
        self.assertEqual(self.one().programs, 1)
        term = self.answer("remove", "yes\n")
        self.assertEqual(term.finish(), 0, term.text)
        self.assertIn("Removed: 1", term.text)
        self.assertEqual(self.svc.states.found()[0], [])
        self.assertIn("no such rebase", self.review("remove", self.id).stderr)

    def test_abort(self):
        term = self.answer("abort", "yes\n")
        self.assertEqual(term.finish(), 0, term.text)
        self.assertIn("Aborted", term.text)
        self.assertFalse(os.path.exists(self.todo))

    def test_keep(self):
        term = self.answer("keep", "yes\n")
        self.assertEqual(term.finish(), 0, term.text)
        self.assertIn("  kept\n", self.review("list").stdout)
        self.assertIn("You keep this state", self.review("show", self.id).stdout)
        self.assertEqual(self.svc.notify_rebase(self.desktop), 0)

    def test_nothing_is_decided_without_a_terminal(self):
        for action in danger.ACTIONS:
            proc = self.review(action, self.id)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("no terminal to confirm on", proc.stderr)
        self.assertEqual(self.one().programs, 1)
        self.assertFalse(self.svc.states.is_kept(self.one()))

    def test_a_change_during_the_question(self):
        term = gd.Terminal([REVIEW, "remove", self.id], "/", self.env)
        term.expect("nothing: ")
        self.add("exec late\n")
        term.send("yes\n")
        self.assertEqual(term.finish(), 1)
        self.assertIn("The state changed after it was shown", term.text)
        self.assertEqual(self.one().programs, 2)

    def test_without_docker_it_asks_a_second_time(self):
        self.fx.switch("down")
        for second, code, left in (("no\n", 1, 1), ("yes\n", 0, 0)):
            term = self.answer("remove", "yes\n")
            term.expect("without the pause? Type yes, anything else changes nothing: ")
            self.assertIn("Docker does not answer", term.text)
            term.send(second)
            self.assertEqual(term.finish(), code, term.text)
            self.assertEqual(len(self.svc.states.found()[0]), left)


if __name__ == "__main__":
    unittest.main()
