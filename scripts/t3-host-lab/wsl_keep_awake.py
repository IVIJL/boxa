#!/usr/bin/python3 -I
"""The one WSL PowerShell invocation used by T3 0.1.16, never a general shell."""
import os
import sys

POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
PREFIX = (
    "$t = Add-Type -Name Power -Namespace T3 -PassThru -MemberDefinition "
    """'[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'; """
)
REQUEST = "$t::SetThreadExecutionState([uint32]2147483649)"
WAIT = "[Console]::Out.WriteLine(); [void][Console]::In.ReadToEnd()"
T3_COMMAND = PREFIX + "[void]" + REQUEST + "; " + WAIT
# T3 considers the first stdout line an acknowledgement. Only signal success
# after Windows accepts the request, then hold it until the server closes stdin.
HOLD = "$ErrorActionPreference = 'Stop'; " + PREFIX + "if (" + REQUEST + " -eq 0) { exit 1 }; " + WAIT


def main(args):
    # T3 checks for PowerShell before offering Reveal in File Explorer. Treat
    # its payload as data for the sibling launcher. No script reaches Windows.
    if len(args) == 6 and args[:5] == [
            "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand"]:
        explorer = os.path.join(os.path.dirname(os.path.abspath(__file__)), "explorer.exe")
        if os.path.isfile(explorer):
            os.execv(explorer, [explorer, "--reveal", args[5]])
        return 64
    if args != ["-NoProfile", "-NonInteractive", "-Command", T3_COMMAND]:
        return 64
    # No caller-supplied script, arguments, working directory or WSLENV imports.
    os.chdir(os.path.dirname(POWERSHELL))
    env = {k: os.environ[k] for k in ("WSL_INTEROP",) if k in os.environ}
    os.execve(POWERSHELL, [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", HOLD], env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
