"""Host command surface: ``boxa review <command>`` (ADR 0040, issue 03).

Commands (all host-only; nothing here runs inside a Container):

  serve [--port N] [--no-notify]   Run the review service in the foreground.
  list                             List pending proposals.
  open [PROPOSAL_ID]               Authorize a fresh browser session and open
                                   the pending list or one proposal.
  channel PROJECT_PATH             Create and print the outbox directory of a
                                   Project (to be mounted into its Container).
  check                            Validate the policy and the state location.
  git-layout ACTION PROJECT_PATH   Protected store layout of a Shared checkout's
                                   Git directory (issue 04): convert, check,
                                   revert, or print the Container mounts.

Nothing is created until one of these runs. State lives only under the
review state directory and the inbox root (see :mod:`review.paths`).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import signal
import sys
import threading
import time
from typing import Optional

from . import gitlayout
from .paths import LocationError, default_paths
from .platform import Platform, RealPlatform
from .policy import PolicyError, channel_id
from .server import ReviewServer
from .service import ReviewService
from .store import StoreError

__all__ = ["main", "SWEEP_INTERVAL", "GC_INTERVAL"]

SWEEP_INTERVAL = 1.0
GC_INTERVAL = 3600.0
_ROOT_RE = re.compile(r"^/r/[0-9a-f]{16}$")
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _err(msg: str) -> int:
    print(f"boxa review: {msg}", file=sys.stderr)
    return 1


def _default_platform() -> Platform:
    return RealPlatform([os.path.join(_SCRIPTS_DIR, "review.sh"), "open"])


def _server_alive(info: Optional[dict]) -> bool:
    if not info or not isinstance(info.get("pid"), int) or not isinstance(info.get("port"), int) \
            or not isinstance(info.get("root"), str) or not _ROOT_RE.match(info["root"]):
        return False
    try:
        os.kill(info["pid"], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    return True


def cmd_serve(svc: ReviewService, args, platform: Platform,
              stop: Optional[threading.Event] = None, ready: Optional[threading.Event] = None) -> int:
    svc.start()
    lock_fd = os.open(os.path.join(svc.store.root, "server.lock"),
                      os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(lock_fd)
        return _err("a review server is already running for this state directory")
    server = ReviewServer(svc, args.port)
    stop = stop or threading.Event()
    svc.store.write_server_info({"instance": server.instance, "port": server.port,
                                 "root": server.root, "pid": os.getpid(),
                                 "started_at": time.time()})

    def loop() -> None:
        last_gc = 0.0
        while not stop.is_set():
            try:
                svc.sweep()
                if not args.no_notify:
                    svc.notify(platform, server.instance, server.base_url)
                    svc.notify_rebase(platform, server.base_url)
                else:
                    svc.rebase_alerts()  # still logged
                if time.time() - last_gc > GC_INTERVAL:
                    svc.store.gc()
                    last_gc = time.time()
            except (PolicyError, LocationError) as exc:
                print(f"boxa review: {exc}", file=sys.stderr, flush=True)
            except Exception as exc:  # noqa: BLE001 - keep serving; report the class only
                print(f"boxa review: sweep failed ({exc.__class__.__name__})",
                      file=sys.stderr, flush=True)
            stop.wait(SWEEP_INTERVAL)

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    server.start_thread()
    print(f"boxa review: serving on {server.origin} (open it with: boxa review open)",
          file=sys.stderr, flush=True)
    if ready is not None:
        ready.set()
    try:
        while not stop.is_set():
            stop.wait(0.5)
    finally:
        server.shutdown()
        worker.join(timeout=5)
        svc.store.clear_server_info(server.instance)
        os.close(lock_fd)
    return 0


def cmd_list(svc: ReviewService) -> int:
    svc.load_policy()
    svc.store.ensure()
    pending = svc.store.pending()
    if not pending:
        print("No pending changes.")
        return 0
    now = time.time()
    for rec in pending:
        age = int((now - rec.get("created_at", now)) // 60)
        print(f"{rec['id']}  {age:>4} min  {os.path.basename(rec['project_key'])}  "
              f"{rec['target_id']}  {rec['effect']}")
    print("\nOpen one with: boxa review open <id>   (or all: boxa review open)")
    return 0


def cmd_open(svc: ReviewService, proposal_id: Optional[str], platform: Platform) -> int:
    svc.load_policy()
    svc.store.ensure()
    info = svc.store.read_server_info()
    if not _server_alive(info):
        return _err("the review server is not running; start it with: boxa review serve")
    nxt = "/"
    if proposal_id:
        rec = svc.store.load(proposal_id)
        if rec is None or rec.get("kind") != "proposal":
            return _err("no such proposal; see: boxa review list")
        nxt = f"/p/{rec['id']}"
    secret = svc.store.create_ticket(info["instance"], nxt)
    url = f"http://127.0.0.1:{info['port']}{info['root']}/auth/{secret}"
    if not platform.open_url(url):
        return _err("could not open a browser on this host")
    print("Opened the review page in your default browser (single-use link, valid 2 minutes).")
    return 0


def cmd_channel(svc: ReviewService, project_path: str) -> int:
    key = os.path.realpath(project_path)
    if not os.path.isdir(key):
        return _err("the Project path is not a directory")
    try:
        policy = svc.load_policy()
    except PolicyError:
        policy = None
    os.makedirs(svc.paths.inbox_root, mode=0o700, exist_ok=True)
    cdir = svc.paths.channel_dir(channel_id(key))
    os.makedirs(cdir, mode=0o700, exist_ok=True)
    print(cdir)
    print(f"Mount it into this Project's Container only: -v {cdir}:/run/boxa-review/outbox",
          file=sys.stderr)
    if policy is None or key not in policy.projects:
        print("Note: the policy has no entry for this Project key yet.", file=sys.stderr)
    return 0


def cmd_check(svc: ReviewService) -> int:
    policy = svc.load_policy()
    for key, project in policy.projects.items():
        print(f"{key}  channel {project.channel}")
        for tid, target in project.targets.items():
            print(f"  {tid}  {target.kind}  {target.path}  scopes={','.join(target.scopes)}"
                  f"{'  secret' if target.secret else ''}")
    print(f"state: {svc.paths.state_dir}\ninbox: {svc.paths.inbox_root}")
    return 0


def _loud(text: str) -> str:
    """Bold red on a terminal, plain text elsewhere."""
    return f"\x1b[1;31m{text}\x1b[0m" if sys.stdout.isatty() else text


def _print_danger(items: list) -> None:
    """Rebase state that runs a program on the host. Boxa cannot block it,
    so the report must be impossible to read past."""
    bar = "!" * 78
    print(_loud(bar))
    print(_loud("!!! DANGER: `git rebase --continue` or `--skip` here would RUN A PROGRAM"))
    print(_loud("!!! on this machine, taken from a file the Container can write."))
    print(_loud("!!! Boxa could NOT block this. Nothing has run yet."))
    print(_loud(bar))
    for item in items:
        print(f"  {item}")
    print("Do NOT continue or skip this rebase until you have read every line above.")
    print("  A line you did not write yourself:  git rebase --edit-todo   (remove it)")
    print("  A rebase you did not start:         git rebase --abort")
    print("  `git rebase --abort` runs none of these lines.")
    print(_loud(bar) + "\n")


def _policy_snippet(store: str) -> str:
    return json.dumps({"id": "git", "kind": "git-store", "path": store,
                       "effect": "Change the protected Git configuration, hooks or helpers",
                       "scopes": ["project"], "operations": ["set-upstream"]}, indent=2)


def cmd_git_layout(svc: ReviewService, action: str, project_path: str) -> int:
    key = os.path.realpath(project_path)
    home = svc.paths.home
    try:
        if action == "convert":
            plan = gitlayout.convert(key)
            print(f"Converted {key}/.git: {len(plan['items'])} entries now live in "
                  f".git/{gitlayout.STORE_NAME} behind links.")
            for sub in plan["submodules"]:
                print(f"  submodule {sub['name']} (work tree: {sub['worktree'] or 'not checked out'})")
            print("Existing hooks were moved unchanged. Undo with: boxa review git-layout revert "
                  f"{key}")
            print("\nThe protection exists only in a Container started with the mounts from "
                  f"`boxa review git-layout mounts {key}`. Add this target to the review policy:")
            print(_policy_snippet(gitlayout.store_dir(key)))
            result = gitlayout.check(key, home)
            for item in result["unprotected"]:
                print(f"Not protected: {item}")
            return 0
        if action == "revert":
            gitlayout.revert(key)
            print(f"Reverted {key}/.git to its layout before the conversion.")
            return 0
        if action == "mounts":
            plan = gitlayout.mount_plan(key)
            print(json.dumps({"docker_args": gitlayout.docker_args(plan), "pins": plan["pins"]},
                             indent=2))
            return 0
        result = gitlayout.check(key, home)
    except gitlayout.LayoutError as exc:
        return _err(f"git-layout {action}: {exc}")
    danger = result.get("danger", [])
    if danger:
        _print_danger(danger)
    for err in result["errors"]:
        print(f"ERROR: {err}")
    for item in result["unprotected"]:
        print(f"Not protected: {item}")
    print("\nEnvironments:")
    for name, (label, supported, reason) in gitlayout.ENVIRONMENTS.items():
        print(f"  {label}: {'supported' if supported else 'unsupported'}. {reason}")
    if result["errors"]:
        print("\nThe layout is not intact: no protection is claimed for this checkout.")
        return 1
    print("\nThe layout on disk is intact.")
    if danger:
        print(_loud("!!! DANGER above: read the rebase to-do before you continue the rebase. !!!"))
        return 3
    return 0


def main(argv: Optional[list] = None, platform: Optional[Platform] = None,
         env: Optional[dict] = None) -> int:
    parser = argparse.ArgumentParser(prog="boxa review",
                                     description="Review Protected changes proposed by Containers.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_serve = sub.add_parser("serve", help="run the review service in the foreground")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.add_argument("--no-notify", action="store_true")
    sub.add_parser("list", help="list pending proposals")
    p_open = sub.add_parser("open", help="open a fresh authorized browser session")
    p_open.add_argument("proposal", nargs="?")
    p_channel = sub.add_parser("channel", help="create and print a Project's outbox directory")
    p_channel.add_argument("project_path")
    sub.add_parser("check", help="validate the policy and state location")
    p_gl = sub.add_parser("git-layout", help="convert, check or revert the Protected store "
                                             "layout of a Shared checkout")
    p_gl.add_argument("action", choices=["convert", "check", "revert", "mounts"])
    p_gl.add_argument("project_path")
    args = parser.parse_args(argv)

    svc = ReviewService(default_paths(env))
    platform = platform or _default_platform()
    try:
        if args.cmd == "serve":
            if not 0 <= args.port <= 65535:
                return _err("--port must be 0..65535")
            return cmd_serve(svc, args, platform)
        if args.cmd == "list":
            return cmd_list(svc)
        if args.cmd == "open":
            return cmd_open(svc, args.proposal, platform)
        if args.cmd == "channel":
            return cmd_channel(svc, args.project_path)
        if args.cmd == "git-layout":
            return cmd_git_layout(svc, args.action, args.project_path)
        return cmd_check(svc)
    except (PolicyError, LocationError, StoreError) as exc:
        return _err(str(exc))


if __name__ == "__main__":
    sys.exit(main())
