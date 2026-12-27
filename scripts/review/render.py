"""Server-rendered HTML for the review pages.

Every dynamic value passes through :func:`html.escape`. There is no script
at all; the single ``<style>`` element carries the per-response CSP nonce.
Nothing loads from outside the page.

What a reader sees of a proposal is decided here once, for the page and for the
terminal (:mod:`review.terminal`): :func:`spelled` says which characters are
spelled out, :func:`diff_rows` which rows a diff has and :func:`meta_rows` what
is said about a record.
"""

from __future__ import annotations

import difflib
import os
import time
import unicodedata
from html import escape
from typing import Optional

from . import approval, danger
from .policy import SCOPE_TEXT

__all__ = ["page", "unauthorized", "message", "index", "proposal", "history", "record",
           "restore_page", "git_command", "git_command_result", "state", "state_result",
           "spent_link", "spelled", "diff_rows", "no_rows", "meta_rows", "secret_pending",
           "secret_withheld", "NO_NEWLINE", "NOTE_TITLE"]

NO_NEWLINE = "no newline at end of file"
NOTE_TITLE = "Agent's note (untrusted, written by the agent)"

_CSS = """
body{font:14px/1.45 system-ui,sans-serif;margin:0 auto;max-width:72rem;padding:1rem 1.5rem;color:#1b1f24}
h1{font-size:1.3rem}h2{font-size:1.1rem;margin-top:1.6rem}
table.meta td{padding:.15rem .8rem .15rem 0;vertical-align:top}
table.meta td:first-child{color:#57606a;white-space:nowrap}
pre.diff{background:#f6f8fa;border:1px solid #d0d7de;padding:.5rem 0;overflow:auto}
pre.diff span{display:block;padding:0 .6rem;white-space:pre}
pre.diff span.ctl{display:inline;padding:0 .15rem;background:#fff8c5;color:#7d4e00;border:1px solid #d4a72c}
.add{background:#dafbe1;color:#116329}.del{background:#ffebe9;color:#82071e}
.hunk{color:#0550ae;background:#ddf4ff}.ctx{color:#1b1f24}.file{color:#57606a}
.note{border-left:4px solid #d4a72c;background:#fff8c5;padding:.4rem .8rem;white-space:pre-wrap}
.warn{border-left:4px solid #cf222e;background:#ffebe9;padding:.4rem .8rem}
.ok{border-left:4px solid #1a7f37;background:#dafbe1;padding:.4rem .8rem}
form{display:inline-block;margin-right:1rem}
button{font:inherit;padding:.4rem 1rem;cursor:pointer}
button.approve{background:#1a7f37;color:#fff;border:0}
button.reject{background:#fff;color:#82071e;border:1px solid #82071e}
ul.list li{margin:.3rem 0}code{font-size:.95em}
"""


def _ts(value: Optional[float]) -> str:
    if not value:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))


def page(title: str, body: str, nonce: str) -> bytes:
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"referrer\" content=\"same-origin\">"
            f"<title>{escape(title)}</title><style nonce=\"{escape(nonce)}\">{_CSS}</style>"
            f"</head><body>{body}</body></html>").encode("utf-8", "backslashreplace")


def unauthorized(nonce: str) -> bytes:
    return page("Boxa review", (
        "<h1>Boxa review</h1><p class=\"warn\">This browser has no review session.</p>"
        "<p>Opening a link never approves anything. To review pending changes, run this in a "
        "host terminal (not inside a Container):</p><pre>boxa review open</pre>"
        "<p>Everything also works in that terminal alone, without a browser. This shows what waits "
        "and names the commands that decide it:</p><pre>boxa review show</pre>"
        "<p>The notification of what waits for your decision has a link that opens its page "
        "without that command. The link works once. When it was used and no browser has a review "
        "session any more, the notification gets a new one within a minute.</p>"), nonce)


def spent_link(sentences: list, nonce: str) -> bytes:
    """A launch link that opens nothing any more: why, and the way on."""
    return page("Boxa review", "<h1>Boxa review</h1>"
                f"<p class=\"warn\">{escape(sentences[0])}</p>"
                + "".join(f"<p>{escape(s)}</p>" for s in sentences[1:])
                + "<p><a href=\"/\">See what waits now</a>, when this browser still has a review "
                "session. Otherwise run this in a host terminal:</p>"
                "<pre>boxa review open    opens the overview in this browser\n"
                "boxa review list    prints it</pre>", nonce)


