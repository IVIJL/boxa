"""Container-side ``boxa-review``: submit a proposal, read its status.

  boxa-review submit --target ID --new FILE
                     (--base FILE | --base-sha256 HEX | --base-absent)
                     [--scope SCOPE] [--note TEXT]
  boxa-review status REQUEST_ID

``submit`` writes one request into the Container's outbox (default
``/run/boxa-review/outbox``, the host channel of this Project) and prints the
request id. The host decides what the target id means; the request carries
no path, no Project key and no command. ``status`` prints the JSON the host
service wrote back, or ``waiting`` while the host has not picked it up.

Approval happens only on the host, in a separately authorized browser.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Optional

from . import fsops
from .request import MAX_REQUEST_BYTES, REQUEST_ID_RE, RequestError, build_request, parse_request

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
    raw = build_request(request_id, args.target, base, new, args.scope, args.note or "")
    try:
        parse_request(raw)  # the same strict check the host applies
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
    print("Submitted for host review. Nothing changes until the user approves it on the host. "
          f"Check with: boxa-review status {request_id}", file=sys.stderr)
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
    args = parser.parse_args(argv)
    if args.cmd == "submit":
        return cmd_submit(args, env)
    return cmd_status(args, env)


if __name__ == "__main__":
    sys.exit(main())
