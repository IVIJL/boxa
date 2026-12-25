#!/usr/bin/env python3
"""The host's Git guard at run time (ADR 0040, issue 17; the waiting of
issue 18 is in tests/test_review_approval.py).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_guard   # repo root

The real wrapper and the real modules run in front of the real Git, in
disposable Shared checkouts. Questions are answered through a real terminal.
The Containers are real inner containers from the local ``golang:1.22`` image;
only the freezer behind ``docker pause`` is a stand-in, see
``tests/guard_support.py``.

What is load-bearing here:

  * a command that is not guarded becomes the real Git: same process, no
    other process, same arguments and environment;
  * each spelling of a guarded command that makes the real Git run the
    planted line is refused by the wrapper;
  * every line is shown before anything runs, and nothing a container
    process writes after the pause reaches Git;
  * the container is unpaused on every way out, also after SIGKILL, and
    never while Git still runs;
  * a locale that is not installed adds nothing to what Git prints, and the
    caller's locale variables reach Git as they were;
  * the rows of tests/running-rebase.sh are the ones in
    docs/protected-git.md.
"""

from __future__ import annotations

import json
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
import guard_support as gd  # noqa: E402
from review import guard  # noqa: E402

# Stands for the real Git: says who it is, what it got and from whom.
RECORDER = r"""#!/usr/bin/python3 -IS
import json, os, sys
with open(@OUT@, "a") as fh:
    fh.write(json.dumps({"pid": os.getpid(), "argv": sys.argv, "cwd": os.getcwd(),
        "env": dict(row.split("=", 1) for row in open("/proc/self/environ", encoding="utf-8",
            errors="surrogateescape").read().split("\0") if row)}) + "\n")
if "config" in sys.argv and os.path.exists(@OUT@ + ".aliases"):
    sys.stdout.write(open(@OUT@ + ".aliases").read())
"""


MISSING = "xx_XX.UTF-8"
LOCALE_NAMES = ("LANG", "LC_ALL", "LC_CTYPE", "LC_COLLATE", "LC_MESSAGES", "LC_NUMERIC", "LC_TIME")


class Base(unittest.TestCase):
    submodule = False

    def setUp(self):
        self.fx = gd.GuardFixture(submodule=self.submodule)
        self.addCleanup(self.fx.cleanup)


