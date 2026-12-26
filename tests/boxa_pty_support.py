"""Runs docker-run.sh on a real pty, with a stand-in `docker`."""

from __future__ import annotations

import os
import pty
import select
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "docker-run.sh")
DESTRUCTIVE = ("stop ", "rm ", "volume rm ", "kill ")

# "q", an empty answer, Esc, Ctrl-C and the end of input.
CANCELS = (b"q\n", b"\n", b"\x1b\n", b"\x03", b"\x04")


class BoxaPtyTestCase(unittest.TestCase):
    """`docker` is the stand-in; it logs its calls to $BOXA_PTY_DOCKER_LOG."""

    docker = "#!/bin/sh\nexit 0\n"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.docker_log = os.path.join(self.home, "docker.log")
        # The working directory names a Project without a Container.
        self.cwd = os.path.join(self.home, "nowhere")
        fake_bin = os.path.join(self.home, "bin")
        for path in (self.cwd, fake_bin):
            os.makedirs(path)
        self._write_bin(fake_bin, "docker", self.docker)
        for name in ("curl", "sudo", "setsid", "ss", "xhost", "notify-send"):
            self._write_bin(fake_bin, name, "#!/bin/sh\nexit 0\n")

        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("BOXA_", "XDG_"))
        }
        # The numbered picker, so that the test needs no fzf.
        self.env.update(
            HOME=self.home,
            PATH=f"{fake_bin}:{self.env['PATH']}",
            BOXA_PICKER_FZF="0",
            BOXA_PTY_DOCKER_LOG=self.docker_log,
        )

    def _assert_untouched(self) -> None:
        """Checked before each answer: nothing may have happened yet."""
        self.assertEqual(self._destructive_calls(), [])

    def _calls(self) -> list[str]:
        with open(self.docker_log, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def _clear_calls(self) -> None:
        with open(self.docker_log, "w", encoding="utf-8"):
            pass

    def _destructive_calls(self) -> list[str]:
        return [call for call in self._calls() if call.startswith(DESTRUCTIVE)]

    @staticmethod
    def _write_bin(directory: str, name: str, body: str) -> None:
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(path, 0o755)

    def _boxa_without_terminal(self, args: list[str]) -> tuple[int, str]:
        self._clear_calls()
        result = subprocess.run(
            ["bash", CLI, *args],
            cwd=self.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            text=True,
            timeout=60,
        )
        return result.returncode, result.stdout

    def _boxa(
        self,
        args: list[str],
        answer: bytes | None = None,
        redirect: str = "",
        confirm: bytes | None = None,
        then: bytes | None = None,
    ) -> tuple[int, str]:
        """Run boxa on its own terminal; answer the picker if one opens.

        `confirm` answers the question for the name of the Project, and `then`
        a second picker.
        """
        self._clear_calls()
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            # A test started as a background job inherits an ignored Ctrl-C.
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            command = f'exec bash "$0" "$@" {redirect}'
            os.execvpe("bash", ["bash", "-c", command, CLI, *args], self.env)
        output = b""
        answered = False
        deadline = time.monotonic() + 60
        try:
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], 0.2)[0]:
                    continue
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
                if answer and not answered and b"/q): " in output:
                    answered = True
                    self._assert_untouched()
                    os.write(fd, answer)
                if confirm and b" to go on: " in output:
                    # Nothing may happen before the question is answered.
                    self._assert_untouched()
                    os.write(fd, confirm)
                    confirm = None
                if then and output.count(b"/q): ") == 2:
                    self._assert_untouched()
                    os.write(fd, then)
                    then = None
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail(f"boxa {args} timed out:\n{output.decode(errors='replace')}")
        finally:
            os.close(fd)
            _, status = os.waitpid(pid, 0)
        return (
            os.waitstatus_to_exitcode(status),
            output.decode(errors="replace").replace("\r\n", "\n"),
        )