def message(title: str, text: str, nonce: str, css: str = "warn") -> bytes:
    return page(title, f"<h1>{escape(title)}</h1><p class=\"{css}\">{escape(text)}</p>"
                       "<p><a href=\"/\">Back to pending changes</a></p>", nonce)


def _lines(data: Optional[bytes]) -> list:
    """Split on LF only and keep it, so every other byte stays part of a line."""
    # surrogateescape keeps every invalid byte as its own distinct character,
    # so two versions never compare equal unless their bytes are equal.
    text = (data or b"").decode("utf-8", "surrogateescape")
    return [part + "\n" for part in text.split("\n")[:-1]] + \
        ([text.rsplit("\n", 1)[-1]] if not text.endswith("\n") and text else [])


def spelled(text: str) -> list:
    """``text`` as ``(is a mark, text)`` pieces that make every character of it
    unambiguous.

    The user approves what is shown, so two different strings must never look
    alike. Printable ASCII and the tab are shown as they are, except spaces and
    tabs at the end, which nobody would see: they are marks. Any other letter,
    digit, punctuation mark or symbol is shown and also listed by code point
    after the text, which exposes look-alike letters and invisible fillers.
    Everything else (controls, format characters, combining marks, separators,
    invalid bytes) is spelled out in place. A mark holds only printable ASCII;
    the output has to set it apart from the text.
    """
    out = []
    listed = []
    end = len(text.rstrip(" \t"))
    for at, ch in enumerate(text):
        code = ord(ch)
        if at >= end:
            out.append((True, "\\t" if ch == "\t" else "\\x20"))
        elif ch == "\t" or 0x20 <= code <= 0x7E:
            out.append((False, ch))
        elif unicodedata.category(ch)[0] in "LNPS":
            out.append((False, ch))
            listed.append(f"U+{code:04X}")
        elif 0xDC80 <= code <= 0xDCFF:
            out.append((True, f"invalid byte 0x{code - 0xDC00:02x}"))
        else:
            out.append((True, {13: "\\r", 11: "\\v", 12: "\\f"}.get(code) or (
                f"\\x{code:02x}" if code < 0x80 else f"\\u{code:04x}")))
    if listed:
        out.append((True, f"non-ASCII: {' '.join(listed)}"))
    return out


def _visible(text: str) -> str:
    """:func:`spelled` as HTML: a mark has its own style."""
    return "".join(f"<span class=\"ctl\">{escape(piece)}</span>" if mark else escape(piece)
                   for mark, piece in spelled(text))


def diff_rows(old: Optional[bytes], new: Optional[bytes], label: str) -> list:
    """The whole diff as ``(kind, sign, text, whether a newline ends it)``;
    ``kind`` is ``file``, ``hunk``, ``add``, ``del`` or ``ctx``."""
    lines = difflib.unified_diff(_lines(old), _lines(new),
                                 f"active: {label}" if old is not None else "(no file)",
                                 f"proposed: {label}", lineterm="", n=3)
    rows = []
    for number, line in enumerate(lines):
        # Only the first two lines are file headers. A content line may itself
        # start with "++" or "--" and must still count as content.
        if number < 2:
            rows.append(("file", "", line, True))
        elif line.startswith("@@"):
            rows.append(("hunk", "", line, True))
        else:
            body = line[1:]
            ends = body.endswith("\n")
            rows.append(({"+": "add", "-": "del"}.get(line[:1], "ctx"), line[:1],
                         body[:-1] if ends else body, ends))
    return rows


def no_rows(old: Optional[bytes], new: Optional[bytes]) -> tuple:
    """``(whether that is a warning, sentence)`` for a diff without a row."""
    if (old or b"") != (new or b""):
        return True, "The versions differ in bytes that cannot be displayed."
    return False, "No textual difference."