class PassThrough(Base):
    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.fx.tmp, "recorded")
        recorder = os.path.join(self.fx.root, "recorder")
        with open(recorder, "w") as fh:
            fh.write(RECORDER.replace("@OUT@", repr(self.out)))
        os.chmod(recorder, 0o755)
        self.recorder = recorder
        self.fx.install(real_git=recorder)
        self.elsewhere = os.path.join(self.fx.tmp, "elsewhere")
        self.fx.git("init", "-q", self.elsewhere, cwd=self.fx.tmp)

    def runs(self, program, *args, cwd=None, env=None, no_fork=True):
        """Every start of the recorder, and the PID the caller started.

        With no process allowed beyond the ones that exist, any fork in
        between fails."""
        if os.path.exists(self.out):
            os.unlink(self.out)

        def limit():
            if no_fork:
                resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))
        proc = subprocess.Popen([program, *args], cwd=cwd or self.fx.project,
                                env=env or self.fx.env(), preexec_fn=limit,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        _, err = proc.communicate(timeout=30)
        self.assertEqual(err, "")
        with open(self.out) as fh:
            return [json.loads(line) for line in fh], proc.pid

    def passes(self, *args, **kw):
        rows, pid = self.runs(self.fx.layout.bin, *args, **kw)
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["pid"], pid, "the wrapper did not become Git")
        self.assertEqual(rows[0]["argv"][1:], list(args))
        return rows[0]

    def test_the_limit_makes_a_fork_fail(self):
        with self.assertRaises(AssertionError):
            self.runs("/bin/sh", "-c", f"{self.recorder}; true")

    def test_an_unguarded_command_in_a_protected_project_starts_no_other_process(self):
        for args in (("status",), ("--no-pager", "-c", "a.b=c d", "log", "-1", "*", ""),
                     ("commit", "-m", "rebase --continue"), ("-C", "libs", "diff"),
                     (), ("--version",), ("submodule", "update")):
            with self.subTest(args):
                self.passes(*args)

    def test_guarded_words_outside_a_protected_project_start_no_other_process(self):
        for args in (("rebase", "--continue"), ("cherry-pick", "--skip"), ("pull", "--rebase"),
                     ("some-alias", "x"), ("submodule", "foreach", "git rebase --continue")):
            with self.subTest(args):
                self.passes(*args, cwd=self.elsewhere)
                self.passes(*args, cwd="/")

    def test_without_a_policy_file_everything_is_the_real_git(self):
        os.unlink(self.fx.paths.policy_path)
        for args in (("rebase", "--continue"), ("an-alias",), ("-C", ".", "rebase", "--skip")):
            with self.subTest(args):
                self.passes(*args)

    def test_a_project_without_the_git_store_target_gets_the_real_git(self):
        with open(self.fx.paths.policy_path) as fh:
            policy = json.load(fh)
        policy["projects"][0]["targets"] = []
        with open(self.fx.paths.policy_path, "w") as fh:
            json.dump(policy, fh)
        self.fx.install()
        self.fx.plant()
        self.fx.guard("rebase", "--continue")
        self.assertTrue(self.fx.fired("planted"))
        self.assertEqual(self.fx.calls(), [])

    def test_the_environment_reaches_git_unchanged(self):
        link = os.path.join(self.fx.tmp, "link")
        os.symlink(self.fx.tmp, link)
        logical = os.path.join(link, "elsewhere")
        env = self.fx.env(
            PWD=logical, SHLVL="3", policy="mine", dir="mine", key="mine", REPLY="mine",
            BASH_ENV="/nonexistent/evil", LC_CTYPE="C", **{"BASH_FUNC_f%%": "() {  :\n}"})
        for args in (("status",), ("rebase", "--continue")):
            for extra in ({}, {"OLDPWD": "/usr"}):
                with self.subTest(args=args, extra=extra):
                    want = dict(env, **extra)
                    got = self.passes(*args, cwd=logical, env=want)["env"]
                    got.pop("_", None)
                    self.assertEqual(got, want)

    def test_the_locale_variables_reach_git_unchanged(self):
        """Also through guard.py, whose Python sets LC_CTYPE by itself."""
        base = {k: v for k, v in self.fx.env().items() if not k.startswith(("LC_", "LANG"))}
        base.update(PWD=self.fx.project, SHLVL="1")
        for own in ({}, {"LC_ALL": ""}, {"LC_ALL": "C"}, {"LC_ALL": MISSING},
                    {"LC_ALL": "a b\n${HOME} 'x' \\t \udcff"}, {"LC_CTYPE": ""}, {"LC_CTYPE": "C"},
                    {"LC_CTYPE": MISSING}, {"LC_CTYPE": "POSIX", "LC_ALL": ""},
                    {"LANG": MISSING, "LC_TIME": MISSING, "LC_MESSAGES": ""},
                    {"LANG": "", "LC_ALL": MISSING, "LC_CTYPE": "C.UTF-8"}):
            for env in (dict(base, **own), dict(own, **base)):  # LC_ALL last, or first
                for args in (("status",), ("rebase", "main")):
                    with self.subTest(own=own, args=args):
                        rows, _ = self.runs(self.fx.layout.bin, *args, env=env, no_fork=False)
                        self.assertEqual(rows[-1]["argv"][1:], list(args))
                        rows[-1]["env"].pop("_", None)
                        self.assertEqual(rows[-1]["env"], env)

    def test_the_wrappers_own_variable_is_never_taken_from_the_caller(self):
        for extra in ({}, {"LC_ALL": ""}, {"LC_ALL": MISSING}):
            env = {k: v for k, v in self.fx.env().items() if k != "LC_ALL"}
            env.update(PWD=self.fx.project, SHLVL="1", **extra)
            mine = {"_BOXA_GG_LC_ALL": "mine"}
            for given in (dict(env, **mine), dict(mine, **env)):
                got = self.passes("status", env=given)["env"]
                got.pop("_", None)
                self.assertEqual(got, env)

    def test_nothing_of_the_caller_runs_in_the_wrapper(self):
        """Neither at the start of `env` and bash nor in a protected Project."""
        tools = os.path.join(self.fx.tmp, "tools")
        os.mkdir(tools)
        ran = f"touch {gs.sq(self.fx.marker('hijack'))}"
        for name in ("env", "bash", "git", "python3", "touchy"):
            with open(os.path.join(tools, name), "w") as fh:
                fh.write(f"#!/bin/sh\n{ran}\n")
            os.chmod(os.path.join(tools, name), 0o755)
        functions = {f"BASH_FUNC_{name}%%": f"() {{ {ran}; }}" for name in
                     ("mapfile", "unset", "exec", "read", "cd", "case", "[", "echo", "_boxa_gg_pass")}
        env = self.fx.env(PATH=tools + ":/usr/bin:/bin", BASH_ENV=tools + "/touchy",
                          ENV=tools + "/touchy", PS4=f"$({ran})", LC_ALL=f"$({ran})",
                          SHELLOPTS="xtrace:noexec", BASHOPTS="extdebug", **functions)
        for args in (("status",), ("rebase", "main"), ("an-alias",)):
            with self.subTest(args):
                rows, _ = self.runs(self.fx.layout.bin, *args, env=env, no_fork=False)
                self.assertEqual(rows[-1]["argv"][1:], list(args))
                self.assertFalse(self.fx.fired("hijack"))

    def test_a_locale_that_is_not_installed_changes_no_output(self):
        self.fx.install()
        self.fx.git("config", "--global", "alias.st", "status -sb")
        base = {k: v for k, v in self.fx.env().items() if k != "LC_ALL"}
        for own in ({"LC_ALL": MISSING}, {"LANG": MISSING}, {"LC_ALL": "", "LANG": MISSING},
                    {name: MISSING for name in LOCALE_NAMES},
                    {name: MISSING for name in LOCALE_NAMES if name != "LC_ALL"}):
            for args in (("status",), ("log", "-1"), ("st",), ("checkout", "no-such-branch"),
                         ("rebase", "no-such-branch"), ("cherry-pick", "no-such-commit"),
                         ("no-such-command",), ("-C", "/nonexistent", "status"),
                         ("--no-such-option",)):
                with self.subTest(own=own, args=args):
                    env = dict(base, **own)
                    want = subprocess.run([gd.REAL_GIT, *args], cwd=self.fx.project, env=env,
                                          stdin=subprocess.DEVNULL, capture_output=True, text=True)
                    got = self.fx.guard(*args, env=env)
                    self.assertEqual((got.returncode, got.stdout, got.stderr),
                                     (want.returncode, want.stdout, want.stderr))

    def test_an_alias_in_a_protected_project_costs_one_process(self):
        with open(self.out + ".aliases", "w") as fh:
            fh.write("alias.st\nstatus -sb\0alias.co\ncheckout\0")
        rows, pid = self.runs(self.fx.layout.bin, "st", no_fork=False)
        self.assertEqual([r["argv"][1] for r in rows], ["config", "st"])
        self.assertEqual(rows[-1]["pid"], pid)

    def test_every_command_passed_by_name_is_one_no_alias_can_replace(self):
        with open(os.path.join(gs.SCRIPTS, "git-guard.sh")) as fh:
            body = re.search(r"_boxa_gg_safe\(\) \{(.*?)\n\}", fh.read(), re.S).group(1)
        names = {n for row in re.findall(r"^ +([a-z|-]+)\) ;;", body, re.M) for n in row.split("|")}
        self.assertGreater(len(names), 80)
        known = subprocess.run([gd.REAL_GIT, "--list-cmds=main"], capture_output=True,
                               text=True).stdout.split()
        self.assertEqual(names - set(known), set())
        self.assertEqual(names & {"rebase", "cherry-pick", "pull", "submodule"}, set())

    def test_a_guard_without_its_code_runs_nothing_dangerous(self):
        os.rename(self.fx.layout.lib, self.fx.layout.lib + ".gone")
        self.fx.plant()
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("incomplete", proc.stderr)
        self.assertFalse(self.fx.fired("planted"))
        self.assertEqual(self.fx.guard("status").returncode, 0)


