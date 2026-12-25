"""The review core: ingest, notify, decide, restore and recover.

The HTTP server and the CLI are thin layers over :class:`ReviewService`.
Everything a Container supplies is untrusted; the Project key comes from the
channel directory a request was found in, the destination and effect from
the host policy, the base and new snapshots from host storage.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import time
from typing import Callable, Optional

from . import approval, fsops, gitlayout, gitops, guardhost
from .apply import Conflict, activate, current_digest, recover
from .classify import classify
from .gitcheck import MemberError, check_member, member_mode, parse_member
from .paths import Paths, check_locations
from .policy import Policy, load_policy
from .request import MAX_REQUEST_BYTES, OpRequest, RequestError, parse_any
from .store import (APPLIED, PENDING, REJECTED, RETENTION_SECONDS, STALE, SUPERSEDED,
                    Store, new_id, proposal_digest)

__all__ = ["ReviewService", "DecisionError", "STATUS_SCHEMA", "MAX_PENDING_PER_PROJECT",
           "MAX_REQUESTS_PER_SWEEP", "SUMMARY_THRESHOLD"]

STATUS_SCHEMA = "boxa.review.status/1"
MAX_PENDING_PER_PROJECT = 32
MAX_REQUESTS_PER_SWEEP = 16
SUMMARY_THRESHOLD = 3
_REQUEST_NAME = re.compile(r"^([0-9a-f]{32})\.json$")


class DecisionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


REBASE_ALERT_TITLE = "DANGER: do NOT continue the rebase yet"


def danger_ops(findings: list) -> list:
    """The operations of ``rebase_findings`` not to continue, in a fixed order."""
    ops = {f.get("op", "rebase") for f in findings}
    return [op for op in gitlayout.CONTINUE_COMMANDS if op in ops]


def danger_scope(findings: list) -> str:
    """:func:`danger_ops` for a sentence: "rebase", "cherry-pick" or
    "rebase or cherry-pick"."""
    return " or ".join(danger_ops(findings))


def rebase_alert(key: str, findings: list) -> tuple:
    """``(title, body)`` of the danger notification for ``rebase_findings``.

    Names the Project and the count only: the lines and strategy names are
    the agent's text."""
    count = sum(len(f["lines"]) or 1 for f in findings)
    scope = danger_scope(findings)
    commands = " or ".join(gitlayout.CONTINUE_COMMANDS[op] for op in danger_ops(findings))
    body = (f"Project {os.path.basename(key)}: the {scope} in progress has {count} line(s) "
            "or setting(s) that run a program on this machine. The Container can write them "
            "and Boxa cannot block it.\n"
            + (f"The Git guard is installed: plain {commands} shows them and asks first, "
               "in a terminal there and from an editor in the browser. " if guardhost.guarded() else
               f"Do not run {commands}: the Git guard is not installed. ")
            + f"In a terminal on this machine run: boxa review git-layout check {key} - it lists "
            f"them and how to remove them or abort the {scope}.")
    title = REBASE_ALERT_TITLE if scope == "rebase" else f"DANGER: do NOT continue the {scope} yet"
    return title, body


def _log(msg: str) -> None:
    print(f"boxa-review: {msg}", file=sys.stderr, flush=True)


