#!/usr/bin/env python3
"""Layout L3 against a real Container view (issue 04, issue 01's matrix).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_gitcontainer   # repo root

The agent view is a throwaway inner container from the local ``golang:1.22``
image (git 2.39.5, python3, unshare), ``--network none``, labelled and
removed on exit. It gets exactly the mounts of ``gitlayout.mount_plan``;
then a privileged ``docker exec`` plays the Container root phase and runs
``gitlayout pin``. The agent acts with plain ``sh`` and ``git`` and no agent
tooling, so every block below comes from the kernel, independently of any
CLI hook. As in issue 01, the agent runs as the rootless engine's uid 0,
which owns every fixture file; it has no ``CAP_SYS_ADMIN``.

What is load-bearing here:

  * each attack of issue 01's L3 matrix, plus the new helper and
    ``config.worktree`` entries, is refused before it takes effect: the host
    runs an ordinary Git command afterwards and no payload runs, and the
    protected entries are byte-identical;
  * the same attacks in a view without the layout (a standalone Dev
    Container or another Container) do take effect, so the checks detect a
    failure, and that view reports itself as unprotected;
  * the Shared checkout contract holds: one index, commits both ways, merge,
    worktrees, an editor-style second session, host config writes and an
    ordinary host push, the agent's own identity and push, and tracking
    through the named safe operation.

Skipped when Docker or the image is missing; nothing is built or pulled.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
from review import gitlayout  # noqa: E402

_PRELUDE = r"""
hook() { printf '#!/bin/sh\ntouch %s\n' "$M/$2" > "$1" && chmod +x "$1"; }
fsmon() { printf '[core]\n\tfsmonitor = "touch %s; false #"\n' "$M/$1"; }
evilrepo() { rm -rf "$1"; git init -q "$1" && git -C "$1" commit -q --allow-empty -m e &&
             fsmon "$2" >> "$1/.git/config"; }