def _diff(old: Optional[bytes], new: Optional[bytes], label: str) -> str:
    rows = diff_rows(old, new, label)
    if not rows:
        warn, text = no_rows(old, new)
        return f"<p class=\"warn\">{text}</p>" if warn else f"<p>{text}</p>"
    out = []
    for kind, sign, text, ends in rows:
        shown = _visible(text) + ("" if ends else f"<span class=\"ctl\">({NO_NEWLINE})</span>")
        out.append(f"<span class=\"{kind}\">{escape(sign)}{shown or ' '}</span>")
    return "<pre class=\"diff\">" + "".join(out) + "</pre>"


def meta_rows(rec: dict) -> list:
    """What is said about a record, as ``(name, value)``."""
    rows = [
        ("Effect", rec["effect"]),
        ("Target", f"{rec['target_id']} ({rec['target_kind']})"
                   + (f", member {rec['member']}" if rec.get("member") else "")),
        ("Destination", rec["destination"]),
        ("Project", rec["project_key"]),
        ("Scope", f"{rec['scope']}: {SCOPE_TEXT.get(rec['scope'], rec['scope'])}"),
        ("Base", rec["base_sha256"] or "(no file)"),
        ("Proposed", rec["new_sha256"]),
        ("State", rec["state"]),
        ("Received", _ts(rec.get("created_at"))),
    ]
    for note in rec.get("host_notes") or []:
        rows.append(("Host check", note))
    if rec.get("decided_at"):
        rows.append(("Decided", _ts(rec["decided_at"])))
    if rec.get("outcome"):
        rows.append(("Outcome", rec["outcome"]))
    return rows


def _meta(rec: dict) -> str:
    return "<table class=\"meta\">" + "".join(
        f"<tr><td>{escape(k)}</td><td>{escape(str(v))}</td></tr>"
        for k, v in meta_rows(rec)) + "</table>"


def secret_pending(rec: dict) -> str:
    return (f"Secret-bearing change: {rec.get('secret_reason') or ''}. It will not be kept in "
            "history, was not shown in any notification and cannot be restored later.")


def secret_withheld(rec: dict) -> str:
    return ("Content withheld: this change was classified as secret-bearing "
            f"({rec.get('secret_reason') or 'policy'}). History keeps only its digests.")


def _note(rec: dict) -> str:
    if not rec.get("note"):
        return ""
    return (f"<h2>{NOTE_TITLE}</h2>"
            f"<div class=\"note\">{escape(rec['note'])}</div>")


def index(pending: list, nonce: str, commands: list = (), states: list = ()) -> bytes:
    waiting = "".join(
        f"<li><a href=\"/g/{escape(d['id'])}\"><code>{_visible(d['command'])}</code></a> in "
        f"{_visible(', '.join(os.path.basename(p) for p in d['projects']))}</li>"
        for d in commands)
    if waiting:
        waiting = ("<h1>Git commands that wait for you</h1>"
                   f"<ul class=\"list\">{waiting}</ul>")
    if states:
        items = "".join(
            f"<li><a href=\"/s/{escape(s.id)}\">{escape(s.op)} in "
            f"{_visible(os.path.basename(s.key))}</a>, {_visible(s.where)}: {s.programs} "
            f"program(s){', kept' if kept else ''}</li>" for s, kept in states)
        waiting += ("<h1>Rebase or cherry-pick state that would run a program</h1>"
                    f"<ul class=\"list\">{items}</ul>")
    if pending:
        items = "".join(
            f"<li><a href=\"/p/{escape(r['id'])}\">{escape(r['effect'])}</a> &mdash; "
            f"<code>{escape(r['target_id'])}</code> in {escape(os.path.basename(r['project_key']))}"
            f", received {escape(_ts(r.get('created_at')))}</li>" for r in pending)
        body = f"<ul class=\"list\">{items}</ul>"
    else:
        body = "<p>No pending changes.</p>"
    return page("Boxa review", waiting + "<h1>Pending changes</h1>" + body +
                "<p><a href=\"/history\">Decision history (30 days)</a></p>", nonce)


