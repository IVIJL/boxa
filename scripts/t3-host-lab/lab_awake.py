"""One guard per host Lab. The picker owns it and is already a singleton."""
import secrets
import sqlite3
import subprocess as sp
import threading
import time

import lab_activity as activity
import lab_lease as lease

FAILURES = (OSError, ValueError, RuntimeError, sp.SubprocessError, sqlite3.Error)
POLL = 10
RENEW = 30


class Guard:
    def __init__(self):
        self.stopping = threading.Event()
        self.quitting = False
        self.thread = threading.Thread(target=self.run, name="lab-awake", daemon=True)
        self.session = secrets.token_hex(12)
        self.daemon = self.direct = self.address = None
        self.retry_at = self.scan_at = self.renew_at = 0
        self.last_work = None
        self.job = False
        self.last = None

    def report(self, state):
        if self.last != state:
            self.last = state
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "Lab keep-awake:", state, flush=True)

    def release(self):
        if self.address:
            lease.request(self.address, "idle", self.session)
            self.address = None
        if self.direct:
            lease.close_child(self.direct)
            self.direct = None
        self.renew_at = 0
        self.last_work = None

    def stop_daemon(self):
        if self.daemon:
            try:
                stop = lease.mode() != "terminal"
            except (OSError, ValueError):
                stop = False  # A failed read does not revoke terminal ownership.
            lease.release_daemon(self.daemon, self.quitting, stop)
            self.daemon = None

    def tick(self, now):
        if not activity.enabled():
            self.release()
            self.stop_daemon()
            self.retry_at = self.scan_at = 0
            self.report("disabled in T3")
            return

        mode = lease.mode()
        if mode != "terminal" and self.daemon:
            # Protect active Lab work across the transfer to a different
            # global mode. An opt-out revokes the owned daemon, not T3 itself.
            if self.address and not self.direct:
                try:
                    self.direct = lease.direct_hold()
                except OSError:
                    self.report("native fallback unavailable")
            self.stop_daemon()
            self.address = None
            self.renew_at = now + POLL if self.direct else 0
        # A terminal or system service may already own the port. Never
        # acquire its process handle. A failed launch cannot take down T3.
        if mode == "terminal" and now >= self.retry_at:
            self.retry_at = now + 60
            # A slow probe is not a death notification. Losing the
            # process would also lose leases from independent workers.
            if self.daemon and self.daemon.poll() is not None:
                self.stop_daemon()
            if self.daemon is None and not lease.find_daemon():
                try:
                    self.daemon = lease.start_daemon()
                except OSError:
                    self.report("daemon unavailable")

        try:
            busy = activity.lab_work()
        except FAILURES:
            self.report("T3 activity check failed")
            busy = None
        # Ordinary turns already hold the machine awake. Only consult
        # Docker when it could change the decision.
        if not busy and now >= self.scan_at:
            try:
                self.job = activity.jobs(self.stopping)
                self.scan_at = now + RENEW
            except FAILURES:
                self.report("Job activity check failed")
                self.job = None
                self.scan_at = now + POLL
        if self.stopping.is_set():
            return
        if not busy and not self.job:
            if busy is None or self.job is None:
                # The daemon's lease expires automatically. Bound the direct
                # fallback too if one data source stays unavailable.
                self.expire_unknown(now)
                return
            self.release()
            self.report("idle")
            return
        if self.direct and self.direct.poll() is not None:
            self.release()
            self.report("direct hold exited")
        self.last_work = now
        if now < self.renew_at:
            return

        address = lease.find_daemon() if mode else None
        if address and lease.request(address, "busy", self.session):
            if self.direct:
                lease.close_child(self.direct)
                self.direct = None
            self.address = address
            self.report("held by Boxa")
        else:
            if not self.direct:
                self.direct = lease.direct_hold()
            self.report("using native fallback")
        self.renew_at = now + RENEW

    def expire_unknown(self, now):
        if self.last_work is not None and now - self.last_work >= lease.TTL:
            self.release()

    def run(self):
        try:
            while not self.stopping.is_set():
                try:
                    self.tick(time.monotonic())
                except FAILURES as exc:
                    self.expire_unknown(time.monotonic())
                    self.report("retry " + type(exc).__name__)
                self.stopping.wait(POLL)
        finally:
            try:
                self.release()
            finally:
                self.stop_daemon()

    def __enter__(self):
        self.thread.start()
        return self

    def close(self, quitting=True):
        self.quitting = quitting
        self.stopping.set()
        self.thread.join()

    def __exit__(self, *_):
        self.close(False)