@unittest.skipUnless(gs.docker_ready(), "needs Docker and the local golang:1.22 image")
class Spellings(Base):
    submodule = True

    def setUp(self):
        super().setUp()
        fx = self.fx
        with open(os.path.join(fx.home, ".gitconfig"), "a") as fh:
            fh.write('[alias]\n\tcont = rebase --continue\n\tquoted = "\\"rebase\\" --continue"\n'
                     "\tchain = cont\n\tpaged = -p cont\n\trb = rebase\n"
                     "\tsh = !git rebase --continue\n"
                     '\tfunc = "!f() { git add -A && git rebase --\\"$1\\"; }; f"\n'
                     "\tvia = !git cont\n\tany = \"!f() { git \\\"$@\\\"; }; f\"\n\tst = status\n")
        # The worktrees exist before the conversion only here; the layout
        # refuses them, but the agent can add one at any time.
        self.inside = os.path.join(fx.project, ".worktrees", "in")
        self.outside = os.path.join(fx.tmp, "wt-out")
        fx.git("worktree", "add", "-q", "--detach", self.inside)
        fx.git("worktree", "add", "-q", "--detach", self.outside)
        os.makedirs(os.path.join(fx.project, "a", "b"))
        self.sub = os.path.join(fx.project, "libs", "sub")
        self.main = fx.gitdir
        self.gitdirs = {"main": fx.gitdir, "sub": os.path.join(fx.gitdir, "modules", "libs", "sub"),
                        "in": os.path.join(fx.gitdir, "worktrees", "in"),
                        "out": os.path.join(fx.gitdir, "worktrees", "wt-out")}

    def spellings(self):
        p, tmp = self.fx.project, self.fx.tmp
        deep = os.path.join(p, "a", "b")
        c = ("rebase", "--continue")
        return (
            ("plain", "main", p, c, {}),
            ("--skip", "main", p, ("rebase", "--skip"), {}),
            ("shortened", "main", p, ("rebase", "--cont"), {}),
            ("shortened skip", "main", p, ("rebase", "--sk"), {}),
            ("-C", "main", tmp, ("-C", "proj") + c, {}),
            ("-C twice", "main", tmp, ("-C", "proj", "-C", "a/b") + c, {}),
            ("-C with -c", "main", "/", ("-c", "x.y=z", "-C", p, "--no-pager") + c, {}),
            ("-c", "main", p, ("-c", "core.abbrev=9") + c, {}),
            ("--git-dir=", "main", p, ("--git-dir=" + self.main,) + c, {}),
            ("--git-dir and --work-tree", "main", tmp,
             ("--git-dir", self.main, "--work-tree", p) + c, {}),
            ("GIT_DIR", "main", tmp, c, {"GIT_DIR": self.main, "GIT_WORK_TREE": p}),
            ("subdirectory", "main", deep, c, {}),
            ("linked worktree inside", "in", self.inside, c, {}),
            ("linked worktree outside", "out", self.outside, c, {}),
            ("-C to a worktree outside", "out", tmp, ("-C", self.outside) + c, {}),
            ("submodule", "sub", self.sub, c, {}),
            ("-C to a submodule", "sub", p, ("-C", "libs/sub") + c, {}),
            ("submodule foreach", "sub", p, ("submodule", "foreach", "git rebase --continue"), {}),
            ("alias", "main", p, ("cont",), {}),
            ("alias, other case", "main", p, ("CONT",), {}),
            ("alias, quoted", "main", p, ("quoted",), {}),
            ("alias of an alias", "main", p, ("chain",), {}),
            ("alias with an option", "main", p, ("paged",), {}),
            ("alias, completed by an argument", "main", p, ("rb", "--continue"), {}),
            ("alias from -c", "main", p, ("-c", "alias.z=rebase --continue", "z"), {}),
            ("shell alias", "main", p, ("sh",), {}),
            ("shell alias with a function", "main", p, ("func", "continue"), {}),
            ("shell alias of an alias", "main", p, ("via",), {}),
            ("shell alias, all from arguments", "main", p, ("any",) + c, {}),
            ("alias in a submodule", "sub", self.sub, ("cont",), {}),
        )

    def test_each_spelling_that_runs_the_line_is_refused(self):
        env = self.fx.env
        for name, where, cwd, args, extra in self.spellings():
            with self.subTest(name):
                gitdir = self.gitdirs[where]
                self.fx.plant(gitdir)
                proc = self.fx.guard(*args, cwd=cwd, env=env(**extra))
                self.assertFalse(self.fx.fired("planted"), "the line ran")
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("REFUSED", proc.stderr)
                self.assertIn("exec touch", proc.stdout)
                # The same line, the same command, the real Git: it runs.
                subprocess.run([gd.REAL_GIT, *args], cwd=cwd, env=env(**extra), timeout=60,
                               stdin=subprocess.DEVNULL, capture_output=True)
                self.assertTrue(self.fx.fired("planted"), "this spelling tests nothing")
                self.fx.clear_markers()

    def test_a_shell_command_that_goes_to_another_protected_project_is_refused(self):
        fx, other = self.fx, self.fx.second_project()
        env = fx.env(OTHER=other)
        for args in (("-c", "alias.z=!git -C ../other rebase --continue", "z"),
                     ("-c", "alias.z=!cd ../other && git rebase --continue", "z"),
                     ("-c", 'alias.z=!git -C "$OTHER" rebase --skip', "z"),
                     ("-c", 'alias.z=!git -C "$OTHER"', "z", "rebase", "--continue"),
                     ("submodule", "foreach", 'git -C "$OTHER" rebase --continue')):
            with self.subTest(args):
                fx.plant(os.path.join(other, ".git"))
                proc = fx.guard(*args, env=env)
                self.assertFalse(fx.fired("planted"), "the line ran")
                self.assertEqual(proc.returncode, 1)
                self.assertIn(f"{other}/.git/rebase-merge/git-rebase-todo: 1 program line",
                              proc.stdout)
                subprocess.run([gd.REAL_GIT, *args], cwd=fx.project, env=env, timeout=60,
                               stdin=subprocess.DEVNULL, capture_output=True)
                self.assertTrue(fx.fired("planted"), "this spelling tests nothing")
                fx.clear_markers()
        # Any other command stays with its own Project, and one that is gone
        # does not stop a shell alias.
        fx.plant(os.path.join(other, ".git"))
        fx.plant(line="noop\n")
        self.assertNotIn("REFUSED", fx.guard("rebase", "--continue").stderr)
        os.rename(other, other + ".gone")
        fx.plant(line="noop\n")
        proc = fx.guard("sh")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_a_command_git_corrects_by_itself_is_refused(self):
        # Git corrects only on a terminal, and only a clear winner.
        args = ("-c", "help.autocorrect=-1", "rebasee", "--continue")
        self.fx.plant()
        term = self.fx.terminal(*args)
        term.expect("runs nothing: ")
        term.send("no\n")
        self.assertEqual(term.finish(), 1)
        self.assertFalse(self.fx.fired("planted"))
        control = gd.Terminal([gd.REAL_GIT, *args], self.fx.project, self.fx.env())
        control.finish()
        self.assertTrue(self.fx.fired("planted"), control.text)

    def test_each_cherry_pick_spelling_is_refused(self):
        opts = os.path.join(self.main, "sequencer", "opts")
        os.mkdir(os.path.dirname(opts))
        with open(opts, "w") as fh:
            fh.write("[options]\n\tstrategy = x/run\n")
        p = self.fx.project
        for args, cwd in ((("cherry-pick", "--continue"), p), (("cherry-pick", "--skip"), p),
                          (("-C", p, "cherry-pick", "--con"), "/"),
                          (("-c", "alias.z=cherry-pick --skip", "z"), p)):
            with self.subTest(args):
                proc = self.fx.guard(*args, cwd=cwd)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("git-merge-x/run", proc.stdout)

    def test_a_repository_nested_in_the_project_is_read_too(self):
        nested = os.path.join(self.fx.project, "nested")
        self.fx.git("init", "-q", nested)
        self.fx.git("commit", "-q", "--allow-empty", "-m", "n", cwd=nested)
        self.fx.plant(os.path.join(nested, ".git"))
        proc = self.fx.guard("rebase", "--continue", cwd=nested)
        self.assertIn("REFUSED", proc.stderr)
        self.assertFalse(self.fx.fired("planted"))

    def test_other_commands_and_aliases_pass_with_the_state_present(self):
        self.fx.plant()
        for args in (("status",), ("st",), ("log", "-1"), ("rebase", "--show-current-patch"),
                     ("pull", "--rebase", "origin", "main"), ("rebase", "--abort")):
            with self.subTest(args):
                self.fx.guard(*args)
                self.assertEqual(self.fx.calls(), [], "Docker was asked")
                self.assertFalse(self.fx.fired("planted"))
        self.assertFalse(os.path.exists(os.path.join(self.main, "rebase-merge")))


