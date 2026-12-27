"""The one seam between the review service and the desktop.

:class:`Platform` has two operations: show a notification, and open a URL in
the user's default browser. Tests replace it with a recorder; the real
implementation below stays thin and mirrors the backend cascade of
``scripts/deliver-allow-for-notification.sh`` (ADR 0009): WSL2 toast through
``powershell.exe``, ``notify-send`` with a default action on Linux,
``terminal-notifier`` or ``osascript`` on macOS.

Click behavior:

* **WSL2** — the toast's protocol launch opens a single-use launch link in the
  Windows default browser, which starts a session and shows the page. This
  holds for a proposal (issue 23), a waiting Git command (issue 18) and a
  dangerous rebase state (issue 20). The link is a credential: it reaches
  PowerShell in the environment and never in an argument.
* **Linux** — the default action runs ``boxa review open <id>`` on the host,
  which authorizes a fresh session and opens the page. The launch link is not
  used. When the command cannot, a second notification says why.
* **macOS** — ``terminal-notifier -open`` gets the launch link, as an argument,
  and behaves like WSL2; ``osascript`` cannot be clicked, the body names the
  terminal command.

``danger`` adds a warning icon (WSL2 toast, ``notify-send -u critical``).
:meth:`Platform.warn` is such a notification without a click, for when no
review server runs that could show a page.

**An old notification.** A link leads to one running server, so a notification
must not outlive it. On WSL2 every toast has the id of what it announces as its
tag: a new one with that tag takes the place of the old one, also silently
(``quiet``), and :meth:`Platform.clear` removes it. For a server that was
killed :mod:`review.watch` does that, but not silently, because both take the
popup off the screen (``quiet_hides``). On Linux nothing
has to be removed: a click asks for the server that runs then.

**What Windows shows.** A popup has the title and four lines of the body, the
notification centre less, and nothing can be expanded (issue
host-test-findings 07). So every notification of the review starts the body
with the terminal command, on a line of its own, and names are cut
(:func:`cut`). ``tests/test_review_danger.py`` holds the limit.

Values reach PowerShell through environment variables, never through string
interpolation. Not verified in this repository: see
``.scratch/tmp/handoffs/host-test-03.md``.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
from typing import Optional

__all__ = ["Platform", "RealPlatform", "cut", "safe_review_url"]

_URL_RE = re.compile(r"^http://127\.0\.0\.1:[0-9]{1,5}/[A-Za-z0-9/_-]*$")
OPEN_HINT = "Or run on the host: boxa review open"
_WSL_APP_ID = "Boxa.AllowFor"  # provisioned by ensure-allow-for-host-state.sh
_WSL_GROUP = "boxa-review"
_DANGER_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "danger.png")


def safe_review_url(url: str) -> bool:
    """Only loopback review URLs with a plain path may leave the service."""
    return bool(_URL_RE.match(url))


def cut(name: str, limit: int = 20) -> str:
    """A name for a notification: a long one must not push the rest out."""
    return name if len(name) <= limit else name[:limit - 3] + "..."


class Platform:
    quiet_hides = False  # a quiet replacement takes the popup off the screen
    sender_fds = ()  # only PowerShell inherits these, to keep sender.lock until it ends

    def notify(self, title: str, body: str, url: str, proposal_id: Optional[str],
               hint: str = OPEN_HINT, danger: bool = False, quiet: bool = False) -> bool:
        """``hint`` is the last line: how to do the same in a terminal. It is
        empty when the body says it.
        ``quiet`` replaces the notification with the same ``proposal_id``
        without a new alert."""
        raise NotImplementedError

    def open_url(self, url: str) -> bool:
        raise NotImplementedError

    def warn(self, title: str, body: str, tag: str = "", quiet: bool = False) -> bool:
        """A danger notification without a click action: warning icon where
        the backend has one."""
        raise NotImplementedError

    def clear(self, tags: list) -> None:
        """Remove the notifications with these ids, or all of them for an
        empty list. A backend that cannot does nothing."""


_CLICK, _TERMINAL = "Click, or run: ", "In a terminal: "


def way_in(command: str, page: bool) -> str:
    """The first line of a short notification, often the only one Windows
    shows. Without a page it must not look as if a click would open something.
    The command has no id: nobody can copy it from a notification."""
    return (_CLICK if page else _TERMINAL) + command


def _tag(proposal_id: Optional[str]) -> str:
    """Windows before 1703 takes 16 characters."""
    return (proposal_id or "summary")[:16]


def _is_wsl() -> bool:
    try:
        with open("/proc/version", encoding="utf-8", errors="replace") as fh:
            return "microsoft" in fh.read().lower()
    except OSError:
        return False


def _detach(argv: list, env: Optional[dict] = None) -> bool:
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        return True
    except OSError:
        return False


_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null
$title  = [System.Security.SecurityElement]::Escape($env:BOXA_TOAST_TITLE)
$open = "<toast scenario='reminder'>"
if ($env:BOXA_TOAST_LAUNCH) {
    $launch = [System.Security.SecurityElement]::Escape($env:BOXA_TOAST_LAUNCH)
    $open = "<toast activationType='protocol' launch='$launch' scenario='reminder'>"
}
$bodyXml = ""
foreach ($p in ($env:BOXA_TOAST_BODY -split "`n", 2)) {
    if ($p) { $bodyXml += "<text>" + [System.Security.SecurityElement]::Escape($p) + "</text>" }
}
if ($env:BOXA_TOAST_ICON) {
    $dir = Join-Path $env:LOCALAPPDATA 'Boxa'
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $icon = Join-Path $dir 'review-danger.png'
    [System.IO.File]::WriteAllBytes($icon, [System.Convert]::FromBase64String($env:BOXA_TOAST_ICON))
    $src = [System.Security.SecurityElement]::Escape(([System.Uri]$icon).AbsoluteUri)
    $bodyXml += "<image placement='appLogoOverride' src='$src'/>"
}
$xml = "$open<visual><binding template='ToastGeneric'><text>$title</text>$bodyXml</binding></visual><actions><action content='Dismiss' arguments='dismiss' activationType='system'/></actions></toast>"
$doc = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime]::new()
$doc.LoadXml($xml)
$toast = [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime]::new($doc)
$toast.Tag = $env:BOXA_TOAST_TAG
$toast.Group = $env:BOXA_TOAST_GROUP
if ($env:BOXA_TOAST_QUIET) { $toast.SuppressPopup = $true }
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]::CreateToastNotifier($env:BOXA_TOAST_APPID).Show($toast)
"""

