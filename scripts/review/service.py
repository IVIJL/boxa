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
import tempfile
import time
from typing import Callable, Optional

from . import approval, danger, fsops, gitlayout, gitops
from .apply import Conflict, activate, current_digest, recover
from .classify import classify
from .gitcheck import MemberError, check_member, member_mode, parse_member
from .paths import Paths, check_locations
from .platform import cut, way_in
from .policy import Policy, load_policy
from .request import MAX_REQUEST_BYTES, OpRequest, RequestError, parse_any
from .store import (APPLIED, PENDING, REJECTED, RETENTION_SECONDS, STALE, SUPERSEDED,
                    Store, new_id, proposal_digest)

__all__ = ["ReviewService", "DecisionError", "not_pending", "STATUS_SCHEMA",
           "MAX_PENDING_PER_PROJECT", "MAX_COALESCED", "MAX_REQUESTS_PER_SWEEP",
           "SUMMARY_THRESHOLD"]

STATUS_SCHEMA = "boxa.review.status/1"
MAX_PENDING_PER_PROJECT = 32
MAX_COALESCED = 100  # further requests for a change that already waits
MAX_REQUESTS_PER_SWEEP = 16
SUMMARY_THRESHOLD = 3
_REQUEST_NAME = re.compile(r"^([0-9a-f]{32})\.json$")


class DecisionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def not_pending(rec: dict) -> str:
    return f"This proposal is no longer pending ({rec['state']}). Nothing was changed."


def _log(msg: str) -> None:
    print(f"boxa-review: {msg}", file=sys.stderr, flush=True)


