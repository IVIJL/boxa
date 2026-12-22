"""Container-side ``boxa-review``: submit a proposal, read its status.

  boxa-review submit --target ID --new FILE
                     (--base FILE | --base-sha256 HEX | --base-absent)
                     [--scope SCOPE] [--note TEXT]
  boxa-review status REQUEST_ID

  boxa-review git status                         is Git protected here, and how to change it
  boxa-review git config [--worktree | --submodule NAME] [--note T] -- ARGS...
  boxa-review git hook NAME --new FILE [--submodule NAME] [--note T]
  boxa-review git helper NAME --new FILE [--note T]
  boxa-review git set-upstream REMOTE/BRANCH [--branch B] [--wait SECONDS]

``submit`` writes one request into the Container's outbox (default
``/run/boxa-review/outbox``, the host channel of this Project) and prints the
request id. The host decides what the target id means; the request carries
no path, no Project key and no command. ``status`` prints the JSON the host
service wrote back, or ``waiting`` while the host has not picked it up.

Approval happens only on the host, in a separately authorized browser.

The ``git`` commands (issue 04) work in a Shared checkout whose Git
directory has a Protected store. ``config`` applies the given ``git config``
arguments to a private copy of the protected configuration and proposes the
result; ``hook`` and ``helper`` propose a file; ``set-upstream`` asks for the
one named safe operation, which the host applies at once when it validates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Optional

from . import fsops
from .gitcheck import GIT_HOOKS, STORE_NAME, MemberError
from .request import (MAX_REQUEST_BYTES, REQUEST_ID_RE, RequestError, build_op, build_request,
                      parse_any)

__all__ = ["main", "DEFAULT_OUTBOX"]

DEFAULT_OUTBOX = "/run/boxa-review/outbox"


def _outbox(env: Optional[dict]) -> str:
    env = os.environ if env is None else env
    return env.get("BOXA_REVIEW_OUTBOX") or DEFAULT_OUTBOX


def _read_file(path: str, limit: int) -> bytes:
    with open(path, "rb") as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path} is larger than {limit} bytes")
    return data


def cmd_submit(args, env: Optional[dict]) -> int:
    try:
        new = _read_file(args.new, MAX_REQUEST_BYTES)
        if args.base_absent:
            base = None
        elif args.base_sha256:
            base = args.base_sha256.lower()
        else:
            base = hashlib.sha256(_read_file(args.base, MAX_REQUEST_BYTES)).hexdigest()
    except (OSError, ValueError) as exc:
        print(f"boxa-review: {exc}", file=sys.stderr)
        return 2
    request_id = os.urandom(16).hex()
    raw = build_request(request_id, args.target, base, new, args.scope, args.note or "",
                        getattr(args, "member", None))
    return _send(raw, request_id, env)


def _send(raw: bytes, request_id: str, env: Optional[dict], quiet: bool = False) -> int:
    try:
        parse_any(raw)  # the same strict check the host applies
    except RequestError as exc:
        print(f"boxa-review: request refused locally: {exc}", file=sys.stderr)
        return 2
    outbox = _outbox(env)
    try:
        dfd = fsops.open_dir_nofollow(outbox)
    except (OSError, fsops.FsError):
        print(f"boxa-review: no review channel at {outbox}; this Container has no host review "
              "channel", file=sys.stderr)
        return 3
    try:
        tmp = fsops.create_temp_at(dfd, raw, 0o644, name=f".{request_id}.tmp")
        os.rename(tmp, f"{request_id}.json", src_dir_fd=dfd, dst_dir_fd=dfd)
    finally:
        os.close(dfd)
    print(request_id)
    if not quiet:
        print("Submitted for host review. Nothing changes until the user approves it on the "
              f"host. Check with: boxa-review status {request_id}", file=sys.stderr)
    return 0


def cmd_status(args, env: Optional[dict]) -> int:
    if not REQUEST_ID_RE.match(args.request_id):
        print("boxa-review: invalid request id", file=sys.stderr)
        return 2
    try:
        dfd = fsops.open_dir_nofollow(_outbox(env))
    except (OSError, fsops.FsError):
        print("boxa-review: no review channel in this Container", file=sys.stderr)
        return 3
    try:
        raw = fsops.read_regular_at(dfd, f"{args.request_id}.status.json", 4096)
        queued = fsops.read_regular_at(dfd, f"{args.request_id}.json", MAX_REQUEST_BYTES)
    except fsops.FsError:
        raw, queued = None, None
    finally:
        os.close(dfd)
    if raw is None:
        print("waiting" if queued is not None else "unknown")
        return 0
    try:
        print(json.dumps(json.loads(raw), sort_keys=True))
    except ValueError:
        print("unknown")
    return 0


# --- git (issue 04) -------------------------------------------------------------

def _git_out(*args: str, cwd: Optional[str] = None) -> Optional[str]:
    try:
        proc = subprocess.run(["git", *args], capture_output=True, timeout=30, cwd=cwd)
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace").strip()


def _checkout(cwd: Optional[str]) -> tuple:
    """``(project, gitdir, store)`` of the Shared checkout around ``cwd``."""
    common = _git_out("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)
    if not common:
        raise MemberError("no-checkout", "not inside a Git checkout")
    gitdir = os.path.normpath(common)
    if os.path.basename(gitdir) != ".git":
        raise MemberError("no-checkout", "the Git directory is not a checkout's .git")
    store = os.path.join(gitdir, STORE_NAME)
    if not os.path.isdir(store):
        raise MemberError("no-store", "this checkout has no Protected store, so its Git "
                                      "configuration is not protected and can be changed "
                                      "directly")
    return os.path.dirname(gitdir), gitdir, store


def _read_opt(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_REQUEST_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError(f"{path} is too large")
    return data


def _wait_status(request_id: str, env: Optional[dict], seconds: float) -> Optional[dict]:
    end = time.monotonic() + seconds
    while True:
        try:
            dfd = fsops.open_dir_nofollow(_outbox(env))
        except (OSError, fsops.FsError):
            return None
        try:
            raw = fsops.read_regular_at(dfd, f"{request_id}.status.json", 8192)
        except fsops.FsError:
            raw = None
        finally:
            os.close(dfd)
        if raw is not None:
            try:
                doc = json.loads(raw)
            except ValueError:
                doc = None
            if isinstance(doc, dict) and doc.get("state") != "pending" or \
                    time.monotonic() >= end:
                return doc
        if time.monotonic() >= end:
            return None
        time.sleep(0.2)


def _propose(args, env, member: str, current: Optional[bytes], new: bytes) -> int:
    if current == new:
        print("boxa-review: the proposed version equals the current one; nothing to propose",
              file=sys.stderr)
        return 1
    request_id = os.urandom(16).hex()
    base = None if current is None else hashlib.sha256(current).hexdigest()
    raw = build_request(request_id, args.target, base, new, None, args.note or "", member)
    rc = _send(raw, request_id, env, quiet=True)
    if rc == 0:
        print(f"Proposed {member} for host review. Nothing changes until the user approves it "
              f"on the host. Check with: boxa-review status {request_id}", file=sys.stderr)
    return rc


_CONFIG_SCOPE_ARGS = {"--global", "--system", "--local", "--worktree", "--file", "-f", "--blob",
                      "--includes", "--edit", "-e"}


def cmd_git_config(args, env) -> int:
    _, gitdir, _ = _checkout(None)
    member = "config.worktree" if args.worktree else "config"
    if args.submodule:
        member = f"modules/{args.submodule}/{member}"
    git_args = [a for a in args.args if a != "--"]
    if not git_args or any(a.split("=", 1)[0] in _CONFIG_SCOPE_ARGS for a in git_args):
        print("boxa-review: give the `git config` arguments for the change, without a file or "
              "scope option", file=sys.stderr)
        return 2
    current = _read_opt(os.path.join(gitdir, member))
    tmp = tempfile.mkdtemp(prefix="boxa-review-git-")
    try:
        path = os.path.join(tmp, "config")
        with open(path, "wb") as fh:
            fh.write(current or b"")
        proc = subprocess.run(["git", "config", "--file", path, *git_args],
                              capture_output=True, timeout=30,
                              env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                                   "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1"})
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr.decode("utf-8", "replace"))
            print("boxa-review: git config refused these arguments; nothing was proposed",
                  file=sys.stderr)
            return 2
        if proc.stdout:
            sys.stdout.write(proc.stdout.decode("utf-8", "replace"))
            return 0  # a read such as --get: nothing to propose
        with open(path, "rb") as fh:
            new = fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _propose(args, env, member, current, new)


def cmd_git_file(args, env, kind: str) -> int:
    _, gitdir, store = _checkout(None)
    if kind == "hook":
        if args.name not in GIT_HOOKS:
            print(f"boxa-review: {args.name!r} is not a Git hook name", file=sys.stderr)
            return 2
        member = f"hooks/{args.name}"
        if args.submodule:
            member = f"modules/{args.submodule}/{member}"
        current_path = os.path.join(gitdir, member)
    else:
        member = f"helpers/{args.name}"
        current_path = os.path.join(store, member)
    try:
        new = _read_file(args.new, MAX_REQUEST_BYTES)
        current = _read_opt(current_path)
    except (OSError, ValueError) as exc:
        print(f"boxa-review: {exc}", file=sys.stderr)
        return 2
    return _propose(args, env, member, current, new)


def cmd_git_set_upstream(args, env) -> int:
    _checkout(None)
    branch = args.branch or _git_out("symbolic-ref", "--quiet", "--short", "HEAD")
    if not branch:
        print("boxa-review: no current branch; pass --branch", file=sys.stderr)
        return 2
    request_id = os.urandom(16).hex()
    rc = _send(build_op(request_id, "set-upstream", branch, args.upstream), request_id, env,
               quiet=True)
    if rc:
        return rc
    doc = _wait_status(request_id, env, args.wait)
    if doc is None:
        print("waiting: the host review service has not answered yet. Check with: "
              f"boxa-review status {request_id}", file=sys.stderr)
        return 4
    state = doc.get("state")
    print(f"{state}: {doc.get('detail') or doc.get('reason')}", file=sys.stderr)
    return 0 if state == "applied" else 1


def cmd_git_status(args, env) -> int:
    from . import gitlayout  # imported here: only this command reads the mount table
    try:
        project, _, _ = _checkout(None)
    except MemberError as exc:
        print(f"Git protection: none. {exc}.")
        return 3
    name = gitlayout.environment()
    desc = gitlayout.describe(project, name)
    state = "in effect" if desc["supported"] else "NOT in effect"
    print(f"Git protection: {state} ({desc['label']}).")
    print(desc["reason"])
    for problem in desc["problems"]:
        print(f"  - {problem}")
    print("\nProtected (read-only here): .git/config, .git/config.worktree, .git/hooks, "
          ".git/commondir, .git/remotes, .git/branches, existing submodules' configuration and "
          f"hooks, and .git/{STORE_NAME}. A direct write fails with \"Read-only file system\" or "
          "\"Device or resource busy\". That is the protection, not a fault.")
    print("\nPropose a change for host review instead:\n"
          "  boxa-review git config remote.upstream.url https://example.org/repo.git\n"
          "  boxa-review git hook pre-push --new ./my-pre-push\n"
          "  boxa-review git helper check --new ./check.sh\n"
          "Track a branch (applied at once when the host validates it):\n"
          "  boxa-review git set-upstream origin/<branch>\n"
          "Or create the branch without tracking: git switch -c <branch> --no-track origin/<branch>")
    return 0 if desc["supported"] else 1


def _git_main(args, env) -> int:
    try:
        if args.gitcmd == "status":
            return cmd_git_status(args, env)
        if args.gitcmd == "config":
            return cmd_git_config(args, env)
        if args.gitcmd in ("hook", "helper"):
            return cmd_git_file(args, env, args.gitcmd)
        return cmd_git_set_upstream(args, env)
    except MemberError as exc:
        print(f"boxa-review: {exc}", file=sys.stderr)
        return 3


def main(argv: Optional[list] = None, env: Optional[dict] = None) -> int:
    parser = argparse.ArgumentParser(prog="boxa-review",
                                     description="Propose a Protected change for host review.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("submit", help="submit a proposal")
    p.add_argument("--target", required=True, help="policy target id")
    p.add_argument("--new", required=True, help="file with the proposed content")
    base = p.add_mutually_exclusive_group(required=True)
    base.add_argument("--base", help="file with the version the proposal was made against")
    base.add_argument("--base-sha256", help="SHA-256 of that version")
    base.add_argument("--base-absent", action="store_true", help="the target did not exist")
    p.add_argument("--scope", help="requested scope (must be allowed by the host policy)")
    p.add_argument("--note", help="short attribution text shown to the user as untrusted")
    s = sub.add_parser("status", help="print the host's status for a request")
    s.add_argument("request_id")
    g = sub.add_parser("git", help="protected Git configuration, hooks and helpers")
    gsub = g.add_subparsers(dest="gitcmd", required=True)
    gsub.add_parser("status", help="explain whether Git is protected here and how to change it")
    gc = gsub.add_parser("config", help="propose a change made by `git config ARGS`")
    gc.add_argument("--worktree", action="store_true", help="change config.worktree")
    for gp in (gc, gsub.add_parser("hook", help="propose a hook"),
               gsub.add_parser("helper", help="propose a helper that hooks or config call")):
        gp.add_argument("--target", default="git", help="policy target id (default: git)")
        gp.add_argument("--note", help="short attribution text shown to the user as untrusted")
    gsub.choices["hook"].add_argument("name")
    gsub.choices["hook"].add_argument("--new", required=True)
    gsub.choices["helper"].add_argument("name")
    gsub.choices["helper"].add_argument("--new", required=True)
    for gp in (gc, gsub.choices["hook"]):
        gp.add_argument("--submodule", help="an existing submodule's name")
    gc.add_argument("args", nargs=argparse.REMAINDER, help="git config arguments")
    gu = gsub.add_parser("set-upstream", help="track REMOTE/BRANCH (automatic when safe)")
    gu.add_argument("upstream")
    gu.add_argument("--branch")
    gu.add_argument("--wait", type=float, default=15.0)
    args = parser.parse_args(argv)
    if args.cmd == "submit":
        return cmd_submit(args, env)
    if args.cmd == "git":
        return _git_main(args, env)
    return cmd_status(args, env)


if __name__ == "__main__":
    sys.exit(main())