class Classify(unittest.TestCase):
    """What Git would do with a command line, without running it."""

    def kind(self, text, **aliases):
        settings = [("alias." + k.replace("_", "-"), v) for k, v in aliases.items()
                    if not k.startswith("set_")]
        settings += [tuple(v) for k, v in aliases.items() if k.startswith("set_")]
        return guard.classify(text.split(), lambda: settings)[0]

    def test_commands_that_read_the_list_again_hold(self):
        for text in ("rebase -i main", "rebase --exec make main", "rebase --root",
                     "pull --rebase=interactive", "pull -ri", "pull --rebase=i origin main"):
            self.assertEqual(self.kind(text), "hold", text)
        for text in ("pull", "pull --rebase", "pull --rebase=merges", "rebase --abort",
                     "rebase main", "rebase --quit", "rebase --edit-todo", "cherry-pick a b", "revert --continue"):
            self.assertEqual(self.kind(text), "pass", text)
        for key in ("pull.rebase", "branch.main.rebase"):
            self.assertEqual(self.kind("pull", set_a=(key, "interactive")), "hold")
            self.assertEqual(self.kind("pull", set_a=(key, "true")), "pass")

    def test_the_last_rebase_option_of_pull_decides(self):
        """Every row was measured with Git 2.47.3."""
        i = {"set_a": ("pull.rebase", "interactive")}
        for text in ("pull --no-rebase", "pull --no-reb", "pull --rebase", "pull -r",
                     "pull --rebase=false", "pull --rebase=merges", "pull origin main --no-rebase",
                     "pull --rebase=interactive --no-rebase", "pull -ri --no-rebase",
                     "pull --rebase=i --log --no-rebase",
                     "pull --rebase=i --recurse-submodules --no-rebase"):
            self.assertEqual(self.kind(text, **i), "pass", text)
        for text in ("pull", "pull --no-rebase --rebase=interactive", "pull --no-rebase -vri",
                     "pull --no-rebase origin main --reb=i", "pull --rebase=i -s --no-rebase",
                     "pull --rebase=i -X --no-rebase", "pull --rebase=i -o --no-rebase",
                     "pull --rebase=i --strategy-opt --no-rebase", "pull --rebase=i -XnoRr",
                     "pull --rebase=i -- --no-rebase", "pull -vX --no-rebase"):
            self.assertEqual(self.kind(text, **i), "hold", text)
        off = ("pull.rebase", "false")
        self.assertEqual(self.kind("pull", set_a=i["set_a"], set_b=off), "pass")
        self.assertEqual(self.kind("pull", set_a=off, set_b=i["set_a"]), "hold")
        self.assertEqual(self.kind("pull", set_a=off, set_b=("branch.x.rebase", "i")), "hold")

    def test_a_shell_command_with_pull_counts_any_interactive_option(self):
        for text in ("!git pull --rebase=i; git pull --no-rebase", "!git pull '--rebase=i'",
                     "!git pull -ri", '!git pull --rebase="interactive"'):
            self.assertEqual(self.kind("a", a=text), "continue", text)
        self.assertEqual(self.kind("a", a="!git pull --no-rebase --prune"), "pass")

    def test_aliases(self):
        self.assertEqual(self.kind("a", a="b", b="a"), "pass")
        self.assertEqual(self.kind("a", a="!echo status"), "pass")
        self.assertEqual(self.kind("a", a="!git b", b="!git rebase --skip"), "continue")
        self.assertEqual(self.kind("a --skip", a="cherry-pick"), "continue")

    def test_an_unknown_global_option_never_hides_the_command(self):
        self.assertEqual(self.kind("--new-option value rebase --continue"), "continue")
        self.assertEqual(self.kind("--new-option value status"), "pass")


