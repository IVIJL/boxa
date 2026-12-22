"""Strict parser for the untrusted proposal a Container submits.

Wire format (UTF-8 JSON, at most :data:`MAX_REQUEST_BYTES`)::

    {
      "schema": "boxa.review.request/1",
      "request_id": "<32 lowercase hex>",
      "target": "<policy target id>",
      "base": {"sha256": "<64 hex>"} | {"absent": true},
      "content_b64": "<base64 of the proposed bytes>",
      "scope": "project",              # optional, must be allowed by policy
      "note": "<attribution text>",    # optional, displayed escaped
      "member": "hooks/pre-push"       # optional, git-store targets only
    }

A named safe Git operation (issue 04) has its own schema and no content::

    {
      "schema": "boxa.review.git-op/1",
      "request_id": "<32 lowercase hex>",
      "op": "set-upstream",
      "branch": "<local branch>",
      "upstream": "<remote>/<branch>"
    }

There is no field for a host path, a Project key, a command or a file to
read: unknown keys are refused, duplicate keys are refused, and the target is
an identifier the host looks up in its own policy. Error messages are fixed
strings; they never echo request content back.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from typing import Optional

from .policy import HARD_MAX_CONTENT, SCOPES, TARGET_ID_RE

__all__ = ["REQUEST_SCHEMA", "OP_SCHEMA", "MAX_REQUEST_BYTES", "MAX_NOTE_CHARS", "RequestError",
           "Request", "OpRequest", "parse_request", "parse_any", "REQUEST_ID_RE",
           "build_request", "build_op"]

REQUEST_SCHEMA = "boxa.review.request/1"
OP_SCHEMA = "boxa.review.git-op/1"
MAX_REQUEST_BYTES = 256 * 1024
MAX_NOTE_CHARS = 500
REQUEST_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_REQUIRED = {"schema", "request_id", "target", "base", "content_b64"}
_OPTIONAL = {"scope", "note", "member"}
_OP_KEYS = {"schema", "request_id", "op", "branch", "upstream"}
_MEMBER_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_REFNAME_RE = re.compile(r"^[A-Za-z0-9._/-]{1,250}$")


class RequestError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Request:
    request_id: str
    target: str
    base_sha256: Optional[str]  # None: the agent saw no file
    content: bytes
    scope: Optional[str]
    note: str
    member: Optional[str] = None


@dataclass(frozen=True)
class OpRequest:
    request_id: str
    op: str
    branch: str
    upstream: str


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise RequestError("schema", "duplicate key")
        out[k] = v
    return out


def _reject_constant(_name):
    raise RequestError("schema", "non-finite number")


def _load(raw: bytes) -> dict:
    if len(raw) > MAX_REQUEST_BYTES:
        raise RequestError("too-large", "request exceeds the size limit")
    try:
        text = raw.decode("utf-8")
        doc = json.loads(text, object_pairs_hook=_no_dups, parse_constant=_reject_constant)
    except RequestError:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise RequestError("schema", "request is not valid UTF-8 JSON") from None
    if not isinstance(doc, dict):
        raise RequestError("schema", "request must be an object")
    return doc


def parse_any(raw: bytes):
    """A :class:`Request` or an :class:`OpRequest`, by schema."""
    doc = _load(raw)
    if doc.get("schema") == OP_SCHEMA:
        return _parse_op(doc)
    return _parse_doc(doc)


def _parse_op(doc: dict) -> OpRequest:
    if set(doc) != _OP_KEYS:
        raise RequestError("schema", "request keys do not match the schema")
    rid = doc["request_id"]
    if not isinstance(rid, str) or not REQUEST_ID_RE.match(rid):
        raise RequestError("schema", "request_id must be 32 lowercase hex characters")
    if doc["op"] != "set-upstream":
        raise RequestError("unknown-op", "unknown operation")
    for key in ("branch", "upstream"):
        val = doc[key]
        if not isinstance(val, str) or not _REFNAME_RE.match(val) or val.startswith(("-", "/")) \
                or ".." in val or "//" in val or val.endswith(("/", ".", ".lock")):
            raise RequestError("schema", f"{key} is not a plain branch name")
    if "/" not in doc["upstream"]:
        raise RequestError("schema", "upstream must be <remote>/<branch>")
    return OpRequest(rid, doc["op"], doc["branch"], doc["upstream"])


def parse_request(raw: bytes) -> Request:
    return _parse_doc(_load(raw))


def _parse_doc(doc: dict) -> Request:
    keys = set(doc)
    if not _REQUIRED <= keys or keys - _REQUIRED - _OPTIONAL:
        raise RequestError("schema", "request keys do not match the schema")
    if doc["schema"] != REQUEST_SCHEMA:
        raise RequestError("schema", "unsupported request schema")
    rid = doc["request_id"]
    if not isinstance(rid, str) or not REQUEST_ID_RE.match(rid):
        raise RequestError("schema", "request_id must be 32 lowercase hex characters")
    target = doc["target"]
    if not isinstance(target, str) or not TARGET_ID_RE.match(target):
        raise RequestError("schema", "target must be a policy target id")
    base = doc["base"]
    if isinstance(base, dict) and set(base) == {"absent"} and base["absent"] is True:
        base_sha = None
    elif isinstance(base, dict) and set(base) == {"sha256"} and isinstance(base["sha256"], str) \
            and _SHA_RE.match(base["sha256"]):
        base_sha = base["sha256"]
    else:
        raise RequestError("schema", "base must be {\"sha256\": hex} or {\"absent\": true}")
    b64 = doc["content_b64"]
    if not isinstance(b64, str):
        raise RequestError("schema", "content_b64 must be a string")
    try:
        content = base64.b64decode(b64.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise RequestError("schema", "content_b64 is not valid base64") from None
    if len(content) > HARD_MAX_CONTENT:
        raise RequestError("too-large", "content exceeds the size limit")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        raise RequestError("binary", "only UTF-8 text content can be reviewed") from None
    if b"\0" in content:
        raise RequestError("binary", "only UTF-8 text content can be reviewed")
    scope = doc.get("scope")
    if scope is not None and scope not in SCOPES:
        raise RequestError("schema", "scope is not a known scope")
    note = doc.get("note", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE_CHARS:
        raise RequestError("schema", f"note must be text of at most {MAX_NOTE_CHARS} characters")
    try:
        note.encode("utf-8")
    except UnicodeEncodeError:
        raise RequestError("schema", "note is not valid Unicode text") from None
    member = doc.get("member")
    if member is not None and (not isinstance(member, str) or not _MEMBER_RE.match(member)
                               or ".." in member.split("/")):
        raise RequestError("schema", "member is not a store entry name")
    return Request(rid, target, base_sha, content, scope, note, member)


def build_request(request_id: str, target: str, base_sha256: Optional[str], content: bytes,
                  scope: Optional[str] = None, note: str = "",
                  member: Optional[str] = None) -> bytes:
    """Serialize a request (used by the Container-side submit command)."""
    doc = {
        "schema": REQUEST_SCHEMA,
        "request_id": request_id,
        "target": target,
        "base": {"absent": True} if base_sha256 is None else {"sha256": base_sha256},
        "content_b64": base64.b64encode(content).decode("ascii"),
    }
    if scope is not None:
        doc["scope"] = scope
    if note:
        doc["note"] = note
    if member is not None:
        doc["member"] = member
    return json.dumps(doc, sort_keys=True).encode("utf-8")


def build_op(request_id: str, op: str, branch: str, upstream: str) -> bytes:
    """Serialize a named safe Git operation."""
    return json.dumps({"schema": OP_SCHEMA, "request_id": request_id, "op": op,
                       "branch": branch, "upstream": upstream}, sort_keys=True).encode("utf-8")
