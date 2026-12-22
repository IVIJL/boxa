#!/usr/bin/env python3
"""Protected changes to Git inputs through the review flow (issue 04).

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_review_git   # repo root

The checkout is converted to layout L3 and the host review service runs on
a disposable state directory. The agent side is the real ``boxa-review git``
command. What is load-bearing here:

  * configuration, hooks and helpers change only through an approved
    proposal, and approval writes the host's own snapshot into the store;
  * configuration that would move hooks or includes out of the store, run a
    Project file, or point a remote into the Project is refused with an
    explanation, so no approval can make mutable Project content a host
    execution input;
  * a hook or configuration that calls a helper is applied only when that
    helper is already approved (a complete version), and an edit to an
    approved helper alone needs a fresh review; old content keeps running
    until then, and rejection, concurrent replacement, a redirected target
    and a rename never run unapproved content;
  * ``set-upstream`` is the only automatic operation, and it is refused
    whenever the publication destination of the branch would change,
    including through ``insteadOf`` and ``pushInsteadOf`` rewrites.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import git_support as gs  # noqa: E402
from review import gitlayout  # noqa: E402
from review.policy import POLICY_SCHEMA, PolicyError, parse_policy  # noqa: E402
from review.service import DecisionError  # noqa: E402
from review.store import APPLIED  # noqa: E402


class GitReviewBase(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.fx = gs.GitFixture()
        self.addCleanup(self.fx.cleanup)
        gitlayout.convert(self.fx.project)
        self.svc = self.fx.start_review()

    def propose(self, *args):
        proc = self.fx.agent("git", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rid = proc.stdout.strip()
        created = self.svc.sweep()
        return rid, created

    def proposed(self, *args):
        rid, created = self.propose(*args)
        status = self.fx.status(rid)
        self.assertEqual(status["state"], "pending", status)
        self.assertEqual(len(created), 1)
        return created[0]

    def refused(self, *args, reason=None):
        rid, created = self.propose(*args)
        self.assertEqual(created, [])
        status = self.fx.status(rid)
        self.assertEqual(status["state"], "invalid", status)
        if reason:
            self.assertEqual(status["reason"], reason, status)
        self.assertTrue(status.get("detail"), "a denial explains itself")
        return status

    def newfile(self, name, text):
        path = os.path.join(self.fx.tmp, name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def store(self, *parts):
        return os.path.join(self.fx.store, *parts)

    def read(self, path):
        with open(path) as fh:
            return fh.read()


class Policy(unittest.TestCase):
    def test_git_store_must_be_the_projects_store(self):
        from review.paths import default_paths
        paths = default_paths({"HOME": "/home/me"})

        def doc(path, **extra):
            t = {"id": "git", "kind": "git-store", "path": path, "effect": "e",
                 "scopes": ["project"]}
            t.update(extra)
            return json.dumps({"schema": POLICY_SCHEMA, "projects": [
                {"key": "/home/me/app", "targets": [t]}]}).encode()

        parse_policy(doc("/home/me/app/.git/boxa-protected", operations=["set-upstream"]), paths)
        for bad in ("/home/me/app/.git", "/home/me/other/.git/boxa-protected",
                    "/home/me/app/.git/boxa-protected/hooks"):
            with self.assertRaises(PolicyError):
                parse_policy(doc(bad), paths)
        with self.assertRaises(PolicyError):
            parse_policy(doc("/home/me/app/.git/boxa-protected", operations=["remote-add"]),
                         paths)


class ConfigProposals(GitReviewBase):
    def test_config_change_is_reviewed_then_applied_from_the_snapshot(self):
        before = self.read(self.store("config"))
        rec = self.proposed("config", "remote.upstream.url", "https://example.invalid/u.git")
        self.assertEqual(self.read(self.store("config")), before, "nothing before approval")
        self.assertEqual(rec["member"], "config")
        self.assertEqual(rec["destination"], self.store("config"))
        self.fx.approve(rec)
        self.assertEqual(self.fx.out("remote", "get-url", "upstream"),
                         "https://example.invalid/u.git")
        self.assertEqual(os.readlink(os.path.join(self.fx.gitdir, "config")),
                         "boxa-protected/config")
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_unset_through_double_dash(self):
        rec = self.proposed("config", "--", "--unset", "remote.origin.fetch")
        self.fx.approve(rec)
        self.assertEqual(self.fx.git("config", "--get", "remote.origin.fetch",
                                     check=False).returncode, 1)

    def test_refused_configuration(self):
        p = self.fx.project
        cases = [
            (("config", "core.hooksPath", ".husky"), "refused-key"),
            (("config", "core.hooksPath", self.store("hooks")), "refused-key"),
            (("config", "include.path", "../shared.cfg"), "include"),
            (("config", "includeIf.gitdir:/x/.path", "/etc/x.cfg"), "include"),
            (("config", "filter.x.clean", "./scripts/clean.sh"), "project-dependency"),
            (("config", "filter.x.clean", "scripts/check.sh %f"), "project-dependency"),
            (("config", "core.fsmonitor", f"{p}/scripts/check.sh"), "project-dependency"),
            (("config", "core.sshCommand", f"sh -c '{p}/scripts/check.sh'"), "project-dependency"),
            (("config", "alias.t", "!make test"), "project-dependency"),
            (("config", "credential.helper", "!./scripts/check.sh"), "project-dependency"),
            (("config", "gpg.ssh.program", f"{p}/scripts/check.sh"), "project-dependency"),
            (("config", "remote.origin.pushurl", f"{p}/.pc-evil.git"), "project-remote"),
            (("config", "remote.evil.url", "file://" + p + "/x.git"), "project-remote"),
            (("config", "remote.evil.url", "../relative.git"), "project-remote"),
            (("config", "remote.evil.url", "ext::sh -c touch% /tmp/x"), "project-remote"),
            (("config", f"url.{p}/evil.git.pushInsteadOf", self.fx.remote), "project-remote"),
            (("config", "protocol.ext.allow", "always"), "refused-key"),
            (("config", "--submodule", "libs/sub", "core.worktree", "../../../../elsewhere"),
             "refused-key"),
        ]
        before = self.read(self.store("config"))
        for args, reason in cases:
            with self.subTest(args=args):
                status = self.refused(*args, reason=reason)
                self.assertNotIn(before, status["detail"], "the host sends back no content")
        self.assertEqual(self.read(self.store("config")), before)

    def test_remote_urls_are_checked_as_git_resolves_them(self):
        # First-round review finding 4: the raw text of a file URL is not the
        # path Git opens. Git percent-decodes it, ignores a host part and
        # collapses slashes; insteadOf rewrites apply before that.
        p = self.fx.project
        evil = os.path.join(p, ".pc-evil.git")
        self.fx.git("init", "-q", "--bare", evil)
        encoded = "file://" + "".join(f"%{ord(c):02x}" if i == 1 else c for i, c in enumerate(evil))
        forms = (encoded, "file:///" + evil, "file://localhost" + evil, "file://x%2F" + evil[1:],
                 evil.replace("/", "//"), os.path.join(p, "libs", "..", ".pc-evil.git"))
        for url in forms:
            with self.subTest(real_git=url):
                # The real behaviour: Git reaches the Project repository.
                self.assertEqual(self.fx.git("ls-remote", url, check=False).returncode, 0, url)
        parent, name = os.path.split(p)
        cases = [(("config", "remote.origin.pushurl", url), "project-remote") for url in forms]
        cases += [
            # A remote name with a slash is a URL to Git.
            (("config", "branch.main.pushRemote", evil), "project-remote"),
            (("config", "remote.pushDefault", "file://" + evil), "project-remote"),
            # A rewrite whose base is outside the Project, applied to a URL
            # that is not a local path at all.
            (("config", f"url.file://{parent}/.insteadOf", "https://evil.invalid/"), None),
            (("config", "remote.x.url", f"https://evil.invalid/{name}/.pc-evil.git"),
             "project-remote"),
        ]
        for args, reason in cases:
            with self.subTest(args=args):
                if reason is None:
                    self.fx.approve(self.proposed(*args))
                else:
                    self.refused(*args, reason=reason)
        # The host user's own global rewrite counts as well; pushInsteadOf
        # rewrites the URL a push uses when the remote has no pushurl.
        self.fx.git("config", "--global", f"url.file://{parent}/.pushInsteadOf",
                    "https://push.invalid/")
        status = self.refused("config", "remote.y.url", f"https://push.invalid/{name}/x.git",
                              reason="project-remote")
        self.assertIn("Git resolves it to", status["detail"])
        self.fx.approve(self.proposed("config", "remote.z.url", "https://push.invalid/other/x.git"))

    def test_allowed_execution_inputs(self):
        for args in (("credential.helper", "store"), ("core.fsmonitor", "false"),
                     ("gpg.program", "/usr/bin/gpg"), ("remote.peer.url", "git@example.invalid:t/a.git"),
                     ("url.ssh://git@example.invalid/.insteadOf", "https://example.invalid/")):
            with self.subTest(args=args):
                rec = self.proposed("config", *args)
                self.fx.approve(rec)

    def test_submodule_configuration_keeps_its_work_tree(self):
        rec = self.proposed("config", "--submodule", "libs/sub", "user.name", "Sub Host")
        self.fx.approve(rec)
        self.assertEqual(self.fx.out("config", "--get", "user.name",
                                     cwd=os.path.join(self.fx.project, "libs", "sub")), "Sub Host")
        self.fx.git("status", "--porcelain")

    def test_unknown_members_and_targets(self):
        from review.request import build_request
        for member, reason in (("helpers/../config", "schema"), ("hooks/not-a-hook", "unknown-member"),
                               ("modules/nope/config", "unknown-member"), ("objects/info/alternates",
                                                                           "unknown-member"),
                               ("layout.json", "unknown-member"), (None, "member-required")):
            with self.subTest(member=member):
                rid = os.urandom(16).hex()
                raw = build_request(rid, "git", None, b"x\n", None, "", member)
                with open(os.path.join(self.fx.outbox, f"{rid}.json"), "wb") as fh:
                    fh.write(raw)
                self.svc.sweep()
                self.assertEqual(self.fx.status(rid)["reason"], reason)


class HooksAndHelpers(GitReviewBase):
    """Criterion 3: complete approved versions only, fresh review per helper."""

    def install_v1(self):
        helper = self.proposed("helper", "check", "--new",
                               self.newfile("check-v1", self.fx.helper_text("v1")))
        hook = self.proposed("hook", "pre-push", "--new", self.newfile("hook", self.fx.hook_text()))
        self.assertIn("helpers/check", hook["helpers"])
        self.fx.approve(helper)
        self.fx.approve(hook)
        self.assertEqual(os.stat(self.store("hooks", "pre-push")).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(self.store("helpers", "check")).st_mode & 0o777, 0o755)
        self.assertEqual(self.fx.host_push().returncode, 0)
        self.assertEqual(self.fx.read_marker("helper-ran"), "v1")
        self.fx.clear_markers()

    def test_hook_before_its_helper_is_incomplete(self):
        hook = self.proposed("hook", "pre-push", "--new", self.newfile("hook", self.fx.hook_text()))
        with self.assertRaises(DecisionError) as cm:
            self.fx.approve(hook)
        self.assertIn("helpers/check", str(cm.exception))
        self.assertFalse(os.path.exists(self.store("hooks", "pre-push")))
        self.assertEqual(self.svc.store.load(hook["id"])["state"], "pending")

    def test_helper_edit_alone_needs_fresh_review_old_runs_until_then(self):
        self.install_v1()
        rec = self.proposed("helper", "check", "--new",
                            self.newfile("check-v2", self.fx.helper_text("v2")))
        self.assertEqual(self.fx.host_push().returncode, 0)
        self.assertEqual(self.fx.read_marker("helper-ran"), "v1", "pending: old content runs")
        self.fx.approve(rec)
        self.assertEqual(self.fx.host_push().returncode, 0)
        self.assertEqual(self.fx.read_marker("helper-ran"), "v2", "approved: new content runs")

    def test_rejection_keeps_the_approved_version(self):
        self.install_v1()
        rec = self.proposed("helper", "check", "--new",
                            self.newfile("check-bad", self.fx.helper_text("rejected")))
        self.svc.decide(rec["id"], "reject", rec["digest"], rec["scope"])
        self.fx.host_push()
        self.assertEqual(self.fx.read_marker("helper-ran"), "v1")

    def test_concurrent_replacement_applies_nothing(self):
        self.install_v1()
        rec = self.proposed("helper", "check", "--new",
                            self.newfile("check-v2", self.fx.helper_text("v2")))
        # The host replaces the helper by rename after the diff was shown.
        tmp = self.store("helpers", ".host-tmp")
        with open(tmp, "w") as fh:
            fh.write(self.fx.helper_text("host"))
        os.chmod(tmp, 0o755)
        os.replace(tmp, self.store("helpers", "check"))
        with self.assertRaises(DecisionError):
            self.fx.approve(rec)
        self.assertEqual(self.svc.store.load(rec["id"])["state"], "stale")
        self.fx.host_push()
        self.assertEqual(self.fx.read_marker("helper-ran"), "host")

    def test_a_newer_proposal_supersedes_the_older_one(self):
        self.install_v1()
        old = self.proposed("helper", "check", "--new",
                            self.newfile("check-v2", self.fx.helper_text("v2")))
        self.proposed("helper", "check", "--new", self.newfile("check-v3", self.fx.helper_text("v3")))
        self.assertEqual(self.svc.store.load(old["id"])["state"], "superseded")
        with self.assertRaises(DecisionError):
            self.fx.approve(old)

    def test_redirected_target_applies_nothing(self):
        self.install_v1()
        rec = self.proposed("helper", "check", "--new",
                            self.newfile("check-v2", self.fx.helper_text("v2")))
        evil = os.path.join(self.fx.project, "scripts", "check.sh")
        os.unlink(self.store("helpers", "check"))
        os.symlink(evil, self.store("helpers", "check"))
        with self.assertRaises(DecisionError):
            self.fx.approve(rec)
        with open(evil) as fh:
            self.assertIn("tracked-script", fh.read(), "nothing was written through the link")

    def test_rename_needs_a_new_complete_version(self):
        self.install_v1()
        renamed = self.proposed("helper", "check2", "--new",
                                self.newfile("check2", self.fx.helper_text("renamed")))
        hook = self.proposed("hook", "pre-push", "--new",
                             self.newfile("hook2", self.fx.hook_text("check2")))
        with self.assertRaises(DecisionError):
            self.fx.approve(hook)  # check2 is not approved yet
        self.fx.host_push()
        self.assertEqual(self.fx.read_marker("helper-ran"), "v1")
        self.fx.clear_markers()
        self.fx.approve(renamed)
        self.fx.approve(hook)
        self.fx.host_push()
        self.assertEqual(self.fx.read_marker("helper-ran"), "renamed")

    def test_mutable_project_scripts_never_become_host_hooks(self):
        p = self.fx.project
        for i, body in enumerate((f"{p}/scripts/check.sh\n", "./scripts/check.sh\n",
                                  "sh scripts/check.sh\n", "make test\n", "npx lint-staged\n",
                                  '"$(git rev-parse --show-toplevel)/scripts/check.sh"\n',
                                  f"exec {gs.sq(p + '/scripts/check.sh')}\n")):
            with self.subTest(body=body):
                self.refused("hook", "pre-push", "--new",
                             self.newfile(f"bad-{i}", "#!/bin/sh\n" + body),
                             reason="project-dependency")
        self.refused("hook", "pre-push", "--new",
                     self.newfile("bad-shebang", f"#!{p}/scripts/check.sh\n"),
                     reason="project-dependency")
        self.refused("helper", "check", "--new",
                     self.newfile("bad-helper", f"#!/bin/sh\n. {p}/scripts/check.sh\n"),
                     reason="project-dependency")
        self.assertFalse(os.path.exists(self.store("hooks", "pre-push")))

    def test_review_page_says_what_runs_on_the_host(self):
        from review import render
        rec = self.proposed("hook", "pre-push", "--new", self.newfile("hook", self.fx.hook_text()))
        html = render._meta(rec)
        self.assertIn("member hooks/pre-push", html)
        self.assertIn("Runs on the host", html)
        self.assertIn("helpers/check", html)


class SetUpstream(GitReviewBase):
    """Criterion 2: the one automatic operation keeps the publication destination."""

    def setUp(self):
        super().setUp()
        self.fx.git("switch", "-q", "feature")
        self.assertEqual(self.upstream(), "")

    def op(self, upstream, branch="feature", expect="applied"):
        proc = self.fx.agent("git", "set-upstream", upstream, "--branch", branch, "--wait", "0")
        rid = None
        for name in os.listdir(self.fx.outbox):
            if name.endswith(".json") and not name.endswith(".status.json"):
                rid = name[:-5]
        self.assertIsNotNone(rid, proc.stderr)
        self.svc.sweep()
        status = self.fx.status(rid)
        self.assertEqual(status["state"], expect, status)
        return status

    def upstream(self):
        return self.fx.git("rev-parse", "--abbrev-ref", "feature@{u}", check=False).stdout.strip()

    def add_remote(self, name, url, fetch_from=None):
        self.fx.git("remote", "add", name, url)  # the host's own config write
        self.fx.git("update-ref", f"refs/remotes/{name}/feature", "refs/remotes/origin/feature")

    def test_tracking_on_the_approved_remote_is_automatic(self):
        status = self.op("origin/feature")
        self.assertEqual(status["reason"], "automatic-operation")
        self.assertEqual(self.upstream(), "origin/feature")
        self.assertEqual(self.svc.notify(mock.Mock(), "i", "http://x"), 0, "no review needed")
        rec = self.svc.store.load(status["proposal"])
        self.assertEqual((rec["kind"], rec["state"]), ("operation", APPLIED))
        self.assertEqual(gitlayout.check(self.fx.project)["errors"], [])

    def test_refusals(self):
        self.add_remote("fork", "https://example.invalid/fork.git")
        cases = (("origin/main", "different-name"), ("nope/feature", "unknown-remote"),
                 ("origin/missing", "different-name"), ("fork/feature", "destination-changes"))
        for upstream, reason in cases:
            with self.subTest(upstream=upstream):
                self.assertEqual(self.op(upstream, expect="refused")["reason"], reason)
        self.assertEqual(self.op("origin/gone", branch="gone", expect="refused")["reason"],
                         "no-branch")
        self.fx.git("branch", "-q", "lonely")
        self.assertEqual(self.op("origin/lonely", branch="lonely", expect="refused")["reason"],
                         "no-tracking-ref")
        self.assertEqual(self.upstream(), "")

    def test_push_insteadof_rewrite_is_part_of_the_destination(self):
        # Same URL text for both remotes, but the host user's global rewrite
        # sends pushes to the fork elsewhere: origin has an explicit pushurl,
        # which pushInsteadOf does not rewrite.
        url = "https://example.invalid/team/app.git"
        self.fx.git("remote", "set-url", "origin", url)
        self.fx.git("remote", "set-url", "--push", "origin", url)
        self.add_remote("fork", url)
        self.fx.git("config", "--global", f"url.file://{self.fx.tmp}/elsewhere/.pushInsteadOf",
                    "https://example.invalid/")
        self.assertEqual(self.op("fork/feature", expect="refused")["reason"],
                         "destination-changes")
        self.fx.git("config", "--global", "--unset",
                    f"url.file://{self.fx.tmp}/elsewhere/.pushInsteadOf")
        self.assertEqual(self.op("fork/feature")["state"], "applied",
                         "without the rewrite both resolve to the same destination")

    def test_insteadof_rewrite_to_the_same_destination_is_allowed(self):
        self.fx.git("remote", "set-url", "origin", "git@example.invalid:team/app.git")
        self.add_remote("alias", "https://mirror.example.invalid/team/app.git")
        self.fx.git("config", "--global", "url.git@example.invalid:team/.insteadOf",
                    "https://mirror.example.invalid/team/")
        self.assertEqual(self.op("alias/feature")["state"], "applied")
        self.assertEqual(self.upstream(), "alias/feature")

    def test_a_pinned_push_remote_keeps_the_destination(self):
        self.add_remote("fork", "https://example.invalid/fork.git")
        self.fx.git("config", "remote.pushDefault", "origin")
        self.assertEqual(self.op("fork/feature")["state"], "applied")

    def test_branch_conditional_config_refuses_the_automatic_path(self):
        # First-round review finding 5: requested while main is checked out,
        # Git evaluates includeIf "onbranch:" for main, but a later push from
        # feature reads the include and publishes elsewhere.
        url = "https://example.invalid/team/app.git"
        self.fx.git("remote", "set-url", "origin", url)
        self.add_remote("fork", url)
        inc = os.path.join(self.fx.home, "onbranch.cfg")
        with open(inc, "w") as fh:
            fh.write(f'[remote "fork"]\n\tpushurl = file://{self.fx.tmp}/elsewhere.git\n')
        self.fx.git("config", "--global", "includeIf.onbranch:feature.path", inc)
        self.fx.git("switch", "-q", "main")
        self.assertEqual(self.fx.out("remote", "get-url", "--push", "fork"), url)
        status = self.op("fork/feature", expect="refused")
        self.assertEqual(status["reason"], "branch-conditional-config")
        self.assertIn("includeif.onbranch:feature.path", status["detail"])
        self.assertEqual(self.upstream(), "")
        self.fx.git("switch", "-q", "feature")
        self.assertEqual(self.fx.out("remote", "get-url", "--push", "fork"),
                         f"file://{self.fx.tmp}/elsewhere.git", "the case is real")
        self.assertEqual(self.op("fork/feature", expect="refused")["reason"],
                         "branch-conditional-config")

    def test_operation_schema_is_strict(self):
        from review.request import build_op
        rid = os.urandom(16).hex()
        raw = json.loads(build_op(rid, "set-upstream", "feature", "origin/feature"))
        raw["merge"] = "refs/heads/main"
        with open(os.path.join(self.fx.outbox, f"{rid}.json"), "w") as fh:
            json.dump(raw, fh)
        self.svc.sweep()
        self.assertEqual(self.fx.status(rid)["state"], "invalid")
        self.assertEqual(self.upstream(), "")

    def test_policy_without_the_operation_refuses_it(self):
        fx = self.fx
        with open(fx.paths.policy_path) as fh:
            doc = json.load(fh)
        doc["projects"][0]["targets"][0]["operations"] = []
        with open(fx.paths.policy_path, "w") as fh:
            json.dump(doc, fh)
        self.assertEqual(self.op("origin/feature", expect="invalid")["reason"],
                         "operation-not-allowed")


if __name__ == "__main__":
    unittest.main()