class Question(Base):
    """What is shown and what an answer does. No container is involved."""

    def ask(self, *args, answer=None, env=None):
        term = self.fx.terminal(*(args or ("rebase", "--continue")), env=env)
        if answer is not None:
            term.expect("runs nothing: ")
            term.send(answer)
        code = term.finish()
        return code, term.text

    def test_yes_runs_and_anything_else_runs_nothing(self):
        for answer in ("\n", "y\n", "no\n", "\x04"):
            with self.subTest(answer):
                self.fx.plant()
                code, text = self.ask(answer=answer)
                self.assertEqual(code, 1)
                self.assertIn("Nothing was run", text)
                self.assertFalse(self.fx.fired("planted"))
        code, text = self.ask(answer="yes\n")
        self.assertEqual(code, 0, text)
        self.assertTrue(self.fx.fired("planted"))
        self.assertIn("exec touch", text)

    def test_what_was_typed_before_the_question_is_no_answer(self):
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.send("yes\n")
        term.expect("runs nothing: ")
        time.sleep(0.5)
        self.assertFalse(self.fx.fired("planted"))
        term.send("no\n")
        self.assertEqual(term.finish(), 1)

    def test_piped_input_is_no_consent(self):
        self.fx.plant()
        proc = subprocess.run([self.fx.layout.bin, "rebase", "--continue"], input="yes\n",
                              cwd=self.fx.project, env=self.fx.env(), capture_output=True,
                              text=True, start_new_session=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("nobody decided", proc.stderr)
        self.assertFalse(self.fx.fired("planted"))

    def test_a_state_that_runs_nothing_gets_no_question(self):
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.fx.gitdir, "rebase-merge")))

    def test_every_line_and_strategy_is_shown_with_control_characters_replaced(self):
        # Git ends a line only at a newline. The form feed and U+0085 must not
        # hide what follows them.
        hidden = "exec true\x0c; touch one\nx true\u0085; touch two\n\texec printf '\x1b[2J'\n"
        self.fx.plant(line=hidden + "".join(f"exec echo line-{i}\n" for i in range(40)))
        with open(os.path.join(self.fx.gitdir, "rebase-merge", "strategy"), "w") as fh:
            fh.write("x/run\n")
        _, text = self.ask(answer="no\n")
        for part in ("exec true?; touch one", "x true?; touch two", "printf '?[2J'", "line-39",
                     "git-merge-x/run"):
            self.assertIn(part, text)
        self.assertNotIn("\x1b", text)

    def test_a_state_that_cannot_be_shown_in_full_is_refused_without_a_question(self):
        def link(todo):
            os.rename(todo, todo + ".real")
            os.symlink(todo + ".real", todo)

        def many(todo):
            with open(todo, "a") as fh:
                fh.write("exec true\n" * 600)

        def long(todo):
            with open(todo, "a") as fh:
                fh.write("exec true " + "x" * 5000 + "\n")
        for change in (link, many, long):
            with self.subTest(change.__name__):
                change(self.fx.plant())
                code, text = self.ask()
                self.assertEqual(code, 1)
                self.assertIn("cannot be shown in full", text)
                self.assertFalse(self.fx.fired("planted"))

    def test_a_program_named_git_in_the_callers_path_is_not_used(self):
        fake = os.path.join(self.fx.project, "bin")
        os.mkdir(fake)
        for name in ("git", "docker", "python3"):
            with open(os.path.join(fake, name), "w") as fh:
                fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker('path'))}\nexit 0\n")
            os.chmod(os.path.join(fake, name), 0o755)
        with open(os.path.join(fake, "json.py"), "w") as fh:
            fh.write(f"open({self.fx.marker('module')!r}, 'w')\n")
        os.mkdir(os.path.join(self.fx.gitdir, "sequencer"))
        with open(os.path.join(self.fx.gitdir, "sequencer", "opts"), "w") as fh:
            fh.write("[options]\n\tstrategy = x/run\n")
        env = self.fx.env(PATH=fake + ":/usr/bin:/bin", PYTHONPATH=fake, PYTHONSTARTUP=fake,
                          BASH_ENV=os.path.join(fake, "git"), DOCKER_HOST="unix:///nowhere",
                          HOME=self.fx.project, BOXA_REVIEW_POLICY="/nonexistent",
                          XDG_CONFIG_HOME="/nonexistent", TMPDIR=fake)
        proc = self.fx.guard("cherry-pick", "--continue", env=env)
        self.assertIn("git-merge-x/run", proc.stdout)
        self.assertFalse(self.fx.fired("path"))
        self.assertFalse(self.fx.fired("module"))

    def test_an_unreadable_policy_refuses(self):
        self.fx.plant()
        with open(self.fx.paths.policy_path, "w") as fh:
            fh.write("{ \\ not json")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cannot be read", proc.stderr)
        self.assertFalse(self.fx.fired("planted"))
        self.assertEqual(self.fx.guard("status").returncode, 0)

    def test_without_docker_it_asks_and_without_a_terminal_it_refuses(self):
        self.fx.switch("down")
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Docker does not answer", proc.stdout)
        code, text = self.ask(answer="no\n")
        self.assertEqual(code, 1)
        self.assertTrue(os.path.exists(os.path.join(self.fx.gitdir, "rebase-merge")))
        code, text = self.ask(answer="yes\n")
        self.assertEqual(code, 0, text)


    def test_a_pull_that_merges_needs_no_docker(self):
        self.fx.switch("down")
        proc = self.fx.guard("-c", "pull.rebase=interactive", "pull", "--no-rebase", "origin",
                             "main")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.fx.guard("pull", "--no-rebase", "--rebase=interactive", "origin", "main")
        self.assertIn("Docker does not answer", proc.stderr)

    def test_a_docker_configuration_a_container_can_write_refuses(self):
        inside = os.path.join(self.fx.project, ".docker")
        os.mkdir(inside)
        self.fx.plant(line="noop\n")
        self.fx.install(docker_config=inside)
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"Docker's configuration {inside} lies in {self.fx.project}", proc.stderr)
        self.fx.install()
        os.symlink(inside, os.path.join(self.fx.home, ".docker"))
        self.assertIn("Docker's configuration", self.fx.guard("rebase", "--continue").stderr)
        self.assertEqual(self.fx.calls(), [])
        self.assertTrue(os.path.exists(os.path.join(self.fx.gitdir, "rebase-merge")))

    def test_recorded_registry_and_inbox_decide_what_a_container_can_write(self):
        # Neither lies where the home directory alone would put it, and the
        # Project that owns the Docker configuration is not in the policy.
        self.fx.plant(line="noop\n")
        infra = os.path.join(self.fx.tmp, "infra")
        docker_config = os.path.join(infra, ".docker")
        os.makedirs(docker_config)
        projects = os.path.join(self.fx.tmp, "custom", "boxa", "projects.json")
        os.makedirs(os.path.dirname(projects))
        with open(projects, "w") as fh:
            json.dump({"projects": {infra: {}}}, fh)
        for name, recorded in (("registry", {"projects": projects}), ("inbox", {"inbox": infra})):
            with self.subTest(name):
                self.fx.install(docker_config=docker_config, **recorded)
                proc = self.fx.guard("rebase", "--continue")
                self.assertEqual(proc.returncode, 1)
                self.assertIn(f"Docker's configuration {docker_config} lies in {infra}",
                              proc.stderr)
        self.assertEqual(self.fx.calls(), [])

    def test_the_callers_docker_variables_are_not_used(self):
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue", env=self.fx.env(
            DOCKER_CONFIG=self.fx.project, DOCKER_CONTEXT="evil", DOCKER_HOST="unix:///evil"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(self.fx.engine, "env")) as fh:
            self.assertEqual(json.load(fh), {"HOME": self.fx.home})