def proposal(rec: dict, old: Optional[bytes], new: Optional[bytes], csrf: str,
             nonce: str) -> bytes:
    parts = [f"<h1>{escape(rec['effect'])}</h1>", _meta(rec)]
    if rec.get("secret"):
        parts.append(f"<p class=\"warn\">{escape(secret_pending(rec))}</p>")
    parts.append(_note(rec))
    parts.append("<h2>Change</h2>")
    parts.append(_diff(old, new, rec["target_id"]))
    if rec["state"] == "pending":
        hidden = (f"<input type=\"hidden\" name=\"csrf\" value=\"{escape(csrf)}\">"
                  f"<input type=\"hidden\" name=\"digest\" value=\"{escape(rec['digest'])}\">"
                  f"<input type=\"hidden\" name=\"scope\" value=\"{escape(rec['scope'])}\">")
        action = f"/p/{escape(rec['id'])}/decide"
        parts.append(
            "<h2>Decision</h2><p>Approving applies exactly the version shown above, for the scope "
            "shown above. If the target changes first, nothing is applied.</p>"
            f"<form method=\"post\" action=\"{action}\">{hidden}"
            "<input type=\"hidden\" name=\"action\" value=\"approve\">"
            "<button class=\"approve\" type=\"submit\">Approve this version</button></form>"
            f"<form method=\"post\" action=\"{action}\">{hidden}"
            "<input type=\"hidden\" name=\"action\" value=\"reject\">"
            "<button class=\"reject\" type=\"submit\">Reject</button></form>")
    parts.append("<p><a href=\"/\">Back to pending changes</a></p>")
    return page("Boxa review: " + rec["effect"], "".join(parts), nonce)


def history(records: list, nonce: str) -> bytes:
    if records:
        items = "".join(
            f"<li><a href=\"/h/{escape(r['id'])}\">{escape(_ts(r.get('decided_at')))}</a> "
            f"{escape(r['state'])} &mdash; {escape(r['effect'])} &mdash; "
            f"<code>{escape(r['target_id'])}</code>"
            f"{' (secret-bearing, not stored)' if r.get('secret') else ''}</li>"
            for r in sorted(records, key=lambda r: r.get("decided_at") or 0, reverse=True))
        body = f"<ul class=\"list\">{items}</ul>"
    else:
        body = "<p>No decisions in the last 30 days.</p>"
    return page("Boxa review history", "<h1>Decision history (30 days)</h1>" + body +
                "<p><a href=\"/\">Back to pending changes</a></p>", nonce)


def record(rec: dict, old: Optional[bytes], new: Optional[bytes], restore: dict,
           nonce: str) -> bytes:
    parts = [f"<h1>{escape(rec['effect'])}</h1>", _meta(rec), _note(rec)]
    if rec.get("secret"):
        parts.append(f"<p class=\"warn\">{escape(secret_withheld(rec))}</p>")
    elif old is not None or new is not None:
        parts.append("<h2>Change</h2>" + _diff(old, new, rec["target_id"]))
    if restore["available"]:
        parts.append(f"<p><a href=\"/h/{escape(rec['id'])}/restore\">Restore the version before "
                     "this change&hellip;</a></p>")
    else:
        parts.append(f"<p class=\"warn\">Restore unavailable: {escape(restore['reason'])}</p>")
    parts.append("<p><a href=\"/history\">Back to history</a></p>")
    return page("Boxa review record", "".join(parts), nonce)


def restore_page(view: dict, csrf: str, nonce: str) -> bytes:
    rec = view["record"]
    parts = [f"<h1>Restore {escape(rec['target_id'])}</h1>", _meta(rec),
             "<h2>What restore would change now</h2>",
             _diff(view["current"], view["restore"], rec["target_id"]),
             f"<form method=\"post\" action=\"/h/{escape(rec['id'])}/restore\">"
             f"<input type=\"hidden\" name=\"csrf\" value=\"{escape(csrf)}\">"
             f"<input type=\"hidden\" name=\"digest\" value=\"{escape(view['digest'])}\">"
             "<p><label><input type=\"checkbox\" name=\"confirm\" value=\"restore\" required> "
             "I confirm restoring this version for the scope shown above.</label></p>"
             "<button class=\"approve\" type=\"submit\">Restore</button></form>",
             "<p><a href=\"/history\">Back to history</a></p>"]
    return page("Boxa review restore", "".join(parts), nonce)