_CLEAR_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
$history = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]::History
if ($env:BOXA_TOAST_TAGS) {
    foreach ($tag in ($env:BOXA_TOAST_TAGS -split ' ')) {
        $history.Remove($tag, $env:BOXA_TOAST_GROUP, $env:BOXA_TOAST_APPID)
    }
} else {
    $history.RemoveGroup($env:BOXA_TOAST_GROUP, $env:BOXA_TOAST_APPID)
}
"""

_OPEN_PS = "Start-Process -FilePath $env:BOXA_REVIEW_URL"


# A service or T3 environment under WSL often has no Windows directory on
# PATH. Then the Windows location of PowerShell is translated by `wslpath`,
# which knows the automount root (`/mnt/` unless /etc/wsl.conf changes it),
# so notifications and the browser launch keep working there.
_POWERSHELL_WINDOWS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


def _wsl_path(windows_path: str) -> Optional[str]:
    """The WSL path of a Windows path, from `wslpath -u`; None without it."""
    exe = shutil.which("wslpath")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-u", windows_path], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    path = proc.stdout.strip()
    return path if proc.returncode == 0 and path.startswith("/") else None


def _powershell() -> Optional[str]:
    exe = shutil.which("powershell.exe")
    if exe:
        return exe
    candidate = _wsl_path(_POWERSHELL_WINDOWS)
    if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
        return candidate
    return None


class RealPlatform(Platform):
    """Desktop backends. ``open_command`` is argv that opens one proposal."""

    def __init__(self, open_command: list) -> None:
        self.open_command = list(open_command)

    @property
    def quiet_hides(self) -> bool:
        return _is_wsl() and _powershell() is not None

    def _ps(self, script: str, env_vars: dict, timeout: float = 30) -> bool:
        exe = _powershell()
        if not exe:
            return False
        env = dict(os.environ, **env_vars)
        env["WSLENV"] = ":".join(env_vars)
        try:
            # -EncodedCommand (UTF-16LE base64) like deliver-allow-for-notification.sh:
            # no quoting survives the WSL argv -> Windows command line hop.
            encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            proc = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                  env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=timeout, check=False,
                                  pass_fds=self.sender_fds, start_new_session=True)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return proc.returncode == 0

    def _toast(self, title: str, body: str, url: str, tag: Optional[str], danger: bool,
               quiet: bool) -> bool:
        values = {"BOXA_TOAST_APPID": _WSL_APP_ID, "BOXA_TOAST_TITLE": title,
                  "BOXA_TOAST_BODY": body}
        if url:
            values["BOXA_TOAST_LAUNCH"] = url
        if danger:
            with open(_DANGER_ICON, "rb") as fh:
                values["BOXA_TOAST_ICON"] = base64.b64encode(fh.read()).decode("ascii")
        values.update(BOXA_TOAST_TAG=_tag(tag), BOXA_TOAST_GROUP=_WSL_GROUP)
        if quiet:
            values["BOXA_TOAST_QUIET"] = "1"
        return self._ps(_TOAST_PS, values)

    def notify(self, title: str, body: str, url: str, proposal_id: Optional[str],
               hint: str = OPEN_HINT, danger: bool = False, quiet: bool = False) -> bool:
        if not safe_review_url(url):
            return False
        text = f"{body}\n{hint}" if hint else body
        if _is_wsl() and _powershell():
            return self._toast(title, text, url, proposal_id, danger, quiet)
        if sys.platform == "darwin":
            if shutil.which("terminal-notifier"):
                return _detach(["terminal-notifier", "-title", title, "-message",
                                text, "-group", _tag(proposal_id), "-open", url])
            if quiet:
                return True
            if shutil.which("osascript"):
                script = ("on run argv\ndisplay notification (item 2 of argv) with title "
                          "(item 1 of argv)\nend run")
                if body.startswith(_CLICK):  # it cannot be clicked here
                    body = _TERMINAL + body[len(_CLICK):]
                return _detach(["osascript", "-e", script, title,
                                f"{body} — {hint}" if hint else body])
            return False
        if shutil.which("notify-send") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            if quiet:
                return True  # a click does not depend on the server that sent it
            open_argv = self.open_command + (
                [proposal_id] if re.fullmatch(r"[0-9a-f]{32}", proposal_id or "") else [])
            # The listener waits for the click detached; argv goes positionally,
            # so nothing is interpolated into the shell text.
            listener = ('a=$(notify-send -t 0 -u "$3" -a boxa -A "default=Open review" "$1" "$2" '
                        '2>/dev/null); shift 3; [ "$a" = default ] || exit 0; '
                        'why=$("$@" 2>&1) || notify-send -a boxa "Boxa review: no page opened" '
                        '"$why"')
            return _detach(["sh", "-c", listener, "sh", title, text,
                            "critical" if danger else "normal"] + open_argv)
        return False

    def clear(self, tags: list) -> None:
        if _is_wsl() and _powershell():
            self._ps(_CLEAR_PS, {"BOXA_TOAST_APPID": _WSL_APP_ID, "BOXA_TOAST_GROUP": _WSL_GROUP,
                                 "BOXA_TOAST_TAGS": " ".join(map(_tag, tags))}, timeout=10)
        elif sys.platform == "darwin" and shutil.which("terminal-notifier"):
            for tag in map(_tag, tags):
                _detach(["terminal-notifier", "-remove", tag])

    def warn(self, title: str, body: str, tag: str = "", quiet: bool = False) -> bool:
        if _is_wsl() and _powershell():
            return self._toast(title, body, "", tag, True, quiet)
        if quiet and not (sys.platform == "darwin" and shutil.which("terminal-notifier")):
            return True
        if sys.platform == "darwin":
            if shutil.which("terminal-notifier"):
                return _detach(["terminal-notifier", "-title", title, "-message", body,
                                "-group", _tag(tag)])
            if shutil.which("osascript"):
                script = ("on run argv\ndisplay notification (item 2 of argv) with title "
                          "(item 1 of argv)\nend run")
                return _detach(["osascript", "-e", script, title, body])
            return False
        if shutil.which("notify-send") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return _detach(["notify-send", "-u", "critical", "-i", "dialog-warning", "-a", "boxa",
                            title, body])
        return False

    def open_url(self, url: str) -> bool:
        if not url.startswith("http://127.0.0.1:"):
            return False
        if _is_wsl() and _powershell():
            return self._ps(_OPEN_PS, {"BOXA_REVIEW_URL": url})
        if sys.platform == "darwin":
            return _detach(["open", url])
        for opener in ("xdg-open", "gio"):
            exe = shutil.which(opener)
            if exe:
                return _detach([exe, url] if opener == "xdg-open" else [exe, "open", url])
        return False