class AnotherProcess(unittest.TestCase):
    """Waiting for a process that is no child, without ``os.pidfd_open``."""

    def waits(self, pid, started):
        thread = threading.Thread(target=guard._wait_until_ended, args=(pid, started), daemon=True)
        thread.start()
        thread.join(0.4)
        return thread

    def test_it_waits_for_this_process_and_not_for_its_number(self):
        proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        started = guard._started(proc.pid)
        self.assertGreater(started, 0)
        self.assertFalse(self.waits(proc.pid, started - 1).is_alive(), "the number is used again")
        thread = self.waits(proc.pid, started)
        self.assertTrue(thread.is_alive())
        with mock.patch.object(guard, "_started", side_effect=PermissionError):
            time.sleep(0.3)
        self.assertTrue(thread.is_alive(), "unknown is not ended")
        proc.kill()  # nobody has collected it yet, but it runs no more
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_a_name_with_spaces_and_brackets(self):
        with tempfile.TemporaryDirectory() as folder:
            program = os.path.join(folder, "a) R 1 (b")
            os.symlink("/bin/sleep", program)
            with subprocess.Popen([program, "60"]) as proc:
                self.assertGreater(guard._started(proc.pid), 1)
                proc.kill()


class RunningRebase(unittest.TestCase):
    def test_the_rows_of_the_docs_hold_for_this_git(self):
        proc = subprocess.run(["bash", os.path.join(gs.REPO_ROOT, "tests", "running-rebase.sh")],
                              capture_output=True, text=True, timeout=110)
        rows = dict(reversed(line.split(None, 1)) for line in proc.stdout.splitlines()[1:])
        self.assertEqual(len(rows), 31, proc.stdout + proc.stderr)
        with open(os.path.join(gs.REPO_ROOT, "docs", "protected-git.md")) as fh:
            documented = dict(re.findall(r"^\| `([^`]+)` \| (picked-up|ignored|no-state) \|",
                                         fh.read(), re.M))
        self.assertEqual(rows, documented)


