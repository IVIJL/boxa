"""Secret-bearing classification of a proposed change.

A change is secret-bearing when the policy says so for its target, or when a
conservative heuristic finds credential-like content in either the current
or the proposed version. Secret-bearing changes are never stored in history,
never shown in a notification and cannot be restored; their content
snapshots are deleted as soon as the proposal is decided.

The heuristic errs towards "secret": a false positive only costs the restore
option for that change.
"""

from __future__ import annotations

import re
from typing import Optional

__all__ = ["classify"]

_PATTERNS = (
    ("private key block", re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("credential assignment", re.compile(
        rb"(?i)\b(pass(word|wd)?|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
        rb"client[_-]?secret|auth|credentials?|bearer)\b[\"']?\s*[:=]")),
    ("authorization header", re.compile(rb"(?i)\bauthorization\s*:")),
    ("credential in URL", re.compile(rb"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")),
    ("known token prefix", re.compile(
        rb"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,}|"
        rb"sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,})")),
)


def classify(policy_secret: bool, *versions: Optional[bytes]) -> tuple:
    """Return ``(secret_bearing, reason)``; the reason names no content."""
    if policy_secret:
        return True, "the policy marks this target as secret-bearing"
    for data in versions:
        if not data:
            continue
        for label, pattern in _PATTERNS:
            if pattern.search(data):
                return True, f"the content looks like it holds a secret ({label})"
    return False, ""
