#!/usr/bin/env python3
"""Layout L3 on the host: conversion, revert, failed setup, check (issue 04).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_gitlayout   # repo root

Every case works on a disposable checkout in a fresh temporary directory
(see ``git_support``). What is load-bearing here:

  * the conversion is reversible to the same ``.git`` tree, and existing
    hooks stay byte-identical with the same mode;
  * a failure at any step, and a SIGKILL at any step followed by ``revert``,
    leaves a checkout that plain Git uses as before;
  * plain host Git works through the links: status, commit with a hook, an
    ordinary push to the local bare fixture, ``git config``, ``remote add``
    and ``push -u`` keep the layout intact;
  * unsupported repository layouts are refused before anything changes;
  * ``check`` reports a broken layout as an error and names what it cannot
    protect;
  * the environment table names Git in WSL, the attached Container, a
    standalone Dev Container and Windows Git over a UNC path, each with a
    reason.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
from review import gitlayout  # noqa: E402
from review.gitlayout import LayoutError  # noqa: E402


class Base(unittest.TestCase):
    submodule = True

    def setUp(self):
        self.fx = gs.GitFixture(submodule=self.submodule)
        self.addCleanup(self.fx.cleanup)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)

    def add_user_hook(self, name="pre-commit", mode=0o755):
        path = os.path.join(self.fx.gitdir, "hooks", name)
        with open(path, "w") as fh:
            fh.write(f"#!/bin/sh\n# the user's own hook\ntouch {gs.sq(self.fx.marker(name))}\n")
        os.chmod(path, mode)
        return path

    def git_works(self):
        self.fx.git("status", "--porcelain")
        self.assertEqual(self.fx.out("config", "--get", "remote.origin.url"), self.fx.remote)
        self.assertEqual(self.fx.out("rev-parse", "--abbrev-ref", "main@{u}"), "origin/main")


class ConvertAndRevert(Base):
    def test_round_trip_restores_the_same_tree_and_keeps_hooks_untouched(self):
        self.add_user_hook("pre-commit")
        self.add_user_hook("post-merge", mode=0o644)  # present but disabled
        before = self.fx.tree_state()
        plan = gitlayout.convert(self.fx.project)
        self.assertEqual(plan["state"], "complete")
        for name in ("config", "config.worktree", "hooks", "commondir", "remotes", "branches"):
            self.assertEqual(os.readlink(os.path.join(self.fx.gitdir, name)),
                             f"boxa-protected/{name}")
        sub = os.path.join(self.fx.gitdir, "modules", "libs", "sub", "config")
        self.assertEqual(os.readlink(sub), "../../../boxa-protected/modules/libs/sub/config")
        # Existing hooks: same bytes, same mode, still where Git looks.
        for name, mode in (("pre-commit", 0o755), ("post-merge", 0o644)):
            path = os.path.join(self.fx.store, "hooks", name)
            self.assertEqual(os.stat(path).st_mode & 0o777, mode)
            with open(path) as fh:
                self.assertIn("the user's own hook", fh.read())
        self.git_works()
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])
        gitlayout.revert(self.fx.project)
        self.assertEqual(self.fx.tree_state(), before)
        self.git_works()

    def test_host_git_works_through_the_links_and_keeps_the_layout(self):
        self.add_user_hook("pre-commit")
        gitlayout.convert(self.fx.project)
        with open(os.path.join(self.fx.store, "hooks", "pre-push"), "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker('pre-push'))}\n")
        os.chmod(os.path.join(self.fx.store, "hooks", "pre-push"), 0o755)
        self.fx.git("commit", "-q", "--allow-empty", "-m", "host commit")
        self.assertTrue(self.fx.fired("pre-commit"), "the user's hook still runs on the host")
        proc = self.fx.host_push("host-branch")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.fx.fired("pre-push"))
        self.assertEqual(self.fx.out("rev-parse", "HEAD"),
                         self.fx.out("rev-parse", "refs/heads/host-branch", cwd=self.fx.remote))
        # Ordinary host writes go through the link into the store.
        self.fx.git("config", "user.signingkey", "ABC")
        self.fx.git("remote", "add", "mirror", os.path.join(self.fx.tmp, "mirror.git"))
        self.fx.git("switch", "-q", "-c", "topic")
        self.fx.git(gs.PUSH, "-q", "-u", "origin", "topic")
        self.fx.git("config", "--unset", "user.signingkey")
        self.assertEqual(self.fx.out("rev-parse", "--abbrev-ref", "topic@{u}"), "origin/topic")
        self.assertEqual(os.readlink(os.path.join(self.fx.gitdir, "config")),
                         "boxa-protected/config")
        with open(os.path.join(self.fx.store, "config")) as fh:
            self.assertIn('[remote "mirror"]', fh.read())
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_revert_refuses_while_approved_helpers_exist(self):
        gitlayout.convert(self.fx.project)
        with open(os.path.join(self.fx.store, "helpers", "check"), "w") as fh:
            fh.write("#!/bin/sh\n")
        with self.assertRaises(LayoutError) as cm:
            gitlayout.revert(self.fx.project)
        self.assertEqual(cm.exception.code, "helpers")
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_hard_links_made_before_the_conversion_stay_outside_the_store(self):
        # First-round review finding 1: before the conversion the Container
        # can give any file of .git a second name. Every file that enters the
        # store is a fresh copy, so the second name no longer reaches it.
        hook = self.add_user_hook("pre-commit")
        g = self.fx.gitdir
        sub_remotes = os.path.join(g, "modules", "libs", "sub", "remotes")
        os.makedirs(sub_remotes, exist_ok=True)
        legacy = os.path.join(sub_remotes, "deploy")
        with open(legacy, "w") as fh:
            fh.write(f"URL: {self.fx.remote}\n")
        aliases = {os.path.join(g, "config"): "config", hook: "hook",
                   os.path.join(g, "modules", "libs", "sub", "config"): "subcfg",
                   legacy: "legacy"}
        for src, name in aliases.items():
            os.link(src, os.path.join(g, f"pc-alias-{name}"))
        before = self.fx.tree_state()
        gitlayout.convert(self.fx.project)
        gitlayout.revert(self.fx.project)
        self.assertEqual(self.fx.tree_state(), before, "the round trip keeps every name")
        gitlayout.convert(self.fx.project)
        for dirpath, _dirs, files in os.walk(self.fx.store):
            for name in files:
                path = os.path.join(dirpath, name)
                self.assertEqual(os.lstat(path).st_nlink, 1, path)
        # The Container now writes every old name.
        with open(os.path.join(g, "pc-alias-config"), "a") as fh:
            fh.write(f'[core]\n\tfsmonitor = "touch {self.fx.marker("fsmon")}; false #"\n')
        with open(os.path.join(g, "pc-alias-hook"), "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker('alias-hook'))}\n")
        with open(os.path.join(g, "pc-alias-subcfg"), "a") as fh:
            fh.write(f'[core]\n\tfsmonitor = "touch {self.fx.marker("sub-fsmon")}; false #"\n')
        with open(os.path.join(g, "pc-alias-legacy"), "w") as fh:
            fh.write("URL: /nonexistent/evil.git\n")
        self.fx.git("status", "--porcelain")
        self.fx.git("commit", "-q", "--allow-empty", "-m", "host commit")
        self.assertFalse(self.fx.fired("fsmon"))
        self.assertFalse(self.fx.fired("sub-fsmon"))
        self.assertFalse(self.fx.fired("alias-hook"))
        self.assertTrue(self.fx.fired("pre-commit"), "the stored copy of the hook runs")
        with open(os.path.join(self.fx.store, "modules", "libs", "sub", "remotes", "deploy")) as fh:
            self.assertEqual(fh.read(), f"URL: {self.fx.remote}\n")
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_a_hard_link_to_a_submodule_pointer_stays_outside_the_layout(self):
        # Second-round review finding 1: the pointer is protected by a
        # read-only mount, not by the store, and gets a fresh inode too.
        sub = os.path.join(self.fx.project, "libs", "sub")
        pointer = os.path.join(sub, ".git")
        alias = os.path.join(self.fx.gitdir, "pc-pointer-alias")
        os.link(pointer, alias)
        before = self.fx.tree_state()
        gitlayout.convert(self.fx.project)
        gitlayout.revert(self.fx.project)
        self.assertEqual(self.fx.tree_state(), before)
        gitlayout.convert(self.fx.project)
        self.assertEqual(os.lstat(pointer).st_nlink, 1)
        evil = os.path.join(self.fx.tmp, "evil-sub")
        self.fx.git("init", "-q", evil)
        with open(os.path.join(evil, ".git", "config"), "a") as fh:
            fh.write(f'[core]\n\tfsmonitor = "touch {self.fx.marker("sub-fsmon")}; false #"\n')
        with open(alias, "w") as fh:  # the Container writes the old name
            fh.write(f"gitdir: {evil}/.git\n")
        self.fx.git("status", "--porcelain", cwd=sub)
        self.fx.git("status", "--porcelain")
        self.assertFalse(self.fx.fired("sub-fsmon"))
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_revert_keeps_what_the_host_added_since(self):
        gitlayout.convert(self.fx.project)
        self.fx.git("config", "--worktree", "core.sparseCheckout", "false", check=False)
        with open(os.path.join(self.fx.store, "remotes", "legacy"), "w") as fh:
            fh.write(f"URL: {self.fx.remote}\n")
        gitlayout.revert(self.fx.project)
        self.assertTrue(os.path.isfile(os.path.join(self.fx.gitdir, "remotes", "legacy")))
        self.git_works()


class FailedSetup(Base):
    """A failure or a crash at any step leaves a usable checkout."""

    def checkpoints(self):
        seen = []
        with mock.patch.object(gitlayout, "_checkpoint", side_effect=seen.append):
            gitlayout.convert(self.fx.project)
        gitlayout.revert(self.fx.project)
        return seen

    def test_failure_at_every_step_rolls_back(self):
        self.add_user_hook("pre-commit")
        before = self.fx.tree_state()
        names = self.checkpoints()
        self.assertGreater(len(names), 20)
        for name in names:
            with self.subTest(step=name):
                def boom(n, target=name):
                    if n == target:
                        raise OSError(5, "injected failure")
                with mock.patch.object(gitlayout, "_checkpoint", side_effect=boom):
                    with self.assertRaises(OSError):
                        gitlayout.convert(self.fx.project)
                self.assertEqual(self.fx.tree_state(), before)
                self.git_works()

    def test_failed_verification_rolls_back(self):
        before = self.fx.tree_state()
        with mock.patch.object(gitlayout, "_host_git_ok", return_value="injected: unreadable"):
            with self.assertRaises(LayoutError) as cm:
                gitlayout.convert(self.fx.project)
        self.assertIn("rolled back", str(cm.exception))
        self.assertEqual(self.fx.tree_state(), before)
        self.git_works()

    def test_sigkill_at_every_directory_and_pointer_step_then_revert(self):
        # Second-round review finding 2: a kill while the discarded original
        # directory is being deleted must not make revert drop the complete
        # copy. Several files in each directory, a kill at each step.
        for gd in (self.fx.gitdir, os.path.join(self.fx.gitdir, "modules", "libs", "sub")):
            for name in os.listdir(os.path.join(gd, "hooks")):
                os.unlink(os.path.join(gd, "hooks", name))
            for d, names in (("hooks", ("pre-commit", "pre-push", "post-merge")),
                             ("remotes", ("one", "two")), ("branches", ("old", "older"))):
                os.makedirs(os.path.join(gd, d), exist_ok=True)
                for n in names:
                    with open(os.path.join(gd, d, n), "w") as fh:
                        fh.write(f"# {d}/{n}\n")
                    os.chmod(os.path.join(gd, d, n), 0o755 if d == "hooks" else 0o644)
        before = self.fx.tree_state()
        names = [n for n in self.checkpoints()
                 if n.split(":", 1)[0] in ("aside", "swap", "discard", "remove", "pointer-copy",
                                           "pointer")]
        self.assertEqual(len([n for n in names if n.startswith("remove:")]), 14)
        for name in names:
            with self.subTest(step=name):
                code = textwrap.dedent(f"""
                    import os, signal, sys
                    sys.path.insert(0, {gs.SCRIPTS!r})
                    from review import gitlayout
                    def kill(n):
                        if n == {name!r}:
                            os.kill(os.getpid(), signal.SIGKILL)
                    gitlayout._checkpoint = kill
                    gitlayout.convert({self.fx.project!r})
                """)
                proc = subprocess.run([sys.executable, "-c", code], env=self.fx.env(),
                                      capture_output=True, timeout=60)
                self.assertEqual(proc.returncode, -signal.SIGKILL, proc.stderr)
                gitlayout.revert(self.fx.project)
                self.assertEqual(self.fx.tree_state(), before)
                self.git_works()

    def test_sigkill_at_every_step_then_revert(self):
        self.add_user_hook("pre-commit")
        before = self.fx.tree_state()
        names = self.checkpoints()
        for name in names[::3] + names[-2:]:
            with self.subTest(step=name):
                code = textwrap.dedent(f"""
                    import os, signal, sys
                    sys.path.insert(0, {gs.SCRIPTS!r})
                    from review import gitlayout
                    def kill(n):
                        if n == {name!r}:
                            os.kill(os.getpid(), signal.SIGKILL)
                    gitlayout._checkpoint = kill
                    gitlayout.convert({self.fx.project!r})
                """)
                proc = subprocess.run([sys.executable, "-c", code], env=self.fx.env(),
                                      capture_output=True, timeout=60)
                self.assertEqual(proc.returncode, -signal.SIGKILL, proc.stderr)
                self.fx.git("status", "--porcelain")  # usable even before the revert
                # An interrupted conversion is never reported as protected.
                self.assertTrue(gitlayout.check(self.fx.project)["errors"])
                gitlayout.revert(self.fx.project)
                self.assertEqual(self.fx.tree_state(), before)
                self.git_works()


class Unsupported(Base):
    def refused(self, needle):
        before = self.fx.tree_state()
        with self.assertRaises(LayoutError) as cm:
            gitlayout.convert(self.fx.project)
        self.assertIn(needle, str(cm.exception))
        self.assertEqual(self.fx.tree_state(), before)
        self.assertFalse(os.path.exists(self.fx.store))

    def test_hooks_path(self):
        self.fx.git("config", "core.hooksPath", ".husky")
        self.refused("core.hooksPath")

    def test_include(self):
        self.fx.git("config", "include.path", "../shared.cfg")
        self.refused("include")

    def test_include_if(self):
        self.fx.git("config", "includeIf.gitdir:/x/.path", "y.cfg")
        self.refused("include")

    def test_hook_symlink_into_the_work_tree(self):
        os.symlink("../../scripts/check.sh", os.path.join(self.fx.gitdir, "hooks", "pre-commit"))
        self.refused("symlink")

    def test_submodule_config_worktree_include(self):
        # First-round review finding 2: an existing submodule's
        # config.worktree enters the store and is checked like its config.
        sub = os.path.join(self.fx.project, "libs", "sub")
        self.fx.git("config", "extensions.worktreeConfig", "true", cwd=sub)
        with open(os.path.join(self.fx.gitdir, "modules", "libs", "sub", "config.worktree"),
                  "w") as fh:
            fh.write(f"[include]\n\tpath = {self.fx.project}/agent.cfg\n")
        self.refused("modules/libs/sub/config.worktree has include.path")

    def test_submodule_legacy_remote_symlink(self):
        remotes = os.path.join(self.fx.gitdir, "modules", "libs", "sub", "remotes")
        os.makedirs(remotes, exist_ok=True)
        os.symlink("../../../../scripts/check.sh", os.path.join(remotes, "deploy"))
        self.refused("modules/libs/sub/remotes/deploy is a symlink")

    def test_an_error_of_the_final_check_rolls_back(self):
        # A key the preflight does not look at but the host check refuses:
        # the conversion checks its own result and undoes itself.
        self.fx.git("config", "extensions.worktreeConfig", "true")
        with open(os.path.join(self.fx.gitdir, "config.worktree"), "w") as fh:
            fh.write(f"[core]\n\tworktree = {self.fx.project}\n")
        self.refused("core.worktree")

    def test_linked_worktrees(self):
        self.fx.git("worktree", "add", "-q", ".worktrees/wa", "-b", "wa")
        self.refused("linked worktrees")

    def test_core_worktree(self):
        self.fx.git("config", "core.worktree", self.fx.project)
        self.refused("core.worktree")

    def test_bare(self):
        self.fx.git("config", "core.bare", "true")
        self.refused("bare")

    def test_nested_submodules(self):
        os.makedirs(os.path.join(self.fx.gitdir, "modules", "libs", "sub", "modules", "x",
                                 "objects"))
        with open(os.path.join(self.fx.gitdir, "modules", "libs", "sub", "modules", "x", "HEAD"),
                  "w") as fh:
            fh.write("ref: refs/heads/main\n")
        self.refused("nested submodules")

    def test_linked_worktree_or_submodule_checkout_as_project(self):
        sub = os.path.join(self.fx.project, "libs", "sub")
        with self.assertRaises(LayoutError) as cm:
            gitlayout.convert(sub)
        self.assertIn(".git is a file", str(cm.exception))

    def test_windows_drive(self):
        with self.assertRaises(LayoutError) as cm:
            gitlayout.preflight("/mnt/c/Users/me/app")
        self.assertIn("/mnt", str(cm.exception))

    def test_already_converted(self):
        gitlayout.convert(self.fx.project)
        with self.assertRaises(LayoutError) as cm:
            gitlayout.convert(self.fx.project)
        self.assertEqual(cm.exception.code, "exists")
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])


class Check(Base):
    def setUp(self):
        super().setUp()
        gitlayout.convert(self.fx.project)

    def test_a_replaced_link_is_an_error(self):
        # A host tool that writes by rename onto the name replaces the link.
        cfg = os.path.join(self.fx.gitdir, "config")
        with open(cfg) as fh:
            data = fh.read()
        os.unlink(cfg)
        with open(cfg, "w") as fh:
            fh.write(data)
        errors = gitlayout.check(self.fx.project)["errors"]
        self.assertTrue(any(".git/config is not the Boxa link" in e for e in errors), errors)

    def test_a_host_hooks_path_is_an_error(self):
        self.fx.git("config", "core.hooksPath", ".husky")
        errors = gitlayout.check(self.fx.project)["errors"]
        self.assertTrue(any("core.hookspath" in e.lower() for e in errors), errors)

    def test_hook_calling_a_project_script_is_named_unprotected(self):
        hook = os.path.join(self.fx.store, "hooks", "pre-push")
        with open(hook, "w") as fh:
            fh.write(f"#!/bin/sh\n{gs.sq(os.path.join(self.fx.project, 'scripts', 'check.sh'))}\n")
        os.chmod(hook, 0o755)
        result = gitlayout.check(self.fx.project)
        self.assertEqual(result["errors"], [])
        self.assertTrue(any("scripts/check.sh" in u for u in result["unprotected"]),
                        result["unprotected"])

    def test_a_store_file_with_another_name_is_an_error(self):
        outside = os.path.join(self.fx.tmp, "alias")
        os.link(os.path.join(self.fx.store, "config"), outside)
        errors = gitlayout.check(self.fx.project)["errors"]
        self.assertTrue(any("boxa-protected/config has 2 names" in e for e in errors), errors)
        os.unlink(outside)
        hook = os.path.join(self.fx.store, "hooks", "pre-push")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.link(hook, outside)
        errors = gitlayout.check(self.fx.project)["errors"]
        self.assertTrue(any("boxa-protected/hooks/pre-push has 2 names" in e for e in errors),
                        errors)

    def test_every_protected_name_outside_the_store_has_one_link(self):
        # The protected paths outside the store: the links at the usual
        # paths and each submodule's .git pointer. (The self-bound
        # directories cannot have a second name.)
        outside = os.path.join(self.fx.tmp, "alias")
        mountinfo = os.path.join(self.fx.tmp, "mountinfo")
        with open(mountinfo, "w") as fh:
            fh.write(f"1 0 8:1 / {self.fx.project} rw,relatime - ext4 /dev/sda rw\n")
        for path, shown in ((os.path.join(self.fx.project, "libs", "sub", ".git"), "libs/sub/.git"),
                            (os.path.join(self.fx.gitdir, "config"), ".git/config"),
                            (os.path.join(self.fx.gitdir, "modules", "libs", "sub", "hooks"),
                             ".git/modules/libs/sub/hooks")):
            with self.subTest(path=shown):
                os.link(path, outside, follow_symlinks=False)
                try:
                    errors = gitlayout.check(self.fx.project)["errors"]
                    self.assertTrue(any(f"{shown} has 2 names" in e for e in errors), errors)
                    problems = gitlayout.verify_view(self.fx.project, mountinfo)
                    self.assertTrue(any(f"{shown} has 2 names" in p for p in problems), problems)
                finally:
                    os.unlink(outside)
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_new_linked_worktree_is_named_unprotected(self):
        self.fx.git("worktree", "add", "-q", ".worktrees/wa", "-b", "wa")
        unprotected = gitlayout.check(self.fx.project)["unprotected"]
        self.assertTrue(any("linked worktree wa" in u for u in unprotected), unprotected)

    def test_mount_plan_covers_every_ancestor(self):
        plan = gitlayout.mount_plan(self.fx.project)
        binds = {b["path"]: b["readonly"] for b in plan["binds"]}
        p, g = self.fx.project, self.fx.gitdir
        self.assertEqual(binds, {
            g: False, self.fx.store: True, f"{g}/modules": False, f"{g}/modules/libs": False,
            f"{g}/modules/libs/sub": False, f"{p}/libs": False, f"{p}/libs/sub": False,
            f"{p}/libs/sub/.git": True})
        self.assertIn(f"{g}/modules/libs/sub/hooks", plan["pins"])
        self.assertIn(f"{g}/modules/libs/sub/remotes", plan["pins"])
        self.assertEqual(len(plan["pins"]), 12)


class Environments(unittest.TestCase):
    def env(self, platform="linux", env=None, files=(), version=""):
        return gitlayout.environment(env or {}, platform, exists=lambda p: p in files,
                                     read=lambda p: version)

    def test_each_named_environment(self):
        self.assertEqual(self.env("win32"), "windows-git")
        self.assertEqual(self.env(env={"MSYSTEM": "MINGW64"}), "windows-git")
        self.assertEqual(self.env(files=("/.dockerenv",), env={"REMOTE_CONTAINERS": "true"}),
                         "devcontainer")
        self.assertEqual(self.env(files=("/.dockerenv",), env={"BOXA_PROJECT_NAME": "app"}),
                         "boxa-container")
        self.assertEqual(self.env(env={"WSL_DISTRO_NAME": "Ubuntu"}), "wsl-host")
        self.assertEqual(self.env(version="Linux 6.18-microsoft-standard-WSL2"), "wsl-host")
        self.assertEqual(self.env(), "linux-host")
        self.assertEqual(self.env("darwin"), "macos-host")

    def test_unsupported_ones_carry_a_reason(self):
        for name in ("devcontainer", "windows-git", "linux-host", "macos-host"):
            label, supported, reason = gitlayout.ENVIRONMENTS[name]
            self.assertFalse(supported, name)
            self.assertIn("No protection is claimed" if name != "windows-git" else "H08", reason)
        self.assertTrue(gitlayout.ENVIRONMENTS["wsl-host"][1])

    def test_view_verification_applies_the_host_check(self):
        # First-round review finding 2: the pin verification refuses an
        # include in the store, as the host check does.
        fx = gs.GitFixture(submodule=False)
        self.addCleanup(fx.cleanup)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"}):
            gitlayout.convert(fx.project)
            with open(os.path.join(fx.store, "config"), "a") as fh:
                fh.write(f"[include]\n\tpath = {fx.project}/agent.cfg\n")
            mountinfo = os.path.join(fx.tmp, "mountinfo")
            with open(mountinfo, "w") as fh:
                fh.write(f"1 0 8:1 / {fx.project} rw,relatime - ext4 /dev/sda rw\n")
            problems = gitlayout.verify_view(fx.project, mountinfo)
        self.assertTrue(any("include.path" in p for p in problems), problems)

    def test_a_view_without_the_mounts_is_unprotected(self):
        fx = gs.GitFixture(submodule=False)
        self.addCleanup(fx.cleanup)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"}):
            gitlayout.convert(fx.project)
        mountinfo = os.path.join(fx.tmp, "mountinfo")
        with open(mountinfo, "w") as fh:
            fh.write(f"1 0 8:1 / {fx.project} rw,relatime - ext4 /dev/sda rw\n")
        problems = gitlayout.verify_view(fx.project, mountinfo)
        self.assertTrue(any("not a mount point" in p for p in problems), problems)
        self.assertTrue(any("not pinned" in p for p in problems), problems)
        self.assertTrue(any("writable here" in p for p in problems), problems)

    def test_a_covered_mount_does_not_count(self):
        # Issue 16: the MCP broker mounts the Project again. The covered
        # mounts stay in the table with the same paths.
        fx = gs.GitFixture(submodule=False)
        self.addCleanup(fx.cleanup)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"}):
            gitlayout.convert(fx.project)
            plan = gitlayout.mount_plan(fx.project)
        rows = ["1 0 8:1 / / rw - ext4 /dev/sda rw", f"2 1 8:1 / {fx.project} rw - ext4 /dev/sda rw",
                f"3 2 8:1 / {fx.gitdir} rw - ext4 /dev/sda rw",
                f"4 3 8:1 / {fx.store} ro - ext4 /dev/sda rw"]
        rows += [f"{i} 3 8:1 / {p} rw - ext4 /dev/sda rw" for i, p in enumerate(plan["pins"], 5)]
        mountinfo = os.path.join(fx.tmp, "mountinfo")

        def view(*more: str) -> dict:
            with open(mountinfo, "w") as fh:
                fh.write("\n".join(rows + list(more)) + "\n")
            return gitlayout._mounts(mountinfo)

        self.assertEqual(view(), {"/": False, fx.project: False, fx.gitdir: False, fx.store: True,
                                  **{p: False for p in plan["pins"]}})
        cover = f"90 2 8:1 / {fx.project} rw - ext4 /dev/sda rw"
        self.assertEqual(view(cover), {"/": False, fx.project: False})
        # A mount on top of a mount: the upper one decides.
        self.assertFalse(view(f"90 4 8:1 / {fx.store} rw - ext4 /dev/sda rw")[fx.store])



class RebaseState(Base):
    """Issue 12: the layout cannot protect rebase state, so the check names it.

    Each case also runs host Git, so the reader of the to-do stays in line
    with what Git executes."""

    def setUp(self):
        super().setUp()
        gitlayout.convert(self.fx.project)
        self.todo = os.path.join(self.fx.gitdir, "rebase-merge", "git-rebase-todo")

    def state_from_nothing(self, todo: str, gitdir=None) -> None:
        """What a Container user can write without any rebase running."""
        gitdir = gitdir or self.fx.gitdir
        head = self.fx.out("rev-parse", "HEAD", cwd=os.path.dirname(gitdir)
                           if gitdir == self.fx.gitdir else self.fx.project)
        state = os.path.join(gitdir, "rebase-merge")
        os.mkdir(state)
        for name, text in (("git-rebase-todo", todo), ("done", ""), ("onto", head + "\n"),
                           ("orig-head", head + "\n"), ("head-name", "refs/heads/main\n"),
                           ("interactive", "")):
            with open(os.path.join(state, name), "w") as fh:
                fh.write(text)

    def host_rebase_stopped(self) -> None:
        env = self.fx.env(GIT_SEQUENCE_EDITOR="sed -i 1s/^pick/edit/")
        self.fx.git("rebase", "-q", "-i", "HEAD~1", env=env)
        self.assertTrue(os.path.exists(self.todo))

    def findings(self) -> list:
        result = gitlayout.check(self.fx.project)
        self.assertEqual(result["errors"], [])
        self.assertFalse([u for u in result["unprotected"] if "git-rebase-todo" in u])
        return result["danger"]

    def test_no_rebase_and_a_rebase_without_program_lines_are_silent(self):
        self.assertEqual(self.findings(), [])
        self.host_rebase_stopped()
        self.assertEqual(self.findings(), [])
        self.fx.git("rebase", "--continue", env=self.fx.env(GIT_EDITOR="true"))
        self.assertEqual(self.findings(), [])

    def test_state_written_from_nothing_runs_on_the_host_and_is_named(self):
        self.state_from_nothing(f"exec touch {gs.sq(self.fx.marker('r1'))}\n")
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn("1 program line(s)", found[0])
        self.assertIn("r1", found[0])
        self.assertFalse(self.fx.fired("r1"), "the check itself runs nothing")
        self.fx.git("rebase", "--continue")
        self.assertTrue(self.fx.fired("r1"), "the limit: host Git runs the line")
        self.assertEqual(self.findings(), [])

    def test_a_line_added_to_the_hosts_own_rebase_is_named(self):
        self.host_rebase_stopped()
        with open(self.todo, "a") as fh:
            fh.write(f"  x touch {gs.sq(self.fx.marker('r2'))}\n# exec in a comment\n")
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn("1 program line(s)", found[0])
        self.fx.git("rebase", "--continue", env=self.fx.env(GIT_EDITOR="true"))
        self.assertTrue(self.fx.fired("r2"), "Git accepts the short form after leading blanks")

    def test_abort_runs_nothing(self):
        self.host_rebase_stopped()
        with open(self.todo, "a") as fh:
            fh.write(f"exec touch {gs.sq(self.fx.marker('r3'))}\n")
        self.fx.git("rebase", "--abort")
        self.assertFalse(self.fx.fired("r3"))
        self.assertEqual(self.findings(), [])

    def test_control_characters_never_reach_the_terminal(self):
        self.state_from_nothing("exec echo \x1b[2J\x1b]0;title\x07 ok\n" + "exec true\n" * 7)
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertNotIn("\x1b", found[0])
        self.assertNotIn("\x07", found[0])
        self.assertIn("8 program line(s)", found[0])

    def test_every_program_line_is_shown_in_full_or_the_report_says_it_is_not(self):
        long_tail = "exec true " + "a" * 900 + " ; touch END-OF-LONG-LINE\n"
        self.state_from_nothing("".join(f"exec echo line-{i}\n" for i in range(40)) + long_tail)
        found = self.findings()
        for i in range(40):
            self.assertIn(f"exec echo line-{i}\n", found[0] + "\n")
        self.assertIn("END-OF-LONG-LINE", found[0])
        self.assertNotIn("INCOMPLETE", found[0])
        self.fx.git("rebase", "--abort")
        self.state_from_nothing("exec echo x\n" * (gitlayout._SHOWN_LINES + 1))
        self.assertIn("THIS LIST IS INCOMPLETE", self.findings()[0])
        self.fx.git("rebase", "--abort")
        self.state_from_nothing("exec " + "b" * (gitlayout._SHOWN_CHARS + 1) + "\n")
        self.assertIn("THIS LIST IS INCOMPLETE", self.findings()[0])

    def test_a_todo_that_is_no_plain_file_is_named(self):
        self.state_from_nothing("")
        elsewhere = os.path.join(self.fx.project, ".pc-todo")
        with open(elsewhere, "w") as fh:
            fh.write(f"exec touch {gs.sq(self.fx.marker('r4'))}\n")
        os.unlink(self.todo)
        os.symlink(elsewhere, self.todo)
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn("commands are unknown", found[0])

    def test_a_submodule_gitdir_is_covered(self):
        sub = os.path.join(self.fx.gitdir, "modules", "libs", "sub")
        self.state_from_nothing("exec true\n", gitdir=sub)
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".git/modules/libs/sub/rebase-merge", found[0])

    def test_the_command_reports_it_first_loudly_and_with_its_own_exit_code(self):
        import contextlib
        import io
        from review import cli
        svc = self.fx.start_review()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.cmd_git_layout(svc, "check", self.fx.project), 0)
        self.assertNotIn("DANGER", out.getvalue())
        self.state_from_nothing(f"exec touch {gs.sq(self.fx.marker('r5'))}\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.cmd_git_layout(svc, "check", self.fx.project), 3)
        text = out.getvalue()
        self.assertTrue(text.startswith("!!!"), text[:200])
        self.assertIn("Boxa could NOT block this", text)
        self.assertIn("r5", text)
        self.assertIn("git rebase --abort", text)
        self.assertTrue(text.rstrip().endswith("!!!"), text[-200:])
        self.assertFalse(self.fx.fired("r5"))

    def test_the_service_warns_once_per_set_of_lines_without_agent_text(self):
        import review_support as rs
        svc, plat = self.fx.start_review(), rs.Recorder()
        self.assertEqual(svc.notify_rebase(plat), 0)
        self.state_from_nothing("exec echo AGENT-TEXT\n")
        self.assertEqual(svc.notify_rebase(plat), 1)
        self.assertEqual(svc.notify_rebase(plat), 0, "not repeated")
        self.assertEqual(plat.notifications, [], "a warning, not a review notification")
        note = plat.warnings[0]
        self.assertNotIn("AGENT-TEXT", note["title"] + note["body"])
        self.assertIn("git rebase --continue", note["body"])
        self.assertIn("abort the rebase", note["body"])
        self.assertIn("DANGER", note["title"])
        self.assertIn("cannot block", note["body"])
        self.assertIn("boxa review show " + svc.states.found()[0][0].id[:8], note["body"])
        self.assertTrue(any("DANGER: rebase state" in line for line in self.fx.log), self.fx.log)
        with open(self.todo, "a") as fh:
            fh.write("exec echo more\n")
        self.assertEqual(svc.notify_rebase(plat), 1, "a changed set")
        self.fx.git("rebase", "--abort")
        self.assertEqual(svc.notify_rebase(plat), 0)
        self.state_from_nothing("exec echo AGENT-TEXT\n")
        self.assertEqual(svc.notify_rebase(plat), 1, "again after it left")


class MergeStrategyState(Base):
    """Issue 15: a merge strategy in rebase or cherry-pick state makes the
    next pick that needs a real merge run ``git-merge-NAME``. A name with a
    ``/`` is a path below the top of the work tree, so the agent can make
    the host run a program it wrote. Each case runs host Git as well."""

    submodule = False

    def setUp(self):
        super().setUp()
        gitlayout.convert(self.fx.project)
        self.bin = os.path.join(self.fx.tmp, "host-bin")
        os.mkdir(self.bin)
        self.strategy = os.path.join(self.fx.gitdir, "rebase-merge", "strategy")
        self.opts = os.path.join(self.fx.gitdir, "sequencer", "opts")
        # main gains a commit that touches f.txt; s15 holds two commits on
        # the old base, the first one in conflict with main. Each pick after
        # the first needs a real merge, never a fast-forward.
        fx = self.fx
        fx.git("switch", "-q", "-c", "s15")
        for name, text in (("f.txt", "s15\n"), ("g.txt", "g\n")):
            fx.write(name, text)
            fx.git("add", name)
            fx.git("commit", "-qm", f"s15 {name}")
        fx.git("switch", "-q", "main")
        fx.write("f.txt", "main\n")
        fx.git("add", "f.txt")
        fx.git("commit", "-qm", "main f.txt")

    def env(self, **extra) -> dict:
        return self.fx.env(PATH=self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
                           GIT_EDITOR="true", **extra)

    def program(self, path: str, marker: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(f"#!/bin/sh\ntouch {gs.sq(self.fx.marker(marker))}\nexit 2\n")
        os.chmod(path, 0o755)

    def host_rebase_stopped(self) -> None:
        """The host's own rebase of s15 onto main, stopped on the conflict."""
        self.fx.git("switch", "-q", "s15")
        proc = self.fx.git("rebase", "main", check=False, env=self.env())
        self.assertNotEqual(proc.returncode, 0, "the first pick stops on the conflict")
        self.fx.write("f.txt", "resolved\n")
        self.fx.git("add", "f.txt")

    def host_cherry_pick_stopped(self, *options: str) -> None:
        """The host's own cherry-pick of s15 onto main, stopped on the conflict."""
        self.fx.git("switch", "-q", "main")
        proc = self.fx.git("cherry-pick", *options, "main..s15", check=False, env=self.env())
        self.assertNotEqual(proc.returncode, 0, "the first pick stops on the conflict")
        self.fx.write("f.txt", "resolved\n")
        self.fx.git("add", "f.txt")

    def findings(self) -> list:
        result = gitlayout.check(self.fx.project)
        self.assertEqual(result["errors"], [])
        return result["danger"]

    def test_a_strategy_from_path_runs_on_rebase_continue_and_is_named(self):
        self.program(os.path.join(self.bin, "git-merge-pc15"), "path-strategy")
        self.host_rebase_stopped()
        self.assertEqual(self.findings(), [])
        with open(self.strategy, "w") as fh:
            fh.write("pc15\n")
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".git/rebase-merge/strategy", found[0])
        self.assertIn("git-merge-pc15 (looked up in PATH)", found[0])
        self.assertIn("git rebase --continue", found[0])
        self.assertFalse(self.fx.fired("path-strategy"), "the check itself runs nothing")
        self.fx.git("rebase", "--continue", check=False, env=self.env())
        self.assertTrue(self.fx.fired("path-strategy"), "the limit: host Git runs the program")

    def test_a_strategy_with_a_slash_runs_a_program_from_the_checkout(self):
        self.host_rebase_stopped()
        self.program(os.path.join(self.fx.project, "git-merge-pc-x", "run"), "checkout-strategy")
        with open(self.strategy, "w") as fh:
            fh.write("pc-x/run\n")
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn("git-merge-pc-x/run (a path below the top of the work tree", found[0])
        # From a subdirectory too: Git runs the program from the top.
        self.fx.git("rebase", "--continue", check=False, env=self.env(),
                    cwd=os.path.join(self.fx.project, "scripts"))
        self.assertTrue(self.fx.fired("checkout-strategy"),
                        "the limit: host Git runs a program the agent wrote")

    def test_abort_runs_nothing(self):
        self.program(os.path.join(self.bin, "git-merge-pc15"), "abort-strategy")
        self.host_rebase_stopped()
        with open(self.strategy, "w") as fh:
            fh.write("pc15\n")
        self.fx.git("rebase", "--abort", env=self.env())
        self.host_cherry_pick_stopped()
        self.fx.git("config", "-f", self.opts, "options.strategy", "pc15")
        self.fx.git("cherry-pick", "--abort", env=self.env())
        self.assertFalse(self.fx.fired("abort-strategy"))
        self.assertEqual(self.findings(), [])

    def test_gits_own_strategies_are_silent(self):
        self.fx.git("switch", "-q", "s15")
        stop_first = self.env(GIT_SEQUENCE_EDITOR="sed -i 1ibreak")
        for args in (("-s", "resolve"), ("-X", "theirs"), ("-s", "ort")):
            self.fx.git("rebase", "-i", *args, "main", env=stop_first)
            self.assertTrue(os.path.exists(self.strategy), args)
            self.assertEqual(self.findings(), [], args)
            self.fx.git("rebase", "--abort", env=self.env())
        self.host_cherry_pick_stopped("--strategy=ort")
        self.assertEqual(self.findings(), [])
        self.fx.git("config", "-f", self.opts, "options.strategy", "octopus")
        self.assertEqual(self.findings(), [])

    def test_a_strategy_in_sequencer_opts_runs_on_cherry_pick_continue_and_is_named(self):
        self.program(os.path.join(self.bin, "git-merge-pc15"), "opts-strategy")
        self.host_cherry_pick_stopped()
        self.assertEqual(self.findings(), [])
        self.fx.git("config", "-f", self.opts, "options.strategy", "pc15")
        found = self.findings()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".git/sequencer/opts: git cherry-pick --continue or --skip would run the "
                      "merge program git-merge-pc15", found[0])
        self.fx.git("cherry-pick", "--continue", check=False, env=self.env())
        self.assertTrue(self.fx.fired("opts-strategy"), "the limit: host Git runs the program")

    def test_an_empty_or_odd_name_is_named_with_control_characters_replaced(self):
        self.host_rebase_stopped()
        with open(self.strategy, "w") as fh:
            fh.write("")
        self.assertIn("git-merge- (looked up in PATH)", self.findings()[0])
        with open(self.strategy, "w") as fh:
            fh.write("x\x1b]0;title\x07\n")
        found = self.findings()
        self.assertNotIn("\x1b", found[0])
        self.assertNotIn("\x07", found[0])
        self.fx.git("rebase", "--abort", env=self.env())
        self.host_cherry_pick_stopped()
        with open(self.opts, "a") as fh:
            fh.write("[broken\n")
        self.assertIn("cannot be read as Git configuration", self.findings()[0])

    def test_the_command_and_the_notification(self):
        import contextlib
        import io
        import review_support as rs
        from review import cli
        svc, plat = self.fx.start_review(), rs.Recorder()
        self.host_cherry_pick_stopped()
        self.fx.git("config", "-f", self.opts, "options.strategy", "AGENT-TEXT")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.cmd_git_layout(svc, "check", self.fx.project), 3)
        text = out.getvalue()
        self.assertTrue(text.startswith("!!!"), text[:200])
        self.assertIn("git-merge-AGENT-TEXT", text)
        self.assertIn("git cherry-pick --abort", text)
        self.assertEqual(svc.notify_rebase(plat), 1)
        note = plat.warnings[0]
        self.assertEqual(note["title"], "DANGER: do NOT continue the cherry-pick yet")
        self.assertNotIn("AGENT-TEXT", note["title"] + note["body"])
        self.assertIn("git cherry-pick --continue", note["body"])
        self.assertIn("abort the cherry-pick", note["body"])
        self.assertTrue(any("DANGER: cherry-pick state" in line for line in self.fx.log),
                        self.fx.log)


if __name__ == "__main__":
    unittest.main()