class ReviewService:
    def __init__(self, paths: Paths, clock: Callable[[], float] = time.time,
                 log: Optional[Callable[[str], None]] = None, own_process: bool = False) -> None:
        self.log = log or _log
        self._own_temp = own_process  # still to be created by start()
        self.paths = paths
        self.clock = clock
        self.store = Store(paths, clock)
        self.states = danger.States(paths, self.store, lambda: list(self.load_policy().projects),
                                    self.log)
        self._rebase_failed = False  # said in the log that a rebase warning was not delivered
        # The notifications of proposals. "" is the summary, else the tag is the proposal's id.
        self._announced: dict = {}  # id of a proposal -> the tag of its notification
        self._links: dict = {}      # tag -> its ticket's hash
        self._retry_at: dict = {}   # id -> when a notification that failed is due again
        self.guard_dir = approval.state_dir_for(paths)
        self._requests_announced: dict = {}  # id of a waiting Git command -> its ticket's hash
        self._requests_looked = False

    # --- setup --------------------------------------------------------------

    def load_policy(self) -> Policy:
        policy = load_policy(self.paths)
        check_locations(self.paths, policy.roots)
        return policy

    def start(self) -> Policy:
        """Validate locations, create state, finish interrupted activations.

        The server does this once, a command that lists, shows or decides each
        time, also while a server runs. A decision holds the store's lock from
        its journal to the end, so a journal or a temporary file that is there
        under the lock belongs to a process that is gone."""
        policy = self.load_policy()
        self.store.ensure()
        with self.store.lock():
            self.recover()
            self.store.drop_temps([self.paths.channel_dir(p.channel)
                                   for p in policy.projects.values()])
            if self._own_temp:
                self._own_temp, tempfile.tempdir = False, self.store.private_temp()
            self.store.gc()  # also the content of a secret whose decision was interrupted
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
                    with self.store.lock():  # see start(): no temporary file without it
                        rec = self.store.load(status["proposal"] or "")
                        if status["state"] == PENDING and rec and rec["state"] != PENDING:
                            status = self._record_status(rec, rid)  # decided by now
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
            secret, secret_reason = classify(target.secret, base, new)  # the rest of the file too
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
                "note": "", "secret": secret, "secret_reason": secret_reason, "created_at": now,
                "decided_at": now,
                # The sentence for the agent quotes the push URL.
                "outcome": "applied" if secret else detail, "superseded_by": None,
            }
            journal = {"op_id": rec_id, "op": "operation", "record": rec,
                       "destination": destination, "expected_sha256": base_sha,
                       "new_sha256": new_sha}
            try:
                activate(self.store, journal, lambda: self.store.save(rec))
            except Conflict as exc:
                return self._status(rid, "refused", "target-changed", detail=str(exc))
            finally:
                self._purge_secret(rec)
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
                    others = rec.setdefault("also_requested", [])
                    if rid != rec["request_id"] and rid not in others:
                        if len(others) >= MAX_COALESCED:
                            return self._status(rid, "rejected", "too-many-pending"), None
                        others.append(rid)
                        self.store.save(rec)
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
                "created_at": now, "decided_at": None, "outcome": "", "superseded_by": None,
            }
            if member_kind is not None:
                rec.update(member=req.member, member_kind=member_kind, host_notes=host_notes,
                           helpers=helpers)
            self.store.save(rec)
            for old in same_target:
                old.update(state=SUPERSEDED, superseded_by=rec_id, decided_at=now,
                           outcome="replaced by a newer proposal for the same target")
                self._settle(old)
                self._purge_secret(old)
        self.log(f"proposal {rec_id} pending for target {target.id}")
        return self._status(rid, "pending", "awaiting-review", rec_id), rec

    def _write_status_at(self, dfd: int, rid: str, status: dict) -> None:
        try:
            fsops.write_atomic_at(dfd, f"{rid}.status.json",
                                  json.dumps(status, sort_keys=True).encode(), 0o644)
        except OSError as exc:
            self.log(f"could not write a status file ({exc.__class__.__name__})")

    def _record_status(self, rec: dict, rid: str) -> dict:
        reason = {APPLIED: "approved-and-applied", REJECTED: "rejected-by-user",
                  STALE: "target-changed", SUPERSEDED: "superseded",
                  PENDING: "awaiting-review"}.get(rec["state"], rec["state"])
        return self._status(rid, rec["state"], reason, rec["id"])

    def _settle(self, rec: dict) -> None:
        """Save a decision without a journal and tell the agent. The mark is for
        :meth:`recover`, when the process is killed before the agent is told."""
        self.store.save(dict(rec, untold=True))
        self.publish_status(rec)
        self.store.save(rec)

    def publish_status(self, rec: dict) -> None:
        """Tell the agent about a decision through its own channel, for each
        request that asked for this change."""
        try:
            dfd = fsops.open_dir_nofollow(self.paths.channel_dir(rec["channel"]))
        except (OSError, fsops.FsError):
            return  # the decision stands, also when the agent cannot be told
        try:
            for rid in [rec["request_id"], *rec.get("also_requested", [])]:
                self._write_status_at(dfd, rid, self._record_status(rec, rid))
        finally:
            os.close(dfd)

    # --- notifications ------------------------------------------------------

    def _end_proposal_links(self, platform, waiting: set) -> None:
        """End the links of proposals that do not wait any more and take their
        notifications back. It does not matter who decided: a terminal is
        another process. The summary goes with the last one it announced."""
        for rec_id in set(self._announced) - waiting:
            del self._announced[rec_id]
        ended = sorted(set(self._links) - set(self._announced.values()))
        for tag in ended:
            self.store.drop_ticket(self._links.pop(tag))
        if ended:
            platform.clear(ended)

    def notify(self, platform, instance: str, base_url: str,
               has_session: Callable[[], bool] = lambda: True) -> int:
        """One notification per new pending proposal; many at once coalesce.

        Its link starts a session once, for the page of the proposal or for the
        list. When it was used, no browser session is left and the proposal
        still waits, a notification with a new link takes its place. It alerts:
        a quiet one is not noticed, and only a click can make it due. One that
        could not be delivered is tried again after a minute. The store's lock
        is not held: a desktop can take 30 seconds, and a decision must not
        wait for it.
        Returns how many were due.
        """
        pending = self.store.pending()
        waiting = {r["id"] for r in pending}
        self._end_proposal_links(platform, waiting)
        self._retry_at = {i: at for i, at in self._retry_at.items() if i in waiting}

        def due(recs: list) -> list:
            return [r for r in recs if time.monotonic() >= self._retry_at.get(r["id"], 0.0)]

        def groups(recs: list) -> list:
            return [recs] if len(recs) >= SUMMARY_THRESHOLD else [[r] for r in recs]

        def in_summary() -> list:
            return [r for r in pending if self._announced.get(r["id"]) == ""]

        new = due([r for r in pending if r["id"] not in self._announced])
        if len(new) >= SUMMARY_THRESHOLD:
            new = in_summary() + new  # it takes the place of an earlier summary
        failed = []
        batch = groups(new)
        for group in batch:
            failed += self._announce(platform, group, instance, base_url)
        used = {tag for tag, ticket in self._links.items() if not self.store.has_ticket(ticket)}
        if used and not has_session():
            again = groups(due(in_summary())) if "" in used else []
            again += [[r] for r in due(pending) if self._announced.get(r["id"]) in used - {""}]
            for group in again:
                failed += self._announce(platform, group, instance, base_url)
            batch += again
        if failed:
            # Never silent: without a notification the user learns about
            # pending work only from this line or from `boxa review list`.
            self.log(f"notification not delivered for {len(failed)} pending change(s): no working "
                     "desktop notification backend. See them with: boxa review list")
        return len(batch)

    def _announce(self, platform, group: list, instance: str, base_url: str) -> list:
        """Send one notification for ``group``; the proposals whose
        notification failed now and not already the last time.

        The text comes from the host policy (effect, target id, Project name).
        It never contains the attribution note, content or a credential; the
        link is one. The terminal command comes first: Windows cuts the end
        (review.platform)."""
        if len(group) == 1:
            rec = group[0]
            tag, page, title = rec["id"], f"/p/{rec['id']}", "Boxa review: change waiting"
            body = (f"{way_in('boxa review show', True)}\n{cut(rec['effect'], 60)}\n"
                    f"Target: {cut(rec['target_id'])} "
                    f"(Project {cut(os.path.basename(rec['project_key']))})")
        else:
            tag, page, title = "", "/", "Boxa review: changes waiting"
            body = (f"{way_in('boxa review list', True)}\n"
                    f"{len(group)} proposed changes await your review.")
        secret, done = self.store.create_ticket(instance, page, None), False
        ticket = hashlib.sha256(secret.encode()).hexdigest()
        try:
            done = platform.notify(title, body, f"{base_url}/auth/{secret}", tag or None,
                                   hint="") is not False
        finally:
            if not done:
                self.store.drop_ticket(ticket)
                failed = [r for r in group if r["id"] not in self._retry_at]
                self._retry_at.update({r["id"]: time.monotonic() + danger.RETRY for r in group})
        if not done:
            return failed
        if tag in self._links:
            self.store.drop_ticket(self._links[tag])
        self._links[tag] = ticket
        for rec in group:
            self._announced[rec["id"]] = tag
            self._retry_at.pop(rec["id"], None)
        return []

    def notify_rebase(self, platform, instance: str = "", base_url: str = "",
                      has_session: Callable[[], bool] = lambda: True) -> int:
        """Announce the rebase and cherry-pick states that would run a program
        (:meth:`review.danger.States.announce`); returns how many were due."""
        sent = self.states.announce(platform, instance, base_url, has_session)
        failed = sum(1 for _, delivered in sent if not delivered)
        if failed and not self._rebase_failed:
            self.log(f"notification not delivered for {failed} rebase warning(s): no working "
                     "desktop notification backend. See them with: boxa review list")
        self._rebase_failed = bool(failed) or (self._rebase_failed and not sent)
        return len(sent)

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
        before = set(self._requests_announced)
        if not self._requests_looked:  # those of a server that was killed
            self._requests_looked = True
            before |= {d["id"] for d in approval.records(self.guard_dir)}
        due = self.requests_due(has_session)
        ended = before - set(self._requests_announced)
        if ended:
            platform.clear(sorted(ended))
        for doc in due:
            secret = self.store.create_ticket(instance, f"/g/{doc['id']}", None)
            self._requests_announced[doc["id"]] = hashlib.sha256(secret.encode()).hexdigest()
            if platform.notify(*self._request_alert(doc, True), f"{base_url}/auth/{secret}",
                               doc["id"], hint="") is False:
                self.log("notification not delivered for a waiting Git command: no working "
                         "desktop notification backend")
        return len(due)

    @staticmethod
    def _request_alert(doc: dict, page: bool) -> tuple:
        """``(title, body)`` of the notification of a waiting Git command."""
        what = f"`git {doc['op']}`" if doc["op"] else "A Git command"
        names = ", ".join(os.path.basename(p) for p in doc["projects"])
        why = (f"would run {doc['programs']} program(s)" if doc["programs"]
               else "waits: Docker does not answer" if doc["down"]
               else "waits: its state changed")
        # The command first: Windows cuts the end (review.platform).
        return "Git waits for your decision", (f"{way_in('boxa review show', page)}\n"
                                               f"{what} in {cut(names)} {why}. Nothing runs yet.")

    def farewell(self, platform, until: float) -> None:
        """The server ends, or was killed (:mod:`review.watch`), and every link
        with it. All notifications go; a rebase state and a Git command that
        still wait keep one without a click. After ``until`` none is sent."""
        self.states.farewell(platform, until)
        for doc in approval.waiting(self.guard_dir):
            if time.monotonic() >= until:
                return
            platform.warn(*self._request_alert(doc, False), doc["id"], quiet=True)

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
            # A finding quotes the version.
            why = chk.findings[0].code if rec.get("secret") else chk.findings[0].message
            raise DecisionError(409, f"This version no longer passes the host checks: {why}. "
                                     "Nothing was changed.")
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
            self.recover()  # an interrupted decision counts before this one
            rec = self.store.load(rec_id)
            if rec is None or rec.get("kind") != "proposal":
                raise DecisionError(404, "No such proposal.")
            if rec["state"] != PENDING:
                raise DecisionError(409, not_pending(rec))
            if digest != rec["digest"]:
                raise DecisionError(409, "The decision does not match the displayed version. "
                                         "Nothing was changed.")
            if scope != rec["scope"]:
                raise DecisionError(409, "The decision names a different scope. Nothing was changed.")
            now = self.clock()
            if action == "reject":
                rec.update(state=REJECTED, decided_at=now, outcome="rejected")
                self._settle(rec)
                self._purge_secret(rec)
                return rec
            if not self._target_still_allowed(rec):
                rec.update(state=STALE, decided_at=now,
                           outcome="the policy for this target changed; nothing was applied")
                self._settle(rec)
                self._purge_secret(rec)
                raise DecisionError(409, "The policy for this target changed since the proposal "
                                         "arrived. Nothing was changed.")

            def finish() -> None:
                rec.update(state=APPLIED, decided_at=self.clock(), outcome="applied")
                self.store.save(rec)
                self.publish_status(rec)  # before the journal goes, or a crash leaves it out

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
                self._settle(rec)
                self._purge_secret(rec)
                raise DecisionError(409, "The target changed since this diff was shown, so the "
                                         "change was not applied. A new proposal and a new diff "
                                         "are needed.") from None
            self._purge_secret(rec)
            return rec

    def _purge_secret(self, rec: dict) -> None:
        if rec.get("secret"):
            self.store.gc()

    # --- history and restore ------------------------------------------------

    def displayed(self, rec_id: str) -> tuple:
        """``(record, old bytes, new bytes)`` to show, all of one moment. The
        content of a decided secret-bearing change is never among them."""
        with self.store.lock():
            rec = self.store.load(rec_id)
            if rec is None:
                raise DecisionError(404, "No such record.")
            if rec.get("secret") and rec["state"] != PENDING:
                return rec, None, None
            return rec, self.store.get_blob(rec["base_sha256"]), \
                self.store.get_blob(rec["new_sha256"])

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
            self.recover()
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
                "superseded_by": None,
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
            if rec is None:
                return
            if rec["state"] != APPLIED:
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

        with self.store.lock():
            outcomes = recover(self.store, applied, not_applied)
            untold = [rec for rec in self.store.records() if rec.pop("untold", False)]
            for rec in untold:
                self.publish_status(rec)
                self.store.save(rec)
            if outcomes or untold:
                self.store.gc()  # the content of a secret goes with its decision
        return outcomes