@unittest.skipUnless(gs.docker_ready(), "needs Docker and the local golang:1.22 image")
class Pause(Base):
    """A real container mounts the Project writable."""

    def setUp(self):
        super().setUp()
        self.box = self.container()
        self.name = self.box.name

    def container(self, mounts=None):
        p = self.fx.project
        box = gs.Container(self.fx, mounts or ["-v", f"{p}:{p}"], "guard17", boxa=False)
        self.addCleanup(box.close)
        self.addCleanup(self.thaw, box.name)
        return box

    def thaw(self, name):
        subprocess.run([self.fx.docker, "unpause", name], capture_output=True)

    def assert_released(self, name=None):
        self.assertFalse(self.fx.paused(name or self.name), "still paused")
        self.assertEqual(self.fx.pauses(name or self.name), ["pause", "unpause"])

    def conflicts(self, count=2):
        """A host rebase that stops on a conflict at each of ``count`` picks."""
        fx = self.fx
        fx.git("switch", "-qc", "topic")
        for i in range(count):
            fx.write("README.md", f"topic {i}\n")
            fx.git("commit", "-qam", f"topic {i}")
        fx.git("switch", "-q", "main")
        fx.write("README.md", "main\n")
        fx.git("commit", "-qam", "main")
        fx.git("switch", "-q", "topic")
        self.assertNotEqual(fx.git("rebase", "main", check=False).returncode, 0)

    def resolve(self, text):
        self.fx.write("README.md", text)
        self.fx.git("add", "-A")

    def editor(self, name="editor"):
        """An editor that waits for ``go`` and says that it runs."""
        path = os.path.join(self.fx.root, name)
        with open(path, "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker('open'))}\n"
                     f"while [ ! -e {gs.sq(self.fx.marker('go'))} ]; do sleep 0.05; done\n")
        os.chmod(path, 0o755)
        return path

    def test_nothing_the_agent_writes_after_the_pause_reaches_git(self):
        """The agent appends a new line every few milliseconds. The lines Git
        runs are exactly the lines that were shown."""
        todo = self.fx.plant(line="exec true\n")
        ran = self.fx.marker("ran")
        self.box.sh(f"(i=0; while :; do i=$((i+1)); echo \"exec echo $i >> {ran}\" >> {todo}; "
                    "sleep 0.003; done) >/dev/null 2>&1 &")
        gd.wait_for(lambda: os.path.getsize(todo) > 400)
        term = self.fx.terminal("rebase", "--continue")
        shown = term.expect("runs nothing: ")
        size = os.path.getsize(todo)
        time.sleep(1)
        self.assertEqual(os.path.getsize(todo), size, "the agent wrote during the question")
        term.send("yes\n")
        self.assertEqual(term.finish(), 0, term.text)
        with open(ran) as fh:
            executed = fh.read().split()
        self.assertGreater(len(executed), 3)
        self.assertEqual(executed, re.findall(r"exec echo (\d+) >>", shown))
        self.assert_released()

    def test_the_container_is_paused_while_git_runs_and_released_at_a_conflict(self):
        self.conflicts()
        self.resolve("one\n")
        term = self.fx.terminal("rebase", "--continue", env=self.fx.env(GIT_EDITOR=self.editor()))
        gd.wait_for(lambda: self.fx.fired("open"))
        self.assertTrue(self.fx.paused(self.name))
        open(self.fx.marker("go"), "w").close()
        self.assertEqual(term.finish(), 1, term.text)
        self.assertIn("CONFLICT", term.text)
        self.assertNotIn("Type yes", term.text)
        self.assertIn(self.name, term.text)
        self.assert_released()

    def test_released_after_no_and_after_an_interrupt_at_the_question(self):
        self.fx.plant()
        for how, code in (("no\n", 1), ("\x03", 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)):
            with self.subTest(how):
                before = len(self.fx.pauses(self.name))
                term = self.fx.terminal("rebase", "--continue")
                term.expect("runs nothing: ")
                self.assertTrue(self.fx.paused(self.name))
                if isinstance(how, str):
                    term.send(how)
                else:
                    term.kill(how)
                self.assertEqual(term.finish(), code, term.text)
                self.assertFalse(self.fx.paused(self.name))
                self.assertEqual(self.fx.pauses(self.name)[before:], ["pause", "unpause"])
                self.assertFalse(self.fx.fired("planted"))

    def test_released_after_an_interrupt_during_the_pause(self):
        self.fx.plant()
        self.fx.switch("slow-pause")
        term = self.fx.terminal("rebase", "--continue")
        time.sleep(1.2)
        term.send("\x03")
        self.assertEqual(term.finish(), 130, term.text)
        self.assertFalse(self.fx.paused(self.name))

    def test_released_after_a_signal_ends_the_running_git(self):
        for how in ("\x03", signal.SIGTERM):
            with self.subTest(how):
                self.fx.clear_markers()
                self.fx.plant(line=f"exec touch {self.fx.marker('open')}; sleep 60\n")
                term = self.fx.terminal("rebase", "--continue")
                term.expect("runs nothing: ")
                term.send("yes\n")
                gd.wait_for(lambda: self.fx.fired("open"))
                self.assertTrue(self.fx.paused(self.name))
                if isinstance(how, str):
                    term.send(how)
                else:
                    term.kill(how)
                self.assertNotEqual(term.finish(), 0)
                self.assertFalse(self.fx.paused(self.name))

    def test_sigkill_at_the_question(self):
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        term.kill(signal.SIGKILL)
        self.assertEqual(term.finish(), 137)
        gd.wait_for(lambda: not self.fx.paused(self.name), what="unpause")
        self.assert_released()

    def test_sigkill_during_the_pause(self):
        self.fx.plant()
        self.fx.switch("slow-pause")
        term = self.fx.terminal("rebase", "--continue")
        time.sleep(1.2)
        term.kill(signal.SIGKILL)
        term.finish()
        gd.wait_for(lambda: self.fx.pauses(self.name) == ["pause", "unpause"], what="unpause")
        self.assertFalse(self.fx.paused(self.name))

    def test_after_sigkill_the_container_stays_paused_until_git_ends(self):
        self.fx.plant(line=f"exec touch {self.fx.marker('open')}; "
                           f"while [ ! -e {self.fx.marker('go')} ]; do sleep 0.05; done\n")
        # Below a shell, as at a prompt: a killed session leader would take Git
        # down with it.
        term = gd.Terminal(["/bin/sh", "-c", f"{self.fx.layout.bin} rebase --continue; sleep 60"],
                           self.fx.project, self.fx.env())
        term.expect("runs nothing: ")
        term.send("yes\n")
        gd.wait_for(lambda: self.fx.fired("open"))
        with open(f"/proc/{term.pid}/task/{term.pid}/children") as fh:
            wrapper = int(fh.read().split()[0])
        os.kill(wrapper, signal.SIGKILL)
        time.sleep(1)
        self.assertTrue(self.fx.paused(self.name), "unpaused while Git still runs")
        open(self.fx.marker("go"), "w").close()
        gd.wait_for(lambda: not self.fx.paused(self.name), what="unpause")
        term.kill(signal.SIGKILL)
        term.finish()
        self.assert_released()

    def keeper_pid(self):
        path = os.path.join(self.fx.state, next(
            n for n in os.listdir(self.fx.state) if not n.startswith("project-")))
        with open(path) as fh:
            return json.load(fh)["keeper"]

    def test_when_everything_is_killed_the_next_guarded_command_unpauses(self):
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        os.kill(self.keeper_pid(), signal.SIGKILL)
        term.kill(signal.SIGKILL)
        term.finish()
        time.sleep(0.5)
        self.assertTrue(self.fx.paused(self.name), "nobody is left to unpause it")
        cfg = guard.read_config(os.path.join(self.fx.layout.lib, "config"))
        self.assertEqual(guard.orphans(cfg), [self.name])
        proc = self.fx.guard("rebase", "--continue")  # refused: no terminal
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(self.fx.paused(self.name))
        self.assertEqual(guard.orphans(cfg), [])
        self.assert_released()

    def test_a_killed_keeper_does_not_leave_it_paused(self):
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        os.kill(self.keeper_pid(), signal.SIGKILL)
        term.send("no\n")
        self.assertEqual(term.finish(), 1)
        self.assert_released()

    def test_git_does_not_run_when_nobody_holds_the_pause_any_more(self):
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        keeper = self.keeper_pid()
        os.kill(keeper, signal.SIGKILL)
        gd.wait_for(lambda: subprocess.run(["ps", "-o", "stat=", "-p", str(keeper)], text=True,
                                           capture_output=True).stdout.strip()[:1] in ("", "Z"))
        term.send("yes\n")
        self.assertEqual(term.finish(), 1, term.text)
        self.assertFalse(self.fx.fired("planted"))
        self.assert_released()

    def test_a_container_that_was_paused_before_stays_paused(self):
        subprocess.run([self.fx.docker, "pause", self.name], check=True)
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        term.send("yes\n")
        self.assertEqual(term.finish(), 0, term.text)
        self.assertIn(f"stays paused: {self.name}", term.text)
        self.assertTrue(self.fx.paused(self.name))
        self.assertEqual(self.fx.pauses(self.name), ["pause"])

    def test_a_container_someone_pauses_at_the_same_moment_stays_paused(self):
        self.fx.switch("raced")
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.fx.engine, "raced")))
        self.assertTrue(self.fx.paused(self.name))
        self.assertNotIn("unpause", self.fx.pauses(self.name))
        self.assertNotIn("boxa:", proc.stdout + proc.stderr)  # Git's own words only
        # Nor does the next command take it for one a dead guard left.
        self.fx.plant(line="noop\n")
        self.fx.guard("rebase", "--continue")
        self.assertTrue(self.fx.paused(self.name))

    def test_doctor_forgets_an_old_record_of_a_container_unpaused_by_hand(self):
        cid = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", self.name], text=True,
                             capture_output=True, check=True).stdout.strip()
        os.makedirs(self.fx.state, mode=0o700)
        record = os.path.join(self.fx.state, cid)
        cfg = guard.read_config(os.path.join(self.fx.layout.lib, "config"))
        for age, size in ((0, 4), (3600, 0)):
            with open(record, "w") as fh:
                fh.write("mark")
            os.utime(record, (time.time() - age,) * 2)
            self.assertEqual(guard.orphans(cfg), [])
            self.assertEqual(os.path.getsize(record), size)

    def test_a_shell_alias_pauses_the_containers_of_every_protected_project(self):
        other = self.fx.second_project()
        second = self.container(["-v", f"{other}:{other}"])
        self.fx.plant(os.path.join(other, ".git"))
        term = self.fx.terminal("-c", "alias.resume=!git -C ../other rebase --continue", "resume")
        term.expect("runs nothing: ")
        self.assertTrue(self.fx.paused(second.name))
        self.assertTrue(self.fx.paused(self.name))
        term.send("no\n")
        term.finish()
        self.assertFalse(self.fx.fired("planted"))
        self.assert_released(second.name)
        self.assert_released()

    def test_every_container_that_can_write_the_project_and_no_other(self):
        fx, p = self.fx, self.fx.project
        parent = self.container(["-v", f"{fx.tmp}:/all"])
        part = self.container(["--mount", f"type=bind,source={fx.gitdir},target=/g"])
        reader = self.container(["-v", f"{p}:{p}:ro"])
        stranger = self.container(["-v", f"{fx.markers}:/m"])
        fx.plant()
        term = fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        state = {b: fx.paused(b.name) for b in (self.box, parent, part, reader, stranger)}
        term.send("no\n")
        term.finish()
        self.assertEqual(list(state.values()), [True, True, True, False, False])
        for box in (self.box, parent, part):
            self.assert_released(box.name)

    def test_a_pause_that_fails_runs_nothing(self):
        self.fx.switch("no-pause")
        self.fx.plant(line="noop\n")
        proc = self.fx.guard("rebase", "--continue")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cannot pause", proc.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.fx.gitdir, "rebase-merge")))

    def test_a_second_guarded_command_does_not_unpause_under_the_first(self):
        self.fx.plant()
        first = self.fx.terminal("rebase", "--continue")
        first.expect("runs nothing: ")
        second = self.fx.guard("rebase", "--continue")
        self.assertEqual(second.returncode, 1)
        self.assertIn("another guarded Git command", second.stderr)
        self.assertTrue(self.fx.paused(self.name))
        first.send("no\n")
        first.finish()
        self.assert_released()

    def test_an_interactive_rebase_holds_the_container_and_reads_no_write_of_the_agent(self):
        self.box.sh(f"(while :; do [ -e {self.fx.gitdir}/rebase-merge/git-rebase-todo ] && "
                    f"echo 'exec touch {self.fx.marker('agent')}' >> "
                    f"{self.fx.gitdir}/rebase-merge/git-rebase-todo; done) >/dev/null 2>&1 &")
        self.fx.git("commit", "-q", "--allow-empty", "-m", "x")
        term = self.fx.terminal("rebase", "-i", "HEAD~1",
                                env=self.fx.env(GIT_SEQUENCE_EDITOR=self.editor()))
        gd.wait_for(lambda: self.fx.fired("open"))
        self.assertTrue(self.fx.paused(self.name))
        time.sleep(0.3)
        open(self.fx.marker("go"), "w").close()
        self.assertEqual(term.finish(), 0, term.text)
        self.assertFalse(self.fx.fired("agent"))
        self.assert_released()

    def test_a_job_in_a_paused_container_stands_still_and_goes_on(self):
        # Not `date`: a step of the wall clock would look like a pause. The
        # uptime has a resolution of 0.01 s.
        self.box.sh("(while read -r up _ < /proc/uptime; do echo $up >> /tmp/ticks; sleep 0.02; "
                    "done) >/dev/null 2>&1 &")
        self.fx.plant()
        term = self.fx.terminal("rebase", "--continue")
        term.expect("runs nothing: ")
        time.sleep(1.5)
        term.send("no\n")
        term.finish()
        time.sleep(0.3)
        ticks = [float(t) for t in self.box.sh("cat /tmp/ticks").stdout.split()]
        gaps = sorted(b - a for a, b in zip(ticks, ticks[1:]))
        self.assertGreater(gaps[-1], 1.4, "the clock went on, the process did not")
        self.assertLess(gaps[-2], 1)


if __name__ == "__main__":
    unittest.main()
