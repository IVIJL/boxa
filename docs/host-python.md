# Python on the host

These host commands run Python on your machine: the
[review](review.md) and the [Git guard](protected-git.md), `boxa mcp`,
[T3](t3.md) and [Agent-browser](agent-browser.md). Everything else in Boxa
works without it, and Containers use the Python of the image.

Boxa finds one Python and uses it everywhere on the host:

1. **The system Python**, `/usr/bin/python3`, when it is 3.11 or newer and
   complete (Debian's `python3-minimal` is not). On macOS it counts only when
   Apple's command line tools have a `python3`; Boxa never opens their
   installation dialog. Nothing is written into it.
2. **Boxa's own**, a pinned CPython build from
   [python-build-standalone](https://github.com/astral-sh/python-build-standalone),
   the builds `uv` uses. Boxa asks first and says what it downloads, from
   where, how big it is and where it goes: about 30 MB, into
   `~/.local/lib/boxa/python/`, where it takes about 130 MB with the archive.
   A download with another SHA-256 than the one in `lib/host-python.conf` is
   deleted, not unpacked.
3. **None.** When you decline, the commands above say why they are off.

The first `python3` in `PATH` does not matter, and neither does `uv`. Boxa
installs no system package and does not change `PATH`.

Boxa runs its own Python code isolated (`-I`), on the host and in the Container:
a `json.py` or an `mcp/` in the Project is never imported, and your `PYTHONPATH`
and other `PYTHON*` variables do not count for Boxa. They stay as they are for
the programs Boxa starts.

```
boxa doctor                      says which Python is used
boxa doctor --fix host-python    asks again, also after a "no"
```

`install.sh` and `boxa update` ask once per build. `install.sh --yes` installs
Boxa's own Python without a question, for your user only; it never installs the
Git guard or its Python. Without a terminal and without `--yes`, Boxa only
prints the command. An update that brings a newer build asks again. Until you
agree Boxa goes on with the build it has, and it keeps the previous one so that
running programs do not lose theirs.

Two programs cannot use a Python in your home, so each gets a copy that belongs
to root, only when Boxa uses its own. Root checks the SHA-256 again after the
archive has left your reach:

| Copy | Why | Made by |
| --- | --- | --- |
| `/usr/local/lib/boxa-git-guard/python/` | whoever can write the interpreter can switch the guard off | `boxa review git-guard install`, in its one `sudo` |
| `/usr/local/lib/boxa/agent-browser/python/` (Linux) | the user `boxa-agent` cannot read your home | the Agent-browser step of `install.sh`, `boxa update` and `boxa doctor` |

The guard needs only Python 3.9, so it can use a system Python that is too old
for the other commands. `boxa uninstall` removes all of it; removing the guard
removes the guard's copy.

There are builds for x86-64 and ARM64, Linux with glibc and macOS. Elsewhere
(musl, NixOS) install the system's `python3`.

## Windows

On WSL2 everything runs inside the distribution. Boxa needs neither Python nor
Git installed in Windows, and the installer never offers or asks for them. When
Source Control in VS Code does not work with a folder in WSL, VS Code needs its
[WSL extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-wsl),
not Git for Windows. A folder opened through `\\wsl.localhost` with Git for
Windows goes around the Git guard.

## A new Python version (maintainers)

`lib/host-python.conf` is the only place with the minimum versions, the pinned
build and its checksums. For a security fix raise `version`, `build` and the
four rows from the release's `SHA256SUMS`, run
`tests.test_host_python` and `tests.test_review_guardhost`, and release Boxa as
usual. `boxa update` then offers the build, and `boxa doctor` says that the
guard's copy is older.