def _rows(text: str, marks: bool = False) -> str:
    """Text for a ``pre``, one row per line; ``marks`` colors a patch."""
    out = []
    for line in text.split("\n"):
        cls = "ctx"
        if marks:
            cls = "file" if line.startswith(("commit ", "diff ")) else \
                {"+": "add", "-": "del", "@": "hunk"}.get(line[:1], "ctx")
        out.append(f"<span class=\"{cls}\">{_visible(line) or ' '}</span>")
    return "<pre class=\"diff\">" + "".join(out) + "</pre>"


def _table(rows: list) -> str:
    return "<table class=\"meta\">" + "".join(
        f"<tr><td>{escape(k)}</td><td>{_visible(v)}</td></tr>" for k, v in rows) + "</table>"


def _programs(doc: dict) -> str:
    head = "<h2>Programs this would run on this machine</h2>"
    if not doc["findings"]:
        return head + f"<p>{escape(approval.NO_PROGRAMS)}</p>"
    return head + "<p>They come from files a Container can write.</p>" \
        + _rows("\n".join(doc["findings"]))


def _commits(doc: dict) -> str:
    out = f"<h2>Commits already made by this {escape(doc['op'] or 'operation')}</h2>"
    if doc["remark"]:
        out += f"<p class=\"note\">{escape(doc['remark'])}</p>"
    if doc["commits"]:
        return out + _rows(doc["commits"].rstrip("\n"), marks=True)
    return out + ("" if doc["remark"] else "<p>None yet.</p>")


def _button(action: str, hidden: str, name: str, css: str, label: str) -> str:
    return (f"<form method=\"post\" action=\"{action}\">{hidden}"
            f"<input type=\"hidden\" name=\"action\" value=\"{name}\">"
            f"<button class=\"{css}\" type=\"submit\">{label}</button></form>")


def git_command(doc: dict, csrf: str, nonce: str) -> bytes:
    """The page of a Git command that waits (:mod:`review.approval`)."""
    good, text = approval.describe(doc)
    rows = [("Command", doc["command"]), ("Project", ", ".join(doc["projects"])),
            ("Started in", doc["directory"]), ("Started", _ts(doc["created"])),
            ("Containers", ", ".join(doc["containers"]) or "none that can write this is running")]
    parts = ["<h1>Git waits for your decision</h1>", _table(rows)]
    if not approval.is_waiting(doc):
        parts.append(f"<p class=\"{'ok' if good else 'warn'}\">{escape(text)}</p>")
        parts.append(_next(doc))
    if doc["down"]:
        parts.append("<p class=\"warn\">Docker does not answer, so nothing can be paused. A "
                     "Container that still runs could change the state while Git reads it. "
                     f"({_visible(doc['down'])})</p>")
    parts.append(_programs(doc))
    if approval.is_waiting(doc):
        hidden = (f"<input type=\"hidden\" name=\"csrf\" value=\"{escape(csrf)}\">"
                  f"<input type=\"hidden\" name=\"digest\" value=\"{escape(doc['digest'])}\">")
        action = f"/g/{escape(doc['id'])}/decide"

        def button(name: str, css: str, label: str) -> str:
            return _button(action, hidden, name, css, label)
        work = escape(doc["op"] or "rebase or cherry-pick")
        parts.append(
            "<h2>Decision</h2><p><b>Agree</b> pauses the Containers, checks that the state is "
            "still the one shown here and lets the waiting command go on. <b>Reject</b> runs "
            f"nothing and leaves the {work} in progress."
            + (f" <b>Abort</b> runs <code>git {work} --abort</code>, which runs none of these "
               "programs." if doc["op"] else " To abort, use Git yourself: this command is a "
               "shell command, so Boxa cannot tell what to abort.") + "</p>"
            + button("agree", "approve", "Agree and run") + button("reject", "reject", "Reject")
            + (button("abort", "reject", f"Abort the {work}") if doc["op"] else ""))
    parts.append(_commits(doc))
    parts.append("<p><a href=\"/\">Back to the overview</a></p>")
    return page("Boxa review: Git waits", "".join(parts), nonce)


def _next(doc: dict) -> str:
    nxt = (doc["result"] or {}).get("next")
    if not isinstance(nxt, str) or not nxt.isalnum():
        return ""
    return f"<p><a href=\"/g/{escape(nxt)}\">Open the new request</a></p>"


