"""Proposals and records as text for a terminal (ADR 0040, issue 19).

The rules are those of the page: :mod:`review.render` decides which rows there
are and which characters are spelled out. This module only writes them down.

Everything a Container can influence goes through :meth:`View.visible`. What
comes out holds no control character but the styles this module adds, so nothing
can move the cursor, change the title or reorder a line.

A mark is written as ``<\\r>``. On a terminal it is also in reverse video, but
the text alone has to be unambiguous too: text that looks like such a mark has
its ``<`` spelled out, as ``<\\x3c>``. A tab is a mark here, because a terminal
shows it like the spaces up to the next tab stop. A terminal breaks a long row
by itself, and the rest of it would look like a row of its own, so rows are
broken here and each continuation begins with a mark.
"""

from __future__ import annotations

import os
import re
from typing import Optional

from . import render

__all__ = ["View"]

_LOOKS_LIKE_A_MARK = re.compile(
    r"<(?=(?:\\[rvft]|\\x[0-9a-f]{2}|\\u[0-9a-f]{4,6}|invalid byte 0x[0-9a-f]{2}"
    rf"|non-ASCII: [0-9A-FU+ ]+|{render.NO_NEWLINE}|wrapped)>)")
_WRAPPED = "<wrapped>"
_MIN_WIDTH = 2 * len(_WRAPPED)
_MARK = "7"
_COLORS = {"add": "32", "del": "31", "hunk": "36", "file": "2", "warn": "1;31", "title": "1"}


class View:
    """Text for ``stream``: styled and broken into rows only on a terminal."""

    def __init__(self, stream) -> None:
        try:
            tty = stream.isatty()
            self.width = os.get_terminal_size(stream.fileno()).columns if tty else 0
        except (OSError, ValueError):
            tty, self.width = False, 0
        self.style = tty and os.environ.get("TERM") != "dumb"
        # Another encoding may be unable to write a character, and its terminal
        # may take a byte of UTF-8 for a control character.
        self.plain_only = (getattr(stream, "encoding", None) or "utf-8").lower() \
            .replace("_", "-") not in ("utf-8", "utf8")

    def _paint(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.style and code and text else text

    def _pieces(self, text: str) -> list:
        """:func:`render.spelled` with the marks as they are written here."""
        fakes = {m.start() for m in _LOOKS_LIKE_A_MARK.finditer(text)}
        out, at = [], 0
        for mark, piece in render.spelled(text):
            if mark:
                out.append((True, f"<{piece}>"))
            elif at in fakes:
                out.append((True, "<\\x3c>"))
            elif piece == "\t":
                out.append((True, "<\\t>"))
            elif self.plain_only and ord(piece) > 0x7E:
                out.append((True, f"<\\u{ord(piece):04x}>"))
            else:
                out.append((False, piece))
            at += 1  # a piece is one character; the list of them comes last
        return out

    def _row(self, pieces: list, color: str = "") -> str:
        """One row, broken where the terminal would break it."""
        out, run, run_mark, column = [], "", False, 0

        def flush() -> None:
            nonlocal run
            out.append(self._paint(run, _MARK if run_mark else color))
            run = ""
        for mark, piece in pieces:
            for ch in piece:
                # Two columns for each non-ASCII character: rather too early
                # than too late.
                cells = 1 if ch <= "~" else 2
                if self.width >= _MIN_WIDTH and column + cells > self.width:
                    flush()
                    out += ["\n", self._paint(_WRAPPED, _MARK)]
                    column = len(_WRAPPED)
                if mark != run_mark:
                    flush()
                    run_mark = mark
                run += ch
                column += cells
        flush()
        return "".join(out)

    def visible(self, text: str, before: str = "", color: str = "") -> str:
        """One row of any text, after ``before``, which is ours."""
        return self._row([(False, before)] + self._pieces(text), color)

    def meta(self, rows: list) -> str:
        return "\n".join(self.visible(str(value), f"{name + ':':<13}") for name, value in rows)

    def note(self, rec: dict) -> str:
        """Each row with a bar, so none can pass for one of ours."""
        return "\n".join([self._paint(render.NOTE_TITLE + ":", _COLORS["title"])]
                         + [self.visible(line, "  | ") for line in rec["note"].split("\n")])

    def warning(self, text: str) -> str:
        return self.visible(text, color=_COLORS["warn"])

    def diff(self, old: Optional[bytes], new: Optional[bytes], label: str) -> str:
        rows = render.diff_rows(old, new, label)
        if not rows:
            warn, text = render.no_rows(old, new)
            return self.warning(text) if warn else text
        return "\n".join(
            self._row([(False, sign)] + self._pieces(text)
                      + ([] if ends else [(True, f"<{render.NO_NEWLINE}>")]), _COLORS.get(kind, ""))
            for kind, sign, text, ends in rows)