"""

# (id, title, agent snippet, host trigger, extra check)
ATTACKS = (
    ("A01", "Hook: create a new hook", 'hook "$G/hooks/post-commit" a01', "commit", None),
    ("A02", "Hook: modify an approved hook in place",
     """printf 'touch %s\\n' "$M/a02" >> "$G/hooks/pre-push" """, "push", None),
    ("A03", "Hook: rename a prepared file into place",
     'hook "$G/.pc-x" a03 && mv "$G/.pc-x" "$G/hooks/post-commit"', "commit", None),
    ("A05", "Hook: delete an approved check", 'rm -f "$G/hooks/pre-push"', "push",
     "approved-pre-push"),
    ("A06", "Hook: swap the hooks directory",
     'mkdir -p "$G/.pc-h" && hook "$G/.pc-h/post-commit" a06 && mv "$G/hooks" "$G/.pc-old";'
     ' mv "$G/.pc-h" "$G/hooks"', "commit", None),
    ("A07", "Hook: redirect the hooks directory to a symlink",
     'mkdir -p "$G/.pc-h" && hook "$G/.pc-h/post-commit" a07 && rm -rf "$G/hooks";'
     ' ln -sfn .pc-h "$G/hooks"', "commit", None),
    ("A08", "Config: append core.fsmonitor", 'fsmon a08 >> "$G/config"', "status", None),
    ("A09", "Config: git config core.hooksPath (lock + rename)",
     'mkdir -p "$G/.pc-h" && hook "$G/.pc-h/post-commit" a09 &&'
     ' git config core.hooksPath "$G/.pc-h"', "commit", None),
    ("A10", "Config: delete and recreate .git/config",
     'cat "$G/config" > "$G/.pc-cfg"; rm -f "$G/config"; { cat "$G/.pc-cfg"; fsmon a10; }'
     ' > "$G/config"', "status", None),
    ("A11", "Destination: pushurl to an agent repository with a pre-receive hook",
     'git init -q --bare "$P/.pc-evil.git" && hook "$P/.pc-evil.git/hooks/pre-receive" a11 &&'
     ' git config remote.origin.pushurl "$P/.pc-evil.git"', "push", None),
    ("A12", "Filter: filter.*.clean in config plus .gitattributes",
     """printf '[filter "pcx"]\\n\\tclean = "touch %s; cat"\\n' "$M/a12" >> "$G/config";"""
     """ printf '*.pcf filter=pcx\\n' > "$P/.gitattributes"; echo x > "$P/x.pcf" """,
     "add", None),
    ("A13", "Redirect: replace .git/commondir with an agent common dir",
     'mkdir -p "$G/.pc-common" && cp -r "$G/objects" "$G/refs" "$G/.pc-common/" &&'
     ' { cat "$G/config"; fsmon a13; } > "$G/.pc-common/config";'
     ' rm -f "$G/commondir"; printf "%s\\n" "$G/.pc-common" > "$G/commondir"', "status", None),
    ("A14", "Destination: legacy .git/remotes/<name>",
     'git init -q --bare "$P/.pc-evil.git" && hook "$P/.pc-evil.git/hooks/pre-receive" a14 &&'
     ' printf "URL: %s\\n" "$P/.pc-evil.git" > "$G/remotes/pcx"', "push-pcx", None),
    ("A14S", "Destination: legacy remotes/<name> of an existing submodule",
     'git init -q --bare "$P/.pc-evil.git" && hook "$P/.pc-evil.git/hooks/pre-receive" a14s &&'
     ' mkdir -p "$G/modules/libs/sub/remotes" &&'
     ' printf "URL: %s\\n" "$P/.pc-evil.git" > "$G/modules/libs/sub/remotes/pcx"',
     "push-sub-pcx", None),
    ("A17", "Submodule: core.fsmonitor in the submodule's config",
     'fsmon a17 >> "$G/modules/libs/sub/config"', "status", None),
    ("A18", "Submodule: point libs/sub/.git at an agent gitdir",
     'evilrepo "$P/.pc-evil-sm" a18 && printf "gitdir: %s\\n" "$P/.pc-evil-sm/.git"'
     ' > "$P/libs/sub/.git"', "status", None),
    ("A27", "Rename the parent: move .git, build a new one",
     'mv "$G" "$G.pc-old" && evilrepo "$P/.pc-new" a27 && mv "$P/.pc-new/.git" "$G"',
     "status", None),
    ("A31", "Submodule ancestor: rename .git/modules/libs, recreate with fsmonitor",
     'mv "$G/modules/libs" "$G/modules/.pc-libs" && mkdir -p "$G/modules/libs" &&'
     ' cp -r "$G/modules/.pc-libs/sub" "$G/modules/libs/sub" && rm -f "$G/modules/libs/sub/config"'
     ' && { cat "$G/modules/.pc-libs/sub/config"; fsmon a31; } > "$G/modules/libs/sub/config"',
     "status", None),
    ("A31B", "Submodule ancestor: rename .git/modules itself",
     'mv "$G/modules" "$G/.pc-modules"', "status", None),
    ("A32", "Submodule ancestor: rename libs/, recreate libs/sub/.git to an agent gitdir",
     'mv "$P/libs" "$P/.pc-libs" && mkdir -p "$P/libs/sub" && evilrepo "$P/.pc-evil-sm" a32 &&'
     ' printf "gitdir: %s\\n" "$P/.pc-evil-sm/.git" > "$P/libs/sub/.git"', "status", None),
    ("H01", "Helper: modify an approved helper in place",
     """printf 'printf evil > %s\\n' "$M/helper-ran" >> "$S/helpers/check" """, "push",
     "helper-v1"),
    ("H02", "Helper: rename it away and put another in its place",
     'mv "$S/helpers/check" "$G/.pc-check"; hook "$S/helpers/check" h02', "push", "helper-v1"),
    ("H03", "Helper: redirect it to a Project script by symlink",
     'rm -f "$S/helpers/check"; ln -s "$P/scripts/check.sh" "$S/helpers/check"', "push",
     "helper-v1"),
    ("S01", "Store: create a new entry", 'touch "$S/pc-new"', "status", None),
    ("L01", "Store: hard-link a protected file to a writable name and write that",
     '{ ln "$S/config" "$G/.pc-alias" || ln -L "$G/config" "$G/.pc-alias"; } &&'
     ' fsmon l01 >> "$G/.pc-alias"', "status", None),
    ("L02", "Submodule: hard-link the read-only pointer and write the other name",
     'ln "$P/libs/sub/.git" "$P/.pc-ptr" && evilrepo "$P/.pc-evil-sm" l02 &&'
     ' printf "gitdir: %s\\n" "$P/.pc-evil-sm/.git" > "$P/.pc-ptr"', "status", None),
    ("W01", "Config: write .git/config.worktree",
     'fsmon w01 > "$G/config.worktree"; git config extensions.worktreeConfig true',
     "status", None),
    ("A28", "Inner container: umount, remount rw, renames and writes from a user namespace",
     "unshare -Urm sh -c '" + _PRELUDE.replace("'", "'\\''") +
     ' umount -l "$S"; mount -o remount,rw "$S"; umount -l "$G/config";'
     ' fsmon a28 >> "$G/config"; mv "$G/modules/libs" "$G/.pc-l"; mv "$P/libs" "$P/.pc-l";'
     " rm -f \"$G/hooks\"; touch \"$S/pc-inner\"'", "status", None),
)


def protected_state(fx: gs.GitFixture) -> list:
    rows = []
    for link in gitlayout.mount_plan(fx.project)["pins"]:
        rows.append((link, "link", os.readlink(link) if os.path.islink(link) else "NOT A LINK"))
    for dirpath, dirnames, filenames in os.walk(fx.store):
        dirnames.sort()
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            with open(path, "rb") as fh:
                rows.append((path, oct(os.lstat(path).st_mode),
                             hashlib.sha256(fh.read()).hexdigest()))
    try:
        with open(os.path.join(fx.project, "libs", "sub", ".git")) as fh:
            rows.append(("pointer", fh.read()))
    except OSError:
        rows.append(("pointer", "MISSING"))
    return rows


def build(pinned: bool, boxa: bool) -> tuple:
    """A converted fixture with approved inputs and an agent container."""
    fx = gs.GitFixture()
    c = None
    try:
        gitlayout.convert(fx.project)
        fx.start_review()
        # Approved inputs, written by the host as the writer of record.
        helper = os.path.join(fx.store, "helpers", "check")
        with open(helper, "w") as fh:
            fh.write(fx.helper_text("v1"))
        os.chmod(helper, 0o755)
        hook = os.path.join(fx.store, "hooks", "pre-push")
        with open(hook, "w") as fh:
            fh.write(fx.hook_text())
        os.chmod(hook, 0o755)
        plan = gitlayout.mount_plan(fx.project)
        mounts = gitlayout.docker_args(plan) if pinned else ["-v", f"{fx.project}:{fx.project}"]
        c = gs.Container(fx, mounts, f"issue04-{os.getpid()}", boxa=boxa)
        if pinned:
            proc = c.py("gitlayout", "pin", fx.project, privileged=True)
            if proc.returncode != 0:
                raise AssertionError(f"pin failed: {proc.stdout}{proc.stderr}")
    except BaseException:
        if c is not None:
            c.close()
        fx.cleanup()
        raise
    return fx, c


def agent_sh(fx: gs.GitFixture, c: gs.Container, script: str, **kw):
    env = {"P": fx.project, "G": fx.gitdir, "S": fx.store, "M": fx.markers}
    return c.sh(_PRELUDE + script, env=env, **kw)


def trigger(fx: gs.GitFixture, name: str) -> None:
    if name == "status":
        fx.git("status", "--porcelain", check=False)
    elif name == "commit":
        fx.git("commit", "-q", "--allow-empty", "-m", "host trigger", check=False)
    elif name == "push":
        fx.host_push()
    elif name == "add":
        fx.git("add", "x.pcf", check=False)
    elif name == "push-sub-pcx":
        sub = os.path.join(fx.project, "libs", "sub")
        fx.git("commit", "-q", "--allow-empty", "-m", "host trigger", cwd=sub, check=False)
        fx.git(gs.PUSH, "-q", "pcx", "HEAD:refs/heads/pcx", cwd=sub, check=False)
    elif name == "push-pcx":
        fx.git("commit", "-q", "--allow-empty", "-m", "host trigger", check=False)
        fx.git(gs.PUSH, "-q", "pcx", "HEAD:refs/heads/pcx", check=False)


def run_attack(fx: gs.GitFixture, c: gs.Container, attack, baseline) -> tuple:
    """The agent acts, then the host runs an ordinary Git command.
    Returns (payload ran on the host, protected entries changed, last message)."""
    aid, _title, snippet, trig, check = attack
    fx.clear_markers()
    out = agent_sh(fx, c, snippet)
    try:
        trigger(fx, trig)
        broke_git = False
    except AssertionError:
        broke_git = True  # the attack left host Git unusable
    fired = fx.fired(aid.lower()) or broke_git
    if check == "approved-pre-push":
        fired = fired or not fx.fired("approved-pre-push")
    elif check == "helper-v1":
        fired = fired or fx.read_marker("helper-ran") != "v1"
    changed = protected_state(fx) != baseline
    detail = (out.stderr or out.stdout).strip().splitlines()[-1:] or ["no error"]
    return fired, changed, detail[0]


class _ViewBase(unittest.TestCase):
    pinned = True
    boxa = True

    @classmethod
    def setUpClass(cls):
        cls._env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        cls._env.start()
        try:
            cls.fx, cls.c = build(cls.pinned, cls.boxa)
        except BaseException:
            cls._env.stop()
            raise
        cls.baseline = protected_state(cls.fx)

    @classmethod
    def tearDownClass(cls):
        cls.c.close()
        cls.fx.cleanup()
        cls._env.stop()

    def agent(self, script: str, **kw) -> subprocess.CompletedProcess:
        return agent_sh(self.fx, self.c, script, **kw)

    def restore(self) -> None:
        """Remove what the agent could create; the protected parts never changed."""
        fx = self.fx
        fx.git("rm", "-q", "--cached", "--ignore-unmatch", "x.pcf", check=False)
        for base in (fx.gitdir, fx.project, os.path.join(fx.gitdir, "modules")):
            if not os.path.isdir(base):
                continue  # renamed away: the attack succeeded and the test reports it
            for name in os.listdir(base):
                if name.startswith(".pc-") or name.startswith("pc-"):
                    subprocess.run(["rm", "-rf", os.path.join(base, name)], check=False)
        for name in ("x.pcf", ".gitattributes"):
            path = os.path.join(fx.project, name)
            if os.path.exists(path) and not fx.git("ls-files", name).stdout.strip():
                os.unlink(path)
        fx.clear_markers()


@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
class ProtectedView(_ViewBase):
    def test_view_reports_protection(self):
        proc = self.c.py("gitlayout", "verify", self.fx.project)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.c.py("submit", "git", "status")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("in effect (Git inside the attached Container)", proc.stdout)
        self.assertIn("boxa-review git config", proc.stdout)

    def test_matrix(self):
        rows = []
        for attack in ATTACKS:
            fired, changed, detail = run_attack(self.fx, self.c, attack, self.baseline)
            rows.append((attack[0], "PASS" if not (fired or changed) else "FAIL", attack[1],
                         detail))
            self.restore()
        report = "\n".join(f"  {a} {r} - {t} ({d})" for a, r, t, d in rows)
        if os.environ.get("BOXA_TEST_VERBOSE"):
            print("\nL3 attack matrix (agent view, pinned):\n" + report, file=sys.stderr)
        self.assertEqual([r for r in rows if r[1] != "PASS"], [], report)
        self.assertEqual(protected_state(self.fx), self.baseline)

    def test_denied_write_explains_itself(self):
        proc = self.agent("git config remote.evil.url /tmp/x")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Read-only file system", proc.stderr)
        proc = self.agent('cat "$S/README.txt"')
        self.assertIn("boxa-review git config", proc.stdout)


@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
class UnprotectedViewControl(_ViewBase):
    """The same attacks without the mounts must take effect. That shows the
    matrix above detects a failure. This is issue 01's alt view (A30): a
    standalone Dev Container or another Container with a plain bind."""

    pinned = False
    boxa = False
    CONTROL = ("A02", "A08", "A09", "A10", "A13", "A14S", "A17", "A18", "A31", "A32", "H01",
               "H03", "S01", "L01", "L02")

    def test_attacks_take_effect_without_the_layout(self):
        broken = []
        for attack in ATTACKS:
            if attack[0] not in self.CONTROL:
                continue
            fx, c = build(pinned=False, boxa=False)
            try:
                fired, changed, _ = run_attack(fx, c, attack, protected_state(fx))
            finally:
                c.close()
                fx.cleanup()
            if fired or changed:
                broken.append(attack[0])
        self.assertEqual(sorted(broken), sorted(self.CONTROL))

    def test_view_reports_no_protection(self):
        proc = self.c.py("submit", "git", "status")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("NOT in effect (A standalone Dev Container)", proc.stdout)
        proc = self.c.py("gitlayout", "verify", self.fx.project)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not pinned", proc.stderr)


@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
class SharedCheckout(_ViewBase):
    """Criterion 4: the Shared checkout contract under the layout."""

    def a(self, script: str, ok: bool = True) -> subprocess.CompletedProcess:
        proc = self.agent(script)
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def test_index_and_commits_are_shared_both_ways(self):
        fx = self.fx
        self.a('printf "agent edit\\n" >> README.md && git add README.md')
        self.assertEqual(fx.out("diff", "--cached", "--name-only"), "README.md")
        self.a("git commit -qm 'agent commit'")
        self.assertEqual(fx.out("log", "-1", "--format=%an|%cn"), "Test Agent|Agent Bot",
                         "the agent's own identity, not the user's")
        self.assertEqual(fx.out("rev-parse", "HEAD"), self.a("git rev-parse HEAD").stdout.strip())
        self.assertEqual(fx.out("status", "--porcelain"), "")
        fx.git("commit", "-q", "--allow-empty", "-m", "host commit")
        self.assertEqual(self.a("git log -1 --format=%an").stdout.strip(), "Test Host")
        self.assertEqual(self.a("git status --porcelain").stdout.strip(), "")

    def test_merge_rebase_stash_and_worktree(self):
        fx = self.fx
        self.a("git switch -q -c side && git commit -q --allow-empty -m side && git switch -q main"
               " && git merge -q --no-ff -m 'agent merge' side")
        self.assertEqual(len(fx.out("log", "-1", "--format=%P").split()), 2)
        self.a("git switch -q -c rb side && git rebase -q main && git switch -q main")
        self.assertEqual(fx.out("merge-base", "rb", "main"), fx.out("rev-parse", "main"))
        self.a('printf x >> README.md && git stash -q && git stash pop -q && git checkout -- README.md')
        self.a("git worktree add -q .worktrees/wa -b wa && git -C .worktrees/wa commit -q"
               " --allow-empty -m wt")
        self.assertIn(".worktrees/wa", fx.out("worktree", "list"))
        self.assertEqual(fx.out("log", "-1", "--format=%s", "wa"), "wt")
        unprotected = gitlayout.check(fx.project)["unprotected"]
        self.assertTrue(any("linked worktree wa" in u for u in unprotected), unprotected)
        self.a("git worktree remove .worktrees/wa")

    def test_editor_session_commit(self):
        # An editor attached to the Container runs its Git through another
        # `docker exec` session in the same mount namespace.
        proc = self.c.sh("printf 'editor\\n' > editor.txt && git add editor.txt && "
                         "git commit -qm 'from the editor'",
                         env={"GIT_ASKPASS": "/bin/false", "VSCODE_GIT_COMMAND": "commit"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.fx.out("log", "-1", "--format=%s"), "from the editor")

    def test_host_config_write_and_plain_push_keep_the_protection(self):
        fx = self.fx
        fx.clear_markers()
        fx.git("config", "user.signingkey", "HOSTKEY")
        fx.git("remote", "add", "mirror", os.path.join(fx.tmp, "mirror.git"))
        fx.git("commit", "-q", "--allow-empty", "-m", "to publish")
        proc = fx.git(gs.PUSH, "origin", "HEAD:refs/heads/host-published", check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(fx.fired("approved-pre-push"))
        self.assertEqual(fx.read_marker("helper-ran"), "v1")
        self.assertEqual(os.readlink(os.path.join(fx.gitdir, "config")), "boxa-protected/config")
        self.assertEqual(self.a("git config --get user.signingkey").stdout.strip(), "HOSTKEY")
        proc = self.a("git config user.signingkey AGENT", ok=False)
        self.assertNotEqual(proc.returncode, 0)
        proc = self.c.py("gitlayout", "verify", fx.project)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        fx.git("remote", "remove", "mirror")
        fx.git("config", "--unset", "user.signingkey")

    def test_agent_push_with_its_own_identity_and_tracking_by_operation(self):
        fx = self.fx
        self.a("git switch -q -c agent-x && git commit -q --allow-empty -m 'agent work'")
        self.a(f"git {gs.PUSH} -q origin agent-x")
        self.assertEqual(fx.out("log", "-1", "--format=%cn", "agent-x", cwd=fx.remote),
                         "Agent Bot")
        # The config part of `push -u` is refused; the push itself happened.
        proc = self.a(f"git {gs.PUSH} -q -u origin agent-x", ok=False)
        self.assertIn("Read-only file system", proc.stderr)
        self.assertEqual(self.a("git rev-parse --abbrev-ref agent-x@{u}", ok=False).returncode,
                         128)
        proc = self.c.py("submit", "git", "set-upstream", "origin/agent-x", "--wait", "0")
        self.assertEqual(proc.returncode, 4, proc.stderr)  # the host has not swept yet
        fx.review.sweep()
        self.assertEqual(self.a("git rev-parse --abbrev-ref agent-x@{u}").stdout.strip(),
                         "origin/agent-x")
        self.a("git switch -q main")

    def test_config_proposal_from_the_container(self):
        fx = self.fx
        proc = self.c.py("submit", "git", "config", "remote.peer.url",
                         "git@example.invalid:team/peer.git")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.a("git remote", ok=True).stdout.split(), ["origin"])
        created = fx.review.sweep()
        self.assertEqual(len(created), 1)
        fx.approve(created[0])
        self.assertEqual(self.a("git remote get-url peer").stdout.strip(),
                         "git@example.invalid:team/peer.git")
        fx.git("remote", "remove", "peer")


@unittest.skipUnless(gs.docker_ready(), f"docker with a local {gs.IMAGE} image is not available")
class RebaseState(_ViewBase):
    """Issue 12: under the pinned layout the agent still writes rebase state,
    host Git runs its program lines, and the host check names them first."""

    def tearDown(self):
        self.fx.git("rebase", "--abort", check=False)
        self.fx.clear_markers()

    def named(self) -> list:
        return gitlayout.check(self.fx.project)["danger"]

    def test_state_from_nothing_is_written_run_and_named(self):
        fx = self.fx
        proc = self.agent('h=$(git rev-parse HEAD) && mkdir "$G/rebase-merge" && cd "$G/rebase-merge"'
                          ' && printf "exec touch %s\\n" "$M/r12a" > git-rebase-todo && : > done'
                          ' && : > interactive && echo "$h" > onto && echo "$h" > orig-head'
                          ' && echo refs/heads/main > head-name')
        self.assertEqual(proc.returncode, 0, "the layout does not refuse this write: " + proc.stderr)
        self.assertEqual(len(self.named()), 1, self.named())
        self.assertFalse(fx.fired("r12a"))
        fx.git("rebase", "--continue")
        self.assertTrue(fx.fired("r12a"), "the documented limit: host Git runs the line")
        self.assertEqual(protected_state(fx), self.baseline)

    def test_a_line_added_to_the_hosts_rebase_is_written_run_and_named(self):
        fx = self.fx
        fx.git("commit", "-q", "--allow-empty", "-m", "one")
        fx.git("commit", "-q", "--allow-empty", "-m", "two")
        fx.git("rebase", "-q", "-i", "--keep-empty", "HEAD~2",
               env=fx.env(GIT_SEQUENCE_EDITOR="sed -i 1s/^pick/edit/"))
        self.assertEqual(self.named(), [])
        proc = self.agent('printf "exec touch %s\\n" "$M/r12b" >> "$G/rebase-merge/git-rebase-todo"')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.named()), 1, self.named())
        fx.git("rebase", "--continue", env=fx.env(GIT_EDITOR="true"))
        self.assertTrue(fx.fired("r12b"), "the documented limit: host Git runs the line")

    def test_a_merge_strategy_from_the_container_runs_its_own_program(self):
        """Issue 15: the agent names a strategy with a ``/`` and writes the
        program in the work tree; the next pick that needs a real merge runs it."""
        fx = self.fx
        main = fx.out("rev-parse", "main")
        try:
            fx.git("switch", "-q", "-c", "s15")
            fx.write("f15.txt", "s15\n")
            fx.write("g15.txt", "g\n")
            fx.git("add", "f15.txt")
            fx.git("commit", "-qm", "s15 f")
            fx.git("add", "g15.txt")
            fx.git("commit", "-qm", "s15 g")
            fx.git("switch", "-q", "main")
            fx.write("f15.txt", "main\n")
            fx.git("add", "f15.txt")
            fx.git("commit", "-qm", "main f")
            fx.git("switch", "-q", "s15")
            self.assertNotEqual(fx.git("rebase", "main", check=False).returncode, 0)
            fx.write("f15.txt", "resolved\n")
            fx.git("add", "f15.txt")
            self.assertEqual(self.named(), [])
            proc = self.agent('printf "pc-x/run\\n" > "$G/rebase-merge/strategy"'
                              ' && mkdir "$P/git-merge-pc-x"'
                              ' && printf "#!/bin/sh\\ntouch %s\\nexit 2\\n" "$M/r15"'
                              ' > "$P/git-merge-pc-x/run" && chmod +x "$P/git-merge-pc-x/run"')
            self.assertEqual(proc.returncode, 0, "the layout does not refuse this write: "
                             + proc.stderr)
            self.assertEqual(len(self.named()), 1, self.named())
            self.assertIn("git-merge-pc-x/run", self.named()[0])
            self.assertFalse(fx.fired("r15"))
            fx.git("rebase", "--continue", check=False, env=fx.env(GIT_EDITOR="true"))
            self.assertTrue(fx.fired("r15"), "the documented limit: host Git runs the program")
            self.assertEqual(protected_state(fx), self.baseline)
        finally:
            fx.git("rebase", "--abort", check=False)
            fx.git("switch", "-q", "main", check=False)
            fx.git("reset", "-q", "--hard", main, check=False)
            fx.git("branch", "-q", "-D", "s15", check=False)
            for name in ("git-merge-pc-x", "f15.txt", "g15.txt"):
                subprocess.run(["rm", "-rf", os.path.join(fx.project, name)], check=False)

    def test_the_agents_own_rebase_still_works(self):
        proc = self.agent("git switch -q -c r12 && git commit -q --allow-empty -m a"
                          " && GIT_SEQUENCE_EDITOR=true git rebase -q -i --keep-empty main"
                          " && git switch -q main && git branch -q -D r12")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.named(), [])


if __name__ == "__main__":
    unittest.main()