def git_command_result(doc: dict, good: bool, text: str, nonce: str) -> bytes:
    return page("Boxa review", "<h1>Boxa review</h1>"
                f"<p class=\"{'ok' if good else 'warn'}\">{escape(text)}</p>" + _next(doc)
                + f"<p><a href=\"/g/{escape(doc['id'])}\">Show this request again</a></p>"
                "<p><a href=\"/\">Back to the overview</a></p>", nonce)


def _state_buttons(doc: dict, csrf: str, no_pause: bool = False, only: str = "") -> str:
    """The forms of a state's page. ``no_pause``: the owner has read that no
    Container can be paused."""
    hidden = (f"<input type=\"hidden\" name=\"csrf\" value=\"{escape(csrf)}\">"
              f"<input type=\"hidden\" name=\"digest\" value=\"{escape(doc['digest'])}\">"
              + ("<input type=\"hidden\" name=\"nopause\" value=\"1\">" if no_pause else ""))
    labels = {"remove": ("approve", "Remove the lines"),
              "abort": ("reject", f"Abort the {escape(doc['op'])}"),
              "keep": ("reject", "Keep them")}
    return "".join(_button(f"/s/{escape(doc['id'])}/decide", hidden, name, *labels[name])
                   for name in danger.possible(doc) if only in ("", name))


def state(doc: dict, csrf: str, nonce: str, notice: str = "") -> bytes:
    """The page of a rebase or cherry-pick state that would run a program
    (:mod:`review.danger`). ``notice``: why it is shown again."""
    op = escape(doc["op"])
    parts = [f"<h1>Do not continue this {op} yet</h1>"]
    if notice:
        parts.append(f"<p class=\"warn\">{_visible(notice)}</p>")
    parts.append(_table([("Operation", doc["op"]), ("Project", doc["key"]),
                         ("Git directory", doc["where"])]))
    if doc["kept"]:
        parts.append("<p class=\"ok\">You keep this state. It is not announced until it "
                     "changes.</p>")
    parts.append(_programs(doc))
    if doc["problem"]:
        parts.append("<p class=\"warn\">Boxa changes nothing here, because the state cannot be "
                     f"read: {_visible(doc['problem'])}. Look at the files in the Git directory "
                     f"yourself before you continue the {op}.</p>")
    else:
        parts.append(
            "<h2>Decision</h2><p><b>Remove</b> takes out what is listed above and leaves the "
            f"{op} in progress with everything else as it is. <b>Abort</b> runs <code>git {op} "
            "--abort</code>, which runs none of these programs. Both pause the Containers and "
            "change nothing when the state is not the one shown here any more. <b>Keep</b> is for "
            "lines you know: nothing changes, and this state is not announced again until it "
            f"changes. To continue the {op}, use Git.</p>")
        if doc["no_abort"]:
            parts.append(f"<p class=\"note\">Boxa offers no Abort here: {_visible(doc['no_abort'])}."
                         "</p>")
        if not doc["complete"]:
            parts.append("<p class=\"note\">The list above is not complete, so this state cannot be "
                         "kept. Remove takes out the lines that are not shown, too.</p>")
        parts.append(_state_buttons(doc, csrf))
        parts.append(f"<h2>What Abort would lose</h2>{_rows(chr(10).join(danger.loss_text(doc)))}")
    parts.append(_commits(doc))
    parts.append("<p><a href=\"/\">Back to the overview</a></p>")
    return page(f"Boxa review: {doc['op']}", "".join(parts), nonce)


def state_result(doc_id: str, good: bool, text: str, nonce: str, ask: str = "") -> bytes:
    return page("Boxa review", "<h1>Boxa review</h1>"
                f"<p class=\"{'ok' if good else 'warn'}\">{_visible(text)}</p>{ask}"
                f"<p><a href=\"/s/{escape(doc_id)}\">Look at this state again</a></p>"
                "<p><a href=\"/\">Back to the overview</a></p>", nonce)


def state_without_pause(doc: dict, action: str, csrf: str, text: str, nonce: str) -> bytes:
    """Docker does not answer: the same decision once more, without a pause."""
    return state_result(doc["id"], False, text, nonce, "<p>Do it without the pause?</p>"
                        + _state_buttons(doc, csrf, no_pause=True, only=action))