class ReviewService:
    def __init__(self, paths: Paths, clock: Callable[[], float] = time.time,
                 log: Optional[Callable[[str], None]] = None) -> None:
        self.log = log or _log
        self.paths = paths
        self.clock = clock
        self.store = Store(paths, clock)
        self._rebase_announced: dict = {}  # Project key -> digest of the announced lines
        self.guard_dir = approval.state_dir_for(paths)
        self._requests_announced: dict = {}  # id of a waiting Git command -> its ticket's hash

    # --- setup --------------------------------------------------------------

    def load_policy(self) -> Policy:
        policy = load_policy(self.paths)
        check_locations(self.paths, policy.roots)
        return policy

    def start(self) -> Policy:
        """Validate locations, create state, finish interrupted activations."""
        policy = self.load_policy()
        self.store.ensure()
        self.recover()
        return policy

    # --- ingest -------------------------------------------------------------

    def sweep(self) -> list:
        """Consume every outbox request; return newly created pending records."""
        policy = self.load_policy()
        created = []
        for project in policy.projects.values():
            try:
                dfd = fsops.open_dir_nofollow(self.paths.channel_dir(project.channel))
            except FileNotFoundError:
                continue
            except fsops.FsError:
                self.log("skipping a channel that is not a plain directory")
                continue
            try:
                names = sorted(n for n in os.listdir(dfd) if _REQUEST_NAME.match(n))
                handled = 0
                for name in names:
                    if handled >= MAX_REQUESTS_PER_SWEEP:
                        break
                    try:
                        if stat.S_ISDIR(os.stat(name, dir_fd=dfd, follow_symlinks=False).st_mode):
                            continue  # cannot be a request; never counts against the limit
                    except FileNotFoundError:
                        continue
                    handled += 1
                    rid = name[:-5]
                    try:
                        raw = fsops.read_regular_at(dfd, name, MAX_REQUEST_BYTES)
                    except fsops.NotRegular:
                        raw, status = None, self._status(rid, "invalid", "not-a-regular-file")
                    except fsops.TooLarge:
                        raw, status = None, self._status(rid, "invalid", "too-large")
                    else:
                        status = None
                    fsops.unlink_at(dfd, name)
                    if status is None:
                        if raw is None:
                            continue
                        status, rec = self._ingest_one(policy, project, rid, raw)
                        if rec is not None:
                            created.append(rec)
                    self._write_status_at(dfd, rid, status)
            finally:
                os.close(dfd)
        return created

    @staticmethod
    def _status(rid: str, state: str, reason: str, proposal: Optional[str] = None,
                detail: str = "") -> dict:
        doc = {"schema": STATUS_SCHEMA, "request_id": rid, "state": state,
               "reason": reason, "proposal": proposal}
        if detail:
            # Host-written explanation for the agent. It names policy and
            # layout facts only, never content the agent did not send.
            doc["detail"] = detail
        return doc

    # --- Git targets (issue 04) ----------------------------------------------

    def _layout_errors(self, project_key: str) -> list:
        try:
            return gitlayout.check(project_key, self.paths.home)["errors"]
        except (gitlayout.LayoutError, OSError, fsops.FsError) as exc:
            return [str(exc) or exc.__class__.__name__]

    def _git_member(self, project_key: str, member: Optional[str]) -> str:
        """The member's kind; raises MemberError when it is not addressable."""
        if member is None:
            raise MemberError("member-required", "a git-store request must name a member")
        try:
            doc = gitlayout.load_manifest(project_key) or {}
        except gitlayout.LayoutError:
            doc = {}
        if doc.get("state") != "complete":
            raise MemberError("layout-unavailable", "the Project's Git directory is not converted")
        subs = [s["name"] for s in doc.get("submodules", []) if isinstance(s, dict)]
        return parse_member(member, subs)[0]

    def _apply_op(self, project, rid: str, op: OpRequest) -> dict:
        targets = [t for t in project.targets.values()
                   if t.kind == "git-store" and op.op in t.operations]
        if len(targets) != 1:
            return self._status(rid, "invalid", "operation-not-allowed",
                                detail="the host policy allows no such operation for this Project")
        target = targets[0]
        errors = self._layout_errors(project.key)
        if errors:
            return self._status(rid, "refused", "layout-unavailable", detail=errors[0])
        env = gitops.host_git_env(self.paths.home)
        with self.store.lock():
            try:
                base, new, detail = gitops.plan_set_upstream(project.key, op.branch, op.upstream,
                                                             env)
            except gitops.OpRefused as exc:
                return self._status(rid, "refused", exc.code, detail=str(exc))
            destination = target.destination("config")
            base_sha, new_sha = self.store.put_blob(base), self.store.put_blob(new)
            rec_id = new_id()
            now = self.clock()
            rec = {
                "id": rec_id, "kind": "operation", "state": APPLIED,
                "project_key": project.key, "channel": project.channel,
                "request_id": rid, "target_id": target.id, "target_kind": target.kind,
                "member": "config", "destination": destination,
                "effect": f"Track {op.upstream} from {op.branch} (automatic, validated)",
                "scope": target.scopes[0], "base_sha256": base_sha, "new_sha256": new_sha,
                "digest": proposal_digest("operation", rec_id, project.key, target.id,
                                          destination, target.scopes[0], base_sha, new_sha),
                "note": "", "secret": False, "secret_reason": "", "created_at": now,
                "decided_at": now, "outcome": detail, "notified_instance": None,
                "superseded_by": None,
            }
            journal = {"op_id": rec_id, "op": "operation", "record": rec,
                       "destination": destination, "expected_sha256": base_sha,
                       "new_sha256": new_sha}
            try:
                activate(self.store, journal, lambda: self.store.save(rec))
            except Conflict as exc:
                return self._status(rid, "refused", "target-changed", detail=str(exc))
        self.log(f"automatic operation {op.op} applied for target {target.id}")
        return self._status(rid, "applied", "automatic-operation", rec_id, detail=detail)

    def _ingest_one(self, policy: Policy, project, rid: str, raw: bytes) -> tuple:
        try:
            req = parse_any(raw)
        except RequestError as exc:
            return self._status(rid, "invalid", exc.code), None
        if req.request_id != rid:
            return self._status(rid, "invalid", "request-id-mismatch"), None
        if isinstance(req, OpRequest):
            return self._apply_op(project, rid, req), None
        target = project.targets.get(req.target)
        if target is None:
            return self._status(rid, "invalid", "unknown-target"), None
        scope = req.scope or target.scopes[0]
        if scope not in target.scopes:
            return self._status(rid, "invalid", "scope-not-allowed"), None
        if len(req.content) > target.max_bytes:
            return self._status(rid, "invalid", "too-large"), None
        member_kind, host_notes, helpers = None, [], []
        if target.kind == "git-store":
            try:
                member_kind = self._git_member(project.key, req.member)
            except MemberError as exc:
                return self._status(rid, "invalid", exc.code, detail=str(exc)), None
            errors = self._layout_errors(project.key)
            if errors:
                return self._status(rid, "invalid", "layout-unavailable", detail=errors[0]), None
            chk = check_member(member_kind, req.member, req.content, project.key, self.paths.home,
                               gitlayout.submodule_worktree(project.key, req.member))
            if not chk.ok:
                return self._status(rid, "invalid", chk.findings[0].code,
                                    detail="; ".join(f.message for f in chk.findings)), None
            host_notes, helpers = chk.notes, sorted(chk.helpers)
        elif req.member is not None:
            return self._status(rid, "invalid", "member-not-allowed"), None
        destination = target.destination(req.member)
        try:
            cur_sha, current = current_digest(destination)
        except Conflict:
            return self._status(rid, "invalid", "target-unavailable"), None
        # Only a match/mismatch verdict goes back: never the current content.
        if cur_sha != req.base_sha256:
            return self._status(rid, "rejected", "stale-base"), None
        if current == req.content:
            return self._status(rid, "rejected", "no-change"), None
        with self.store.lock():
            same_target = [r for r in self.store.pending()
                           if r["project_key"] == project.key and r["target_id"] == target.id
                           and r["destination"] == destination]
            for rec in same_target:
                if rec["base_sha256"] == cur_sha and rec["scope"] == scope \
                        and self.store.get_blob(rec["new_sha256"]) == req.content:
                    return self._status(rid, "pending", "coalesced", rec["id"]), None
            pending_here = [r for r in self.store.pending() if r["project_key"] == project.key]
            if len(pending_here) - len(same_target) >= MAX_PENDING_PER_PROJECT:
                return self._status(rid, "rejected", "too-many-pending"), None
            secret, secret_reason = classify(target.secret, current, req.content)
            if current is not None:
                self.store.put_blob(current)
            new_sha = self.store.put_blob(req.content)
            rec_id = new_id()
            now = self.clock()
            rec = {
                "id": rec_id, "kind": "proposal", "state": PENDING,
                "project_key": project.key, "channel": project.channel,
                "request_id": rid, "target_id": target.id, "target_kind": target.kind,
                "destination": destination, "effect": target.effect, "scope": scope,
                "base_sha256": cur_sha, "new_sha256": new_sha,
                "digest": proposal_digest("proposal", rec_id, project.key, target.id,
                                          destination, scope, cur_sha, new_sha),
                "note": req.note, "secret": secret, "secret_reason": secret_reason,
                "created_at": now, "decided_at": None, "outcome": "",
                "notified_instance": None, "superseded_by": None,
            }
            if member_kind is not None:
                rec.update(member=req.member, member_kind=member_kind, host_notes=host_notes,
                           helpers=helpers)
            self.store.save(rec)
            for old in same_target:
                old.update(state=SUPERSEDED, superseded_by=rec_id, decided_at=now,
                           outcome="replaced by a newer proposal for the same target")
                self.store.save(old)
                self.publish_status(old)
        self.log(f"proposal {rec_id} pending for target {target.id}")
        return self._status(rid, "pending", "awaiting-review", rec_id), rec

    def _write_status_at(self, dfd: int, rid: str, status: dict) -> None:
        try:
            fsops.write_atomic_at(dfd, f"{rid}.status.json",
                                  json.dumps(status, sort_keys=True).encode(), 0o644)
        except OSError as exc:
            self.log(f"could not write a status file ({exc.__class__.__name__})")

    def publish_status(self, rec: dict) -> None:
        """Tell the agent about a decision through its own channel."""
        reason = {APPLIED: "approved-and-applied", REJECTED: "rejected-by-user",
                  STALE: "target-changed", SUPERSEDED: "superseded",
                  PENDING: "awaiting-review"}.get(rec["state"], rec["state"])
        try:
            dfd = fsops.open_dir_nofollow(self.paths.channel_dir(rec["channel"]))
        except (FileNotFoundError, fsops.FsError):
            return
        try:
            self._write_status_at(dfd, rec["request_id"],
                                  self._status(rec["request_id"], rec["state"], reason, rec["id"]))
        finally:
            os.close(dfd)

    # --- notifications ------------------------------------------------------

    def notifications_due(self, instance: str) -> list:
        """Pending records not yet announced by this server instance."""
        return [r for r in self.store.pending() if r.get("notified_instance") != instance]

    def notify(self, platform, instance: str, base_url: str) -> int:
        """One notification per new pending proposal; many at once coalesce.

        Text comes from the host policy (effect, target id, Project name).
        It never contains the attribution note, content or a credential.
        Returns the number of notifications sent.
        """
        with self.store.lock():
            due = self.notifications_due(instance)
            if not due:
                return 0
            if len(due) >= SUMMARY_THRESHOLD:
                messages = [("Boxa review: changes waiting",
                             f"{len(due)} proposed changes await your review.",
                             f"{base_url}/", None)]
            else:
                messages = [("Boxa review: change waiting",
                             f"{r['effect']}\nTarget: {r['target_id']} "
                             f"(Project {os.path.basename(r['project_key'])})",
                             f"{base_url}/p/{r['id']}", r["id"]) for r in due]
            for rec in due:
                rec["notified_instance"] = instance
                self.store.save(rec)
        failed = sum(1 for title, body, url, rec_id in messages
                     if platform.notify(title, body, url, rec_id) is False)
        if failed:
            # Never silent: without a notification the user learns about
            # pending work only from this line or from `boxa review list`.
            self.log(f"notification not delivered for {failed} pending change(s): no working "
                     "desktop notification backend. See them with: boxa review list")
        return len(messages)

    def rebase_alerts(self) -> list:
        """Projects whose rebase or cherry-pick state gained lines or
        settings that run a program (``gitlayout.rebase_findings``).

        One ``(title, body)`` per Project and distinct set of lines; the
        same set is not announced twice by this instance. The text names
        the Project and the count only. The lines themselves are written
        by the agent, so they are shown by ``boxa review git-layout check``
        in a terminal and never in a notification."""
        alerts = []
        for key in self.load_policy().projects:
            try:
                findings = gitlayout.rebase_findings(key)
            except (gitlayout.LayoutError, OSError):
                continue
            if not findings:
                self._rebase_announced.pop(key, None)
                continue
            digest = hashlib.sha256(json.dumps(
                [[f["where"], f["lines"]] for f in findings]).encode()).hexdigest()
            if self._rebase_announced.get(key) == digest:
                continue
            self._rebase_announced[key] = digest
            scope = danger_scope(findings)
            self.log(f"DANGER: {scope} state that runs a program in {key}; do not continue the "
                     f"{scope} before: boxa review git-layout check {key}")
            alerts.append(rebase_alert(key, findings))
        return alerts

    def notify_rebase(self, platform) -> int:
        """Send :meth:`rebase_alerts` as danger notifications; returns how
        many were due. They have no click action: the review page cannot
        act on a rebase."""
        alerts = self.rebase_alerts()
        failed = sum(1 for title, body in alerts if platform.warn(title, body) is False)
        if failed:
            self.log(f"notification not delivered for {failed} rebase warning(s): no working "
                     "desktop notification backend")
        return len(alerts)

    # --- waiting Git commands (issue 18) ----------------------------------------

    def requests_due(self, has_session: Callable[[], bool] = lambda: True) -> list:
        """Waiting Git commands this server has not announced yet, or whose
        link was used and no browser session is left: the owner may come back
        the next day and needs a way in. The links of ended ones are revoked."""
        waiting = approval.waiting(self.guard_dir)
        for req_id in set(self._requests_announced) - {doc["id"] for doc in waiting}:
            ticket = self._requests_announced.pop(req_id)
            if ticket:
                self.store.drop_ticket(ticket)
        due = [doc for doc in waiting if doc["id"] not in self._requests_announced
               or (self._requests_announced[doc["id"]]
                   and not self.store.has_ticket(self._requests_announced[doc["id"]])
                   and not has_session())]
        for doc in due:
            self._requests_announced[doc["id"]] = ""
            self.log(f"a Git command waits for a decision: boxa review show "
                     f"{approval.short(doc['id'])}")
        return due

    def notify_requests(self, platform, instance: str, base_url: str,
                        has_session: Callable[[], bool] = lambda: True) -> int:
        """One notification per waiting Git command. Its link starts a session
        for the request's page, once, as ``boxa review open`` would, because
        the owner must get from the click to the decision without a terminal.
        The text holds nothing the agent wrote."""
        due = self.requests_due(has_session)
        for doc in due:
            secret = self.store.create_ticket(instance, f"/g/{doc['id']}", None)
            self._requests_announced[doc["id"]] = hashlib.sha256(secret.encode()).hexdigest()
            what = f"`git {doc['op']}`" if doc["op"] else "A Git command"
            names = ", ".join(os.path.basename(p) for p in doc["projects"])
            why = (f"would run {doc['programs']} program(s) that a Container can write"
                   if doc["programs"] else "waits, because Docker does not answer and nothing can "
                   "be paused" if doc["down"] else "waits, because its state changed")
            body = f"{what} in {names} {why}. Nothing runs until you agree."
            if platform.notify("Git waits for your decision", body, f"{base_url}/auth/{secret}",
                               doc["id"], hint="Or in a terminal: boxa review show "
                               + approval.short(doc["id"])) is False:
                self.log("notification not delivered for a waiting Git command: no working "
                         "desktop notification backend")
        return len(due)

    # --- decisions ----------------------------------------------------------

    def _target_still_allowed(self, rec: dict) -> bool:
        try:
            policy = self.load_policy()
        except Exception:  # noqa: BLE001 - any policy problem blocks applying
            return False
        target = policy.target(rec["project_key"], rec["target_id"])
        return target is not None and target.destination(rec.get("member")) == rec["destination"] \
            and rec["scope"] in target.scopes and target.kind == rec["target_kind"]

    def _git_precheck(self, rec: dict) -> None:
        """Before a git-store version becomes active: the layout is intact,
        the content still passes, and every store helper it calls exists.
        Raises DecisionError and leaves the proposal pending otherwise."""
        errors = self._layout_errors(rec["project_key"])
        if errors:
            raise DecisionError(409, "The Protected store layout is not intact, so nothing can "
                                     f"be applied: {errors[0]}. Nothing was changed.")
        content = self.store.get_blob(rec["new_sha256"])
        if content is None:
            raise DecisionError(409, "The proposed snapshot is missing. Nothing was changed.")
        chk = check_member(rec["member_kind"], rec["member"], content, rec["project_key"],
                           self.paths.home,
                           gitlayout.submodule_worktree(rec["project_key"], rec["member"]))
        if not chk.ok:
            raise DecisionError(409, "This version no longer passes the host checks: "
                                     f"{chk.findings[0].message}. Nothing was changed.")
        store = rec["destination"][:-len(rec["member"]) - 1]
        missing = []
        for helper in sorted(chk.helpers):
            try:
                st = os.stat(os.path.join(store, helper), follow_symlinks=False)
            except FileNotFoundError:
                missing.append(helper)
                continue
            if not stat.S_ISREG(st.st_mode):
                missing.append(helper)
        if missing:
            raise DecisionError(409, "This version calls Protected store content that is not "
                                     f"approved yet ({', '.join(missing)}). Approve that first, "
                                     "so that only a complete version runs on the host. Nothing "
                                     "was changed.")

    def decide(self, rec_id: str, action: str, digest: str, scope: str) -> dict:
        if action not in ("approve", "reject"):
            raise DecisionError(400, "Unknown action.")
        with self.store.lock():
            rec = self.store.load(rec_id)
            if rec is None or rec.get("kind") != "proposal":
                raise DecisionError(404, "No such proposal.")
            if rec["state"] != PENDING:
                raise DecisionError(409, f"This proposal is no longer pending ({rec['state']}). "
                                         "Nothing was changed.")
            if digest != rec["digest"]:
                raise DecisionError(409, "The decision does not match the displayed version. "
                                         "Nothing was changed.")
            if scope != rec["scope"]:
                raise DecisionError(409, "The decision names a different scope. Nothing was changed.")
            now = self.clock()
            if action == "reject":
                rec.update(state=REJECTED, decided_at=now, outcome="rejected")
                self.store.save(rec)
                self.publish_status(rec)
                self._purge_secret(rec)
                return rec
            if not self._target_still_allowed(rec):
                rec.update(state=STALE, decided_at=now,
                           outcome="the policy for this target changed; nothing was applied")
                self.store.save(rec)
                self.publish_status(rec)
                self._purge_secret(rec)
                raise DecisionError(409, "The policy for this target changed since the proposal "
                                         "arrived. Nothing was changed.")

            def finish() -> None:
                rec.update(state=APPLIED, decided_at=self.clock(), outcome="applied")
                self.store.save(rec)

            if rec.get("member_kind"):
                self._git_precheck(rec)
            journal = {"op_id": rec["id"], "op": "decision", "record_id": rec["id"],
                       "destination": rec["destination"], "expected_sha256": rec["base_sha256"],
                       "new_sha256": rec["new_sha256"]}
            if rec.get("member_kind"):
                journal["mode_new"] = member_mode(rec["member_kind"])
            try:
                activate(self.store, journal, finish)
            except Conflict as exc:
                rec.update(state=STALE, decided_at=self.clock(),
                           outcome=f"not applied: {exc}")
                self.store.save(rec)
                self.publish_status(rec)
                self._purge_secret(rec)
                raise DecisionError(409, "The target changed since this diff was shown, so the "
                                         "change was not applied. A new proposal and a new diff "
                                         "are needed.") from None
            self.publish_status(rec)
            self._purge_secret(rec)
            return rec

    def _purge_secret(self, rec: dict) -> None:
        if rec.get("secret"):
            self.store.gc()

    # --- history and restore ------------------------------------------------

    def history(self) -> list:
        return [r for r in self.store.records() if r["state"] != PENDING]

    def restore_view(self, rec_id: str) -> dict:
        """What restoring the version before ``rec_id`` would do, right now."""
        rec = self.store.load(rec_id)
        if rec is None:
            raise DecisionError(404, "No such record.")
        view = {"record": rec, "available": False, "reason": "", "digest": "",
                "current": None, "restore": None}
        if rec.get("secret"):
            view["reason"] = ("This change was classified as secret-bearing "
                              f"({rec.get('secret_reason') or 'policy'}). Its content was not "
                              "kept in history, so it cannot be restored here.")
            return view
        if rec["state"] != APPLIED:
            view["reason"] = "Only an applied change can be restored."
            return view
        if rec["base_sha256"] is None:
            view["reason"] = ("Before this change the target did not exist. Removing a target is "
                              "not supported by restore.")
            return view
        if not self._target_still_allowed(rec):
            view["reason"] = ("The host policy no longer allows this target, destination or "
                              "scope, so restore is unavailable.")
            return view
        if self.clock() - (rec.get("decided_at") or 0) > RETENTION_SECONDS:
            view["reason"] = "This version is older than 30 days and has expired."
            return view
        restore = self.store.get_blob(rec["base_sha256"])
        if restore is None:
            view["reason"] = "The previous version is no longer stored."
            return view
        try:
            cur_sha, current = current_digest(rec["destination"])
        except Conflict as exc:
            view["reason"] = f"The target cannot be checked: {exc}."
            return view
        if cur_sha != rec["new_sha256"]:
            view["reason"] = ("The target changed after this change was applied. Restoring it "
                              "would overwrite that newer version, so it needs a new proposal "
                              "and review.")
            return view
        view.update(available=True, current=current, restore=restore,
                    digest=proposal_digest("restore", rec["id"], rec["project_key"],
                                           rec["target_id"], rec["destination"], rec["scope"],
                                           cur_sha, rec["base_sha256"]))
        return view

    def restore(self, rec_id: str, digest: str, confirmed: bool) -> dict:
        if not confirmed:
            raise DecisionError(400, "Restore needs explicit confirmation. Nothing was changed.")
        with self.store.lock():
            view = self.restore_view(rec_id)
            if not view["available"]:
                raise DecisionError(409, view["reason"] + " Nothing was changed.")
            if digest != view["digest"]:
                raise DecisionError(409, "The target changed since the restore diff was shown. "
                                         "Nothing was changed.")
            rec = view["record"]
            new_rec_id = new_id()
            now = self.clock()
            restore_rec = {
                "id": new_rec_id, "kind": "restore", "state": APPLIED,
                "restore_of": rec["id"], "project_key": rec["project_key"],
                "channel": rec["channel"], "request_id": rec["request_id"],
                "target_id": rec["target_id"], "target_kind": rec["target_kind"],
                "destination": rec["destination"], "effect": "Restore the previous version",
                "scope": rec["scope"], "base_sha256": rec["new_sha256"],
                "new_sha256": rec["base_sha256"],
                "digest": proposal_digest("proposal", new_rec_id, rec["project_key"],
                                          rec["target_id"], rec["destination"], rec["scope"],
                                          rec["new_sha256"], rec["base_sha256"]),
                "note": "", "secret": False, "secret_reason": "", "created_at": now,
                "decided_at": now, "outcome": f"restored the version before {rec['id']}",
                "notified_instance": None, "superseded_by": None,
            }
            if rec.get("member_kind"):
                errors = self._layout_errors(rec["project_key"])
                if errors:
                    raise DecisionError(409, "The Protected store layout is not intact: "
                                             f"{errors[0]}. Nothing was changed.")
                restore_rec.update(member=rec["member"], member_kind=rec["member_kind"])
            journal = {"op_id": new_rec_id, "op": "restore", "record": restore_rec,
                       "destination": rec["destination"], "expected_sha256": rec["new_sha256"],
                       "new_sha256": rec["base_sha256"]}
            try:
                activate(self.store, journal, lambda: self.store.save(restore_rec))
            except Conflict as exc:
                raise DecisionError(409, f"Restore was not applied: {exc}.") from None
            return restore_rec

    # --- recovery -----------------------------------------------------------

    def recover(self) -> list:
        def applied(journal: dict) -> None:
            if journal.get("op") in ("restore", "operation"):
                rec = journal.get("record")
                if isinstance(rec, dict) and self.store.load(rec.get("id", "")) is None:
                    self.store.save(rec)
                return
            rec = self.store.load(journal.get("record_id", ""))
            if rec is not None and rec["state"] != APPLIED:
                rec.update(state=APPLIED, decided_at=self.clock(),
                           outcome="applied (completed after an interruption)")
                self.store.save(rec)
                self.publish_status(rec)

        def not_applied(journal: dict) -> None:
            if journal.get("op") in ("restore", "operation"):
                return
            rec = self.store.load(journal.get("record_id", ""))
            if rec is None or rec["state"] != PENDING:
                return
            if journal.get("current_sha256") == rec["base_sha256"]:
                rec.update(outcome="an approval was interrupted before it took effect; "
                                   "approve again to apply")
            else:
                rec.update(state=STALE, decided_at=self.clock(),
                           outcome="the target changed while an approval was interrupted")
                self.publish_status(rec)
            self.store.save(rec)

        return recover(self.store, applied, not_applied)
