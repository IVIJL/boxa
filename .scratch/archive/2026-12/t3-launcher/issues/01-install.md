# 01 — Install the T3 launcher from Boxa on a second machine

Status: done

## Parent

Local T3 web.

## ADR

None. Host launcher integration.

## What to build

Provide one installation command for the local web on Windows through WSL
and on x86-64 Linux. Make the current integration transferable before publication.

## Acceptance criteria

- [x] Prepare the verified runtime without starting Projects or opening a browser.
- [x] Install user launchers on Windows and Linux with a repeatable command.
- [x] Test shortcut handling with this WSL and an isolated XDG directory.
- [x] Test the offline source transfer against clean Boxa copies and document usage.

## Blocked by

None.

## Comments

2026-12-17. Implemented the installer in the checkout and the local Boxa
installation. Checked distro and user argument handling, native browser
selection, existing-file protection and no credential storage. Repeated
the WSL command, confirmed the Start menu link and verified that the
previous Windows desktop shortcut was preserved. No GUI was automated.

All 27 Python tests passed on the installed copy. Validated desktop entries
with desktop-file-validate under a temporary XDG_DATA_HOME. Help, naming,
auto-mode, Bash/Zsh syntax, Bash completion, panel fixture and two HTTP
checks passed. Both running T3 projects were left online.

The delivery script is a self-contained source patch for existing Boxa.
Tested compatibility checks, conflicting file refusal, install, repeat and
the Python suite in clean archives of e68bde7 and c3f821e. For the cold
cache test replayed the actual downloaded T3 archive including SHA-256
verification. Native graphical launch in Omarchy is still unverified.
VS Code attachment is a separate follow-up.
