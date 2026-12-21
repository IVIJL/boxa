"""The review core: ingest, notify, decide, restore and recover.

The HTTP server and the CLI are thin layers over :class:`ReviewService`.
Everything a Container supplies is untrusted; the Project key comes from the
channel directory a request was found in, the destination and effect from
the host policy, the base and new snapshots from host storage.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from typing import Callable, Optional

from . import fsops
from .apply import Conflict, activate, current_digest, recover
from .classify import classify
from .paths import Paths, check_locations
from .policy import Policy, load_policy
from .request import MAX_REQUEST_BYTES, RequestError, parse_request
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


def _log(msg: str) -> None:
    print(f"boxa-review: {msg}", file=sys.stderr, flush=True)


class ReviewService:
    def __init__(self, paths: Paths, clock: Callable[[], float] = time.time,
                 log: Optional[Callable[[str], None]] = None) -> None:
        self.log = log or _log
        self.paths = paths
        self.clock = clock
        self.store = Store(paths, clock)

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
    def _status(rid: str, state: str, reason: str, proposal: Optional[str] = None) -> dict:
        return {"schema": STATUS_SCHEMA, "request_id": rid, "state": state,
                "reason": reason, "proposal": proposal}

    def _ingest_one(self, policy: Policy, project, rid: str, raw: bytes) -> tuple:
        try:
            req = parse_request(raw)
        except RequestError as exc:
            return self._status(rid, "invalid", exc.code), None
        if req.request_id != rid:
            return self._status(rid, "invalid", "request-id-mismatch"), None
        target = project.targets.get(req.target)
        if target is None:
            return self._status(rid, "invalid", "unknown-target"), None
        scope = req.scope or target.scopes[0]
        if scope not in target.scopes:
            return self._status(rid, "invalid", "scope-not-allowed"), None
        if len(req.content) > target.max_bytes:
            return self._status(rid, "invalid", "too-large"), None
        try:
            cur_sha, current = current_digest(target.path)
        except Conflict:
            return self._status(rid, "invalid", "target-unavailable"), None
        # Only a match/mismatch verdict goes back: never the current content.
        if cur_sha != req.base_sha256:
            return self._status(rid, "rejected", "stale-base"), None
        if current == req.content:
            return self._status(rid, "rejected", "no-change"), None
        with self.store.lock():
            same_target = [r for r in self.store.pending()
                           if r["project_key"] == project.key and r["target_id"] == target.id]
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
                "destination": target.path, "effect": target.effect, "scope": scope,
                "base_sha256": cur_sha, "new_sha256": new_sha,
                "digest": proposal_digest("proposal", rec_id, project.key, target.id,
                                          target.path, scope, cur_sha, new_sha),
                "note": req.note, "secret": secret, "secret_reason": secret_reason,
                "created_at": now, "decided_at": None, "outcome": "",
                "notified_instance": None, "superseded_by": None,
            }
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

    # --- decisions ----------------------------------------------------------

    def _target_still_allowed(self, rec: dict) -> bool:
        try:
            policy = self.load_policy()
        except Exception:  # noqa: BLE001 - any policy problem blocks applying
            return False
        target = policy.target(rec["project_key"], rec["target_id"])
        return target is not None and target.path == rec["destination"] \
            and rec["scope"] in target.scopes and target.kind == rec["target_kind"]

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

            journal = {"op_id": rec["id"], "op": "decision", "record_id": rec["id"],
                       "destination": rec["destination"], "expected_sha256": rec["base_sha256"],
                       "new_sha256": rec["new_sha256"]}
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
            if journal.get("op") == "restore":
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
            if journal.get("op") == "restore":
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
