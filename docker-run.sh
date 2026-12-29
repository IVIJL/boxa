#!/bin/bash
# Sources below use runtime-resolved BOXA_DIR paths with source= annotations.
# shellcheck disable=SC1091
# Boxa uses bash 4+ features (mapfile, associative arrays). macOS ships
# bash 3.2, so transparently re-exec under a newer bash if one is installed
# (Homebrew), otherwise fail with an actionable message.
if [ "${BASH_VERSINFO[0]:-0}" -lt 4 ]; then
    for _newer_bash in /opt/homebrew/bin/bash /usr/local/bin/bash; do
        if [ -x "$_newer_bash" ]; then
            exec "$_newer_bash" "$0" "$@"
        fi
    done
    echo "boxa requires bash 4 or newer (this is bash ${BASH_VERSION})." >&2
    echo "On macOS, install a modern bash:  brew install bash" >&2
    exit 1
fi
set -euo pipefail

# =============================================================================
# Boxa — portable dev container with default-deny firewall
# =============================================================================
# Run 'boxa --help' for usage information.
# Install: sudo ln -s /path/to/boxa/docker-run.sh /usr/local/bin/boxa
# =============================================================================

show_help() {
    cat <<'EOF'
Boxa — portable dev container with default-deny firewall

Usage:

Containers:
  boxa [--ssh-config] [--memory SIZE] [--memory-swap SIZE] [path]
                                   Start/attach container for project
  boxa <name>                    Attach to running boxa-<name>
  boxa ls                        List running containers
  boxa mem [project|path]        Show per-project memory diagnostics
  boxa mem set <size> [project|path]
                                   Set a durable per-project Memory limit
  boxa mem set --global <size>   Set the durable global Memory limit
  boxa mem unset [project|path]  Remove durable per-project Memory limits
  boxa mem unset --global       Remove the durable global Memory limits
  boxa ssh                       Show SSH gate state for the current Project
  boxa ssh add                   Add keys to the current Project persona
  boxa ssh off|on [project|path]
                                   Set the durable per-project SSH gate
  boxa ssh off|on --pick          Set the SSH gate for selected Projects
  boxa ssh off|on --global
                                   Set the durable global SSH gate
  boxa forge                     Open the persona and Project dashboard
  boxa forge add [github|gitlab] Register a verified persona
  boxa forge list                List configured personas
  boxa forge keys <name>         Manage a persona's SSH keys
  boxa forge use [<name>]        Assign a persona to selected Projects
  boxa forge default <name>      Set the global default persona
  boxa forge remove <name> [--force]
                                   Remove a persona
  boxa forge on|off [project|path]
                                   Set the durable per-project forge gate
  boxa forge on|off --global     Set the durable global forge gate
  boxa forge set|unset github|gitlab
                                   Store, rotate, or remove a forge token
  boxa stop [name] [--clean]     Stop one container (--clean name: also its data)
  boxa stop --all [--reason TOKEN]
                                   Stop every boxa Container without cleanup
  boxa stop <name> --force       Emergency stop of one Container that hangs
  boxa remove [name|path]        Remove project data and path-keyed config

Ports & connect:
  boxa port <port>               Expose port via Traefik
  boxa ports [--all] [--external]
                                   List active port routes
  boxa connect                   Pick source, targets, and services
  boxa connect <target> <port>   Forward one TCP port to another boxa
  boxa connect host <port> [local-port] [--name <label>] [--all]
                                   Forward one TCP port from the host
                                   --all trusts it in every present/future box
                                   Auto-port: host port, checksum slot,
                                   slot+1, then an interactive prompt
  boxa connections               List cross-boxa and Host TCP forwards

Firewall:
  boxa allow [domain]            List or add allowed firewall domain
  boxa deny [domain]             Remove allowed domain (interactive)
  boxa blocked                   Show blocked DNS queries, allow interactively
  boxa allow-for [N] [name]      Open/status an Allow-for window
  boxa allow-for --stop [name]   Close the active window immediately

Agent-browser:
  boxa agent-browser <cmd> [args]
                                   Manage the Agent-browser command family

MCP:
  boxa mcp <cmd> [args]          Manage MCP servers for boxa Containers

Review (proposed, ADR 0040):
  boxa review <cmd> [args]       Review changes proposed by Containers, in a
                                   browser (open) or in the terminal alone
                                   (list, show, approve, reject, history,
                                   restore)

DNS:
  boxa dns-install [--local|--external]
                                   Configure host resolver for *.test (per-OS)
  boxa dns-status                Show DNS mode + resolver state + verification
  boxa dns-uninstall             Remove host resolver config + dns.conf

Maintenance:
  boxa build [--no-cache|--clean|--progress=plain]
                                   Build/rebuild the boxa image
  boxa update                    Update boxa (skip rebuild for skill and session text only)
  boxa doctor [--fix [step…]]    Check or repair host provisioning
  boxa doctor --fix ownership [project|path]
                                   Repair Project bind-mount ownership
  boxa keep-awake <command>      Manage the optional host keep-awake daemon
  boxa prune [--all]             Remove build cache + dangling images (never volumes)
  boxa uninstall [--purge-ca]    Remove everything (containers, volumes, image).
  boxa claude-token              Generate/regenerate Claude Code token
  boxa sync-skills               Sync host skills to all running containers

Editors & misc:
  boxa t3 install                Prepare T3 and create a launcher (WSL2 or Linux)
  boxa t3 --web                  Open one T3 Code web client for all Projects
  boxa t3 --lab                  Open host T3 Lab (prepare with boxa t3 install --lab)
  boxa t3 --lab-client <choice>  Choose the web client of the stopped Lab (see docs/t3.md)
  boxa t3 [path]                 Open T3 Code inside one Project
  boxa cursor [name]             Open Cursor attached to running boxa
  boxa code [name]               Open VS Code attached to running boxa
  boxa clip                      Grab clipboard image for container use
  boxa ssh-config [add|edit]     Manage boxa SSH config

Examples:
  boxa                           Mount CWD at host project path inside container
  boxa ~/projects/app            Mount specific project
  boxa port 3000                 Route 3000.<project>.test (and external fallback URL)
  boxa allow pypi.org            Allow pypi.org (and *.pypi.org) through firewall
  boxa cursor                    Open Cursor for CWD project

Run 'boxa <command> --help' for details.
EOF
    exit 0
}

show_command_help() {
    local command="${1:-}"

    case "$command" in
        t3)
            host_python::require T3 || exit 1
            host_python -I "$BOXA_DIR/scripts/t3.py" --help
            exit 0
            ;;
        agent-browser)
            cat <<'EOF'
Usage: boxa agent-browser <command> [args]

Manage the Agent-browser session for a boxa Container. The session launches
Host agent Chrome on the host and an in-Container CDP bridge. See ADR 0010.

Commands:
  start [--no-open] [--no-clipboard] [proj]  Start a session
  stop [project]                          Stop a session
  status [project]                        Show session status
  open [--project|-p NAME] <url> [...]    Open one or more URLs
  paste [project]                         Type the host clipboard into Chrome
  allow-for <N> [project]                 Open a network window for N minutes
  allow-for --stop [project]              Close the window immediately
  allow [domain]                          List or add an allowlist entry
  deny <domain>                           Remove an allowlist entry
  blocked [--project|-p NAME]             Pick denied hosts and allow them

The allow-for window puts the proxy in harvest mode and records a JSONL log.
Agent-browser allowlist entries match only the literal host, unlike boxa allow.
Quote a glob for subdomains (for example, '*.example.com'). Allow automatically
pairs apex and www hosts (qr.cz also adds www.qr.cz); deny removes both. Both
commands SIGHUP every live proxy.

start --no-clipboard (macOS) denies Chrome the system pasteboard for the whole
session: neither a page nor the agent can then read what you last copied. The
cost is real — Cmd+V inside that window stops working (use paste instead, which
types the clipboard in from outside the sandbox), and drag-and-drop crashes
Chrome, because AppKit builds every drag on a pasteboard. Without the flag the
clipboard behaves normally.

blocked reads the last session's live or archived proxy log. It resolves an
explicit project, then the CWD basename, then offers a picker over live sessions
and Containers with archived logs.

Examples:
  boxa agent-browser start my-app
  boxa agent-browser open https://example.com
  boxa agent-browser paste
  boxa agent-browser allow '*.example.com'
  boxa agent-browser blocked -p my-app
EOF
            ;;
        mcp)
            "$BOXA_DIR/scripts/mcp-cli.sh" --help
            ;;
        review)
            "$BOXA_DIR/scripts/review.sh" --help
            ;;
        allow-for)
            cat <<'EOF'
Usage:
  boxa allow-for [N] [project]
  boxa allow-for --stop [project]

Open an Allow-for window for N minutes (default 15) in one Container. Domains
outside the Allowlist are passively allowed and recorded. With no arguments,
show the CWD Container's status when a window is active; otherwise start a
15-minute window. Starting again resets the clock. See ADR 0009.

Examples:
  boxa allow-for 30
  boxa allow-for 30 my-app
  boxa allow-for --stop
EOF
            ;;
        allow)
            cat <<'EOF'
Usage: boxa allow [domain]

With no domain, list the firewall Allowlist. Otherwise add the domain; an entry
matches that domain and all of its subdomains.

Example:
  boxa allow pypi.org
EOF
            ;;
        mem)
            cat <<'EOF'
Usage:
  boxa mem [project|path]
  boxa mem set <size> [project|path] [--swap <size>]
  boxa mem set --global <size> [--swap <size>]
  boxa mem unset [project|path]
  boxa mem unset --global

Show one Project's configured Memory and Memory+swap limits, current Container
usage, remaining headroom, and recent OOM evidence. The target defaults to the
Project for the current directory. Process detail is best-effort where the
platform does not expose per-process cgroup attribution. See ADR 0020.

`mem set` durably writes the Memory and optional Memory+swap limits to
~/.config/boxa/resources.conf. Its Project target also defaults to the current
directory; an explicit running or stopped Project name, or existing path, is
accepted.

`mem unset` removes both limits from the selected scope, exposing the next
configured or derived fallback.

Examples:
  boxa mem
  boxa mem my-app
  boxa mem ~/projects/app
EOF
            ;;
        ssh)
            cat <<'EOF'
Usage:
  boxa ssh
  boxa ssh add
  boxa ssh off|on [project|path]
  boxa ssh off|on --pick
  boxa ssh off|on --global

Show the effective SSH agent forwarding gate for the current Project, its
source, per-project ssh-agent liveness and key fingerprints, and the path to
~/.config/boxa/ssh.conf. `add` manages keys on the Project's assigned persona
and is available only while the gate is `on`. `off` forwards no signing
socket. Legacy `agent` and `user` config values migrate on first read. Project
changes default to the current directory and take effect when the Container is
next created. `--pick` selects one or more known Projects interactively.
EOF
            ;;
        forge)
            cat <<'EOF'
Usage:
  boxa forge
  boxa forge status
  boxa forge add [github|gitlab]
  boxa forge list
  boxa forge keys <name>
  boxa forge use [<name>]
  boxa forge default <name>
  boxa forge remove <name> [--force]
  boxa forge on|off [project|path]
  boxa forge on|off --global
  boxa forge set github|gitlab
  boxa forge unset github|gitlab
  boxa forge setup [github|gitlab]
  boxa forge checklist github|gitlab
  boxa forge adopt github|gitlab

Open the shared dashboard of live persona probes, token ages, key fingerprints,
Project assignments, and SSH gate states. Bare forge, status, and setup use the
same dashboard and contextual actions. `list` shows the persona catalog once.
`add` runs the selected kind checklist and registers the verified account.
`keys` generates, adopts, detaches, or verifies one persona's SSH keys.
`use` assigns one persona to one or more Projects and turns forge access on
there; without a name it first opens the persona picker. `default` sets the
global fallback persona. `remove` refuses personas used by a Project or as the
default unless `--force` also cleans those references.
`set` reads a token from a hidden prompt,
stores it in a host-owned 0600 file, then verifies the authenticated identity.
Probe failures keep the credential for offline use. `on` and `off` durably
write the selected project or global scope. Stored environment credentials win
over in-Container gh/glab config files. Changes are frozen at Container
creation; run `boxa stop && boxa` to apply them, rather than expecting a live
update. `setup` opens the same dashboard, optionally preferring a forge when the
empty state starts add-persona; `checklist` runs one new-account checklist
directly; `adopt` offers consent-first import from the host CLI config.
EOF
            ;;
        doctor)
            cat <<'EOF'
Usage: boxa doctor [--fix [step…]]

Check host provisioning regardless of repository state. The default run
silently repairs unconditional steps and reports skipped or declined elective
steps. Bare --fix repairs missing elective steps; declined electives must be
named explicitly. Run plain boxa doctor to list the available ids. See ADR 0017.

On WSL2 doctor also checks what Boxa installed in Windows. Only --fix repairs
it, and Windows then asks for permission (UAC) once per missing item:
  windows-dns       Windows DNS (NRPT) rule for .test
  windows-ca        mkcert root CA and the Firefox policy that trusts it
  windows-firewall  firewall rule of keep-awake

Examples:
  boxa doctor
  boxa doctor --fix
  boxa doctor --fix mcp-onboarding
  boxa doctor --fix windows-dns windows-ca
  boxa doctor --fix ownership [project|path]

The ownership step is Project-scoped and requires its Container to be running.
It follows ownership_fix from ~/.config/boxa/shared/ownership.conf
EOF
            ;;
        keep-awake)
            cat <<'EOF'
Usage: boxa keep-awake <enable|refresh|disable|status> [options]

Manage the optional host daemon that prevents idle sleep while coding agents
hold active leases. Enable builds it from the checked-out Go source in a
pinned golang Docker container (with local Go as fallback), installs platform
system autostart by default, starts it, and creates a global Host connection on port
17777. Use enable --autostart <system|terminal|none> to choose startup.
Disable reverses those changes; status reports every component.

Commands:
  enable [--autostart <system|terminal|none>]
           Build, install, start, and expose keep-awake to every box
  refresh  Rebuild the enabled daemon and restart it in place
  disable  Stop and remove keep-awake, autostart, and its Host connection
  status   Report daemon reachability, holders, autostart, and Host connection
EOF
            ;;
        build)
            cat <<'EOF'
Usage: boxa build [--no-cache|--clean|--progress=plain]

Build or rebuild the boxa image. Builds use the cache by default.

Options:
  --no-cache        Perform a full rebuild without cache
  --clean           Wipe build cache and dangling images before rebuilding
  --progress=plain  Show the full build log

Examples:
  boxa build
  boxa build --no-cache
EOF
            ;;
        uninstall)
            cat <<'EOF'
Usage: boxa uninstall [--purge-ca]

Remove all boxa Containers, volumes, and the image. --purge-ca also removes the
mkcert root CA from system trust stores; on WSL2 this requires UAC approval.
EOF
            ;;
        ports)
            cat <<'EOF'
Usage: boxa ports [--all] [--external] [-m|--machine-readable]

List active port routes. By default, include only running Containers and ports
that are currently listening.

Options:
  --all       Include stopped Containers and skip the listening filter
  --external  Show the external sslip.io URL alongside the active URL
  -m, --machine-readable
              Emit tab-separated rows
              (container<TAB>port<TAB>url[<TAB>external]) without headers,
              separators, or column alignment

Example:
  boxa ports --all
EOF
            ;;
        connect)
            cat <<'EOF'
Usage:
  boxa connect
  boxa connect <target> <port> [local-port] [--from source]
  boxa connect host <port> [local-port] [--name <label>] [--from source | --all]
  boxa connect rm host <port> [--from source | --all]

With no arguments, pick a source, target boxaes, and published TCP services.
The explicit form forwards one TCP port from the source boxa to a target.
The reserved target `host` forwards a host service; --name sets its label.
Host connections are per-box by default. --all deliberately widens trust to
every present and future box; it cannot be combined with --from.
On native Linux, each Host connection keeps a standing, narrowly scoped host
firewall rule for exactly as long as the entry exists.
Host auto-port order: host port -> 15000-15999 checksum slot -> slot+1 ->
interactive prompt. An explicit local-port always wins. The selected port
is persisted unchanged.
Inner Docker connects to the forward at 10.0.2.2:<local-port>.

Examples:
  boxa connect api 5432
  boxa connect db 5432 15432
  boxa connect api 5432 --from web
  boxa connect host 17777 --name keep-awake
  boxa connect host 17777 --name keep-awake --all
  boxa connect rm host 17777
  boxa connect rm host 17777 --all
EOF
            ;;
        ls)             printf 'boxa ls                        List running containers\n' ;;
        stop)
            cat <<'EOF'
Usage:
  boxa stop [project] [--clean]
  boxa stop --all [--reason TOKEN]
  boxa stop <project> --force

Stop one boxa Container, or stop every boxa Container non-interactively with
--all. The all-Container path preserves volumes, routes, and HTTPS artifacts.
Without a project, or when it has no Container, you pick the Container; nothing
is stopped before you choose. Without a terminal a project that has no Container
is an error.
A project can be typed as the name of its folder: a_b means the Project a-b. When a
Container boxa-a_b exists besides boxa-a-b, nothing is stopped and both are named.
--clean also deletes the data of the Project (volumes, routes, HTTPS artifacts),
and only of a Project named in full. `boxa stop --clean` without a project asks
you to type the name after you pick the Container. A project that has no
Container is an error; `boxa remove` deletes the data of such a Project.
--reason tags that run and raises a Closeout notification when it completes.
When you type the command at the prompt of a terminal and the shutdown inside a
Container cannot finish, `boxa stop` says why and counts down 120 s: press r to
check again, s for the emergency stop now, c or Ctrl-C to cancel. Without an answer
that Container gets the emergency stop below. A script, a pipe, a background job,
--clean and --reason never do that.
--force is an emergency stop, the last resort for the running Container of one
Project that does not answer. It works only on the host and on a terminal, with
the exact name of the Project and no other flag, and you type that name again to
confirm. Docker gets one `docker stop` with a grace of 10 s. Agents and terminals
end, Inner containers get no Compose shutdown, and writes in progress can be lost.
The inner cleanup, the closeout of Allow-for and Agent-browser and the archive of
OOM events are skipped. The Container and all volumes are kept. It exits with 0
only when the end is confirmed.
After it, read the state and the logs with the two printed `docker` commands. To
start the Container again, check that the printed Project path is still the folder
of this Project, open that folder and only there run plain `boxa`, with no
argument. If the Container lacks a mount or Docker cannot start it, Boxa removes it
and creates a new one. One in the state `dead` cannot be started again. Then look at
the Inner containers and their data. `boxa stop <project>` stays possible.
EOF
            ;;
        remove)
            cat <<'EOF'
Usage: boxa remove [name|path]

Delete the data of a Project (volumes, routes, HTTPS artifacts, agent-browser
logs), its registered path, its forge and SSH settings, and its ssh-agent. The
files of the Project stay. A stopped Container is removed too. A Project whose
Container is running or paused is not removed.
With a name or a path you are not asked to confirm. Without one you pick the
Project and then type what the picker showed, its name or its path. For
"* Remove all" you type: remove all. Any other answer deletes nothing. It goes on
after an error and names the Projects that failed. Without a terminal the name or
the path is required.
A Project can be typed as the name of its folder: a_b means the Project a-b, unless
only a_b itself has a Container, a volume, a registered path, a route or an HTTPS
file. When both names have something, nothing is deleted and both are listed. Only
old data of a_b and the registered path of a folder a_b, when a-b has nothing else,
go together. An entry of the picker is exactly that name. Without an answer from
Docker nothing is deleted.
EOF
            ;;
        port)           printf 'boxa port <port>               Expose port via Traefik\n' ;;
        connections)    printf 'boxa connections               List cross-boxa and Host TCP forwards\n' ;;
        deny)           printf 'boxa deny [domain]             Remove allowed domain (interactive)\n' ;;
        blocked)        printf 'boxa blocked                   Show blocked DNS queries, allow interactively\n' ;;
        dns-install|dns-status|dns-uninstall)
            "$BOXA_DIR/scripts/dns-install.sh" --help
            ;;
        update)         printf 'boxa update                    Update boxa (skip rebuild for skill and session text only)\n' ;;
        prune)
            cat <<'EOF'
Usage: boxa prune [--all]

Free Docker disk space: build cache and dangling images only. Volumes —
project data — are NEVER touched; volumes are deleted only by boxa remove,
boxa stop --clean, and boxa uninstall.

By default a build-cache reserve of the boxa image size + 2 GB is kept so
the next boxa build stays fast; --all wipes the entire build cache instead.
EOF
            ;;
        claude-token)   printf 'boxa claude-token              Generate/regenerate Claude Code token\n' ;;
        sync-skills)    printf 'boxa sync-skills               Sync host skills to all running containers\n' ;;
        cursor)         printf 'boxa cursor [name]             Open Cursor attached to running boxa\n' ;;
        code)           printf 'boxa code [name]               Open VS Code attached to running boxa\n' ;;
        clip)           printf 'boxa clip                      Grab clipboard image for container use\n' ;;
        ssh-config)     printf 'boxa ssh-config [add|edit]     Manage boxa SSH config\n' ;;
        '')
            show_help
            ;;
        *)
            printf "Unknown boxa command: %s\nRun 'boxa help' for the command overview.\n" "$command" >&2
            exit 2
            ;;
    esac

    case "$command" in
        agent-browser|mcp|review|allow-for|allow|mem|ssh|doctor|keep-awake|build|uninstall|ports|connect|dns-install|dns-status|dns-uninstall) ;;
        *) printf "\nRun 'boxa <command> --help' for details.\n" ;;
    esac
    exit 0
}

SSH_WARNING=""
SSH_STATUS=""
BOXA_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

# Time limits for commands that wait on Docker. `boxa ls` must answer even
# when a Container is frozen, so its one deadline starts here, at CLI entry,
# and covers everything below: the convergence sweep, the list and the cleanup
# of its children. `boxa stop` bounds every step on its own and has no total,
# see lib/deadline.sh. Other commands start no deadline.
# shellcheck source=lib/deadline.sh
source "$BOXA_DIR/lib/deadline.sh"
# shellcheck source=lib/stop-recovery.sh
source "$BOXA_DIR/lib/stop-recovery.sh"
if [ "${1:-}" = ls ]; then
    _boxa::deadline_start "$BOXA_LIST_TOTAL_MS"
    _boxa::bound_docker_calls
elif [ "${1:-}" = stop ]; then
    _boxa::deadline_start "$BOXA_STOP_TOTAL_MS"
    _boxa::bound_docker_calls
    _BOXA_BOUNDED_MAIN_PID="$$"
fi

# Brand module — single source of truth for CLI_NAME and the values derived
# from it (image tag, shared-infra container names, …). Sourced first so the
# derived assignments below read from it; a rename touches lib/brand.sh only.
# See lib/brand.sh and release issue #05.
# shellcheck source=lib/brand.sh
source "$BOXA_DIR/lib/brand.sh"

IMAGE="$BRAND_IMAGE"
TRAEFIK_CONFIG_DIR="$HOME/.config/$CLI_NAME/traefik/dynamic"
CONNECT_CONFIG_DIR="$HOME/.config/$CLI_NAME/connect"
HOST_CONNECTION_STATE_DIR="$HOME/.local/state/$CLI_NAME/host-connections"
DNS_CONFIG_DIR="$HOME/.config/$CLI_NAME/dns"

# Container names that belong to shared boxa infrastructure, not to any
# user project. Enumeration / cleanup sites filter these out via
# `filter_user_containers` so per-project loops never accidentally stop or
# tear down the shared proxy / resolver.
#
# Naming convention: shared infra uses an UNDERSCORE separator
# (`boxa_traefik`, `boxa_dns`) — `boxa::sanitize` converts `_` to
# `-`, so no user project token can ever produce these names, making the
# project / infra namespaces provably disjoint (see ADR 0007).
BOXA_SHARED_CONTAINER_NAMES=(
    "$BRAND_TRAEFIK_CONTAINER"
    "$BRAND_DNS_CONTAINER"
)

# Allowlist module — defines ALLOWLIST_HOST_FILE, IPSET_NAME, allowlist::* fns
# shellcheck source=lib/allowlist.sh
source "$BOXA_DIR/lib/allowlist.sh"

# Project ownership policy is shared with the Container entrypoint.
# shellcheck source=lib/ownership.sh
source "$BOXA_DIR/lib/ownership.sh"
OWNERSHIP_CONFIG_HOST_FILE="$SHARED_CONFIG_HOST_DIR/$OWNERSHIP_CONFIG_NAME"

# Naming module — owns the format of container names, volumes, hostname,
# workspace alias and traefik route hosts. See lib/naming.sh and
# docs/adr/0005-project-naming-from-sanitized-basename.md.
# shellcheck source=lib/naming.sh
source "$BOXA_DIR/lib/naming.sh"

# A start of a Project and a deletion of its data exclude each other.
# shellcheck source=lib/project-lock.sh
source "$BOXA_DIR/lib/project-lock.sh"

# Per-project Memory and Memory+swap limit resolution (ADR 0020).
# shellcheck source=lib/resources.sh
source "$BOXA_DIR/lib/resources.sh"

# Per-project opt-in SSH agent forwarding gate (ADR 0026).
# shellcheck source=lib/ssh.sh
source "$BOXA_DIR/lib/ssh.sh"

# Host-side forge credentials and per-project opt-in gate (ADR 0032).
# shellcheck source=lib/forge.sh
source "$BOXA_DIR/lib/forge.sh"

# Per-project Memory autopsy: cgroup live data, inspect post-mortem state,
# project-aggregate RSS, OOM archives, and concrete recovery commands.
# shellcheck source=lib/mem-report.sh
source "$BOXA_DIR/lib/mem-report.sh"

# Picker module — single + multi interactive selection with consistent UX
# across fzf and the no-fzf fallback. See lib/picker.sh and
# docs/adr/0006-interactive-picker-conventions.md.
# shellcheck source=lib/picker.sh
source "$BOXA_DIR/lib/picker.sh"

# HTTPS state + cert lifecycle modules. Sourced unconditionally — every entry
# point that touches cert files gates on `boxa::https_active`, which is
# false until the user opts in via dns-install --enable-https (Phase 6). See
# lib/https.sh, lib/mkcert.sh, lib/cert.sh and docs/adr/0008.
# shellcheck source=lib/https.sh
source "$BOXA_DIR/lib/https.sh"
# shellcheck source=lib/mkcert.sh
source "$BOXA_DIR/lib/mkcert.sh"
# shellcheck source=lib/cert.sh
source "$BOXA_DIR/lib/cert.sh"
# Keep-awake relay target selection is shared with the lifecycle helper.
# shellcheck source=lib/host-platform.sh
source "$BOXA_DIR/lib/host-platform.sh"
# shellcheck source=lib/keep-awake-probe.sh
source "$BOXA_DIR/lib/keep-awake-probe.sh"
# The one Python of the host commands; found when a command first needs it.
# shellcheck source=lib/host-python.sh
source "$BOXA_DIR/lib/host-python.sh"
# Protection mounts of a Project's Container (ADR 0040, issue 13). Inert
# without a host review policy file.
# shellcheck source=lib/protection.sh
source "$BOXA_DIR/lib/protection.sh"
# shellcheck source=lib/system-file.sh disable=SC1091
source "$BOXA_DIR/lib/system-file.sh"

# --- Helper functions --------------------------------------------------------

readonly BOXA_MKCERT_CA_MOUNT_PATH="/run/boxa/mkcert-rootCA.pem"
readonly BOXA_MKCERT_CA_TRUST_PATH="/usr/local/share/ca-certificates/boxa-mkcert-rootCA.crt"

# Print the host's public mkcert root CA path, or fail silently when HTTPS has
# never been enabled. Discovery stays in lib/mkcert.sh so this lifecycle hook
# follows the same binary/version/CAROOT rules as certificate provisioning.
_boxa::mkcert_root_ca() {
    local caroot root_ca
    caroot="$(_mkcert::caroot)" || return 1
    root_ca="$caroot/rootCA.pem"
    [ -f "$root_ca" ] || return 1
    printf '%s' "$root_ca"
}

# Add only the public root certificate to a new Container. The fixed file
# mount deliberately excludes rootCA-key.pem and the rest of CAROOT.
_boxa::append_mkcert_ca_args() {
    local root_ca
    root_ca="$(_boxa::mkcert_root_ca 2>/dev/null)" || return 0
    DOCKER_ARGS+=(
        -v "$root_ca:$BOXA_MKCERT_CA_MOUNT_PATH:ro"
        -e "NODE_EXTRA_CA_CERTS=$BOXA_MKCERT_CA_TRUST_PATH"
        -e "REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt"
        -e "SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt"
    )
}

# Percent-encode a filesystem path for embedding in a URI path component.
# RFC 3986 unreserved chars and `/` pass through; everything else is
# %-encoded. Needed because host project paths can contain spaces or
# diacritics (e.g. ~/Code/My App) that would otherwise produce an invalid
# folder URI for vscode-remote://.
url_encode_path() {
    local LC_ALL=C s="$1" out="" c
    local -i i
    for ((i=0; i<${#s}; i++)); do
        c="${s:$i:1}"
        case "$c" in
            [a-zA-Z0-9._~/-]) out+="$c" ;;
            *) printf -v c '%%%02X' "'$c"; out+="$c" ;;
        esac
    done
    printf '%s' "$out"
}

set_tab_title() {
    # shellcheck disable=SC1003 # literal backslash for OSC escape terminator
    printf '\033]0;%s\033\\' "$1"
}

# Portable fire-and-forget background launcher. setsid + nohup gives a
# bulletproof detach on Linux (new session + SIGHUP ignored); macOS BSD
# coreutils lacks `setsid`, so degrade to plain `nohup`. Both survive
# parent shell exit — the new-session isolation that only setsid provides
# isn't needed for the helper jobs we launch here (they don't read tty
# and don't fork further job-control trees).
#
# Stdin/stdout/stderr are detached so the child can't tail-pipe noise
# into the user's terminal even if it crashes early.
detach_bg() {
    if command -v setsid >/dev/null 2>&1; then
        setsid nohup "$@" </dev/null >/dev/null 2>&1 &
    else
        nohup "$@" </dev/null >/dev/null 2>&1 &
    fi
    disown 2>/dev/null || true
}

# Filter a stream of `docker ps` output (one container per line, optional
# tab-separated extra fields) down to user-owned boxa containers. Drops
# BOXA_SHARED_CONTAINER_NAMES entries. awk-based so empty result still
# exits 0 (unlike `grep -v` which needs trailing `|| true`).
filter_user_containers() {
    awk -F '\t' -v shared="${BOXA_SHARED_CONTAINER_NAMES[*]}" '
        BEGIN {
            n = split(shared, arr, " ")
            for (i = 1; i <= n; i++) excl[arr[i]] = 1
        }
        !($1 in excl)
    '
}

# Probe TCP listeners that would clash with our `-p 127.0.0.1:<port>:<port>`
# publish for Traefik. The conflict set is narrow:
#   - 127.0.0.1:<port>           direct overlap with our IPv4 bind.
#   - 0.0.0.0:<port> / *:<port>  IPv4 wildcard, also serves 127.0.0.1.
#   - [::]:<port>                IPv6 wildcard; with IPV6_V6ONLY=0 it also
#                                claims the IPv4 wildcard. We can't see
#                                the V6ONLY flag from a probe, so we
#                                flag it conservatively — false-positive
#                                aborts beat docker's nameless bind error.
# Listeners on other addresses coexist with our bind and are ignored:
#   - 127.0.0.2:<port> (or any other 127.x alias)
#   - [::1]:<port>               pure IPv6 loopback, distinct address
#                                family from 127.0.0.1.
#   - any non-loopback interface address (192.168.x.x:<port>, etc.).
#
# When held, echoes a single descriptive line (`pid <N> (<comm>)`
# when ss/lsof can see the owner; a "needs root to inspect" hint
# otherwise) and returns 0. When free, prints nothing and returns 1.
# Mirrors the predicate shape of _dns::port_53_held_by_other in
# scripts/dns-install.sh.
#
# Usage: _boxa::port_held_by_other <port>
_boxa::port_held_by_other() {
    local port="$1"
    local listeners=""
    if command -v ss >/dev/null 2>&1; then
        # ss -p surfaces `users:(("name",pid=N,fd=M))` when this process
        # (or root) can read the owning task; column is empty otherwise.
        # awk's dynamic-regex form double-escapes backslashes: `\\.` in the
        # literal collapses to `\.` for the regex engine.
        listeners="$(ss -lntp 2>/dev/null \
            | awk -v port="$port" 'NR>1 && $4 ~ "(^127\\.0\\.0\\.1|^0\\.0\\.0\\.0|^\\*|^\\[::\\]):"port"$"')"
    elif command -v lsof >/dev/null 2>&1; then
        # lsof NAME column always has the form `<addr>:<port> (LISTEN)`;
        # match the conflict-set addresses explicitly so a service bound
        # to e.g. 192.168.x.x:<port> or [::1]:<port> doesn't block startup.
        # This matters most on macOS, where ss is absent and lsof is the path.
        listeners="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null \
            | awk -v port="$port" 'NR>1 && $0 ~ " (127\\.0\\.0\\.1|0\\.0\\.0\\.0|\\*|\\[::\\]):"port" \\(LISTEN\\)$"')"
    else
        # No probe tool available — we cannot prove a conflict, so let
        # docker run surface the bind error in its own words.
        return 1
    fi
    [ -n "$listeners" ] || return 1

    local desc=""
    if command -v ss >/dev/null 2>&1; then
        desc="$(printf '%s\n' "$listeners" \
            | grep -oE 'users:\(\("[^"]+",pid=[0-9]+' \
            | sed -E 's/users:\(\("([^"]+)",pid=([0-9]+)/pid \2 (\1)/' \
            | head -1)"
    else
        desc="$(printf '%s\n' "$listeners" | awk 'NR==1 {printf "pid %s (%s)", $2, $1}')"
    fi
    [ -z "$desc" ] && desc="(listener present; rerun with sudo to see PID)"
    printf '%s\n' "$desc"
    return 0
}

# Tell whether the existing boxa_traefik container was started in HTTPS
# mode. We look for the websecure entrypoint flag in `docker inspect` because
# the container's `docker run` args are the single source of truth: bind
# mounts and port publishes are fixed at create time, so the flag's presence
# in `.Config.Cmd` cleanly distinguishes a HTTP-only container from an
# HTTPS-capable one regardless of run/exited state.
# Returns 0 (HTTPS) when the flag is set, 1 (HTTP-only or no container).
# A failed inspect returns its own status, which `boxa ls` needs to tell "no
# answer in time" from "HTTP-only".
_boxa::traefik_has_https() {
    local details
    details="$(docker inspect boxa_traefik 2>/dev/null)" || return "$?"
    [[ "$details" == *'--entrypoints.websecure.address=:443'* ]]
}

# Effective URL scheme to advertise to the user — `https` only when both the
# persisted `https_active` opt-in is on AND the running boxa_traefik was
# actually started with the `websecure` entrypoint. Combining both checks
# closes the degraded-HTTPS hole: bootstrap_traefik can downgrade to HTTP-only
# when 127.0.0.1:443 is held at startup, and apply_port_routes then writes
# `web` routers via the same _boxa::traefik_has_https gate — so displayed
# URLs must follow the running mode, not the persisted wish, or every printed
# `https://` URL would 404. Returns the bare scheme (no `://`) so URL shape
# stays explicit at the call site.
boxa::url_scheme() {
    if boxa::https_active && _boxa::traefik_has_https; then
        printf '%s' 'https'
    else
        printf '%s' 'http'
    fi
}

bootstrap_traefik() {
    docker network inspect devproxy >/dev/null 2>&1 || docker network create devproxy

    mkdir -p "$TRAEFIK_CONFIG_DIR"
    seed_allowed_domains
    seed_default_ports

    # Reconcile a degraded HTTPS start. When `https_active` is on but the
    # existing boxa_traefik was created HTTP-only (a previous run hit a
    # transient 127.0.0.1:443 squatter and downgraded), recreate it as soon
    # as port 443 is free again — otherwise the WARN's promise that "freeing
    # 443 and re-running enables HTTPS" would silently fail forever, because
    # neither the restart-if-exited branch nor the run-if-missing branch
    # below ever touches a present container. We only flip the HTTP → HTTPS
    # direction; HTTPS → HTTP belongs to Phase 6's active migration once the
    # user explicitly opts out via dns-install --disable-https.
    if docker ps -a --filter "name=^boxa_traefik$" --format '{{.ID}}' | grep -q .; then
        if boxa::https_active \
            && ! _boxa::traefik_has_https \
            && ! _boxa::port_held_by_other 443 >/dev/null; then
            echo "Recreating Traefik to enable HTTPS (127.0.0.1:443 is now free)..."
            docker stop boxa_traefik >/dev/null 2>&1 || true
            docker rm boxa_traefik >/dev/null
        fi
    fi

    # If traefik exists but is exited, restart it. The container's docker run
    # args are baked in at create time, so a flip in `https_active` since the
    # previous start is not picked up here — that path is owned by Phase 6's
    # active migration (stop + remove + start). The reconcile block above
    # already handles the one Phase-4 case where the persistent intent is
    # HTTPS but the running container is HTTP-only.
    if docker ps -a --filter "name=^boxa_traefik$" --filter "status=exited" --format '{{.ID}}' | grep -q .; then
        echo "Restarting Traefik proxy..."
        docker start boxa_traefik
        return
    fi

    if ! docker ps --format '{{.Names}}' | grep -qx boxa_traefik; then
        # Pre-flight: docker run -p 127.0.0.1:80:80 would fail with
        # "bind: address already in use" but never names the offender.
        # Probe first so we can fail loud with PID + comm — the user can
        # stop the process or remap its port in a single step.
        local owner
        if owner="$(_boxa::port_held_by_other 80)"; then
            echo -e "\033[1;31m==> Cannot start Traefik: 127.0.0.1:80 is occupied by ${owner}\033[0m" >&2
            echo "    Stop that process (or remap its port) and re-run." >&2
            exit 1
        fi

        # Resolve the effective HTTPS mode for this `docker run`. We branch
        # off `boxa::https_active` (the persisted opt-in) but downgrade to
        # off when 127.0.0.1:443 is already taken: serving HTTP-only is
        # strictly better than aborting the whole boxa start. The persisted
        # https.conf is left alone — a transient port-443 squatter must not
        # silently flip the user's preference.
        local https_mode="off"
        if boxa::https_active; then
            local owner443
            if owner443="$(_boxa::port_held_by_other 443)"; then
                echo -e "\033[1;33mWARN: HTTPS disabled for this Traefik start — 127.0.0.1:443 is occupied by ${owner443}.\033[0m" >&2
                echo "      Free port 443 and re-run to enable HTTPS; HTTP-only routing continues meanwhile." >&2
            else
                https_mode="on"
            fi
        fi

        echo "Starting Traefik proxy..."

        # Build the publish, mount, and Traefik flag sets as arrays so the
        # HTTPS branch is a single additive block instead of duplicated
        # docker-run invocations.
        local -a publish_args=(
            -p 127.0.0.1:80:80
        )
        local -a mount_args=(
            -v /var/run/docker.sock:/var/run/docker.sock:ro
            -v "$TRAEFIK_CONFIG_DIR:/etc/traefik/dynamic:ro"
        )
        local -a traefik_args=(
            --providers.docker=true
            --providers.docker.exposedbydefault=false
            --providers.docker.network=devproxy
            --providers.file.directory=/etc/traefik/dynamic
            --providers.file.watch=true
            --entrypoints.web.address=:80
        )

        if [ "$https_mode" = "on" ]; then
            # Ensure the certs dir exists before docker bind-mounts it,
            # otherwise the daemon would create it as root-owned and
            # subsequent host-side cert writes by ensure_project_cert
            # (running as the user) would fail.
            mkdir -p "$BOXA_CERTS_DIR"
            publish_args+=(-p 127.0.0.1:443:443)
            mount_args+=(-v "$BOXA_CERTS_DIR:$BOXA_CERT_CONTAINER_PATH:ro")
            # Permanent 301 from web → websecure happens at the entrypoint
            # level, before any router rule evaluates, so every HTTP request
            # to any host gets redirected. The websecure entrypoint serves
            # the per-project leaf certs picked up via the file provider's
            # <project>-tls.yml fragments written by _cert::write_tls_yml.
            traefik_args+=(
                --entrypoints.websecure.address=:443
                --entrypoints.web.http.redirections.entrypoint.to=websecure
                --entrypoints.web.http.redirections.entrypoint.scheme=https
                --entrypoints.web.http.redirections.entrypoint.permanent=true
            )
        fi

        docker run -d --name boxa_traefik --restart unless-stopped \
            --network devproxy \
            "${publish_args[@]}" \
            "${mount_args[@]}" \
            traefik:v3 \
            "${traefik_args[@]}"
    fi
}

seed_allowed_domains() {
    local defaults="$BOXA_DIR/config/default-allowlist.conf"
    if [ -f "$defaults" ]; then
        allowlist::ensure_seeded "$ALLOWLIST_HOST_FILE" "$defaults"
    fi
}

# Move legacy single-file shared config into the ADR 0036 directory mount and
# ensure every manifest member exists. The warning is one-shot: it is due when
# at least one file moves. Containers that Docker gave no answer about stay due
# in $pending_file until a later `boxa ls` has checked them.
# Usage: prepare_shared_config [stop]   `stop` takes the time of `boxa stop`
# shellcheck disable=SC2120 # `boxa stop` passes it through _boxa::run_guarded.
prepare_shared_config() {
    local caller="${1:-}"
    mkdir -p "$SHARED_CONFIG_HOST_DIR"

    # Next to shared/, never in it: that directory is a mount manifest.
    local pending_file="$ALLOWLIST_HOST_DIR/shared-config-check.pending"
    local filename legacy_file shared_file
    local migrated=false
    for filename in "${SHARED_CONFIG_FILES[@]}"; do
        legacy_file="$ALLOWLIST_HOST_DIR/$filename"
        shared_file="$SHARED_CONFIG_HOST_DIR/$filename"
        if [ -f "$legacy_file" ] && [ ! -e "$shared_file" ]; then
            # "*" means every running Container. Written before the move, so an
            # interrupted run does not lose the check.
            $migrated || echo '*' > "$pending_file"
            mv "$legacy_file" "$shared_file"
            migrated=true
        fi
    done
    seed_allowed_domains
    for filename in "${SHARED_CONFIG_FILES[@]}"; do
        shared_file="$SHARED_CONFIG_HOST_DIR/$filename"
        [ -e "$shared_file" ] || : > "$shared_file"
    done

    # Only `boxa ls` takes up an old check: it has a time limit, and `boxa stop`
    # has other work to do.
    if $migrated \
        || { [ -f "$pending_file" ] && [ -n "${_BOXA_DEADLINE_END_MS:-}" ] \
            && [ "$caller" != stop ]; }; then
        local containers container mounts stale_containers due rc=0 mounts_rc
        local -a unchecked=() silent=()
        # The command keeps its time: this check ends with the share of the sweep.
        local _BOXA_DEADLINE_END_MS="${_BOXA_DEADLINE_END_MS:-}"
        if [ "$caller" = stop ]; then
            _BOXA_DEADLINE_END_MS="$BOXA_STOP_SWEEP_SHARE_MS"
        elif [ -n "$_BOXA_DEADLINE_END_MS" ]; then
            _BOXA_DEADLINE_END_MS="$BOXA_LIST_SWEEP_SHARE_MS"
        fi

        due="$(< "$pending_file")"
        due="${due:-*}"
        containers=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' 2>/dev/null \
            | filter_user_containers) || rc=$?
        [ "$due" = '*' ] \
            || containers=$(grep -xF -f <(printf '%s\n' "$containers") <<< "$due" || true)
        stale_containers=""
        while IFS= read -r container; do
            [ -n "$container" ] || continue
            [ -z "$_BOXA_DEADLINE_END_MS" ] || _boxa::deadline_sample
            mounts_rc=0
            mounts=$(docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' \
                "$container" 2>/dev/null) || mounts_rc=$?
            if [ "$mounts_rc" -ne 0 ]; then
                # The next check starts with those that had no turn, so one
                # Container that never answers cannot block the others.
                if [ "$mounts_rc" -eq "$BOXA_BOUNDED_NOT_STARTED" ]; then
                    unchecked+=("$container")
                else
                    silent+=("$container")
                fi
                continue
            fi
            for filename in "${SHARED_CONFIG_FILES[@]}"; do
                if printf '%s\n' "$mounts" \
                        | grep -qxF "/etc/boxa-shared/$filename"; then
                    stale_containers+="${stale_containers:+$'\n'}$container"
                    break
                fi
            done
        done <<< "$containers"
        unchecked+=(${silent[@]+"${silent[@]}"})
        if [ -n "$stale_containers" ]; then
            echo "WARNING: Shared config moved to ~/.config/boxa/shared/."
            echo "  These running Containers still hold legacy file mounts:"
            while IFS= read -r container; do
                [ -n "$container" ] && echo "    - $container"
            done <<< "$stale_containers"
            echo "  Run 'boxa stop && boxa' for each to pick up future allowlist changes."
        fi

        if [ "$rc" -ne 0 ]; then
            echo "Incomplete: shared config moved to ~/.config/boxa/shared/, but Docker did not list the running Containers that may still hold the old file mounts." >&2
        elif [ "${#unchecked[@]}" -gt 0 ]; then
            printf '%s\n' "${unchecked[@]}" > "$pending_file"
            _boxa::note_containers "Incomplete: shared config moved to ~/.config/boxa/shared/, but Docker did not say whether these Containers still hold the old file mounts: " \
                "${unchecked[@]}"
        else
            rm -f "$pending_file"
        fi
        if [ -f "$pending_file" ]; then
            echo "  Run 'boxa ls' to check again. Until then, a Container from before the move may miss allowlist changes." >&2
        fi
    fi
}

shared_config_unexpected_files() {
    [ -d "$SHARED_CONFIG_HOST_DIR" ] || return 0

    local path filename manifest_file listed
    while IFS= read -r path; do
        filename="${path##*/}"
        listed=false
        for manifest_file in "${SHARED_CONFIG_FILES[@]}"; do
            if [ "$filename" = "$manifest_file" ]; then
                listed=true
                break
            fi
        done
        $listed || printf '%s\n' "$filename"
    done < <(find "$SHARED_CONFIG_HOST_DIR" -mindepth 1 -maxdepth 1 -print | sort)
}

# Keep ~/.config/boxa/dns/boxa.conf bit-for-bit identical to the
# baked-in template at $BOXA_DIR/config/dns/boxa.conf. Two scenarios
# are handled here, both transparent to the user:
#
#   1. Missing file        → seed from template (first run).
#   2. Template drifted    → in-place rewrite + restart boxa_dns if it
#                            is running, so dnsmasq picks up the new
#                            config. SIGHUP is NOT enough — dnsmasq's
#                            documented SIGHUP semantics explicitly skip
#                            re-reading the config file.
#
# The rewrite path uses `cat > "$runtime"` (not `rm + cp`) so the file's
# inode stays the same. Docker Desktop snapshots bind-mounted files
# under /run/desktop/mnt/host/...; an unlink-then-create cycle invalidates
# the snapshot, and the next `docker restart boxa_dns` then fails with
# "mount src ... no such file or directory" — observed during the
# listen-address fix rollout.
#
# Custom user edits to the runtime file are NOT preserved: this is
# internal boxa plumbing and the template owns the canonical config.
# Per-host dnsmasq tweaks should patch config/dns/boxa.conf in the
# repo (which then ships through this mechanism to every install).
ensure_dns_runtime_config() {
    local template="$BOXA_DIR/config/dns/boxa.conf"
    local runtime="$DNS_CONFIG_DIR/boxa.conf"
    mkdir -p "$DNS_CONFIG_DIR"

    if [ ! -f "$runtime" ]; then
        cat "$template" > "$runtime"
        return 0
    fi

    if cmp -s "$template" "$runtime"; then
        return 0
    fi

    echo "Refreshing boxa_dns config from updated template..."
    cat "$template" > "$runtime"
    if docker ps --format '{{.Names}}' | grep -qx boxa_dns; then
        docker restart boxa_dns >/dev/null
    fi
}

# Restore ~/.config/boxa/dns.conf when the meta config has gone missing
# but a previous local-mode install left state behind. boxa_dns is only
# ever created by bootstrap_dns in local mode (external mode skips the
# container entirely), so its presence — running or stopped — is a safe
# tell that the user was on local mode before the file vanished.
#
# Does NOT auto-invoke `boxa dns-install` merely because metadata vanished:
# that would write host resolver files and prompt for sudo / UAC without proof
# they are useful. General repair of a missing host drop-in lives in the
# interactive `boxa update`/doctor flows. The narrower WSL2 heal-later case is
# owned by `dns-install.sh auto-transition`: after bootstrap proves both paths
# healthy, it provisions the deliberately skipped artifacts before advertising
# .test again.
ensure_dns_meta_config() {
    local conf="$HOME/.config/boxa/dns.conf"
    [ -f "$conf" ] && return 0
    docker ps -a --filter "name=^boxa_dns$" --format '{{.ID}}' | grep -q . || return 0

    mkdir -p "$(dirname "$conf")"
    cat > "$conf" <<EOF
# Restored after dns.conf went missing — boxa inferred local mode from
# the existing boxa_dns container. Re-run 'boxa dns-install' if you
# need host resolver setup or want a different mode.
preferred=local
active_domain=$BOXA_LOCAL_TLD
external_provider=sslip.io
EOF
    boxa::reset_dns_cache
    echo "Restored ~/.config/boxa/dns.conf (inferred local mode from boxa_dns container)."
}

# Soft-broken state detector for the host DNS resolver: dns.conf is present
# (so the user already ran `boxa dns-install` at some point) but the
# per-platform resolver drop-in is gone — wiped by an OS upgrade, a system
# reinstall, or a stray `dns-install uninstall`. In this state the resolver
# container still runs and external (sslip.io) URLs still work, but the
# browser cannot resolve `*.test`. General repair lives in the interactive
# `boxa update`/doctor flows. On WSL2, bootstrap has one proof-driven exception:
# auto-transition provisions artifacts skipped by a fresh degraded install once
# both functional paths pass, accepting the then-useful sudo/UAC prompt.
#
# Also fires for the degraded state `dns-install --auto` leaves behind
# (preferred=local + external active_domain), whether resolver setup failed or
# a conclusive WSL2 path probe intentionally skipped both dead artifacts. This
# short-circuits before the platform checks so the normal provisioning entry
# points retry once the functional path heals.
#
# Returns 0 when self-heal is needed, 1 otherwise. The predicate keys off
# *the live runtime* rather than `_dns::detect_platform`: we check for the
# drop-in path that the *currently running* host resolver would consume.
# That diverges from `_dns::detect_platform` for one case — WSL2 distros
# without systemd-resolved active. There `_dns::install_wsl2` deliberately
# only installs the Windows NRPT rule (NRPT-only is a supported partial
# setup) and never creates `/etc/systemd/resolved.conf.d/boxa.conf`, so
# mirroring the platform string would loop us into an idempotent repair
# that re-fires the UAC prompt every update without ever satisfying the
# check. Probing NRPT itself costs a PowerShell round-trip per invocation;
# we leave that verification to `boxa dns-status`.
_boxa::resolver_drop_in_missing() {
    [ -f "$HOME/.config/boxa/dns.conf" ] || return 1

    local domain preferred
    domain="$(boxa::route_domain)"
    preferred="$(boxa::dns_preferred)"

    # Pure external-mode users (preferred=external) deliberately have no host
    # drop-in and must be skipped, or we'd force-flip them to local:
    # `dns-install --auto` defaults to local-first.
    if [ "$domain" != "$BOXA_LOCAL_TLD" ] && [ "$preferred" != "local" ]; then
        return 1
    fi

    # Degraded state: preferred=local but advertising the external fallback.
    # Flag it for self-heal before platform-specific artifact checks; on WSL2
    # dns-install's functional probe decides whether retrying may write either
    # artifact, and returns success without touching them while still broken.
    if [ "$domain" != "$BOXA_LOCAL_TLD" ]; then
        return 0
    fi

    # Normal local mode (active_domain=test): verify the platform-specific
    # drop-in the *currently running* host resolver consumes is actually
    # present and readable for it: an older Boxa left it 600 of root under
    # `umask 077`. (NRPT-only WSL2 has no Linux drop-in by design — see the header
    # note — so it falls through to `return 1`; that path is a successful
    # install, not a degraded one, and is left to `boxa dns-status` to verify.)
    local uname_s
    uname_s="$(uname -s 2>/dev/null || echo Unknown)"
    case "$uname_s" in
        Darwin)
            if boxa::readable_by_all "/etc/resolver/$BOXA_LOCAL_TLD"; then return 1; fi
            return 0
            ;;
        Linux) ;;
        *) return 1 ;;
    esac
    if command -v systemctl >/dev/null 2>&1 \
        && systemctl is-active --quiet systemd-resolved 2>/dev/null; then
        if boxa::readable_by_all "/etc/systemd/resolved.conf.d/boxa.conf"; then return 1; fi
        return 0
    fi
    if grep -hE '^[[:space:]]*dns[[:space:]]*=' \
        /etc/NetworkManager/NetworkManager.conf \
        /etc/NetworkManager/conf.d/*.conf 2>/dev/null \
        | grep -q dnsmasq; then
        if boxa::readable_by_all "/etc/NetworkManager/dnsmasq.d/boxa.conf"; then return 1; fi
        return 0
    fi
    return 1
}

# Detect-and-repair entry point used by the `boxa update` flow. Called once
# outside the BOXA_UPDATE_PULLED gate so the "already up to date" path also
# self-heals between updates. Idempotent — once the drop-in is in place, the
# predicate returns false and nothing further runs.
#
# `--local` (not `--auto`) so a port-53 conflict or sudo failure surfaces as
# an error instead of silently rewriting dns.conf to user-selected external
# mode. A conclusive WSL2 path failure is different: dns-install preserves the
# sticky local preference, keeps the degraded external domain active, and
# returns success without writing artifacts.
_boxa::self_heal_resolver_drop_in() {
    _boxa::resolver_drop_in_missing || return 0
    echo ""
    echo -e "\033[1;36m==> dns.conf present but host resolver drop-in missing or unreadable — re-running dns-install to repair\033[0m"
    if ! "$BOXA_DIR/scripts/dns-install.sh" install --local; then
        echo -e "\033[1;33mWARN: dns-install reported errors; *.${BOXA_LOCAL_TLD} URLs may not resolve. Existing dns.conf left unchanged — run 'boxa dns-status' to diagnose.\033[0m" >&2
    fi
}

# Start the boxa_dns dnsmasq container whenever local DNS is preferred. A DNS
# degradation advertises the external domain but keeps this resolver alive so
# the functional probe can observe recovery and heal back to .test. A user-
# selected external preference still skips it. Mirrors bootstrap_traefik: lazy
# network create, restart-if-exited, run-if-missing.
#
# Runs dnsmasq as root inside the container so it can bind the privileged
# port 53; the host-side port mapping stays loopback-only per ADR 0007.
#
# Image guard: the resolver reuses the boxa image (dnsmasq is already
# baked in per ADR 0001). On a clean checkout without `boxa build`, the
# image is absent; we degrade with a visible WARNING rather than letting
# `docker run` implicit-pull an unrelated `ivijl/boxa:latest` from a
# registry. The user's own container creation later in this script still
# fails-loud at its own image-inspect guard.
_boxa::bootstrap_dns_resolver() {
    # Phase 4 self-heal: ensure_dns_meta_config runs first because it can
    # restore the sticky preference when dns.conf was missing and we infer
    # local mode from container presence.
    ensure_dns_meta_config

    [ "$(boxa::dns_preferred)" != "external" ] || return 0

    if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
        echo "WARNING: boxa_dns not started — image $IMAGE not built locally." >&2
        echo "         .test URLs will not resolve from the host until you run: boxa build" >&2
        return 0
    fi

    docker network inspect devproxy >/dev/null 2>&1 || docker network create devproxy
    ensure_dns_runtime_config

    if docker ps -a --filter "name=^boxa_dns$" --filter "status=exited" --format '{{.ID}}' | grep -q .; then
        echo "Restarting DNS resolver..."
        docker start boxa_dns
        return
    fi

    if ! docker ps --format '{{.Names}}' | grep -qx boxa_dns; then
        echo "Starting DNS resolver..."
        docker run -d --name boxa_dns --pull=never --restart unless-stopped \
            --network devproxy \
            -u root \
            -p 127.0.0.1:53:53/udp \
            -p 127.0.0.1:53:53/tcp \
            -v "$DNS_CONFIG_DIR/boxa.conf:/etc/boxa-dns.conf:ro" \
            --entrypoint dnsmasq \
            "$IMAGE" \
            --keep-in-foreground --conf-file=/etc/boxa-dns.conf
    fi
}

# Probe the functional WSL2 DNS path after every resolver bootstrap and let
# dns-install.sh own the sticky-preference transition. Reset the naming cache
# because the helper runs in a child process and may have rewritten dns.conf.
bootstrap_dns() {
    _boxa::bootstrap_dns_resolver
    if [ -x "$BOXA_DIR/scripts/dns-install.sh" ]; then
        "$BOXA_DIR/scripts/dns-install.sh" auto-transition || true
        boxa::reset_dns_cache
    fi
}

_boxa::dns_degradation_reminder() {
    local machine_output="${1:-false}"
    [ "$(boxa::dns_preferred)" = "local" ] || return 0
    [ "$(boxa::route_domain)" != "$BOXA_LOCAL_TLD" ] || return 0
    if [ "$machine_output" = true ]; then
        echo "DNS degradation active — run 'boxa dns-status' for cause and recovery steps." >&2
    else
        echo "DNS degradation active — run 'boxa dns-status' for cause and recovery steps."
    fi
}

seed_default_ports() {
    local ports_file="$HOME/.config/boxa/default-ports.conf"
    mkdir -p "$HOME/.config/boxa"
    if [ ! -f "$ports_file" ]; then
        cat > "$ports_file" <<'PORTS'
3000
3001
4173
4200
5000
5173
5174
8000
8080
8081
8090
8888
9000
9090
PORTS
    fi
    # Ensure required ports are present (e.g. markdown-preview on 8090)
    grep -qxF "8090" "$ports_file" 2>/dev/null || echo "8090" >> "$ports_file"
}

# Phase 3 hook: when HTTPS is active, refresh the per-project leaf cert and
# Traefik TLS file-provider config before route files are written. Until
# Phase 4 flips https_active on, this is a noop. Failures inside the cert
# pipeline are non-fatal — boxa keeps serving HTTP-only routes — and the
# cert lib emits its own colored WARN lines so no failure goes silent.
ensure_https_for_container() {
    local container="$1"
    boxa::https_active || return 0
    local project="${container#boxa-}"
    ensure_project_cert "$project" || true
}

apply_port_routes() {
    local container="$1"
    local project="${container#boxa-}"
    ensure_https_for_container "$container"
    local ports_file="$HOME/.config/boxa/default-ports.conf"
    [ -f "$ports_file" ] || return 0

    # Decide the entrypoint flavor once per call based on the *running*
    # Traefik, not the persisted opt-in. When `https_active=true` but
    # 127.0.0.1:443 was held at bootstrap, bootstrap_traefik silently
    # downgrades the container to HTTP-only — pointing routers at a
    # non-existent `websecure` entrypoint would then 404 every port.
    # Every apply_port_routes call site (main flow, restart_exited_container,
    # `boxa port`) runs after bootstrap_traefik has materialised the
    # Traefik container in its effective mode, so the inspect result is
    # authoritative. The persisted flag still drives ensure_https_for_container
    # above so per-project certs keep getting refreshed in the background:
    # the moment port 443 frees and bootstrap_traefik recreates Traefik
    # with `websecure`, the next apply_port_routes pass flips the YAML.
    local websecure_mode="false"
    if _boxa::traefik_has_https; then
        websecure_mode="true"
    fi

    while read -r port _rest; do
        port="${port%%#*}"
        [ -z "$port" ] && continue

        local host_rule="" sep="" host
        while IFS= read -r host; do
            host_rule+="${sep}Host(\`${host}\`)"
            sep=" || "
        done < <(boxa::route_hosts "$project" "$port")
        local config_file="${TRAEFIK_CONFIG_DIR}/${container}-${port}.yml"
        local router_name="${container}-${port}"

        # `tls: {}` makes Traefik pick the matching cert out of the
        # per-project <project>-tls.yml fragment written by
        # _cert::write_tls_yml (via ensure_https_for_container above). The
        # entrypoint-level web→websecure redirect set by bootstrap_traefik
        # means we don't list `web` here at all when HTTPS is on — every
        # HTTP hit is upgraded before any router rule runs.
        if [ "$websecure_mode" = "true" ]; then
            cat > "$config_file" <<YAML
http:
  routers:
    ${router_name}:
      rule: "${host_rule}"
      entryPoints:
        - websecure
      tls: {}
      service: ${router_name}
  services:
    ${router_name}:
      loadBalancer:
        servers:
          - url: "http://${container}:${port}"
YAML
        else
            cat > "$config_file" <<YAML
http:
  routers:
    ${router_name}:
      rule: "${host_rule}"
      entryPoints:
        - web
      service: ${router_name}
  services:
    ${router_name}:
      loadBalancer:
        servers:
          - url: "http://${container}:${port}"
YAML
        fi
    done < "$ports_file"
}

# Remove per-project HTTPS artifacts (leaf cert + key + meta + Traefik TLS
# fragment). Used by `boxa remove` and by `boxa stop --clean`, alongside
# the per-port route-file cleanup (`rm -f $TRAEFIK_CONFIG_DIR/boxa-<project>-*.yml`).
# A plain `boxa stop` deliberately leaves both the routes and these
# artifacts in place — the project's identity (cert + routes) is tied to
# the project lifecycle, not the container lifecycle, per ADR 0008. Silent
# (2>/dev/null) so a remove on a project that never had HTTPS active
# doesn't generate spurious WARNs.
#
# Usage: _boxa::remove_project_https_artifacts <project>
_boxa::remove_project_https_artifacts() {
    local project="$1"
    [ -n "$project" ] || return 0
    _boxa::main_runs || return 1
    rm -f \
        "$BOXA_CERTS_DIR/${project}.pem" \
        "$BOXA_CERTS_DIR/${project}.key" \
        "$BOXA_CERTS_DIR/${project}.meta" \
        "$BOXA_CERT_TLS_DIR/${project}-tls.yml" \
        2>/dev/null || true
}

# Remove agent-browser session archives (.netlog.json + .proxy.log +
# .summary.md) that belong to this project's container. Files live under
# /var/log/boxa/agent-browser/ and are owned by the boxa-agent user
# (ADR 0010), so deletion goes through `sudo -n -u boxa-agent rm` — same
# identity the broker uses when archiving on `agent-browser stop`. It never
# asks for a password: what is not permitted right now stays, with a warning.
# Without archives of this project in a readable dir nothing privileged runs.
#
# Prints what it removed on stdout. Returns 0 when nothing is left, 2 when it
# is not known whether there are archives, 3 when some were not deleted, and 1
# when the main process is gone.
#
# The archive filename shape is `boxa-<project>-<ISO_TS>.<ext>` where
# `<ISO_TS>` matches `[0-9]{8}T[0-9]{6}Z`. A naive `boxa-<project>-*.<ext>`
# glob would catch prefix-collision projects (`foo` matching `foo-bar`'s
# files), so we walk the glob explicitly, verify the last dash-segment is
# the ISO ts shape, and require the pre-ts prefix to equal `boxa-<project>`
# before deleting. Same defence as _boxa::remove_project_route_yamls.
#
# Usage: _boxa::remove_project_agent_browser_archives <project>
_boxa::remove_project_agent_browser_archives() {
    local project="$1"
    [ -n "$project" ] || return 0
    local archive_dir="/var/log/boxa/agent-browser"
    # Missing, unless it is only out of sight in a directory closed to us.
    if [ ! -d "$archive_dir" ]; then
        [ -d "${archive_dir%/*}" ] && [ ! -x "${archive_dir%/*}" ] || return 0
    fi
    local container="boxa-${project}"

    # The archive dir is 0750 boxa-agent (ADR 0010). A member of that group
    # lists it directly. A host shell without an active membership cannot —
    # `boxa remove` immediately after install / before `newgrp` would see an
    # empty glob and silently leave this project's archives behind — so it
    # lists as boxa-agent. If that fails, the state of the archives is
    # unknown and we say so.
    # The listing runs in /: `find` fails when it cannot return to the
    # directory it started in, and boxa-agent may not enter the caller's.
    #
    # macOS: the archive tree is developer-owned (the broker's _AGENT_RUN
    # block — agent-side processes run as the developer there), so both the
    # listing and the deletion run unprefixed; `env` keeps the array
    # non-empty for bash-3.2 `set -u`.
    local -a agent_run=(sudo -n -u boxa-agent)
    [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ] && agent_run=(env)
    local -a lister=("${agent_run[@]}")
    if [ -r "$archive_dir" ] && [ -x "$archive_dir" ]; then lister=(env); fi
    local listing again="To delete only them, allow sudo first and run it again: sudo -v && boxa remove $project"
    # Typed again, any other name could mean the Project that it is converted to.
    boxa::is_project_name "$project" \
        || again="Do not run boxa remove $project for them, that can mean another Project. Look at them yourself: sudo find $archive_dir -name '$container-*'"
    if ! listing=$(cd / && "${lister[@]}" \
        find "$archive_dir" -maxdepth 1 -type f \
             \( -name "${container}-*.netlog.json" \
             -o -name "${container}-*.proxy.log" \
             -o -name "${container}-*.summary.md" \) 2>/dev/null); then
        echo "  WARN: $archive_dir could not be read without a password, so it is not known whether agent-browser logs of $container remain there." >&2
        echo "    $again" >&2
        return 2
    fi

    local -a victims=()
    local f base ts head ext
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        base="$(basename "$f")"
        # Strip the longest known extension. Order matters: `.netlog.json`
        # must be tried before `.json` would be — we only know three exts
        # so an explicit case is cleaner than a generic strip.
        case "$base" in
            *.netlog.json) ext="netlog.json"; base="${base%.netlog.json}" ;;
            *.proxy.log)   ext="proxy.log";   base="${base%.proxy.log}"   ;;
            *.summary.md)  ext="summary.md";  base="${base%.summary.md}"  ;;
            *) continue ;;
        esac
        ts="${base##*-}"
        # ISO 8601 basic-format ts: 8 digits, literal T, 6 digits, Z.
        [[ "$ts" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || continue
        head="${base%-"$ts"}"
        [ "$head" = "$container" ] || continue
        # Re-build the validated path rather than trusting $f post-find,
        # so a future change to the loop can't accidentally widen scope.
        victims+=("$archive_dir/${container}-${ts}.${ext}")
    done <<< "$listing"

    [ "${#victims[@]}" -gt 0 ] || return 0
    _boxa::main_runs || return 1

    if "${agent_run[@]}" rm -f -- "${victims[@]}" 2>/dev/null; then
        echo "  Removed ${#victims[@]} agent-browser archive file(s)"
    else
        echo "  WARN: agent-browser logs of $container remain in $archive_dir. sudo did not permit their deletion without a password, or it failed. Files found: ${#victims[@]}" >&2
        echo "    $again" >&2
        return 3
    fi
}

# Remove per-port Traefik route YAMLs for a project, plus any sibling
# `.pre-https-backup` files left by scripts/migrate-routes-to-https.sh.
# Companion to _boxa::remove_project_https_artifacts — the three
# together represent the full Traefik footprint of a project. Live route
# files are named `boxa-<project>-<port>.yml` by apply_port_routes;
# backups add a `.pre-https-backup` suffix on top. Both must go: leftover
# backups would be resurrected by _boxa::restore_https_route_backups
# during a later HTTPS rollback, recreating routes for a project whose
# data was already removed.
#
# A naive `boxa-<project>-*.yml*` glob is unsafe twice over: it would
# catch route files of any project whose sanitized name starts with
# `<project>-` (e.g. removing `foo` would eat `boxa-foo-bar-8080.yml`
# for the unrelated project `foo-bar`), and it would also catch any
# non-route YAML that happens to share the prefix. Walk the glob
# explicitly, strip both possible suffixes to get the bare
# `boxa-<project>-<port>` shape, require the final dash segment to be
# a numeric port (mirroring the guard in _boxa::list_routed_containers),
# and then require the pre-port prefix to equal `boxa-<project>` so
# prefix-collision projects survive untouched. The `<project>-tls.yml`
# cert fragment lacks the `boxa-` prefix and is owned by the cert
# helper above.
#
# Usage: _boxa::remove_project_route_yamls <project>
_boxa::remove_project_route_yamls() {
    local project="$1"
    [ -n "$project" ] || return 0
    [ -d "$TRAEFIK_CONFIG_DIR" ] || return 0
    local f base suffix prefix
    for f in "$TRAEFIK_CONFIG_DIR/boxa-${project}-"*.yml \
             "$TRAEFIK_CONFIG_DIR/boxa-${project}-"*.yml.pre-https-backup; do
        [ -f "$f" ] || continue
        base="$(basename "$f")"
        base="${base%.pre-https-backup}"
        base="${base%.yml}"
        suffix="${base##*-}"
        case "$suffix" in
            ''|*[!0-9]*) continue ;;
        esac
        prefix="${base%-*}"
        [ "$prefix" = "boxa-${project}" ] || continue
        _boxa::main_runs || return 1
        rm -f "$f" 2>/dev/null || true
    done
}

# --- HTTPS lifecycle orchestration (ADR 0008 Phase 6) ------------------------

# Helper used by both upgrade and downgrade paths: emit the unique list of
# per-project containers that currently have at least one `<container>-<port>.yml`
# under $TRAEFIK_CONFIG_DIR. Stdin is unused; output one container name per
# line. Empty when the dir is missing or contains no per-project files.
_boxa::list_routed_containers() {
    [ -d "$TRAEFIK_CONFIG_DIR" ] || return 0
    local f base suffix
    {
        for f in "$TRAEFIK_CONFIG_DIR"/boxa-*-*.yml; do
            [ -f "$f" ] || continue
            base="$(basename "$f" .yml)"
            # Only per-project route files have a numeric port as their
            # final dash-segment. <project>-tls.yml fragments emitted by
            # _cert::write_tls_yml (and any future non-route dynamic
            # config) end on a non-numeric suffix — stripping the last
            # dash group would otherwise yield a bogus container name for
            # any project whose own sanitized name starts with `boxa-`
            # (e.g. project `boxa-foo` has both `boxa-boxa-foo-3000.yml`
            # AND `boxa-foo-tls.yml` under this dir).
            suffix="${base##*-}"
            case "$suffix" in
                ''|*[!0-9]*) continue ;;
            esac
            printf '%s\n' "${base%-*}"
        done
    } | sort -u
}

# Restore every `<name>.yml` from its `<name>.yml.pre-https-backup` sibling
# under $TRAEFIK_CONFIG_DIR. Used by the HTTPS upgrade rollback path when
# the post-bootstrap verification detects that Traefik came up HTTP-only
# despite migration already having rewritten the YAMLs. Iterating every
# backup file is safe even if some are leftovers from an earlier successful
# upgrade: those routes' .yml is currently websecure, and restoring the
# backup brings it back to its original HTTP form — which matches the
# `active=false` state the caller is rolling back to.
#
# Prints the number of files restored. Returns 0; missing backups or copy
# failures are reported on stderr but never bubble up — the caller has
# already committed to a rollback and there is nothing useful to abort to.
_boxa::restore_https_route_backups() {
    [ -d "$TRAEFIK_CONFIG_DIR" ] || return 0
    local b target restored=0
    for b in "$TRAEFIK_CONFIG_DIR"/*.pre-https-backup; do
        [ -f "$b" ] || continue
        target="${b%.pre-https-backup}"
        if cp "$b" "$target" 2>/dev/null; then
            restored=$((restored + 1))
        else
            echo "WARN: could not restore $target from $b" >&2
        fi
    done
    [ "$restored" -gt 0 ] \
        && echo "    Restored $restored route file(s) to HTTP from .pre-https-backup."
    return 0
}

# Full HTTPS upgrade orchestration. The two entry points that call it
# (`boxa update`'s prompt and `boxa dns-install --enable-https`) must
# go through the same path, otherwise the standalone command would only
# flip `active=true` and leave the running Traefik + every existing route
# file pointing at the wrong entrypoint — the regression Codex flagged in
# Phase 6 review round 3.
#
# Returns 0 on full success. Returns 1 on any failure, with `active=false`
# rolled back so the system ends in a coherent HTTP-only state. https.conf
# is intentionally left untouched on a 443-busy pre-flight bail: that is a
# transient blocker, not a user decision, so the next `boxa update` still
# offers the prompt.
_boxa::run_https_upgrade() {
    local owner443="" skip_port_check=0
    # Idempotency carve-out: if our own HTTPS-mode boxa_traefik is
    # already running, it is the listener on 127.0.0.1:443 and probing
    # for an "other" owner would spuriously flag ourselves and block a
    # re-enable. The orchestration below tears down and recreates that
    # container anyway, so a real external squatter would still surface
    # via bootstrap_traefik's own pre-flight + the post-recreate HTTPS
    # verification, which together drive the rollback path.
    if docker ps --filter "name=^boxa_traefik$" --format '{{.ID}}' | grep -q . \
        && _boxa::traefik_has_https; then
        skip_port_check=1
    fi
    if [ "$skip_port_check" -eq 0 ] && owner443="$(_boxa::port_held_by_other 443)"; then
        echo -e "\033[1;33m==> Cannot enable HTTPS now: 127.0.0.1:443 is occupied by ${owner443}.\033[0m"
        echo "    Free port 443, then rerun 'boxa dns-install --enable-https' (or 'boxa update')."
        echo "    https.conf is left untouched."
        return 1
    fi
    # `_BOXA_HTTPS_FLIP_ONLY=1` tells dns-install.sh that the wrapper
    # is driving the full lifecycle: it should do the bare state flip
    # (CA install + https.conf active=true) and skip the re-exec into
    # this orchestration that direct script invocations get routed
    # through.
    if ! _BOXA_HTTPS_FLIP_ONLY=1 "$BOXA_DIR/scripts/dns-install.sh" --enable-https; then
        echo -e "\033[1;31m==> HTTPS enable failed. Boxa stays HTTP-only; rerun 'boxa dns-install --enable-https' to retry.\033[0m"
        return 1
    fi
    # Drop the in-process cache so the migrator and the Traefik recreate
    # below both see `active=true` from the freshly-written https.conf
    # instead of the stale `false` we loaded when this command started.
    boxa::reset_https_cache
    if "$BOXA_DIR/scripts/migrate-routes-to-https.sh" --auto; then
        # Static Traefik flags (entrypoints, redirect) are baked in at
        # `docker run` time, so a live restart would keep the old HTTP-only
        # command line. Tear down (when present) and bootstrap right here —
        # leaving it to the next `boxa <project>` would blackhole every
        # already-running project until the user touches one of them again,
        # and on a clean install would leave `boxa ports` reporting HTTP
        # URLs immediately after a green "HTTPS enabled" message because
        # `boxa::url_scheme` keys off a live HTTPS Traefik, not https.conf.
        if docker ps -a --filter "name=^boxa_traefik$" --format '{{.ID}}' | grep -q .; then
            echo "Recreating boxa_traefik with HTTPS entrypoints..."
            docker stop boxa_traefik >/dev/null 2>&1 || true
            docker rm boxa_traefik >/dev/null 2>&1 || true
        fi
        # Subshell-wrap so bootstrap_traefik's own `exit 1` (fires when
        # 127.0.0.1:80 is grabbed in the race window) cannot tear down
        # the whole boxa process before we get to roll the upgrade
        # back. A docker-run failure in the function's final docker
        # invocation propagates the same way: the subshell exits with
        # the failing rc and `! ( ... )` catches it.
        if ! ( bootstrap_traefik ); then
            echo -e "\033[1;31m==> bootstrap_traefik failed during HTTPS upgrade (likely a port :80/:443 race or docker run error).\033[0m" >&2
            echo "    Rolling back to HTTP — route files restored from backup, https.conf active=false." >&2
            _boxa::restore_https_route_backups
            boxa::write_https_field active false || true
            boxa::reset_https_cache
            return 1
        fi
        # TOCTOU defence: a process could have grabbed 127.0.0.1:443 between
        # the pre-flight probe at the top of this function and the
        # bootstrap_traefik call above. bootstrap_traefik handles that by
        # downgrading the recreated container to HTTP-only and warning, but
        # it returns success — so without this check we would print
        # "HTTPS enabled" while every websecure route file points at an
        # entrypoint the container does not have. Verify the running
        # container really is HTTPS-capable; if not, roll the whole upgrade
        # back to a coherent HTTP-only state. Runs unconditionally now that
        # we always bootstrap above: a fresh-install Traefik can lose :443
        # to the same race as a recreated one.
        if ! _boxa::traefik_has_https; then
            echo -e "\033[1;31m==> Traefik came up HTTP-only despite the upgrade (port 443 was lost between pre-flight and bootstrap).\033[0m" >&2
            echo "    Rolling back to HTTP — route files restored from backup, https.conf active=false." >&2
            _boxa::restore_https_route_backups
            boxa::write_https_field active false || true
            boxa::reset_https_cache
            return 1
        fi
        echo ""
        echo -e "\033[1;32mHTTPS enabled. New URL format:\033[0m"
        echo "    https://<port>.<project>.${BOXA_LOCAL_TLD}"
        echo "    https://<port>.<project>.127.0.0.1.$(boxa::external_provider)"
        echo "    HTTP requests on :80 are 301-redirected to HTTPS."
        return 0
    fi
    # Partial migration. The migrator has already restored every file it
    # successfully rewrote from .pre-https-backup, so on-disk route YAMLs
    # are coherent HTTP again. All we need to do here is roll `active`
    # back: apply_port_routes will then stop emitting the websecure
    # template on future invocations, and the existing HTTP-only Traefik
    # keeps serving the (now HTTP-only) routes without a restart. The
    # user fixes the underlying issue (typically cert generation),
    # optionally inspects *.pre-https-backup for the would-be HTTPS body,
    # and reruns 'boxa dns-install --enable-https'.
    echo -e "\033[1;31m==> Route migration failed — aborting HTTPS upgrade.\033[0m"
    echo "    Route files have been restored to HTTP; *.pre-https-backup files in"
    echo "    $TRAEFIK_CONFIG_DIR are kept for inspection."
    echo "    Fix the cert / permission issue, then rerun 'boxa dns-install --enable-https'."
    echo "    https.conf rolled back to active=false."
    boxa::write_https_field active false || true
    boxa::reset_https_cache
    return 1
}

# Full HTTPS downgrade orchestration: rewrite every per-project route YAML
# back to the HTTP `web` template, tear down the HTTPS-mode Traefik, and
# recreate it HTTP-only. Used by `boxa dns-install --disable-https`.
#
# Order matters: a naive "stop HTTPS Traefik, rewrite YAMLs, bootstrap HTTP"
# sequence creates a brief window where the HTTPS Traefik is gone but new
# YAMLs are not yet written, so requests get connection-refused. That's
# unavoidable because the static Traefik command line is fixed at create
# time; the alternative is bounded to that ~1s gap. We pick:
#
#   1. dns-install --disable-https              (flip active=false)
#   2. docker stop+rm boxa_traefik (if HTTPS) (so apply_port_routes branches HTTP)
#   3. apply_port_routes for every routed container (rewrite YAMLs)
#   4. bootstrap_traefik                        (recreate HTTP-only)
#
# Step 2 must come before step 3 because `_boxa::traefik_has_https` keys
# off `docker inspect`, not on `active` in https.conf — leaving the HTTPS
# container in place would have apply_port_routes keep emitting websecure.
_boxa::run_https_downgrade() {
    # Sentinel: see _boxa::run_https_upgrade for the rationale. Tells
    # dns-install.sh to do the bare https.conf flip instead of recursing
    # back through this orchestration via 'boxa dns-install ...'.
    if ! _BOXA_HTTPS_FLIP_ONLY=1 "$BOXA_DIR/scripts/dns-install.sh" --disable-https; then
        echo -e "\033[1;31m==> HTTPS disable failed (https.conf write error). Aborting.\033[0m" >&2
        return 1
    fi
    boxa::reset_https_cache

    local had_https_traefik=0
    if docker inspect boxa_traefik 2>/dev/null \
        | grep -q -- '--entrypoints.websecure.address=:443'; then
        had_https_traefik=1
        echo "Removing HTTPS-mode boxa_traefik..."
        docker stop boxa_traefik >/dev/null 2>&1 || true
        docker rm boxa_traefik >/dev/null 2>&1 || true
    fi

    # Rewrite every per-project route YAML via the live apply_port_routes
    # template. Now that the HTTPS Traefik is gone, `_boxa::traefik_has_https`
    # returns false, so apply_port_routes emits the `web` branch for every
    # container. Files for ports that are no longer listed in
    # default-ports.conf are not touched here — same behavior as
    # `boxa port`'s reroute pass.
    local rewritten=0 container
    while IFS= read -r container; do
        [ -z "$container" ] && continue
        apply_port_routes "$container"
        rewritten=$((rewritten + 1))
    done < <(_boxa::list_routed_containers)

    # Recreate Traefik HTTP-only. bootstrap_traefik handles the "no
    # container exists" branch by running a fresh `docker run` with the
    # HTTP-only command line (because active=false now). When no Traefik
    # was running before (had_https_traefik=0), the recreate is still
    # cheap and converges the system to the expected state.
    #
    # Subshell-wrap so a port-:80 grab in the race window (which makes
    # bootstrap_traefik `exit 1`) does not abort the whole script after
    # we have already removed the old HTTPS Traefik. We cannot un-remove
    # what we already tore down, but degrading to a clean "config and
    # routes are HTTP-only, Traefik down" state with a loud message
    # leaves the user one `boxa <project>` away from recovery instead
    # of a script that died mid-orchestration.
    if [ "$had_https_traefik" -eq 1 ]; then
        if ! ( bootstrap_traefik ); then
            echo -e "\033[1;31m==> bootstrap_traefik failed during HTTP-only recreate (likely a port :80 race or docker run error).\033[0m" >&2
            echo "    https.conf and route files are coherent HTTP-only, but boxa_traefik is down." >&2
            echo "    Free port 80 and run 'boxa <project>' to bring Traefik back up." >&2
            return 1
        fi
    fi

    echo ""
    echo -e "\033[1;32mHTTPS disabled. URLs reverted to http://. Rewrote routes for ${rewritten} container(s).\033[0m"
    return 0
}

connection_config_file() {
    local source_project="$1"
    printf '%s/%s.tsv' "$CONNECT_CONFIG_DIR" "$source_project"
}

global_connection_config_file() {
    printf '%s/_all.tsv' "$CONNECT_CONFIG_DIR"
}

allocate_connection_port() {
    local source="$1" target="$2" target_port="$3" used_file="$4"
    local checksum candidate i
    checksum=$(printf '%s' "${source}:${target}:${target_port}" | cksum | awk '{print $1}')
    candidate=$((15000 + checksum % 1000))

    for i in $(seq 0 999); do
        local port=$((15000 + (candidate - 15000 + i) % 1000))
        if ! awk -F '\t' -v p="$port" '$4 == p { found=1 } END { exit found ? 0 : 1 }' "$used_file" 2>/dev/null; then
            printf '%s' "$port"
            return 0
        fi
    done

    echo "No free boxa connection port in 15000-15999." >&2
    return 1
}

connection_port_is_persisted() {
    local port="$1" config_file="$2"
    awk -F '\t' -v p="$port" '$4 == p { found=1 } END { exit found ? 0 : 1 }' \
        "$config_file" 2>/dev/null
}

select_host_connection_port() {
    local source_project="$1" source_container="$2" host_port="$3" config_file="$4"
    local global_config_file
    local listening_output checksum checksum_port next_port candidate entered

    global_config_file="$(global_connection_config_file)"

    if ! listening_output=$(list_listening_ports_in_container "$source_container"); then
        echo "Could not inspect listening ports in ${source_container}." >&2
        return 1
    fi

    checksum=$(printf '%s' "${source_project}:host:${host_port}" | cksum | awk '{print $1}')
    checksum_port=$((15000 + checksum % 1000))
    next_port=$((15000 + (checksum_port - 15000 + 1) % 1000))

    for candidate in "$host_port" "$checksum_port" "$next_port"; do
        if ! grep -qxF "$candidate" <<< "$listening_output" \
            && ! connection_port_is_persisted "$candidate" "$config_file" \
            && ! connection_port_is_persisted "$candidate" "$global_config_file"; then
            printf '%s' "$candidate"
            return 0
        fi
    done

    while true; do
        printf 'Local port (1-65535): ' >&2
        if ! IFS= read -r entered; then
            echo "No local port selected." >&2
            return 1
        fi
        if ! [[ "$entered" =~ ^[0-9]+$ ]] || [ "$entered" -lt 1 ] || [ "$entered" -gt 65535 ]; then
            echo "Local port must be a number from 1 to 65535." >&2
            continue
        fi
        if grep -qxF "$entered" <<< "$listening_output"; then
            echo "Local port ${entered} is already bound inside ${source_container}." >&2
            continue
        fi
        if connection_port_is_persisted "$entered" "$config_file" \
            || connection_port_is_persisted "$entered" "$global_config_file"; then
            echo "Local port ${entered} is already used by a persisted connection." >&2
            continue
        fi
        printf '%s' "$entered"
        return 0
    done
}

connection_port_is_persisted_per_box() {
    local port="$1" config_file global_config_file
    global_config_file="$(global_connection_config_file)"

    for config_file in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$config_file" ] || continue
        [ "$config_file" != "$global_config_file" ] || continue
        if connection_port_is_persisted "$port" "$config_file"; then
            return 0
        fi
    done
    return 1
}

host_connection_target_is_persisted_per_box() {
    local host_port="$1" config_file global_config_file
    global_config_file="$(global_connection_config_file)"

    for config_file in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$config_file" ] || continue
        [ "$config_file" != "$global_config_file" ] || continue
        if awk -F '\t' -v p="$host_port" \
            '$2 == "host" && $3 == p { found=1 } END { exit found ? 0 : 1 }' "$config_file"; then
            return 0
        fi
    done
    return 1
}

host_connection_target_has_other_record() {
    local host_port="$1" match_count=0 config_file

    for config_file in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$config_file" ] || continue
        match_count=$((match_count + $(awk -F '\t' -v p="$host_port" \
            '$2 == "host" && $3 == p { count++ } END { print count + 0 }' "$config_file")))
    done
    [ "$match_count" -gt 1 ]
}

select_global_host_connection_port() {
    local host_port="$1" global_config_file="$2"
    local running_containers listening_output checksum checksum_port next_port candidate entered container

    running_containers="$(list_boxa_container_names)"
    listening_output=""
    while IFS= read -r container; do
        [ -n "$container" ] || continue
        local container_listening
        if ! container_listening="$(list_listening_ports_in_container "$container")"; then
            echo "Could not inspect listening ports in ${container}." >&2
            return 1
        fi
        listening_output="$(printf '%s\n%s' "$listening_output" "$container_listening")"
    done <<< "$running_containers"

    checksum=$(printf '%s' "all:host:${host_port}" | cksum | awk '{print $1}')
    checksum_port=$((15000 + checksum % 1000))
    next_port=$((15000 + (checksum_port - 15000 + 1) % 1000))

    for candidate in "$host_port" "$checksum_port" "$next_port"; do
        if ! grep -qxF "$candidate" <<< "$listening_output" \
            && ! connection_port_is_persisted "$candidate" "$global_config_file" \
            && ! connection_port_is_persisted_per_box "$candidate"; then
            printf '%s' "$candidate"
            return 0
        fi
    done

    while true; do
        printf 'Local port (1-65535): ' >&2
        if ! IFS= read -r entered; then
            echo "No local port selected." >&2
            return 1
        fi
        if ! [[ "$entered" =~ ^[0-9]+$ ]] || [ "$entered" -lt 1 ] || [ "$entered" -gt 65535 ]; then
            echo "Local port must be a number from 1 to 65535." >&2
            continue
        fi
        if grep -qxF "$entered" <<< "$listening_output"; then
            echo "Local port ${entered} is already bound inside a running boxa container." >&2
            continue
        fi
        if connection_port_is_persisted "$entered" "$global_config_file" \
            || connection_port_is_persisted_per_box "$entered"; then
            echo "Local port ${entered} is already used by a persisted connection." >&2
            continue
        fi
        printf '%s' "$entered"
        return 0
    done
}

start_container_connection() {
    local source_container="$1" target_container="$2" target_port="$3" local_port="$4" alias="$5"
    local log_file="/tmp/boxa-connect-${local_port}.log"
    local pid_file="/tmp/boxa-connect-${local_port}.pid"

    # bash -c, not -lc: a login shell sources ~/.bash_logout on exit, where
    # clear_console fails without a TTY and, under set -e, overrides our exit 0.
    docker exec -u node \
        -e TARGET_CONTAINER="$target_container" \
        -e TARGET_PORT="$target_port" \
        -e LOCAL_PORT="$local_port" \
        -e CONNECT_ALIAS="$alias" \
        -e LOG_FILE="$log_file" \
        -e PID_FILE="$pid_file" \
        "$source_container" bash -c '
            set -euo pipefail
            if ss -ltn "sport = :${LOCAL_PORT}" | grep -q ":${LOCAL_PORT}"; then
                if [ -f "$PID_FILE" ]; then
                    pid="$(cat "$PID_FILE")"
                    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
                        exit 0
                    fi
                fi
                echo "Local port ${LOCAL_PORT} is already bound by another process." >&2
                exit 1
            fi
            if ! command -v socat >/dev/null 2>&1; then
                echo "socat is not installed in this boxa image." >&2
                exit 1
            fi
            rm -f "$PID_FILE"
            if command -v setsid >/dev/null 2>&1; then
                setsid nohup socat TCP-LISTEN:"${LOCAL_PORT}",bind=127.0.0.1,reuseaddr,fork TCP:"${TARGET_CONTAINER}:${TARGET_PORT}" >"$LOG_FILE" 2>&1 &
            else
                nohup socat TCP-LISTEN:"${LOCAL_PORT}",bind=127.0.0.1,reuseaddr,fork TCP:"${TARGET_CONTAINER}:${TARGET_PORT}" >"$LOG_FILE" 2>&1 &
            fi
            echo $! > "$PID_FILE"
        '
}

resolve_host_connection_ip() {
    local source_container="$1"

    docker exec -u root "$source_container" bash -lc '
        getent ahostsv4 host.docker.internal | awk "NR == 1 { print \$1; exit }"
    '
}

host_connection_state_file() {
    local host_port="$1"
    printf '%s/%s.state' "$HOST_CONNECTION_STATE_DIR" "$host_port"
}

host_connection_ipv4_is_valid() {
    local ip="${1:-}" octet
    local -a octets

    [[ "$ip" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || return 1
    IFS=. read -ra octets <<< "$ip"
    for octet in "${octets[@]}"; do
        [ "$octet" -ge 0 ] 2>/dev/null && [ "$octet" -le 255 ] 2>/dev/null || return 1
        case "$octet" in
            0) ;;
            0*) return 1 ;;
        esac
    done
}

host_connection_cidr_is_valid() {
    local cidr="${1:-}" prefix
    case "$cidr" in */*) ;; *) return 1 ;; esac
    prefix="${cidr#*/}"
    host_connection_ipv4_is_valid "${cidr%/*}" || return 1
    [[ "$prefix" =~ ^[0-9]+$ ]] \
        && [ "$prefix" -ge 0 ] 2>/dev/null \
        && [ "$prefix" -le 32 ] 2>/dev/null
}

host_connection_relay_matches_process() {
    local pid="${1:-}" host_ip="$2" host_port="$3" comm="" cmdline=""
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1

    if [ -r "/proc/${pid}/comm" ] && [ -r "/proc/${pid}/cmdline" ]; then
        comm="$(< "/proc/${pid}/comm")"
        cmdline="$({ tr '\0' ' ' < "/proc/${pid}/cmdline"; } 2>/dev/null || true)"
    else
        comm="$(ps -o comm= -p "$pid" 2>/dev/null || true)"
        cmdline="$(ps -o args= -p "$pid" 2>/dev/null || true)"
        comm="${comm#"${comm%%[![:space:]]*}"}"
    fi

    [ "${comm##*/}" = socat ] \
        && [[ "$cmdline" == *"TCP-LISTEN:${host_port},bind=${host_ip},"* ]]
}

host_connection_relay_is_alive() {
    local pid="${1:-}" host_ip="$2" host_port="$3"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    host_connection_relay_matches_process "$pid" "$host_ip" "$host_port"
}

terminate_connection_process_group() {
    local pid="${1:-}" host_ip="$2" host_port="$3" attempt
    [[ "$pid" =~ ^[0-9]+$ ]] || return 0
    kill -0 "$pid" 2>/dev/null || return 0
    if ! host_connection_relay_matches_process "$pid" "$host_ip" "$host_port"; then
        echo "Not stopping Host connection relay PID ${pid}: process identity does not match ${host_ip}:${host_port}." >&2
        return 0
    fi

    if kill -TERM -- "-$pid" 2>/dev/null; then
        for attempt in 1 2 3 4 5 6 7 8 9 10; do
            : "$attempt"
            kill -0 -- "-$pid" 2>/dev/null || break
            sleep 0.01
        done
        if kill -0 -- "-$pid" 2>/dev/null; then
            kill -KILL -- "-$pid" 2>/dev/null || true
        fi
    else
        # Compatibility with state created without setsid: socat's forked
        # connection handlers are direct children while the listener lives.
        if kill -STOP "$pid" 2>/dev/null; then
            if command -v pkill >/dev/null 2>&1; then
                pkill -TERM -P "$pid" 2>/dev/null || true
            fi
            kill -TERM "$pid" 2>/dev/null || true
            kill -CONT "$pid" 2>/dev/null || true
            for attempt in 1 2 3 4 5 6 7 8 9 10; do
                : "$attempt"
                kill -0 "$pid" 2>/dev/null || break
                sleep 0.01
            done
            if kill -0 "$pid" 2>/dev/null; then
                kill -KILL "$pid" 2>/dev/null || true
            fi
        fi
    fi
    wait "$pid" 2>/dev/null || true
}

host_connection_ip_is_host_owned() {
    local host_ip="$1" platform interfaces

    if host_python::resolve; then
        host_python - "$host_ip" <<'PY'
import socket
import sys

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind((sys.argv[1], 0))
except OSError:
    raise SystemExit(1)
finally:
    sock.close()
PY
        return
    fi

    platform="$(uname -s 2>/dev/null || true)"
    case "$platform" in
        Linux)
            if command -v ip >/dev/null 2>&1 \
                && interfaces="$(ip -4 addr 2>/dev/null)" \
                && [ -n "$interfaces" ]; then
                awk -v target="$host_ip" '
                    $1 == "inet" {
                        split($2, address, "/")
                        if (address[1] == target) found=1
                    }
                    END { exit found ? 0 : 1 }
                ' <<< "$interfaces"
                return
            fi
            ;;
        Darwin)
            if command -v ifconfig >/dev/null 2>&1 \
                && interfaces="$(ifconfig 2>/dev/null)" \
                && [ -n "$interfaces" ]; then
                awk -v target="$host_ip" '
                    $1 == "inet" && $2 == target { found=1 }
                    END { exit found ? 0 : 1 }
                ' <<< "$interfaces"
                return
            fi
            ;;
    esac

    echo "Could not determine whether Host connection address ${host_ip} is host-owned: there is no Python for it and the ${platform:-unknown-platform} interface probe could not run. Run 'boxa doctor --fix host-python' and retry." >&2
    return 2
}

host_connection_ufw_active() {
    command -v ufw >/dev/null 2>&1 || return 1
    LC_ALL=C sudo ufw status 2>/dev/null | grep -qi '^Status: active'
}

host_connection_ufw_rule_is_present() {
    local host_ip="$1" host_port="$2" subnet="$3"

    LC_ALL=C sudo ufw status 2>/dev/null \
        | awk -v ip="$host_ip" -v port="${host_port}/tcp" -v source="$subnet" '
            index($0, ip) && index($0, port) && $NF == source { found=1 }
            END { exit found ? 0 : 1 }
        '
}

host_connection_support_finding() {
    local source_container="$1" host_port="$2"
    local host_ip state_file state_ip relay_pid subnet ufw_owned
    local relay_target_kind relay_target_address

    host_ip="$(resolve_host_connection_ip "$source_container")"
    if [ -z "$host_ip" ]; then
        printf 'host address could not be resolved'
        return 0
    fi
    if ! docker exec -u root "$source_container" \
        iptables -C OUTPUT -p tcp -d "$host_ip" --dport "$host_port" -j ACCEPT \
        >/dev/null 2>&1; then
        printf 'container firewall rule missing'
        return 0
    fi

    state_file="$(host_connection_state_file "$host_port")"
    [ -f "$state_file" ] || return 1
    IFS='|' read -r state_ip relay_pid subnet ufw_owned \
        relay_target_kind relay_target_address \
        < <(awk -F '\t' 'NR == 1 {
            printf "%s|%s|%s|%s|%s|%s", $1, $2, $3, $4, $5, $6
        }' "$state_file")
    : "$ufw_owned"
    if [ "$state_ip" != "$host_ip" ] \
        || ! host_connection_relay_is_alive "$relay_pid" "$state_ip" "$host_port"; then
        printf 'host relay dead or stale'
        return 0
    fi
    if [ -n "$subnet" ] && host_connection_ufw_active \
        && ! host_connection_ufw_rule_is_present "$state_ip" "$host_port" "$subnet"; then
        printf 'host ufw slot missing'
        return 0
    fi
    return 1
}

host_connection_tcp_touch() {
    local source_container="$1" local_port="$2"

    docker exec -u node -e LOCAL_PORT="$local_port" "$source_container" bash -lc '
        exec 3<>"/dev/tcp/127.0.0.1/${LOCAL_PORT}" || exit 1
        read_rc=0
        IFS= read -r -t 0.5 -N 1 <&3 || read_rc=$?
        exec 3<&-
        exec 3>&-
        [ "$read_rc" -eq 0 ] || [ "$read_rc" -gt 128 ]
    ' >/dev/null 2>&1
}

host_connection_runtime_finding() {
    local source_container="$1" host_port="$2" local_port="$3"
    local listening_output running_output support_finding

    if ! listening_output="$(list_listening_ports_in_container "$source_container")" \
        || ! grep -qxF "$local_port" <<< "$listening_output"; then
        printf 'managed listener missing'
        return 0
    fi
    if ! running_output="$(list_running_connection_ports_in_container "$source_container")" \
        || ! grep -qxF "$local_port" <<< "$running_output"; then
        printf 'managed forward process missing'
        return 0
    fi
    if support_finding="$(host_connection_support_finding "$source_container" "$host_port")"; then
        printf '%s' "$support_finding"
        return 0
    fi
    return 1
}

host_connection_repair_command() {
    local alias="$1" host_port="$2" local_port="$3" source_project="$4"
    local all_connections="$5"

    printf 'boxa connect host %q %q --name %q' "$host_port" "$local_port" "$alias"
    if [ "$all_connections" = true ]; then
        printf ' --all'
    else
        printf ' --from %q' "$source_project"
    fi
}

# Check-only doctor finding (ADR 0037, category C in ADR 0017 terms): a
# catalog entry whose command is `codex mcp-server` can never start, because
# current Codex releases removed that subcommand. Doctor explains it and prints
# the removal command; it never removes a user's catalog entry, so there is no
# `--fix` action and no step id. The whole decision (match by command, wording)
# lives in the unit-tested Python core (`mcp.catalog`), which prints nothing on
# a clean catalog so doctor stays silent on a host that never had the entry.
report_retired_codex_delegate_entries() {
    host_python::resolve || return 0
    host_python::mcp "$BOXA_DIR/scripts" retired-codex-delegate-text 2>/dev/null || true
}

report_broken_host_connections() {
    local config_file global_config_file source_project source_container all_connections
    local alias target_container target_port local_port finding repair_command
    local running_container report_started=false

    [ -d "$CONNECT_CONFIG_DIR" ] || return 0
    global_config_file="$(global_connection_config_file)"
    for config_file in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$config_file" ] || continue
        if [ "$config_file" = "$global_config_file" ]; then
            source_project=""
            source_container="all boxes"
            all_connections=true
        else
            source_project="$(basename "$config_file" .tsv)"
            source_container="${BRAND_OBJECT_PREFIX}-${source_project}"
            all_connections=false
        fi
        while IFS=$'\t' read -r alias target_container target_port local_port; do
            [ -n "${alias:-}" ] || continue
            case "$alias" in \#*) continue ;; esac
            [ "$target_container" = host ] || continue
            finding=""
            if [ "$all_connections" = true ]; then
                while IFS= read -r running_container; do
                    [ -n "$running_container" ] || continue
                    if finding="$(host_connection_runtime_finding \
                        "$running_container" "$target_port" "$local_port")"; then
                        finding="${running_container}: ${finding}"
                        break
                    fi
                done < <(list_boxa_container_names)
            elif docker ps --filter "name=^${source_container}$" \
                --format '{{.ID}}' | grep -q .; then
                finding="$(host_connection_runtime_finding \
                    "$source_container" "$target_port" "$local_port")" || finding=""
            fi
            [ -n "$finding" ] || continue
            if [ "$report_started" = false ]; then
                echo ""
                echo "Broken Host connections (report-only):"
                report_started=true
            fi
            repair_command="$(host_connection_repair_command "$alias" "$target_port" \
                "$local_port" "$source_project" "$all_connections")"
            echo "  - ${source_container} -> host:${target_port}: ${finding}"
            echo "      ${repair_command}"
        done < "$config_file"
    done
}

host_connection_bridge_subnet() {
    docker network inspect devproxy \
        --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' 2>/dev/null \
        | awk '{for(i=1;i<=NF;i++) if($i ~ /^[0-9].*\//) {print $i; exit}}'
}

stop_host_connection_host_side() {
    local host_port="$1" state_file host_ip relay_pid subnet ufw_owned
    local relay_target_kind relay_target_address
    local ufw_output ufw_rc=0

    state_file="$(host_connection_state_file "$host_port")"
    [ -f "$state_file" ] || return 0
    IFS='|' read -r host_ip relay_pid subnet ufw_owned \
        relay_target_kind relay_target_address \
        < <(awk -F '\t' 'NR == 1 {
            printf "%s|%s|%s|%s|%s|%s", $1, $2, $3, $4, $5, $6
        }' "$state_file")

    terminate_connection_process_group "$relay_pid" "$host_ip" "$host_port"

    if [ "$ufw_owned" = true ] && [ -n "$subnet" ]; then
        if ! host_connection_ipv4_is_valid "$host_ip" \
            || ! host_connection_cidr_is_valid "$subnet"; then
            echo "Refusing to remove malformed Host connection ufw state for ${host_ip}:${host_port} from ${subnet}." >&2
            return 1
        fi
        if command -v ufw >/dev/null 2>&1; then
            ufw_output="$(LC_ALL=C sudo ufw delete allow proto tcp from "$subnet" \
                to "$host_ip" port "$host_port" 2>&1)" || ufw_rc=$?
            if [ "$ufw_rc" -ne 0 ] \
                && ! grep -qi 'Could not delete non-existent rule' <<< "$ufw_output"; then
                echo "Could not remove Host connection ufw slot for ${host_ip}:${host_port} from ${subnet}." >&2
                return 1
            fi
        fi
    fi

    rm -f "$state_file" "$HOST_CONNECTION_STATE_DIR/${host_port}.relay.log"
}

start_host_connection_host_side() {
    local host_ip="$1" host_port="$2"
    local state_file old_ip="" old_pid="" old_subnet="" old_ufw_owned=false
    local old_target_kind="" old_target_address=""
    local relay_pid="" relay_log desired_subnet="" state_subnet=""
    local relay_target_kind=loopback relay_target_address=127.0.0.1
    local ufw_output ufw_rc=0 ufw_owned=false
    local relay_retry relay_ready=false relay_reused=false ownership_rc=0
    local keep_awake_port="${BOXA_KEEP_AWAKE_PORT:-17777}" platform=""

    state_file="$(host_connection_state_file "$host_port")"
    host_connection_ip_is_host_owned "$host_ip" || ownership_rc=$?
    if [ "$ownership_rc" -gt 1 ]; then
        echo "Could not determine whether ${host_ip} is host-owned; aborting Host connection ${host_ip}:${host_port} setup." >&2
        return "$ownership_rc"
    fi
    if [ "$ownership_rc" -eq 1 ]; then
        if [ -f "$state_file" ]; then
            if ! stop_host_connection_host_side "$host_port"; then
                echo "Could not clean up stale host relay state for Host connection port ${host_port}." >&2
                return 1
            fi
        fi
        return 0
    fi

    if [ "$host_port" = "$keep_awake_port" ]; then
        platform="${BOXA_KEEP_AWAKE_PLATFORM:-$(host_platform::detect 2>/dev/null || true)}"
        if ! keep_awake_probe::select_target "$platform" "$host_port"; then
            # An unreachable daemon on WSL2 is the one moment the Windows
            # firewall rule matters, so heal it here rather than on every start:
            # hosts whose probe succeeds never reach this branch. The helper
            # declines unless the rule is genuinely missing and the daemon is
            # genuinely running, and a healed rule earns exactly one retry.
            # The helper's own interop calls are unbounded, and wedged Windows
            # interop must not turn a bounded relay failure into a start that
            # never finishes. The bound is generous because the elevation
            # dialog it may raise is paced by the user clicking it.
            local heal_timeout="${BOXA_KEEP_AWAKE_HEAL_TIMEOUT_SECONDS:-120}"
            local -a heal_cmd=("$BOXA_DIR/scripts/ensure-keep-awake.sh" heal-firewall)
            command -v timeout >/dev/null 2>&1 \
                && heal_cmd=(timeout "$heal_timeout" "${heal_cmd[@]}")
            if [ "$platform" = wsl2 ] \
                && [ -x "$BOXA_DIR/scripts/ensure-keep-awake.sh" ] \
                && "${heal_cmd[@]}"; then
                keep_awake_probe::select_target "$platform" "$host_port" || true
            fi
        fi
        if [ -z "$KEEP_AWAKE_PROBE_TARGET_ADDRESS" ]; then
            if [ -f "$state_file" ]; then
                stop_host_connection_host_side "$host_port" || true
            fi
            if [ "$platform" = wsl2 ]; then
                echo "Host connection relay target selection: daemon unreachable on loopback and gateway. Hint: ensure the keep-awake daemon is running and Windows Firewall allows port ${host_port}." >&2
            else
                echo "Host connection relay target selection: daemon unreachable on loopback. Hint: ensure the keep-awake daemon is running on port ${host_port}." >&2
            fi
            return 1
        fi
        relay_target_kind="$KEEP_AWAKE_PROBE_TARGET_KIND"
        relay_target_address="$KEEP_AWAKE_PROBE_TARGET_ADDRESS"
    fi

    if ! command -v socat >/dev/null 2>&1; then
        echo "host socat not found. Install it (Debian/Ubuntu: sudo apt-get install -y socat; Fedora/RHEL: sudo dnf install -y socat; Arch: sudo pacman -S socat; macOS: brew install socat). It is required for the Host connection relay on this platform." >&2
        return 1
    fi

    if [ -f "$state_file" ]; then
        IFS='|' read -r old_ip old_pid old_subnet old_ufw_owned \
            old_target_kind old_target_address \
            < <(awk -F '\t' 'NR == 1 {
                printf "%s|%s|%s|%s|%s|%s", $1, $2, $3, $4, $5, $6
            }' "$state_file")
        if [ "$old_ip" = "$host_ip" ] \
            && [ "$old_target_kind" = "$relay_target_kind" ] \
            && [ "$old_target_address" = "$relay_target_address" ] \
            && host_connection_relay_is_alive "$old_pid" "$old_ip" "$host_port"; then
            relay_pid="$old_pid"
            ufw_owned="$old_ufw_owned"
            relay_reused=true
        else
            stop_host_connection_host_side "$host_port" || return 1
            old_subnet=""
            old_ufw_owned=false
        fi
    fi

    if [ -z "$relay_pid" ]; then
        mkdir -p "$HOST_CONNECTION_STATE_DIR"
        relay_log="$HOST_CONNECTION_STATE_DIR/${host_port}.relay.log"
        if command -v setsid >/dev/null 2>&1; then
            setsid nohup socat "TCP-LISTEN:${host_port},bind=${host_ip},fork,reuseaddr" \
                "TCP:${relay_target_address}:${host_port}" > "$relay_log" 2>&1 &
        else
            nohup socat "TCP-LISTEN:${host_port},bind=${host_ip},fork,reuseaddr" \
                "TCP:${relay_target_address}:${host_port}" > "$relay_log" 2>&1 &
        fi
        relay_pid=$!
        for relay_retry in 1 2 3 4 5 6 7 8 9 10; do
            : "$relay_retry"
            if host_connection_relay_is_alive "$relay_pid" "$host_ip" "$host_port"; then
                if [ "$host_port" = "$keep_awake_port" ]; then
                    keep_awake_probe::status "$host_ip" "$host_port" >/dev/null \
                        && relay_ready=true
                elif (exec 3<> "/dev/tcp/${host_ip}/${host_port}") 2>/dev/null; then
                    relay_ready=true
                fi
            fi
            if [ "$relay_ready" = true ]; then
                break
            fi
            sleep 0.02
        done
        if [ "$relay_ready" = false ]; then
            terminate_connection_process_group "$relay_pid" "$host_ip" "$host_port"
            rm -f "$state_file" "${state_file}.tmp" "$relay_log"
            if [ "$host_port" = "$keep_awake_port" ]; then
                echo "Host connection keep-awake readiness failed: daemon did not return an HTTP response through relay ${host_ip}:${host_port}; cleaned up the failed relay and firewall state. Hint: ensure the daemon is running and Windows Firewall permits the selected target." >&2
            else
                echo "Host connection relay ${host_ip}:${host_port} did not become ready; cleaned up the failed relay and firewall state." >&2
            fi
            return 1
        fi
    fi

    if [ "$relay_reused" = true ] && [ "$host_port" = "$keep_awake_port" ] \
        && ! keep_awake_probe::status "$host_ip" "$host_port" >/dev/null; then
        stop_host_connection_host_side "$host_port" || true
        echo "Host connection keep-awake readiness failed: daemon did not return an HTTP response through relay ${host_ip}:${host_port}. Hint: ensure the daemon is running and the Windows firewall permits the selected target." >&2
        return 1
    fi

    if host_connection_ufw_active; then
        desired_subnet="$(host_connection_bridge_subnet)"
        if ! host_connection_cidr_is_valid "$desired_subnet"; then
            terminate_connection_process_group "$relay_pid" "$host_ip" "$host_port"
            echo "Could not determine the devproxy bridge subnet for Host connection ${host_ip}:${host_port}." >&2
            return 1
        fi
        if [ -n "$old_subnet" ] && [ "$old_subnet" != "$desired_subnet" ]; then
            stop_host_connection_host_side "$host_port" || return 1
            start_host_connection_host_side "$host_ip" "$host_port"
            return
        fi
    fi

    if [ -n "$desired_subnet" ]; then
        ufw_output="$(LC_ALL=C sudo ufw allow proto tcp from "$desired_subnet" \
            to "$host_ip" port "$host_port" 2>&1)" || ufw_rc=$?
        if [ "$ufw_rc" -ne 0 ]; then
            terminate_connection_process_group "$relay_pid" "$host_ip" "$host_port"
            echo "Could not create Host connection ufw slot for ${host_ip}:${host_port} from ${desired_subnet}." >&2
            return 1
        fi
        if [ "$old_ufw_owned" = true ] \
            || ! grep -qi 'Skipping adding existing rule' <<< "$ufw_output"; then
            ufw_owned=true
        fi
    fi

    mkdir -p "$HOST_CONNECTION_STATE_DIR"
    state_subnet="$desired_subnet"
    if [ -z "$state_subnet" ] && [ "$old_ufw_owned" = true ]; then
        state_subnet="$old_subnet"
    fi
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$host_ip" "$relay_pid" "$state_subnet" "$ufw_owned" \
        "$relay_target_kind" "$relay_target_address" \
        > "${state_file}.tmp"
    mv "${state_file}.tmp" "$state_file"
}

# Boxes started from an image built before Host connections lack the
# root-owned allow/deny helpers baked into newer images. Inject them from the
# repo copy so a global connection can reach such boxes without a restart —
# the helpers are self-contained (plain iptables against the final OUTPUT
# REJECT rule, present in old firewalls too).
ensure_host_connection_helpers() {
    local source_container="$1" helper

    if docker exec -u root "$source_container" sh -c \
        'test -x /usr/local/bin/start-host-connection-allow \
         && test -x /usr/local/bin/stop-host-connection-allow' 2>/dev/null; then
        return 0
    fi
    for helper in start-host-connection-allow stop-host-connection-allow; do
        docker cp "$BOXA_DIR/scripts/${helper}.sh" \
            "${source_container}:/usr/local/bin/${helper}" || return 1
    done
    docker exec -u root "$source_container" sh -c \
        'chown root:root /usr/local/bin/start-host-connection-allow \
             /usr/local/bin/stop-host-connection-allow \
         && chmod 755 /usr/local/bin/start-host-connection-allow \
             /usr/local/bin/stop-host-connection-allow'
}

start_host_connection() {
    local source_container="$1" host_port="$2" local_port="$3" alias="$4"
    local host_ip

    host_ip="$(resolve_host_connection_ip "$source_container")"
    if [ -z "$host_ip" ]; then
        echo "Could not resolve host.docker.internal inside ${source_container}." >&2
        return 1
    fi

    if ! ensure_host_connection_helpers "$source_container"; then
        echo "Could not provision Host connection helpers in ${source_container} (image predates Host connections?)." >&2
        return 1
    fi
    if ! docker exec -u root "$source_container" \
        /usr/local/bin/start-host-connection-allow "$host_ip" "$host_port"; then
        echo "Could not create the container firewall slot for Host connection ${host_ip}:${host_port} in ${source_container}." >&2
        return 1
    fi
    if ! start_host_connection_host_side "$host_ip" "$host_port"; then
        if ! docker exec -u root "$source_container" \
            /usr/local/bin/stop-host-connection-allow "$host_ip" "$host_port"; then
            echo "Could not roll back the container firewall slot for failed Host connection ${host_ip}:${host_port} in ${source_container}." >&2
        fi
        return 1
    fi
    if ! start_container_connection "$source_container" "$host_ip" "$host_port" \
        "$local_port" "$alias"; then
        echo "Could not start the container-side forward for Host connection ${host_ip}:${host_port} in ${source_container}." >&2
        return 1
    fi
}

stop_container_connection() {
    local source_container="$1" local_port="$2"
    local pid_file="/tmp/boxa-connect-${local_port}.pid"

    # bash -c, not -lc: see start_container_connection (~/.bash_logout + set -e).
    docker exec -u node \
        -e PID_FILE="$pid_file" \
        -e LOCAL_PORT="$local_port" \
        "$source_container" bash -c '
            set -euo pipefail
            if [ -f "$PID_FILE" ]; then
                pid="$(cat "$PID_FILE")"
                if [[ "$pid" =~ ^[0-9]+$ ]]; then
                    comm=""
                    cmdline=""
                    if [ -r "/proc/${pid}/comm" ] && [ -r "/proc/${pid}/cmdline" ]; then
                        comm="$(< "/proc/${pid}/comm")"
                        cmdline="$({ tr "\0" " " < "/proc/${pid}/cmdline"; } 2>/dev/null || true)"
                    fi
                    if [ "$comm" = socat ] \
                        && [[ "$cmdline" == *"TCP-LISTEN:${LOCAL_PORT},bind=127.0.0.1,"* ]]; then
                        if ! kill -TERM -- "-$pid" 2>/dev/null; then
                            if kill -STOP "$pid" 2>/dev/null; then
                                if command -v pkill >/dev/null 2>&1; then
                                    pkill -TERM -P "$pid" 2>/dev/null || true
                                fi
                                kill -TERM "$pid" 2>/dev/null || true
                                kill -CONT "$pid" 2>/dev/null || true
                                for attempt in 1 2 3 4 5 6 7 8 9 10; do
                                    : "$attempt"
                                    kill -0 "$pid" 2>/dev/null || break
                                    sleep 0.01
                                done
                                if kill -0 "$pid" 2>/dev/null; then
                                    kill -KILL "$pid" 2>/dev/null || true
                                fi
                            fi
                        fi
                    elif kill -0 "$pid" 2>/dev/null; then
                        echo "Not stopping container connection PID ${pid}: process identity does not match local port ${LOCAL_PORT}." >&2
                    fi
                fi
                rm -f "$PID_FILE"
            fi
        '
}

stop_host_connection() {
    local source_container="$1" host_port="$2" local_port="$3"
    local host_ip

    host_ip="$(resolve_host_connection_ip "$source_container")"
    if [ -z "$host_ip" ]; then
        echo "Could not resolve host.docker.internal inside ${source_container}." >&2
        return 1
    fi

    if ! ensure_host_connection_helpers "$source_container"; then
        echo "Could not provision Host connection helpers in ${source_container} (image predates Host connections?)." >&2
        return 1
    fi
    if ! docker exec -u root "$source_container" \
        /usr/local/bin/stop-host-connection-allow "$host_ip" "$host_port"; then
        echo "Could not remove the container firewall slot for Host connection ${host_ip}:${host_port} in ${source_container}." >&2
        return 1
    fi
    if ! stop_container_connection "$source_container" "$local_port"; then
        echo "Could not stop the container-side forward for Host connection port ${local_port} in ${source_container}." >&2
        return 1
    fi
}

remove_host_connection() {
    local source_project="$1" source_container="$2" all_connections="$3" target_port="$4"
    local config_file connection_description connection_row connection_local_port
    local running_container tmp global_stop_failed

    if [ "$all_connections" = true ]; then
        config_file="$(global_connection_config_file)"
        connection_description="all boxes"
    else
        config_file="$(connection_config_file "$source_project")"
        connection_description="$source_container"
    fi
    if [ ! -f "$config_file" ]; then
        echo "No Host connection for ${connection_description} on port ${target_port}." >&2
        return 1
    fi
    connection_row="$(awk -F '\t' -v p="$target_port" '$2 == "host" && $3 == p { print; exit }' "$config_file")"
    if [ -z "$connection_row" ]; then
        echo "No Host connection for ${connection_description} on port ${target_port}." >&2
        return 1
    fi
    IFS=$'\t' read -r _alias _target _port connection_local_port <<< "$connection_row"

    if [ "$all_connections" = true ]; then
        # One broken box must not strand the slots in every healthy box:
        # clean what we can, keep the record and host relay for a retry.
        global_stop_failed=false
        while IFS= read -r running_container; do
            [ -n "$running_container" ] || continue
            if ! stop_host_connection "$running_container" "$target_port" "$connection_local_port"; then
                echo "Failed to remove global Host connection in ${running_container}." >&2
                global_stop_failed=true
            fi
        done < <(list_boxa_container_names)
        if [ "$global_stop_failed" = true ]; then
            echo "Global Host connection on port ${target_port} kept persisted; fix the reported boxes and re-run the removal." >&2
            return 1
        fi
    elif docker ps --filter "name=^${source_container}$" --format '{{.Names}}' | grep -qx "$source_container"; then
        stop_host_connection "$source_container" "$target_port" "$connection_local_port" || return 1
    fi

    if ! host_connection_target_has_other_record "$target_port"; then
        stop_host_connection_host_side "$target_port" || return 1
    fi

    tmp="${config_file}.tmp"
    awk -F '\t' -v p="$target_port" '!($2 == "host" && $3 == p)' "$config_file" > "$tmp"
    mv "$tmp" "$config_file"
    if [ "$all_connections" = true ]; then
        echo "Removed global Host connection: all boxes -> host:${target_port}"
    else
        echo "Removed Host connection: ${source_container} -> host:${target_port}"
    fi
}

sweep_host_connections() {
    local config_file source_project source_container target_port
    local global_config_file all_connections
    local -a target_ports

    [ -d "$CONNECT_CONFIG_DIR" ] || return 0
    global_config_file="$(global_connection_config_file)"
    for config_file in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$config_file" ] || continue
        if [ "$config_file" = "$global_config_file" ]; then
            source_project=""
            source_container=""
            all_connections=true
        else
            source_project="$(basename "$config_file" .tsv)"
            source_container="${BRAND_OBJECT_PREFIX}-${source_project}"
            all_connections=false
        fi
        mapfile -t target_ports < <(
            awk -F '\t' '$1 !~ /^#/ && $2 == "host" { print $3 }' "$config_file"
        )
        for target_port in "${target_ports[@]}"; do
            remove_host_connection "$source_project" "$source_container" \
                "$all_connections" "$target_port"
        done
    done
}

start_boxa_connections() {
    local container="$1"
    local source_project="${container#boxa-}"
    local config_file global_config_file replay_file start_connection_fn
    local -a start_connection_args repair_command repair_scope
    config_file="$(connection_config_file "$source_project")"
    global_config_file="$(global_connection_config_file)"

    for replay_file in "$global_config_file" "$config_file"; do
        [ -f "$replay_file" ] || continue
        if [ "$replay_file" = "$global_config_file" ]; then
            repair_scope=(--all)
        else
            repair_scope=(--from "$source_project")
        fi
        while IFS=$'\t' read -r alias target_container target_port local_port; do
            [ -n "${alias:-}" ] || continue
            case "$alias" in \#*) continue ;; esac
            if [ "$target_container" = host ]; then
                start_connection_args=("$container" "$target_port" "$local_port" "$alias")
                start_connection_fn=start_host_connection
            else
                start_connection_args=("$container" "$target_container" "$target_port" "$local_port" "$alias")
                start_connection_fn=start_container_connection
            fi
            if "$start_connection_fn" "${start_connection_args[@]}"; then
                echo "Connection: ${alias} 10.0.2.2:${local_port} → ${target_container}:${target_port}"
            else
                if [ "$target_container" = host ]; then
                    repair_command=(boxa connect host "$target_port" "$local_port" --name "$alias")
                else
                    repair_command=(boxa connect "${target_container#boxa-}" "$target_port" "$local_port")
                fi
                repair_command+=("${repair_scope[@]}")
                printf 'WARNING: persisted connection %s for %s failed to start (%s:%s via 10.0.2.2:%s). Repair with: ' \
                    "$alias" "$container" "$target_container" "$target_port" "$local_port" >&2
                printf '%q ' "${repair_command[@]}" >&2
                printf '\n' >&2
            fi
        done < "$replay_file"
    done
    return 0
}

list_boxa_container_names() {
    docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers
}

# Probe LISTENING TCP ports inside a running container by reading
# /proc/net/tcp[6] directly — no binary inside the container is required.
# Prints ports newline-separated and sorted unique on stdout.
#
# Exit code is the signal to the caller:
#   0  probe succeeded (output may be empty = genuinely no listeners)
#   != probe failed   (docker exec hung/erroreded, container gone, no perms)
#
# Distinguishing the two matters so the `ports` command can hide routes only
# when the probe affirmatively found nothing, and fall back to "show all
# routes" if the probe itself was unreliable. Uses GNU `timeout` when
# available; macOS default install lacks it, so on those hosts the call
# runs unguarded — `docker exec` on a healthy container returns promptly,
# and a true hang there is a separate problem worth surfacing anyway.
list_listening_ports_in_container() {
    local container="$1" raw rc=0
    if command -v timeout >/dev/null 2>&1; then
        raw=$(timeout 3 docker exec "$container" sh -c 'cat /proc/net/tcp /proc/net/tcp6 2>/dev/null') || rc=$?
    else
        raw=$(docker exec "$container" sh -c 'cat /proc/net/tcp /proc/net/tcp6 2>/dev/null') || rc=$?
    fi
    [ "$rc" -ne 0 ] && return "$rc"
    printf '%s\n' "$raw" \
        | awk 'BEGIN { for (i = 0; i < 256; i++) hex[sprintf("%02X", i)] = i }
               $4 == "0A" {
                 n = split($2, parts, ":")
                 h = parts[n]
                 port = hex[substr(h, 1, 2)] * 256 + hex[substr(h, 3, 2)]
                 print port
               }' \
        | sort -un
}

# Print the local ports whose boxa-managed forward PID is still alive. This is
# paired with the listener probe by `boxa connections`, so an unrelated process
# that steals a persisted port is reported as down rather than as our forward.
list_running_connection_ports_in_container() {
    local container="$1"
    docker exec -u node "$container" bash -lc '
        for pid_file in /tmp/boxa-connect-*.pid; do
            [ -f "$pid_file" ] || continue
            pid="$(cat "$pid_file")"
            [[ "$pid" =~ ^[0-9]+$ ]] || continue
            kill -0 "$pid" 2>/dev/null || continue
            port="${pid_file#/tmp/boxa-connect-}"
            printf "%s\n" "${port%.pid}"
        done
    ' | sort -un
}

discover_published_tcp_services() {
    local target_container="$1"
    local target_project="${target_container#boxa-}"
    local rows
    rows=$(docker exec -u node "$target_container" bash -lc \
        'docker ps --format "{{.Names}}\t{{.Ports}}"' 2>/dev/null || true)
    [ -n "$rows" ] || return 0

    while IFS=$'\t' read -r inner_name ports; do
        [ -n "${inner_name:-}" ] || continue
        [ -n "${ports:-}" ] || continue
        IFS=',' read -ra entries <<< "$ports"
        local entry
        for entry in "${entries[@]}"; do
            entry="${entry#"${entry%%[![:space:]]*}"}"
            entry="${entry%"${entry##*[![:space:]]}"}"
            [[ "$entry" == *"->"*"/tcp"* ]] || continue

            local left right host_port private_port
            left="${entry%%->*}"
            right="${entry#*->}"
            right="${right%%/*}"
            host_port="${left##*:}"
            private_port="$right"
            [[ "$host_port" =~ ^[0-9]+$ ]] || continue
            [[ "$private_port" =~ ^[0-9]+$ ]] || continue

            printf '%s\t%s\t%s\t%s\t%s\n' \
                "$target_project" "$target_container" "$inner_name" "$host_port" "$private_port"
        done
    done <<< "$rows"
}

upsert_connection_record() {
    local source_project="$1" alias="$2" target_container="$3" target_port="$4" local_port="$5"
    local config_file tmp
    config_file="$(connection_config_file "$source_project")"
    mkdir -p "$CONNECT_CONFIG_DIR"
    touch "$config_file"

    if connection_record_local_port_conflicts "$config_file" "$target_container" \
        "$target_port" "$local_port"; then
        echo "Local port ${local_port} is already used by another persisted connection." >&2
        return 1
    fi

    tmp="${config_file}.tmp"
    awk -F '\t' -v t="$target_container" -v p="$target_port" \
        'BEGIN { OFS = FS } !($2 == t && $3 == p)' "$config_file" > "$tmp"
    printf '%s\t%s\t%s\t%s\n' "$alias" "$target_container" "$target_port" "$local_port" >> "$tmp"
    mv "$tmp" "$config_file"
}

upsert_global_connection_record() {
    local alias="$1" target_container="$2" target_port="$3" local_port="$4"
    local config_file tmp
    config_file="$(global_connection_config_file)"
    mkdir -p "$CONNECT_CONFIG_DIR"
    touch "$config_file"

    if connection_record_local_port_conflicts "$config_file" "$target_container" \
        "$target_port" "$local_port"; then
        echo "Local port ${local_port} is already used by another persisted connection." >&2
        return 1
    fi

    tmp="${config_file}.tmp"
    awk -F '\t' -v t="$target_container" -v p="$target_port" \
        'BEGIN { OFS = FS } !($2 == t && $3 == p)' "$config_file" > "$tmp"
    printf '%s\t%s\t%s\t%s\n' "$alias" "$target_container" "$target_port" "$local_port" >> "$tmp"
    mv "$tmp" "$config_file"
}

connection_record_local_port_conflicts() {
    local config_file="$1" target_container="$2" target_port="$3" local_port="$4"

    awk -F '\t' -v t="$target_container" -v p="$target_port" -v lp="$local_port" \
        '$4 == lp && !($2 == t && $3 == p) { found=1 } END { exit found ? 0 : 1 }' \
        "$config_file"
}

# --- Steps of `boxa stop` ----------------------------------------------------
# Nothing is done to a Container whose identity is not verified, nothing is
# removed without a verified end, nothing is deleted without a confirmed
# removal, and no success is reported for an action that is not confirmed
# (ADR 0035, second amendment). What a step inside the Container did counts only
# with its own single acknowledgement (third and fourth amendment).
#
# A target is one record, made by pin_stop_targets from the first listing and
# before any wait for a person:
#
#   <outcome>|<name>|<full ID>|<start time>|<stop timeout in seconds>|<state>|<why>
#
# The stop timeout is `unlimited` for a Container that has ended and would have
# none. It is only removed, so nothing makes a time limit from this word. The
# last two fields are only for BOXA_STOP_LEFT_ALONE: the state that Docker gave,
# and why the Container is no target.
#
# _boxa::stop_load_target reads it into stop_outcome, stop_name, stop_id,
# stop_started, stop_timeout, stop_state and stop_why. The caller declares these,
# and also:
#   stop_clean    true when the data of the Project is deleted too
#   stop_failed   true when the command must end with 1
#   stop_stalled  true when a target waits for its recovery
#
# A step has its own limits from lib/deadline.sh, asks for the identity again
# before it changes something, and addresses the full ID. It returns 0 or one
# of the values below, which no command in it returns by accident. Except for
# the first value the step has already said why. _boxa::stop_settle decides
# what each of them means for the next step.
BOXA_STOP_FAILED=71      # a confirmed failure that the stop goes on after
BOXA_STOP_UNKNOWN=72     # no answer in time: neither failed nor "did not happen"
BOXA_STOP_CHANGED=73     # replaced or started again meanwhile
BOXA_STOP_GONE=74        # verified: there is no such Container any more
BOXA_STOP_UNVERIFIED=75  # an error or unusable data instead of an identity
BOXA_STOP_REFUSED=76     # Docker did not stop or did not remove the Container
BOXA_STOP_NO_GRACE=77    # no known limit for the inner cleanup
BOXA_STOP_DATA_LEFT=78   # removed, but not all of its data was deleted
BOXA_STOP_NO_HELPER=80   # no helper could run, so nothing was cleaned up inside
BOXA_STOP_LEFT_ALONE=81  # a name of no Project and no proof that Boxa made it
BOXA_STOP_STALLED=82     # the preparation cannot finish, the recovery goes on with it
# Between run_inner_shutdown and prepare_container_for_stop only: the client of a
# step ended without the acknowledgement from inside the Container.
BOXA_STOP_NO_RESULT=79

# What the last _boxa::stop_inspect saw.
_BOXA_STOP_SEEN_ID='' _BOXA_STOP_SEEN_STARTED=''
_BOXA_STOP_SEEN_STATUS='' _BOXA_STOP_SEEN_TIMEOUT=''

_boxa::stop_load_target() {
    IFS='|' read -r stop_outcome stop_name stop_id stop_started stop_timeout \
        stop_state stop_why <<< "$1"
}

_boxa::stop_target_record() {
    printf '%s|%s|%s|%s|%s|%s|%s\n' "$stop_outcome" "$stop_name" "$stop_id" \
        "$stop_started" "$stop_timeout" "$stop_state" "$stop_why"
}

# The one decision after a step, for a single target and for a batch. The
# target goes on only while stop_outcome is 0. A status that is none of ours,
# for example of a worker that was killed, proves nothing and stops it too.
# Usage: _boxa::stop_settle <status of the step>
_boxa::stop_settle() {
    case "$1" in
        0) ;;
        "$BOXA_STOP_FAILED") stop_failed=true ;;
        # Neither an end nor a failure yet, lib/stop-recovery.sh decides.
        "$BOXA_STOP_STALLED") stop_outcome="$1" stop_stalled=true ;;
        "$BOXA_STOP_GONE")
            # One that somebody else removed is stopped too, but its data stays.
            stop_outcome="$1"
            [ "$stop_clean" != true ] || stop_failed=true
            ;;
        "$BOXA_STOP_LEFT_ALONE")
            stop_outcome="$1"
            _boxa::stop_left_ended || stop_failed=true
            ;;
        "$BOXA_STOP_UNKNOWN"|"$BOXA_STOP_CHANGED"|"$BOXA_STOP_UNVERIFIED"|"$BOXA_STOP_REFUSED"|"$BOXA_STOP_NO_GRACE"|"$BOXA_STOP_NO_HELPER"|"$BOXA_STOP_DATA_LEFT")
            stop_outcome="$1" stop_failed=true
            ;;
        *)
            stop_outcome="$BOXA_STOP_UNKNOWN" stop_failed=true
            _boxa::stop_note UNKNOWN "A step of the stop of $stop_name ended without a result." \
                "Nothing more was done for it."
            ;;
    esac
}

# Run a step in this shell, unless the target has stopped going on.
# Usage: _boxa::stop_phase <step> [args...]
_boxa::stop_phase() {
    local rc=0
    [ "$stop_outcome" -eq 0 ] || return 0
    "$@" || rc=$?
    _boxa::stop_settle "$rc"
}

# --- The report for T3 Lab ---
# A verified stop (ADR 0035, seventh amendment) tells its caller the course and
# the result apart from all other output. Only fixed words, numbers and the ID
# that the caller itself gave go there:
#
#   boxa-stop 1 <full ID> step <check|prepare|inner|outer|remove>
#   boxa-stop 1 <full ID> long <longest time in s> <grace of the Inner containers in s>
#   boxa-stop 1 <full ID> browser <processes|display-grant|firewall-rule|files|files-unknown|unknown>
#                                              left of its Agent-browser session, one line for each
#   boxa-stop 1 <full ID> stalled <reason> <number> <rest in s> <nonce>
#                                              only when asked for, see _boxa::stop_stalled
#   boxa-stop 1 <full ID> result <word>        the last line, exactly once
#                                              A step of the recovery for T3 Lab
#                                              has other lines, see lib/stop-recovery.sh
#   boxa-stop 1 shared <ok|unclear>            only for `stop --shared-if-idle`
#
# Without a report descriptor this does nothing. A caller that is gone must not
# end the stop, so a broken pipe is ignored.
_boxa::stop_report() {
    [ -n "$_BOXA_BOUNDED_REPORT_FD" ] || return 0
    ( trap '' PIPE; printf 'boxa-stop 1 %s\n' "$*" >&"$_BOXA_BOUNDED_REPORT_FD" ) 2>/dev/null || true
}

# The caller declares stop_outcome and stop_failed.
_boxa::stop_report_result() {
    local word=unknown
    case "$stop_outcome" in
        0) if [ "$stop_failed" = true ]; then word="stopped-errors"; else word=stopped; fi ;;
        "$BOXA_STOP_CHANGED") word=changed ;;
        "$BOXA_STOP_GONE") word=gone ;;
        "$BOXA_STOP_UNVERIFIED") word=unverified ;;
        "$BOXA_STOP_REFUSED") word=refused ;;
        "$BOXA_STOP_NO_GRACE") word=no-grace ;;
        "$BOXA_STOP_NO_HELPER") word=no-helper ;;
    esac
    _boxa::stop_report "$stop_id" result "$word"
}

# Ask this after a wait and before a success is reported or something new is
# started that is no bounded call. It cannot take back an action that already
# started: that one may have finished, but nobody waits for its report any more.
# Usage: _boxa::stop_owner_runs <what the command worked on>
_boxa::stop_owner_runs() {
    ! _boxa::main_runs || return 0
    echo "The boxa process was ended meanwhile. The work on $1 ends here without a final result." >&2
    echo "  What had already started may have finished. Check: docker ps -a --filter 'name=^boxa-'" >&2
    return 1
}

# Print how to stop $stop_name again. `boxa stop <name>` makes a name of a
# Project from what it gets, so it never stops the Container with a legacy
# name. The list of `boxa stop` has the exact names.
_boxa::stop_again() {
    if boxa::is_project_name "${stop_name#boxa-}"; then
        printf 'boxa stop %s' "${stop_name#boxa-}"
    else
        printf 'boxa stop, and choose %s' "$stop_name"
    fi
}

# Print how to finish the cleanup of the Agent-browser session of <Container>. The
# broker takes the exact name, `boxa agent-browser stop` converts one too.
_boxa::stop_browser_again() {
    if boxa::is_project_name "${1#boxa-}"; then
        printf 'boxa agent-browser stop %s' "${1#boxa-}"
    else
        printf '%q stop %s' "$BOXA_DIR/scripts/agent-browser-broker.sh" "$1"
    fi
}

# Say why nothing more is done to the target, how to check it and how to go on.
# Usage: _boxa::stop_note <label> <reason> <what was not done> [check command]
_boxa::stop_note() {
    local text project="${stop_name#boxa-}" check="${4:-}"
    [ -n "$check" ] || check="docker inspect -f '{{.State.Status}}' $stop_id"
    text="$1: $2"$'\n'"  $3"
    if [ "$stop_clean" = true ]; then
        text+=" No data of the Project $project was deleted."
    fi
    text+=$'\n'"  Check: $check"
    text+=$'\n'"  Then run again: $(_boxa::stop_again)"
    if [ "$stop_clean" = true ]; then
        text+=" --clean"$'\n'"  Without a Container: boxa remove $project (deletes its forge and SSH settings too)"
    fi
    printf '%s\n' "$text" >&2
}

# Usage: _boxa::stop_note_unverified <what was not done>
_boxa::stop_note_unverified() {
    _boxa::stop_note UNVERIFIED \
        "Docker answered with an error or with unusable data, so $stop_name could not be verified." "$1"
}

_boxa::stop_note_changed() {
    local text project="${stop_name#boxa-}"
    if [ "$_BOXA_STOP_SEEN_ID" = "$stop_id" ]; then
        text="ERROR: $stop_name was started again meanwhile. It was left alone."
    else
        text="ERROR: $stop_name was replaced by another Container meanwhile. The other Container was left alone."
    fi
    [ "$stop_clean" != true ] || text+=" No data of the Project $project was deleted."
    printf '%s\n  To stop what runs there now: %s\n' "$text" "$(_boxa::stop_again)" >&2
}

_boxa::stop_note_gone() {
    local text project="${stop_name#boxa-}"
    text="Note: Container $stop_name is already gone, nothing more was done for it."
    if [ "$stop_clean" = true ]; then
        text+=$'\n'"  No data of the Project $project was deleted. To delete it: boxa remove $project"
        text+=$'\n'"  (deletes its forge and SSH settings too)"
    fi
    printf '%s\n' "$text" >&2
}

# True when the Container that is left alone had already ended.
_boxa::stop_left_ended() {
    case "$stop_state" in exited|created|dead) return 0 ;; esac
    return 1
}

# Name a Container that is no target: its exact name and state, why, and what a
# person can do. Its name has only the characters that _boxa::stop_list lets pass.
_boxa::stop_note_left_alone() {
    local project="${stop_name#boxa-}" other next="stop it yourself: docker stop"
    if _boxa::stop_left_ended; then
        next="remove it yourself: docker rm"
        printf 'NOTE: %s has already ended, its state is %s. It was left alone: %s.\n' \
            "$stop_name" "$stop_state" "$stop_why" >&2
    else
        printf 'LEFT ALONE: %s, its state is %s. Nothing of it was stopped: %s.\n' \
            "$stop_name" "$stop_state" "$stop_why" >&2
    fi
    printf '  Check: docker inspect %s\n  If you know that it can go, %s %s\n' \
        "$stop_id" "$next" "$stop_id" >&2
    other="$(boxa::sanitize "$project")"
    [ -z "$other" ] \
        || echo "  Do not use its name: for boxa stop, $project means the Project $other, which is another Container." >&2
}

# Say why a target is left alone from the start: stop_outcome is the one that
# pin_stop_targets read, before anything was done.
_boxa::stop_note_pinned() {
    case "$stop_outcome" in
        "$BOXA_STOP_UNKNOWN")
            if [ "$stop_clean" = true ]; then
                echo "Docker did not answer in time about $stop_name. Nothing of it was stopped or deleted." >&2
            else
                echo "Docker did not answer in time about $stop_name. Nothing of it was stopped." >&2
            fi
            echo "  Check: docker inspect -f '{{.State.Status}}' $stop_id" >&2
            ;;
        "$BOXA_STOP_NO_GRACE")
            _boxa::stop_note ERROR \
                "$stop_name has an unlimited stop timeout, so no finite time limit is known for its stop. Only after it has ended can boxa stop remove it." \
                "Nothing of it was stopped."
            ;;
        "$BOXA_STOP_LEFT_ALONE") _boxa::stop_note_left_alone ;;
        "$BOXA_STOP_CHANGED") _boxa::stop_note_changed ;;
        "$BOXA_STOP_GONE") _boxa::stop_note_gone ;;
        *) _boxa::stop_note_unverified "Nothing of it was stopped." ;;
    esac
}

# List Containers, also ended ones, as rows `<name><TAB><full ID>` in
# _BOXA_STOP_ROWS. Returns 0 only for a successful and well-formed answer, also
# an empty one. A row that Docker cannot give, a name that was not asked for, or a
# name or an ID that comes twice makes the whole answer unusable. A name that Boxa
# does not give to a Project does not: it concerns only its own row, see
# pin_stop_targets. Everything that is no such answer is BOXA_STOP_UNKNOWN or
# BOXA_STOP_UNVERIFIED, so no caller can take it for "there is none".
# Usage: _boxa::stop_list <filter> <regex of the expected names>
_boxa::stop_list() {
    local out row name id rc=0 valid=$'^[a-zA-Z0-9][a-zA-Z0-9_.-]*\t[0-9a-f]{64}$'
    local -A seen=()
    _BOXA_STOP_ROWS=()
    out="$(docker ps -a --no-trunc --filter "$1" --format '{{.Names}}\t{{.ID}}')" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        return "$BOXA_STOP_UNKNOWN"
    elif [ "$rc" -ne 0 ]; then
        return "$BOXA_STOP_UNVERIFIED"
    fi
    [ -n "$out" ] || return 0
    mapfile -t _BOXA_STOP_ROWS <<< "$out"
    for row in "${_BOXA_STOP_ROWS[@]}"; do
        [[ "$row" =~ $valid ]] || return "$BOXA_STOP_UNVERIFIED"
        name="${row%%$'\t'*}" id="${row#*$'\t'}"
        if [[ ! "$name" =~ $2 ]] || [ -n "${seen[$name]:-}${seen[$id]:-}" ]; then
            return "$BOXA_STOP_UNVERIFIED"
        fi
        seen[$name]=1 seen[$id]=1
    done
}

# Returns 0 only when it is proven that no Container has the name $stop_name.
_boxa::stop_name_free() {
    local exact="^${stop_name//./\\.}\$"
    _boxa::stop_list "name=$exact" "$exact" 2>/dev/null || return "$?"
    [ "${#_BOXA_STOP_ROWS[@]}" -eq 0 ] || return "$BOXA_STOP_CHANGED"
}

# Is the target gone? Two empty lists prove it: nothing has its ID and nothing
# has its name. Returns BOXA_STOP_GONE then, _CHANGED when another Container
# has the name, and _UNVERIFIED also for an ID that is still listed.
_boxa::stop_absent() {
    _BOXA_STOP_SEEN_ID=''
    _boxa::stop_list "id=$stop_id" . 2>/dev/null || return "$?"
    [ "${#_BOXA_STOP_ROWS[@]}" -eq 0 ] || return "$BOXA_STOP_UNVERIFIED"
    _boxa::stop_name_free || return "$?"
    return "$BOXA_STOP_GONE"
}

# True for an RFC 3339 time as Docker writes it. A Container that was never
# started has 0001-01-01T00:00:00Z.
_boxa::stop_valid_time() {
    local month day days=31
    local valid='^([0-9]{4})-(0[1-9]|1[0-2])-([0-9]{2})T([01][0-9]|2[0-3])(:[0-5][0-9]){2}(\.[0-9]+)?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$'
    [[ "$1" =~ $valid ]] || return 1
    local year=$((10#${BASH_REMATCH[1]}))
    month="${BASH_REMATCH[2]}" day=$((10#${BASH_REMATCH[3]}))
    case "$month" in
        04|06|09|11) days=30 ;;
        02)
            days=28
            if ((year % 4 == 0 && (year % 100 != 0 || year % 400 == 0))); then days=29; fi
            ;;
    esac
    [ "$day" -ge 1 ] && [ "$day" -le "$days" ]
}

# Ask Docker about the target by its name or by its full ID. Sets
# _BOXA_STOP_SEEN_ID, _STARTED, _STATUS and _TIMEOUT and returns 0, or
# BOXA_STOP_UNKNOWN, _CHANGED, _GONE or _UNVERIFIED. The timeout is a number of
# seconds or `unlimited`.
#
# `index` is needed for the timeout: Docker leaves the key out when it is not
# set, and `.Config.StopTimeout` is an error then. `json` makes it `null`.
# Usage: _boxa::stop_inspect <$stop_name or $stop_id>
_boxa::stop_inspect() {
    local out rc=0 id name started status timeout
    local valid='^[0-9a-f]{64} /[^ |]+ [^ ]+ (created|running|paused|restarting|removing|exited|dead) [^ ]+$'
    _BOXA_STOP_SEEN_ID='' _BOXA_STOP_SEEN_STARTED=''
    _BOXA_STOP_SEEN_STATUS='' _BOXA_STOP_SEEN_TIMEOUT=''
    out="$(docker inspect --type container \
        -f '{{.Id}} {{.Name}} {{.State.StartedAt}} {{.State.Status}} {{json (index .Config "StopTimeout")}}' \
        "$1" 2>/dev/null)" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        return "$BOXA_STOP_UNKNOWN"
    elif [ "$rc" -ne 0 ]; then
        _boxa::stop_absent
        return "$?"
    fi
    [[ "$out" != *$'\n'* && "$out" =~ $valid ]] || return "$BOXA_STOP_UNVERIFIED"
    read -r id name started status timeout <<< "$out"
    _boxa::stop_valid_time "$started" || return "$BOXA_STOP_UNVERIFIED"
    if [ "$timeout" = null ]; then
        # Docker's own default for a Container without a stop timeout.
        timeout=10
    elif [[ "$timeout" =~ ^-[1-9][0-9]*$ ]]; then
        timeout=unlimited
    elif [[ ! "$timeout" =~ ^(0|[1-9][0-9]{0,8})$ ]]; then
        return "$BOXA_STOP_UNVERIFIED"
    fi
    [ "$1" = "$stop_name" ] || [ "$1" = "$id" ] || return "$BOXA_STOP_UNVERIFIED"
    [ "$name" = "/$stop_name" ] || return "$BOXA_STOP_CHANGED"
    _BOXA_STOP_SEEN_ID="$id" _BOXA_STOP_SEEN_STARTED="$started"
    _BOXA_STOP_SEEN_STATUS="$status" _BOXA_STOP_SEEN_TIMEOUT="$timeout"
}

# A name that Boxa does not give to a Project, like boxa-a_b, says nothing about
# who made the Container, and the Project of the sanitized name is another one. So
# such a Container is a target only when it has all marks that `docker run` below
# gives to a Boxa, each one with exactly this name: the hostname, the one Project
# name, the one Project path with a directory of that name, mounted at itself, and
# the volume of the inner Docker. That is the proof of the emergency stop
# (_boxa::stop_force_read), and it must be about the ID and the start time that
# _boxa::stop_inspect just read. Returns 1 with stop_why when anything is missing.
# The marks cannot change in an existing Container, so they are read only once.
_boxa::stop_prove_legacy() {
    local answer='' rc=0 force_reason='' force_look=''
    local force_id='' force_started='' force_state='' force_path='' force_alias=''
    local force_container="$stop_name" force_project="${stop_name#boxa-}"
    stop_why="Boxa does not give such a name to a Project"
    if [ "$CLEAN_VOLUMES" = true ]; then
        stop_why+=", and --clean finds the data by that name"
        return 1
    fi
    stop_why+=", and nothing proves that it is a Boxa"
    [ -n "$force_project" ] || return 1
    answer="$(docker inspect --type container -f "$_BOXA_STOP_FORCE_TEMPLATE" "$stop_id" 2>/dev/null)" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        force_reason="Docker did not answer in time about its marks"
    elif [ "$rc" -ne 0 ]; then
        force_reason="Docker answered with an error about its marks"
    elif _boxa::stop_force_read "$answer" exact \
        && { [ -z "$force_alias" ] || _boxa::stop_force_prove_alias; }; then
        if [ "$force_id" = "$stop_id" ] && [ "$force_started" = "$_BOXA_STOP_SEEN_STARTED" ]; then
            stop_why=''
            return 0
        fi
        force_reason="it was started again meanwhile"
    fi
    stop_why+=", because $force_reason"
    return 1
}

# True when the last _boxa::stop_inspect saw the same run of the same Container.
_boxa::stop_seen_same_run() {
    [ "$_BOXA_STOP_SEEN_ID" = "$stop_id" ] \
        && [ "$_BOXA_STOP_SEEN_STARTED" = "$stop_started" ]
}

# True when the last _boxa::stop_inspect saw an ended Container. Paused and
# restarting are not ended: what is inside is only frozen, or it comes back.
_boxa::stop_seen_ended() {
    case "$_BOXA_STOP_SEEN_STATUS" in exited|created|dead) return 0 ;; esac
    return 1
}

# Before anything that changes something: is $stop_name still the same run of
# the same Container? Only a valid answer lets the step go on. Docker has no
# "stop this ID if it still has this name", so a short time between this check
# and the action stays, see docs/docker-in-docker.md.
# Usage: _boxa::stop_recheck <what is not done otherwise>
_boxa::stop_recheck() {
    local rc=0
    _boxa::stop_inspect "$stop_name" || rc=$?
    if [ "$rc" -eq 0 ] && ! _boxa::stop_seen_same_run; then
        rc="$BOXA_STOP_CHANGED"
    fi
    case "$rc" in
        0) ;;
        "$BOXA_STOP_UNKNOWN")
            _boxa::stop_note UNKNOWN \
                "Docker did not answer in time whether $stop_name is still the same Container." "$1"
            ;;
        "$BOXA_STOP_CHANGED") _boxa::stop_note_changed ;;
        "$BOXA_STOP_GONE") _boxa::stop_note_gone ;;
        *) _boxa::stop_note_unverified "$1" ;;
    esac
    return "$rc"
}

# Run a command and hold its errors back in _BOXA_STOP_ERRORS. Its stdout stays
# live. Its status goes into _BOXA_STOP_RC, which is empty when it got lost. The
# status follows the errors, so nothing waits for a client that outlives its
# KILL.
_boxa::stop_hold_errors() {
    local fd rc
    _BOXA_STOP_ERRORS='' _BOXA_STOP_RC=''
    {
        exec {fd}< <(
            rc=0
            "$@" 2>&1 1>&3 || rc=$?
            printf '\0%s\n' "$rc"
        )
    } 3>&1
    IFS= read -r -d '' -u "$fd" _BOXA_STOP_ERRORS || true
    read -r -u "$fd" _BOXA_STOP_RC || true
    exec {fd}<&-
    [[ "$_BOXA_STOP_RC" =~ ^[0-9]+$ ]] || _BOXA_STOP_RC=''
    while [[ "$_BOXA_STOP_ERRORS" == *$'\n' ]]; do
        _BOXA_STOP_ERRORS="${_BOXA_STOP_ERRORS%$'\n'}"
    done
}

# Say so when this stop can outlast the longest known caller. Every later step
# counts with its full limit, for this target alone.
# Usage: _boxa::stop_note_long_grace <limit of the inner cleanup in ms> <grace in s>
_boxa::stop_note_long_grace() {
    local cleanup_ms="$1" grace="$2" worst_ms outer_ms=0 steps=8 queries=12 shared=2
    # A verified stop leaves Traefik and DNS to its caller.
    if [ "$STOP_VERIFIED" = true ]; then steps=4 queries=6 shared=0; fi
    # One without a finite timeout goes on only when it has ended, and then
    # there is no outer stop.
    [ "$stop_timeout" = unlimited ] \
        || outer_ms=$((stop_timeout * 1000 + BOXA_STOP_OUTER_MARGIN_MS))
    _boxa::deadline_sample
    # Queries: up to six for the identity, as only the last check can need two
    # lists more, and six for Traefik and DNS with a reserve. Steps are the calls
    # that have a limit of their own.
    worst_ms=$((_BOXA_DEADLINE_ELAPSED_MS + cleanup_ms \
        + outer_ms + BOXA_STOP_OOM_LIMIT_MS \
        + (1 + shared) * BOXA_DOCKER_REMOVE_LIMIT_MS + shared * BOXA_STOP_INFRA_LIMIT_MS))
    if [ "$stop_clean" = true ]; then
        # Two lists for the proof of the removal, one of the volumes, and the
        # name before every volume and before the files.
        queries=$((queries + 4 + ${#BOXA_PROJECT_VOLUME_SUFFIXES[@]}))
        steps=$((steps + ${#BOXA_PROJECT_VOLUME_SUFFIXES[@]}))
        worst_ms=$((worst_ms + ${#BOXA_PROJECT_VOLUME_SUFFIXES[@]} * BOXA_DOCKER_REMOVE_LIMIT_MS))
    fi
    worst_ms=$((worst_ms + queries * BOXA_DOCKER_QUERY_LIMIT_MS \
        + (queries + steps) * BOXA_BOUNDED_GRACE_MS))
    [ "$worst_ms" -gt "$BOXA_STOP_CALLER_WAIT_MS" ] || return 0
    printf 'NOTE: stopping %s can take up to %s s. The configured stop grace of its Inner containers alone is %s s. T3 Lab waits %s s for boxa stop. Nothing is cut short.\n' \
        "$stop_name" "$(((worst_ms + 999) / 1000))" "$grace" \
        "$((BOXA_STOP_CALLER_WAIT_MS / 1000))" >&2
    _boxa::stop_report "$stop_id" long "$(((worst_ms + 999) / 1000))" "$grace"
}

# --- Steps that run inside the Container -------------------------------------
# The exit status of `docker exec` does not say whether the process inside ended
# or only its client, so a step inside acknowledges its own end. Its script comes
# from here and works with an image of any age. As its last act it writes one
# line to stderr, which is held back here, and never reaches the user:
#
#   boxa-stop-ack <nonce of this stop> <step> <result> end
#
# Only that complete line counts, and only when it is the only one, whatever the
# status of the client. Without it the result is not known and the step may still
# run inside. The statuses 123 and 124 are the exception: lib/deadline.sh uses
# them for a call without an answer, so they stay one also after such a line.
# shellcheck disable=SC2016 # Expanded by the bash in the Container.
_BOXA_STOP_ACK_SCRIPT='nonce="$1" step="$2"; shift 2; ack() { printf "\nboxa-stop-ack %s %s %s end\n" "$nonce" "$step" "$1" >&2; }; '

# Take every acknowledgement out of _BOXA_STOP_ERRORS, also an incomplete one,
# and set _BOXA_STOP_ACK to its result. A second one, whatever it says, or one
# that is not complete and valid leaves _BOXA_STOP_ACK empty, and so do errors
# that were cut short, because their end could have another one.
# Usage: _boxa::stop_take_ack <step> <regex of the results>
_boxa::stop_take_ack() {
    # The helper can write bytes that are no text in the locale of the host.
    local LC_ALL=C last="${_BOXA_STOP_ERRORS##*$'\n'}" line text='' found=0 mark=boxa-stop-ack
    local valid="^$mark $inner_nonce $1 ($2) end\$"
    _BOXA_STOP_ACK=''
    while IFS= read -r line; do
        if [[ "$line" == *"$mark"* ]]; then
            found=$((found + 1))
            [[ ! "$line" =~ $valid ]] || _BOXA_STOP_ACK="${BASH_REMATCH[1]}"
            line="${line%%"$mark"*}"
            if [ -z "$line" ]; then
                # The line end ahead of it belongs to it too.
                case "$text" in $'\n'|*$'\n\n') text="${text%$'\n'}" ;; esac
                continue
            fi
        fi
        text+="$line"$'\n'
    done <<< "$_BOXA_STOP_ERRORS"
    # The last line can be the beginning of the mark itself.
    if [ -n "$last" ] && [ "$last" != "$mark" ] && [[ "$mark" == "$last"* ]]; then
        found=$((found + 1))
        text="${text%"$last"$'\n'}"
    fi
    if [ "$found" -ne 1 ] || [ -z "$_BOXA_STOP_RC" ]; then _BOXA_STOP_ACK=''; fi
    while [[ "$text" == *$'\n' ]]; do text="${text%$'\n'}"; done
    _BOXA_STOP_ERRORS="$text"
}

# Run a script in the Container that ends with `ack <result>`. Its stdout is
# live, its errors go to $inner_errors. Returns 0 with the result in
# _BOXA_STOP_ACK, BOXA_STOP_UNKNOWN after the limit, or BOXA_STOP_NO_RESULT when
# the client ended and there is no single valid acknowledgement.
# Usage: _boxa::stop_inner_step <step> <regex of the results> <limit in ms> \
#            <stdin file> <script> [args...]
_boxa::stop_inner_step() {
    local step="$1" results="$2" limit_ms="$3" stdin_file="$4" script="$5"
    local -a call=(docker exec)
    shift 5
    [ "$stdin_file" = /dev/null ] || call+=(-i)
    call+=(-u node "$stop_id" bash -c "$_BOXA_STOP_ACK_SCRIPT$script" \
        boxa-stop "$inner_nonce" "$step" "$@")
    _boxa::stop_hold_errors _boxa::bounded_stream "$limit_ms" "$stdin_file" "${call[@]}"
    _boxa::stop_take_ack "$step" "$results"
    [ -z "$_BOXA_STOP_ERRORS" ] \
        || inner_errors+="${inner_errors:+$'\n'}$_BOXA_STOP_ERRORS"
    if [ -n "$_BOXA_STOP_RC" ] && _boxa::bounded_gap "$_BOXA_STOP_RC"; then
        return "$BOXA_STOP_UNKNOWN"
    fi
    [ -n "$_BOXA_STOP_ACK" ] || return "$BOXA_STOP_NO_RESULT"
}

_boxa::stop_show_inner_errors() {
    [ -z "$inner_errors" ] || printf '%s\n' "$inner_errors" >&2
    inner_errors=''
}

# What happens when the preparation inside cannot finish and nothing confirms a
# failure (ADR 0035, tenth amendment). Set only here and by the callers below:
#   empty    say why and end the work on the target
#   report   the same, and tell the caller of a verified stop with a `stalled` line
#   window   only the line: the owner is at the terminal and the recovery goes on
#   quiet    neither, for a look that changes nothing
_BOXA_STOP_STALLS=''

# Usage: _boxa::stop_stalled <reason> <number> <outcome>
# The number is the time limit in seconds, the status of a helper that did not
# start, or 0. $inner_rest is what is left of the time limit of a cleanup whose
# client got lost. No outer stop was sent for the target before this.
_boxa::stop_stalled() {
    local stall_label stall_text stall_undone stall_check stall_next
    [ "$_BOXA_STOP_STALLS" != quiet ] || return "$3"
    _boxa::stop_show_inner_errors
    [ -z "$_BOXA_STOP_STALLS" ] \
        || _boxa::stop_report "$stop_id" stalled "$1" "$2" "$inner_rest" "$inner_nonce"
    [ "$_BOXA_STOP_STALLS" != window ] || return "$BOXA_STOP_STALLED"
    _boxa::stop_stall_text "$1" "$2"
    _boxa::stop_note "$stall_label" "$stall_text" "$stall_undone" "$stall_check"
    return "$3"
}

# The text for a reason. Sets stall_label, stall_text, stall_undone, stall_check
# (empty: the state of the Container) and stall_next, what a person can do.
# Usage: _boxa::stop_stall_text <reason> <number>
_boxa::stop_stall_text() {
    local helper=/usr/local/bin/boxa-shutdown-inner step='' list="docker exec -u node $stop_id docker ps -a"
    stall_label=UNKNOWN stall_check=''
    stall_undone="The inner cleanup was not started. The Container was not stopped or removed."
    stall_next="boxa ls in another terminal shows its memory. End what blocks it there, then check again."
    case "$1" in
        probe-*) step="check of the inner Docker" ;;
        helper-*) step="check for the shutdown helper" ;;
        cleanup-*)
            step="inner cleanup"
            stall_undone="The Container was not stopped or removed."
            stall_next="The cleanup can still finish by itself. In another terminal this shows what is left: $list"
            ;;
    esac
    case "$1" in
        probe-silent) stall_text="$stop_name did not answer within $2 s about its inner Docker." ;;
        helper-silent) stall_text="$stop_name did not answer within $2 s about its shutdown helper." ;;
        cleanup-silent)
            stall_text="The inner cleanup of $stop_name did not finish within $2 s. It may still run inside the Container."
            ;;
        *-lost)
            stall_text="The result of the $step of $stop_name was lost. It may still run inside the Container."
            ;;
        grace-unreadable)
            stall_text="The configured stop grace of the Inner containers of $stop_name could not be read in full, so a safe time limit for their cleanup is not known."
            stall_check="$list"
            stall_next="Look at the Inner containers in another terminal: $list"
            ;;
        helper-unusable)
            stall_label=ERROR
            stall_text="The shutdown helper of $stop_name cannot be used, so its Inner containers were not shut down. It is there but empty or not an executable file, or its directory cannot be searched."
            ;;
        helper-missing)
            stall_label=ERROR
            stall_text="$stop_name has no shutdown helper of its own and this Boxa checkout has no readable one, so its Inner containers were not shut down."
            printf -v stall_check 'ls -l %q' "$BOXA_DIR/scripts/shutdown-inner-containers.sh"
            ;;
        helper-failed)
            # What bash gives for a command that it could not start, for example
            # without its interpreter. The helper itself ends with 0 or 1.
            stall_label=ERROR
            stall_text="The shutdown helper of $stop_name could not be started (status $2), so it is not confirmed that its Inner containers were shut down."
            stall_undone="The Container was not stopped or removed."
            ;;
    esac
    case "$1" in
        helper-unusable|helper-failed)
            stall_check="docker exec -u node $stop_id ls -ld ${helper%/*} $helper" ;;
    esac
    case "$1" in
        helper-unusable|helper-failed|helper-missing)
            stall_next="Repair the helper, then check again. In another terminal: $stall_check" ;;
    esac
}

# Read what the inner cleanup needs: the configured stop grace into inner_grace,
# and which helper to run into inner_helper and inner_stdin. This only looks and
# can be repeated.
#
# Containers created before ADR 0035 do not have the installed helper yet;
# rebuilding the image does not replace their existing root filesystem. The helper
# from the current host checkout is streamed in that mixed-version case so the
# explicit shutdown contract also applies during upgrades. Only a proven absence
# allows that. A helper that is there and cannot be used, or none at all, ends the
# work on the target: a cleanup that never ran has not failed.
#
# The caller declares:
#   inner_errors   errors that are held back. They are shown here, except before
#                  BOXA_STOP_FAILED and BOXA_STOP_NO_RESULT, which the caller judges
#   inner_step     the last step: probe, helper or cleanup
#   inner_nonce    the number of the acknowledgements, new for every use
#   inner_rest     what is left of the limit of a lost cleanup in s, otherwise 0
#   inner_grace, inner_helper, inner_stdin
_boxa::stop_inner_ready() {
    local installed_helper="/usr/local/bin/boxa-shutdown-inner"
    local checkout_helper="$BOXA_DIR/scripts/shutdown-inner-containers.sh"
    local rc=0
    inner_nonce="$BASHPID$RANDOM$RANDOM$RANDOM"
    inner_helper=("$installed_helper") inner_stdin=/dev/null inner_rest=0

    # The configured stop grace is read here and not by the installed helper, so
    # that it works with an image of any age. It is the largest sum in one group:
    # a Compose project, or all unmanaged Inner containers. Every listed one must
    # have its line, otherwise the limit of the cleanup could be too short. The
    # second read is for one that ended between the two calls.
    inner_step=probe
    # shellcheck disable=SC2016 # Expanded by the bash in the Container.
    _boxa::stop_inner_step probe 'no-socket|no-daemon|grace-(0|[1-9][0-9]{0,8}|unreadable|unlimited)' \
        "$BOXA_STOP_READY_LIMIT_MS" /dev/null '
        if [ ! -S "$XDG_RUNTIME_DIR/docker.sock" ]; then
            echo "ERROR: inner Docker socket is unavailable; cleanup cannot be verified." >&2
            ack no-socket
            exit 0
        fi
        if ! docker info >/dev/null 2>&1; then
            echo "ERROR: inner Docker daemon is unreachable; cleanup cannot be verified." >&2
            ack no-daemon
            exit 0
        fi
        read_grace() {
            local listed inspected row grace group sum
            local -a ids=() rows=()
            local -A sums=()
            largest=0 unlimited=""
            listed="$(docker ps -aq 2>/dev/null)" || return 1
            [ -n "$listed" ] || return 0
            mapfile -t ids <<< "$listed"
            inspected="$(docker inspect --type container --format \
                "{{.Config.StopTimeout}}|{{index .Config.Labels \"com.docker.compose.project\"}}" \
                "${ids[@]}" 2>/dev/null)" || return 1
            mapfile -t rows <<< "$inspected"
            [ "${#rows[@]}" -eq "${#ids[@]}" ] || return 1
            for row in "${rows[@]}"; do
                [[ "$row" == *"|"* ]] || return 1
                grace="${row%%|*}" group="${row#*|}"
                # Without a grace of its own it has the 10 s of Docker. A
                # negative one means that Docker waits without an end.
                case "$grace" in "<nil>"|"<no value>") grace=10 ;; esac
                if [[ "$grace" =~ ^-[1-9][0-9]*$ ]]; then unlimited=1 grace=0; fi
                [[ "$grace" =~ ^(0|[1-9][0-9]{0,8})$ ]] || return 1
                [ "$group" != "<no value>" ] || group=""
                sum=$((${sums["group:$group"]:-0} + grace))
                sums["group:$group"]=$sum
                [ "$sum" -le "$largest" ] || largest=$sum
            done
        }
        if ! read_grace && ! read_grace; then
            ack grace-unreadable
        elif [ -n "$unlimited" ]; then
            ack grace-unlimited
        else
            ack "grace-$largest"
        fi' > /dev/null || rc=$?
    if [ "$rc" -eq "$BOXA_STOP_UNKNOWN" ]; then
        _boxa::stop_stalled probe-silent "$((BOXA_STOP_READY_LIMIT_MS / 1000))" "$rc" || return "$?"
    fi
    [ "$rc" -eq 0 ] || return "$rc"
    case "$_BOXA_STOP_ACK" in
        no-*) return "$BOXA_STOP_FAILED" ;;
        grace-unreadable)
            _boxa::stop_stalled grace-unreadable 0 "$BOXA_STOP_NO_GRACE" || return "$?"
            ;;
        grace-unlimited)
            # A known grace without an end is never cut, so there is no recovery.
            [ "$_BOXA_STOP_STALLS" != quiet ] || return "$BOXA_STOP_NO_GRACE"
            _boxa::stop_show_inner_errors
            _boxa::stop_note ERROR \
                "An Inner container of $stop_name has an unlimited stop timeout, so no finite time limit is known for the cleanup. Stop and remove that Inner container yourself first." \
                "The inner cleanup was not started. The Container was not stopped or removed." \
                "docker exec -u node $stop_id docker ps -a"
            return "$BOXA_STOP_NO_GRACE"
            ;;
    esac
    inner_grace="${_BOXA_STOP_ACK#grace-}"

    # `test` is false for "no such file" and for "cannot look" alike, so an
    # absence also needs a directory that can be searched, and no entry there,
    # which a dangling link is. A script must be readable to run, and an empty
    # one would succeed without any cleanup.
    inner_step=helper
    # shellcheck disable=SC2016 # Expanded by the bash in the Container.
    _boxa::stop_inner_step helper 'present|absent|unusable' "$BOXA_DOCKER_PROBE_LIMIT_MS" /dev/null '
        dir="${1%/*}"
        if [ -f "$1" ] && [ -s "$1" ] && [ -r "$1" ] && [ -x "$1" ]; then
            ack present
        elif [ ! -d "$dir" ] || [ ! -x "$dir" ] || [ -e "$1" ] || [ -L "$1" ]; then
            ack unusable
        else
            ack absent
        fi' "$installed_helper" > /dev/null || rc=$?
    if [ "$rc" -eq "$BOXA_STOP_UNKNOWN" ]; then
        _boxa::stop_stalled helper-silent "$((BOXA_DOCKER_PROBE_LIMIT_MS / 1000))" "$rc" || return "$?"
    fi
    [ "$rc" -eq 0 ] || return "$rc"
    case "$_BOXA_STOP_ACK" in
        unusable) _boxa::stop_stalled helper-unusable 0 "$BOXA_STOP_NO_HELPER" || return "$?" ;;
        absent)
            # An empty file would be a cleanup that does nothing and succeeds.
            if [ ! -f "$checkout_helper" ] || [ ! -r "$checkout_helper" ] || [ ! -s "$checkout_helper" ]; then
                _boxa::stop_stalled helper-missing 0 "$BOXA_STOP_NO_HELPER" || return "$?"
            fi
            inner_helper=(bash -s)
            inner_stdin="$checkout_helper"
            ;;
    esac
}

# The file in the Container where a cleanup leaves its result too, when somebody
# asked for stalls, so that it can be read after the client was lost or gave up.
# The number is known only to that cleanup. It goes away with the Container.
# Usage: _boxa::stop_late_file <nonce>
_boxa::stop_late_file() { printf '/tmp/.boxa-stop-%s' "$1"; }

# Run the Compose-aware helper inside one Container. The caller declares what
# _boxa::stop_inner_ready needs.
run_inner_shutdown() {
    local rc=0 limit_ms recover_now=0 before
    local untouched="The inner cleanup was not started. The Container was not stopped or removed."
    local -a command=()

    _boxa::stop_inner_ready || return "$?"
    _boxa::stop_recheck "$untouched" || rc=$?
    if [ "$rc" -ne 0 ]; then
        _boxa::stop_show_inner_errors
        return "$rc"
    fi

    _boxa::stop_report "$stop_id" step inner
    limit_ms=$((inner_grace * 1000 + BOXA_STOP_CLEANUP_MARGIN_MS))
    [ "$limit_ms" -ge "$BOXA_STOP_CLEANUP_MIN_MS" ] || limit_ms="$BOXA_STOP_CLEANUP_MIN_MS"
    _boxa::stop_note_long_grace "$limit_ms" "$inner_grace"

    if [ "$inner_stdin" != /dev/null ]; then
        printf 'Using current shutdown helper for older Container: %s\n' "$stop_name"
    fi
    inner_step=cleanup
    # The wrapper itself ends with 0, so no status of the helper can look like a
    # missing answer. A streamed helper leaves no file: with its client the rest of
    # the script can be lost too, and then its status means nothing.
    # shellcheck disable=SC2016 # Expanded by the bash in the Container.
    command=('"$@"; ack "$?"' "${inner_helper[@]}")
    if [ -n "$_BOXA_STOP_STALLS" ] && [ "$inner_stdin" = /dev/null ]; then
        # shellcheck disable=SC2016 # Expanded by the bash in the Container.
        command=('late="$1"; shift; "$@"; rc=$?
            ( umask 077; set -C; printf "done %s\n" "$rc" > "$late" ) 2>/dev/null
            ack "$rc"' "$(_boxa::stop_late_file "$inner_nonce")" "${inner_helper[@]}")
    fi
    _boxa::recover_clock || recover_now=0
    before="$recover_now"
    _boxa::stop_inner_step cleanup '0|[1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-5]' "$limit_ms" "$inner_stdin" \
        "${command[@]}" || rc=$?
    if [ "$rc" -eq "$BOXA_STOP_UNKNOWN" ]; then
        _boxa::stop_stalled cleanup-silent "$((limit_ms / 1000))" "$rc" || return "$?"
    elif [ "$rc" -eq "$BOXA_STOP_NO_RESULT" ]; then
        # The services inside still have the rest of their time.
        inner_rest=$(((limit_ms + 999) / 1000))
        if [ "$before" -gt 0 ] && _boxa::recover_clock && [ "$recover_now" -ge "$before" ]; then
            inner_rest=$(((limit_ms - recover_now + before + 999) / 1000))
            [ "$inner_rest" -ge 0 ] || inner_rest=0
        fi
    fi
    [ "$rc" -eq 0 ] || return "$rc"
    case "$_BOXA_STOP_ACK" in
        0) ;;
        126|127) _boxa::stop_stalled helper-failed "$_BOXA_STOP_ACK" "$BOXA_STOP_NO_HELPER" || return "$?" ;;
        *) return "$BOXA_STOP_FAILED" ;;
    esac
    _boxa::stop_show_inner_errors
}

# Say what the Agent-browser closeout left on this host, and tell T3 Lab. The
# stop goes on: none of it is in the Container. The kinds are the exit status of
# closeout-agent-browser-on-stop.sh, in sync with _STOP_LEFT_* in
# agent-browser-broker.sh. Any other failure means that it is not known.
# Usage: _boxa::stop_note_browser <status of the closeout>
_boxa::stop_note_browser() {
    local rc="$1" left=32 index word text
    local -a kinds=(
        "processes|Still running: a process of the session (browser, relay or proxy)."
        "display-grant|Still open: the access of boxa-agent to your X display."
        "firewall-rule|Still open: the host firewall rule for the browser port."
        "files|Left: log and profile files of the session."
        "files-unknown|Not checked without a password: log and profile files of the session."
        "unknown|Not known: what is left of the session."
    )
    [ "$rc" -ne 0 ] || return 0
    if [ "$rc" -gt 64 ] && [ "$rc" -le 96 ]; then left=$((rc - 64)); fi
    if _boxa::bounded_gap "$rc"; then
        echo "NOTE: closing the Agent-browser session of $stop_name did not finish within $((BOXA_STOP_BROWSER_LIMIT_MS / 1000)) s. Parts of it may still run on the host." >&2
    else
        echo "NOTE: the Agent-browser session of $stop_name is not fully cleaned up on this host. The stop goes on." >&2
    fi
    for index in "${!kinds[@]}"; do
        [ "$((left & (1 << index)))" -ne 0 ] || continue
        word="${kinds[$index]%%|*}" text="${kinds[$index]#*|}"
        echo "  $text" >&2
        _boxa::stop_report "$stop_id" browser "$word"
    done
    echo "  Finish it: $(_boxa::stop_browser_again "$stop_name")" >&2
}

# Remind after the result of a stop that its session still waits for a cleanup.
# The closeout keeps the state file exactly then.
# Usage: _boxa::stop_note_browser_left <Container name>
_boxa::stop_note_browser_left() {
    # The same path as in closeout-agent-browser-on-stop.sh.
    [ -f "${XDG_STATE_HOME:-$HOME/.local/state}/boxa/agent-browser/sessions/$1.json" ] || return 0
    echo "NOTE: $1 is stopped, but the cleanup of its Agent-browser session on this host is not complete, see above. Finish it: $(_boxa::stop_browser_again "$1")" >&2
}

# Prepare a boxa container for shutdown — close allow-for and Agent-browser
# state first, then stop Inner containers while the outer Container is
# still reachable. The caller owns the outer `docker stop` invocation.
prepare_container_for_stop() {
    local rc=0
    local untouched="The inner cleanup was not started. The Container was not stopped or removed."

    # The first check also covers the time that a person took at the picker or the
    # typed confirmation.
    _boxa::stop_recheck "$untouched" || return "$?"
    _boxa::stop_report "$stop_id" step prepare

    # Close any live allow-for window BEFORE docker stop. Three reasons this
    # has to run here and not in the restart closeout:
    #   1. MODE=stop calls `docker rm` right after this — the container fs
    #      (including /etc/boxa-shared/.allow-for.state and the dnsmasq
    #      queries log) is about to be destroyed. After `docker rm` there's
    #      nothing for closeout-allow-for-on-restart to harvest.
    #   2. The teardown daemon dies on SIGKILL from `docker stop` without
    #      running its own teardown — no trap handler, just a sleep loop.
    #   3. Running teardown while the container is still alive gives the
    #      harvest full access to the dnsmasq queries log, so the captured
    #      domain list is complete instead of "no data available".
    # Best-effort: a failed or silent teardown must not block container
    # shutdown. `docker exec` on a stopped container fails harmlessly, which
    # handles the rare race where the container exits between our `test -f` and
    # the teardown invocation.
    docker exec -u root "$stop_id" test -f /etc/boxa-shared/.allow-for.state 2>/dev/null || rc=$?
    if _boxa::bounded_gap "$rc"; then
        echo "NOTE: $stop_name did not say in time whether it has an open Allow-for window. If it has one, its summary will be missing." >&2
    elif [ "$rc" -eq 0 ]; then
        _boxa::stop_recheck "$untouched" || return "$?"
        _boxa::bounded_stream "$BOXA_STOP_ALLOW_FOR_LIMIT_MS" /dev/null \
            docker exec -u root "$stop_id" /usr/local/bin/teardown-allow-for-window --now 2>/dev/null || rc=$?
        if _boxa::bounded_gap "$rc"; then
            echo "NOTE: closing the Allow-for window of $stop_name did not finish within $((BOXA_STOP_ALLOW_FOR_LIMIT_MS / 1000)) s. Its summary may be missing." >&2
        fi
    fi

    # Close any live Agent-browser session BEFORE docker stop — the broker
    # signals the in-container bridge socat via `docker exec`, which needs
    # the container still alive. Silent no-op when no session JSON exists.
    # Best-effort: a failed or silent teardown must not block container shutdown,
    # and it never asks for a password. What it leaves is said and reported.
    # The session file has only the name, so the name is checked right before,
    # and the broker gets the full ID for what it does in the Container.
    if [ -x "$BOXA_DIR/scripts/closeout-agent-browser-on-stop.sh" ]; then
        _boxa::stop_recheck "$untouched" || return "$?"
        rc=0
        BOXA_AGENT_BROWSER_CONTAINER_ID="$stop_id" \
            _boxa::bounded_stream "$BOXA_STOP_BROWSER_LIMIT_MS" /dev/null \
            "$BOXA_DIR/scripts/closeout-agent-browser-on-stop.sh" "$stop_name" || rc=$?
        _boxa::stop_note_browser "$rc"
    fi
    _boxa::stop_prepare_inner
}

# The part of the preparation inside. A recovery repeats only this, and only when
# no cleanup was started before.
_boxa::stop_prepare_inner() {
    local inner_errors='' inner_step='' inner_nonce='' inner_rest=0 inner_grace='' inner_stdin=''
    local inner_rc=0 rc=0
    local -a inner_helper=()

    # An ended Container has no inner Docker to clean up. Its state is read only
    # after a failure, so one that ends during the cleanup counts too. Until
    # then its errors are held back; progress on stdout stays live.
    run_inner_shutdown || inner_rc=$?
    case "$inner_rc" in
        "$BOXA_STOP_FAILED"|"$BOXA_STOP_NO_RESULT") ;;
        *) return "$inner_rc" ;;
    esac

    # One look at the same Container decides, nothing is run inside again.
    rc=0
    _boxa::stop_recheck "The Container was not stopped or removed." || rc=$?
    [ "$rc" -ne "$BOXA_STOP_GONE" ] || return "$rc"
    if [ "$rc" -eq 0 ] && _boxa::stop_seen_ended; then return 0; fi
    _boxa::stop_show_inner_errors
    [ "$rc" -eq 0 ] || return "$rc"
    case "$_BOXA_STOP_SEEN_STATUS" in
        paused)
            printf '%s is paused: its Inner containers are frozen and could not be shut down cleanly.\n' \
                "$stop_name" >&2
            ;;
        # Between two runs no process is left inside.
        restarting) ;;
        *)
            if [ "$inner_rc" -eq "$BOXA_STOP_NO_RESULT" ]; then
                _boxa::stop_stalled "$inner_step-lost" 0 "$BOXA_STOP_UNKNOWN" || return "$?"
            fi
            ;;
    esac
    _boxa::stop_note_failed_cleanup
    return "$BOXA_STOP_FAILED"
}

_boxa::stop_note_failed_cleanup() {
    printf 'ERROR: inner Docker cleanup failed for %s; continuing with outer Container shutdown.\n' \
        "$stop_name" >&2
}

# Stop the outer Container with its own configured stop timeout. The single
# path says so and hides Docker's errors, a batch does neither. An error of
# `docker stop` returns BOXA_STOP_FAILED only when the Container has ended.
# One without a finite timeout gets no `docker stop`: it must have ended.
# Usage: stop_outer_container <single|batch>
stop_outer_container() {
    local rc=0 answered=true limit_ms still=''
    _boxa::stop_recheck "The Container was not stopped or removed." || return "$?"
    _boxa::stop_report "$stop_id" step outer
    if [ "$stop_timeout" = unlimited ]; then
        ! _boxa::stop_seen_ended || return 0
        _boxa::stop_note ERROR \
            "$stop_name has an unlimited stop timeout and its state is $_BOXA_STOP_SEEN_STATUS, so no finite time limit is known for its stop." \
            "The Container was not stopped or removed."
        return "$BOXA_STOP_NO_GRACE"
    fi
    limit_ms=$((stop_timeout * 1000 + BOXA_STOP_OUTER_MARGIN_MS))
    if [ "$1" = single ]; then
        echo "Stopping container $stop_name..."
        _boxa::bounded_call "$limit_ms" docker stop "$stop_id" > /dev/null 2>&1 || rc=$?
    else
        _boxa::bounded_call "$limit_ms" docker stop "$stop_id" > /dev/null || rc=$?
    fi
    [ "$rc" -ne 0 ] || return 0
    ! _boxa::bounded_gap "$rc" || answered=false

    # Docker may have done it anyway. Ask once, about the same ID.
    rc=0
    _boxa::stop_inspect "$stop_id" || rc=$?
    if [ "$rc" -eq 0 ] && ! _boxa::stop_seen_same_run; then rc="$BOXA_STOP_CHANGED"; fi
    case "$rc" in
        0)
            if _boxa::stop_seen_ended; then
                [ "$answered" = false ] || return "$BOXA_STOP_FAILED"
                return 0
            fi
            still=" Its state is still $_BOXA_STOP_SEEN_STATUS."
            ;;
        "$BOXA_STOP_GONE")
            _boxa::stop_note_gone
            return "$rc"
            ;;
        "$BOXA_STOP_CHANGED")
            _boxa::stop_note_changed
            return "$rc"
            ;;
    esac
    if [ "$answered" = false ]; then
        _boxa::stop_note UNKNOWN \
            "Docker did not confirm within $((limit_ms / 1000)) s that $stop_name stopped.$still It may still stop later." \
            "The Container was not removed."
        return "$BOXA_STOP_UNKNOWN"
    elif [ "$rc" -eq 0 ]; then
        _boxa::stop_note ERROR "Docker answered the stop of $stop_name with an error.$still" \
            "The Container was not removed."
        return "$BOXA_STOP_REFUSED"
    fi
    _boxa::stop_note UNVERIFIED \
        "Docker answered the stop of $stop_name with an error and did not say whether it has ended." \
        "The Container was not removed."
    return "$BOXA_STOP_UNVERIFIED"
}

# Remove the stopped outer Container. The OOM events are archived first, as in
# _boxa::remove_container_after_oom_sweep, which other commands use.
remove_outer_container() {
    local rc=0 undone="The Container was not removed."
    _boxa::stop_report "$stop_id" step remove
    if [ -x "$BOXA_DIR/scripts/sweep-oom-events.sh" ]; then
        _boxa::bounded_call "$BOXA_STOP_OOM_LIMIT_MS" \
            "$BOXA_DIR/scripts/sweep-oom-events.sh" || rc=$?
        if _boxa::bounded_gap "$rc"; then
            _boxa::stop_note UNKNOWN \
                "The archiving of OOM events before the removal of $stop_name did not finish within $((BOXA_STOP_OOM_LIMIT_MS / 1000)) s." "$undone"
            return "$BOXA_STOP_UNKNOWN"
        fi
    fi
    _boxa::stop_recheck "$undone" || return "$?"
    if ! _boxa::stop_seen_ended; then
        _boxa::stop_note ERROR \
            "$stop_name has not ended after its stop, its state is $_BOXA_STOP_SEEN_STATUS." "$undone"
        return "$BOXA_STOP_REFUSED"
    fi
    rc=0
    docker rm "$stop_id" > /dev/null || rc=$?
    if _boxa::bounded_gap "$rc"; then
        _boxa::stop_note UNKNOWN \
            "Docker did not confirm the removal of $stop_name within $((BOXA_DOCKER_REMOVE_LIMIT_MS / 1000)) s. It may still be removed later." \
            "Nothing more was done for it."
        return "$BOXA_STOP_UNKNOWN"
    elif [ "$rc" -ne 0 ]; then
        _boxa::stop_note ERROR \
            "Docker answered the removal of outer Container $stop_name with an error, so the removal is not confirmed." \
            "The Container has ended. It is not known whether it still exists."
        return "$BOXA_STOP_REFUSED"
    fi
}

# Why the deletion of data must end here, in _BOXA_STOP_REASON: empty only when
# it is proven that no other Container has the name now.
_boxa::stop_read_name_reason() {
    local rc=0
    _BOXA_STOP_REASON=''
    _boxa::stop_name_free || rc=$?
    case "$rc" in
        0) ;;
        "$BOXA_STOP_CHANGED")
            _BOXA_STOP_REASON="Another Container has the name $stop_name now, it was left alone." ;;
        "$BOXA_STOP_UNKNOWN")
            _BOXA_STOP_REASON="Docker did not answer in time whether the name $stop_name is still free." ;;
        *)
            _BOXA_STOP_REASON="Docker answered with an error when asked whether the name $stop_name is still free." ;;
    esac
}

# Delete the routes and the HTTPS files of a Project, in this order, and end at
# the first one that stays. `boxa remove` deletes them best-effort instead, with
# _boxa::remove_project_route_yamls, which explains the check of the names, and
# _boxa::remove_project_https_artifacts. A missing file is fine. Sets
# _BOXA_STOP_REASON when not all are deleted, and $deleted, $unconfirmed and
# $untouched of the caller. Returns 1 when the main process is gone.
# Usage: _boxa::stop_delete_files <project>
_boxa::stop_delete_files() {
    local project="$1" dir="$TRAEFIK_CONFIG_DIR" file base error present result=0
    local -a files=()
    if [ -d "$dir" ] && { [ ! -r "$dir" ] || [ ! -x "$dir" ]; }; then
        _BOXA_STOP_REASON="The directory of the routes cannot be read."
        unconfirmed="$dir"
    fi
    for file in "$dir/boxa-$project-"*.yml "$dir/boxa-$project-"*.yml.pre-https-backup; do
        [ -e "$file" ] || [ -L "$file" ] || continue
        base="${file##*/}"
        base="${base%.pre-https-backup}"
        [[ "${base%.yml}" =~ ^"boxa-$project-"[0-9]+$ ]] || continue
        files+=("$file")
    done
    files+=("$BOXA_CERTS_DIR/$project.pem" "$BOXA_CERTS_DIR/$project.key" \
        "$BOXA_CERTS_DIR/$project.meta" "$BOXA_CERT_TLS_DIR/$project-tls.yml")
    for file in "${files[@]}"; do
        present=''
        if [ -e "$file" ] || [ -L "$file" ]; then present=1; fi
        if [ -z "$_BOXA_STOP_REASON" ] && ! _boxa::main_runs; then
            _BOXA_STOP_REASON="The boxa process was ended meanwhile."
            result=1
        fi
        if [ -n "$_BOXA_STOP_REASON" ]; then
            [ -z "$present" ] || untouched+=("$file")
            continue
        fi
        # Also without $present: a directory that cannot be entered hides it.
        if ! error="$(rm -f -- "$file" 2>&1)" || [ -e "$file" ] || [ -L "$file" ]; then
            _BOXA_STOP_REASON="A file could not be deleted: ${error:-$file is still there}"
            unconfirmed="$file"
        elif [ -n "$present" ]; then
            deleted+=("$file")
        fi
    done
    return "$result"
}

# Delete the data of the Project after its Container: first the volumes, then
# the routes and the HTTPS files. Another Container under the name would use the
# same data, so the name must be free before every deletion. The first missing
# answer or error ends it, and what was and was not deleted is said then.
#
# The caller holds the lock of the Project, so no `boxa` starts it meanwhile. The
# checks of the name are for a Container that something else creates.
delete_stopped_project_data() {
    local project="${stop_name#boxa-}" suffix volume listed='' unconfirmed='' rc=0
    local result="$BOXA_STOP_DATA_LEFT"
    local -a existing=() deleted=() untouched=() check=()
    _boxa::stop_absent || rc=$?
    case "$rc" in
        "$BOXA_STOP_GONE") ;;
        "$BOXA_STOP_CHANGED")
            _boxa::stop_note_changed
            return "$rc"
            ;;
        "$BOXA_STOP_UNKNOWN")
            _boxa::stop_note UNKNOWN \
                "Docker did not answer in time whether $stop_name is removed and its name is free." \
                "Nothing more was done for it."
            return "$rc"
            ;;
        *)
            _boxa::stop_note UNVERIFIED \
                "Docker did not confirm that $stop_name is removed and its name is free." \
                "Nothing more was done for it."
            return "$BOXA_STOP_UNVERIFIED"
            ;;
    esac

    _BOXA_STOP_REASON='' rc=0
    listed="$(docker volume ls --filter "name=${stop_name}-" --format '{{.Name}}' 2>/dev/null)" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        _BOXA_STOP_REASON="Docker did not answer in time which volumes the Project has."
    elif [ "$rc" -ne 0 ]; then
        _BOXA_STOP_REASON="Docker answered with an error when asked which volumes the Project has."
    fi
    [ -z "$_BOXA_STOP_REASON" ] || untouched=("all volumes of the Project")
    if [ -z "$_BOXA_STOP_REASON" ]; then
        # The filter matches parts of names too, so compare the whole name.
        for suffix in "${BOXA_PROJECT_VOLUME_SUFFIXES[@]}"; do
            volume="$(boxa::volume_name "$project" "$suffix")"
            ! grep -qxF -- "$volume" <<< "$listed" || existing+=("$volume")
        done
    fi
    for volume in ${existing[@]+"${existing[@]}"}; do
        [ -n "$_BOXA_STOP_REASON" ] || _boxa::stop_read_name_reason
        if [ -n "$_BOXA_STOP_REASON" ]; then
            untouched+=("$volume")
            continue
        fi
        _boxa::stop_hold_errors docker volume rm "$volume" > /dev/null
        if [ "$_BOXA_STOP_RC" = 0 ]; then
            deleted+=("$volume")
            continue
        fi
        unconfirmed="$volume"
        if [ -z "$_BOXA_STOP_RC" ] || _boxa::bounded_gap "$_BOXA_STOP_RC"; then
            _BOXA_STOP_REASON="Docker did not confirm in time that $volume was deleted. It may still be deleted later."
        else
            _BOXA_STOP_REASON="Docker answered the deletion of $volume with an error, so it is not confirmed whether it was deleted: ${_BOXA_STOP_ERRORS#Error response from daemon: }"
        fi
    done
    [ -n "$_BOXA_STOP_REASON" ] || _boxa::stop_read_name_reason
    if [ -z "$_BOXA_STOP_REASON" ]; then
        # The bounded calls ask this for themselves, but these are local changes.
        _boxa::stop_delete_files "$project" || result="$BOXA_STOP_UNKNOWN"
        [ -n "$_BOXA_STOP_REASON" ] || return 0
        echo "INCOMPLETE: the volumes of the Project $project are deleted, but not all of its routes and HTTPS files. $_BOXA_STOP_REASON" >&2
        _boxa::note_containers "  Deleted: " "${deleted[@]:-nothing}"
        if [ -n "$unconfirmed" ]; then
            echo "  Not deleted: $unconfirmed" >&2
            check=("${unconfirmed%/*}" "$unconfirmed")
        fi
        if [ "${#untouched[@]}" -gt 0 ]; then
            _boxa::note_containers "  Not touched: " "${untouched[@]}"
            check+=("${untouched[@]}")
        fi
        if [ "${#check[@]}" -gt 0 ]; then
            { printf '  Check: ls -ld'; printf ' %q' "${check[@]}"; echo; } >&2
        fi
        echo "  Then remove the cause and delete these files yourself." >&2
        echo "  boxa remove $project is another option, but it deletes the forge and SSH settings of the Project too and does not say when a file stays." >&2
        return "$result"
    fi

    echo "INCOMPLETE: not all data of the Project $project was deleted. $_BOXA_STOP_REASON" >&2
    _boxa::note_containers "  Deleted: " "${deleted[@]:-nothing}"
    [ -z "$unconfirmed" ] || echo "  Not confirmed: $unconfirmed" >&2
    [ "${#untouched[@]}" -eq 0 ] || _boxa::note_containers "  Not touched: " "${untouched[@]}"
    echo "  Its routes and HTTPS files stay." >&2
    echo "  Check: docker volume ls --filter name=${stop_name}-" >&2
    echo "  An option for the rest, without a Container: boxa remove $project (deletes its forge and SSH settings too, so check first)" >&2
    return "$BOXA_STOP_DATA_LEFT"
}

# Stop and remove Traefik or DNS when no Container of a Project runs. Only a
# listing that answered and was empty means that. Docker's errors end the
# command with Docker's status. Returns 1 when an answer did not come in time.
# Usage: stop_shared_if_idle <container>
stop_shared_if_idle() {
    local container="$1" remaining running rc=0
    remaining=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers) || rc=$?
    if [ "$rc" -eq 0 ]; then
        [ -z "$remaining" ] || return 0
        running=$(docker ps --format '{{.Names}}') || rc=$?
        if [ "$rc" -eq 0 ]; then
            grep -qx "$container" <<< "$running" || return 0
        elif ! _boxa::bounded_gap "$rc"; then
            # T3 Lab must hear that the state is not known.
            [ "$STOP_VERIFIED" = false ] || return 1
            return 0
        fi
    fi
    if _boxa::bounded_gap "$rc"; then
        echo "Docker did not answer in time which Containers still run. $container was left as it is." >&2
        return 1
    fi
    [ "$rc" -eq 0 ] || exit "$rc"

    _boxa::bounded_call "$BOXA_STOP_INFRA_LIMIT_MS" docker stop "$container" > /dev/null || rc=$?
    if _boxa::bounded_gap "$rc"; then
        echo "Docker did not confirm within $((BOXA_STOP_INFRA_LIMIT_MS / 1000)) s that $container stopped. It may still stop later, it was not removed." >&2
        echo "  Check: docker inspect -f '{{.State.Status}}' $container" >&2
        return 1
    fi
    [ "$rc" -eq 0 ] || exit "$rc"
    docker rm "$container" > /dev/null || rc=$?
    if _boxa::bounded_gap "$rc"; then
        echo "Docker did not confirm the removal of $container in time. It may still be removed later." >&2
        echo "  Check: docker inspect -f '{{.State.Status}}' $container" >&2
        return 1
    fi
    [ "$rc" -eq 0 ] || exit "$rc"
    echo "Stopped: $container (no remaining containers)"
}

stop_idle_shared_containers() {
    local result=0 container
    for container in boxa_traefik boxa_dns; do
        _boxa::main_runs || return 1
        stop_shared_if_idle "$container" || result=1
    done
    return "$result"
}

attach_to_container() {
    local name="$1" project_path="${2:-}"
    # A Container of a protected Project without its protection mounts is
    # never attached, T3 included (ADR 0040). An attach also restarts a
    # missing review server. No-op without a review policy.
    if protection::policy_exists; then
        if [ -z "$project_path" ]; then
            project_path="$(_boxa::container_project_path "$name" 2>/dev/null || true)"
        fi
        protection::refuse_unprotected_running "$name" "$project_path" || exit 1
        protection::ensure_server
    fi
    # The T3 launcher continues in the parent process, with no interactive shell.
    if [ "${MODE:-}" = t3-start ]; then exit 0; fi
    if [ -z "$project_path" ]; then
        project_path="$(_boxa::container_project_path "$name" 2>/dev/null || true)"
    fi
    _boxa::forge_token_expiry_heads_up "$project_path"
    echo "Attaching to running container: $name"
    set_tab_title "${name#boxa-}"
    # Prefer the host project path advertised by Phase 2 containers; fall back
    # to /workspace/<name> for legacy containers that pre-date this layout.
    local ws
    ws=$(docker exec -u node "$name" sh -c 'printf %s "$BOXA_PROJECT_HOST_PATH"' 2>/dev/null || true)
    if [ -z "$ws" ] || ! docker exec -u node "$name" test -d "$ws" 2>/dev/null; then
        ws="/workspace/${name#boxa-}"
        if ! docker exec -u node "$name" test -d "$ws" 2>/dev/null; then
            ws="/workspace"
        fi
    fi
    exec docker exec -it -u node -w "$ws" "${_BOXA_ATTACH_ID:-$name}" zsh
}

# --- Docker DNS upstream detection (ADR 0015) -------------------------------
# Find the non-loopback DNS upstream(s) the Docker embedded resolver forwards
# to, so init-firewall.sh can open a narrow port-53 hole for that forward.
#
# On native Linux the embedded resolver at 127.0.0.11 forwards external queries
# FROM the container's netns to the daemon's upstream, so a non-loopback
# upstream (e.g. Omarchy's daemon.json 172.17.0.1, or a router/static
# nameserver inherited from the host's resolv.conf) hits the firewall's DNS pin
# and is rejected. A loopback upstream (systemd-resolved 127.0.0.53) is proxied
# host-side and never reaches the container firewall — nothing to allow. Docker
# Desktop forwards upstream inside its own VM (never through the container
# firewall) and reads that VM's resolv.conf, not this host's, so the
# inherited-resolv.conf path is skipped there.

ipv4_private_upstream() {
    # stdin → space-separated unique RFC1918-private dotted-quads (or nothing).
    # Only a private upstream (Docker bridge gateway, corporate stub) ever earns
    # a port-53 hole in the container firewall. Public resolvers (1.1.1.1,
    # 8.8.8.8, …) are dropped here AND refused container-side: ADR 0009 requires
    # external DNS to be unreachable from inside, and a public upstream is never
    # needed anyway — the embedded resolver forwards host-side, so dnsmasq still
    # resolves via 127.0.0.11 with no hole. Loopback (127.x) is excluded for
    # free: it is proxied host-side and is not in the private ranges below.
    grep -oE '[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}' \
        | grep -E '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)' \
        | awk '!seen[$0]++' \
        | tr '\n' ' ' \
        | sed 's/ *$//' \
        || true
}

detect_docker_dns_upstream() {
    local conf os content
    # 1. Explicit daemon DNS (daemon.json "dns") — takes precedence over the
    #    host resolv.conf and applies on every platform. Read the ACTIVE
    #    daemon's file (rootless dockerd uses $XDG_CONFIG_HOME/docker, rootful
    #    uses /etc/docker), not a fixed order, so a stale config for the other
    #    daemon kind is never read. Parse without jq (install.sh does not
    #    provision it host-side): flatten newlines so a multi-line array
    #    matches, then isolate the bracketed "dns" value — its elements are
    #    IP/hostname strings, so [^]] stops at the array's own closing bracket
    #    and never captures IPs from sibling keys like "bip".
    if docker info --format '{{join .SecurityOptions ","}}' 2>/dev/null | grep -q 'name=rootless'; then
        conf="${XDG_CONFIG_HOME:-$HOME/.config}/docker/daemon.json"
    else
        conf="/etc/docker/daemon.json"
    fi
    if [ -r "$conf" ]; then
        # Capture the "dns" array's CONTENT (between the brackets). A present,
        # non-empty "dns" is authoritative and overrides the host resolv.conf
        # below even if every entry is loopback (→ allow nothing); only an
        # absent or empty "dns" falls through to tier 2.
        content=$(tr -d '\r\n' < "$conf" \
            | sed -n 's/.*"dns"[[:space:]]*:[[:space:]]*\[\([^]]*\)\].*/\1/p')
        if [ -n "${content//[[:space:]]/}" ]; then
            printf '%s\n' "$content" | ipv4_private_upstream
            return 0
        fi
    elif [ -e "$conf" ]; then
        # Exists but root-only (e.g. 0600): we run as the invoking user, so
        # reading it would fail and abort the whole start under `set -e`. Warn
        # and emit nothing rather than guess — an explicit daemon DNS we can't
        # read must NOT silently fall through to resolv.conf. The host-visible
        # DNS probe after start is the safety net. See ADR 0015.
        echo "WARNING: $conf exists but is not readable; cannot honor an explicit Docker daemon DNS (see ADR 0015)." >&2
        return 0
    fi

    # 2. No explicit dns: a NATIVE-Linux daemon inherits the host's
    #    /etc/resolv.conf and forwards its non-loopback nameservers from the
    #    container netns (same mechanism, same breakage). Only a PRIVATE
    #    nameserver is emitted: a host that lists public resolvers (1.1.1.1,
    #    8.8.8.8) directly forwards them host-side in practice, so no hole is
    #    needed, and ADR 0009 forbids exposing them inside regardless. All-
    #    loopback resolv.conf (systemd-resolved) yields nothing — proxied
    #    host-side. Take only the address field ($2) so an inline comment or
    #    trailing metadata carrying another IP is never treated as an upstream.
    os=$(docker info --format '{{.OperatingSystem}}' 2>/dev/null || true)
    case "$os" in
        *"Docker Desktop"*) return 0 ;;
    esac
    [ -r /etc/resolv.conf ] || return 0
    awk '$1=="nameserver"{print $2}' /etc/resolv.conf | ipv4_private_upstream
}

# Detect the Docker DNS upstream(s) and write them to the host file that is
# bind-mounted into the container. Called on BOTH the create and the
# `docker start` restart paths so a daemon-DNS change is picked up without
# recreating the container — a docker -e env var would freeze at create time.
# Written in place as transition-window hygiene for Containers that still hold
# the legacy single-file mount. New directory-mounted Containers do not depend
# on the member file's inode.
write_dns_upstream_file() {
    mkdir -p "$(dirname "$DNS_UPSTREAM_HOST_FILE")"
    detect_docker_dns_upstream > "$DNS_UPSTREAM_HOST_FILE"
}

# Surface in-container DNS health to the host operator. init-firewall.sh runs
# its own upstream-DNS probe, but that output lands only in `docker logs` (the
# container starts detached, before we attach), so a total DNS outage can look
# like a clean boot. Re-probe here, after the firewall is up, where the output
# reaches the user's terminal. Runs on both the create and restart paths.
# See docs/adr/0015.
warn_if_dns_broken() {
    local name="$1"
    if ! docker exec -u node "$name" \
            sh -c 'dig +short +time=3 +tries=1 github.com 2>/dev/null | grep -q .'; then
        echo "WARNING: DNS resolution is failing inside the container."
        echo "         Either this host sets a non-loopback Docker daemon DNS that docker-run.sh could not"
        echo "         detect, or it points at a PUBLIC resolver (daemon.json \"dns\" or /etc/resolv.conf) that"
        echo "         boxa refuses to expose inside (ADR 0009). Point the Docker daemon DNS at a private stub"
        echo "         or loopback resolver (e.g. systemd-resolved 127.0.0.53). See docs/adr/0015 (BOXA_DNS_UPSTREAM)."
    fi
}

# Block until a freshly (re)started container either reaches its node phase or
# exits. The container runs detached (docker run -d / docker start), so when the
# root entrypoint aborts — most commonly init-firewall.sh's `exit 1` on a failed
# verification — the explanatory ERROR lands only in `docker logs` and the start
# looks silently broken: the caller would barrel on to `docker exec`, which then
# fails with a cryptic "container is not running". Detect the outcome and, on
# failure, surface the container's own log on the user's terminal with a reason.
#
# Readiness signal: PID 1's owner flips root -> node when the entrypoint drops
# privileges via setpriv, which happens ONLY after init-firewall and all other
# root setup passed. This is race-free and needs no in-container sentinel — a
# file marker under /run would read stale across restarts (/run is overlayfs,
# not tmpfs, so it persists). Returns 0 when ready, 1 (after printing the log)
# when the container died during init.
wait_for_boxa_ready() {
    local name="$1" owner waited=0 waiting_message_shown=false
    local last_line progress_shown=""
    while [ "$waited" -lt 120 ]; do
        if [ "$(docker inspect -f '{{.State.Status}}' "$name" 2>/dev/null || true)" != "running" ]; then
            echo "" >&2
            echo "ERROR: boxa failed to start — container '$name' exited during initialization." >&2
            echo "       Root setup did not pass (most often the firewall verification). Last log lines:" >&2
            echo "" >&2
            docker logs --tail 25 "$name" 2>&1 | sed 's/^/    /' >&2 || true
            echo "" >&2
            echo "       Full log:  docker logs $name" >&2
            return 1
        fi
        owner=$(docker exec "$name" stat -c '%U' /proc/1 2>/dev/null || true)
        [ "$owner" = "node" ] && return 0
        if [ "$waiting_message_shown" = false ]; then
            echo "Waiting for container init (firewall, DNS setup)..."
            waiting_message_shown=true
        fi
        # A one-time inner Docker storage migration (ADR 0038) is legitimately
        # long on a large data-root. While the entrypoint keeps reporting it,
        # relay each NEW progress line and extend the wait; giving up early
        # would exec start-rootless-docker.sh against a not-yet-stamped
        # data-root and fail the start for no reason. Only a line not seen
        # before resets the cap, so a final or stale migration line cannot
        # keep a later hang waiting forever (the heartbeat is 5 s).
        last_line=$(docker logs --tail 1 "$name" 2>&1 || true)
        case "$last_line" in
            "boxa: Checking inner Docker storage ownership"*|\
            "boxa: Migrating inner Docker storage ownership"*|\
            "boxa: Ownership migration"*)
                if [ "$last_line" != "$progress_shown" ]; then
                    echo "$last_line"
                    progress_shown=$last_line
                    waited=0
                fi
                ;;
        esac
        sleep 0.5
        waited=$((waited + 1))
    done
    # Still in the root phase after the cap (a pathologically slow but not-yet-
    # failed start) — don't block the user further; downstream exec still works
    # if it eventually came up, and re-fails loudly if it did not.
    return 0
}

# Preserve any pending OOM evidence while Docker can still correlate the
# Container ID to its Project. This must complete before every destructive
# removal of a user Container; the ordinary invocation-time sweep stays
# detached so non-destructive commands keep their current latency.
_boxa::remove_container_after_oom_sweep() {
    local name="$1"
    if [ -x "$BOXA_DIR/scripts/sweep-oom-events.sh" ]; then
        "$BOXA_DIR/scripts/sweep-oom-events.sh" || true
    fi
    [ -z "${_BOXA_BOUNDED_MAIN_PID:-}" ] || _boxa::main_runs || return 1
    docker rm "$name" > /dev/null
}

# macOS only. The Claude binary lives in the shared boxa-mac-claude-bin volume
# (ADR 0016) because the host install is Mach-O. Docker seeds a named volume
# from the image only while the volume is EMPTY, so once it exists it masks
# /home/node/.local/share/claude for good: every later image rebuild ships a
# newer Claude that no Container ever sees, and repair_claude_bin keeps
# relinking the stale version. Linux/WSL2 is unaffected — there the directory
# is the host bind mount and tracks the host install live.
#
# The fix is to copy the image-baked version into the volume ourselves. The
# helper Container mounts the volume at a DIFFERENT path so the image content
# at the real path stays visible, and the copy is additive: versions already in
# the volume (including a newer one produced by `claude update` in some
# Container) are kept, so a running Container never loses the binary it is
# executing from.
readonly MAC_CLAUDE_BIN_VOLUME="boxa-mac-claude-bin"

read -r -d '' _BOXA_MAC_CLAUDE_BIN_SYNC <<'SYNC' || true
set -eu
img=/home/node/.local/share/claude/versions
vol=/mnt/boxa-claude-bin/versions
latest() { ls -1 "$1" 2>/dev/null | grep -v '^\.' | sort -V | tail -1; }
new=$(latest "$img")
[ -n "$new" ] || { echo "SKIP image has no Claude version"; exit 0; }
mkdir -p "$vol"
cur=$(latest "$vol")
if [ -n "$cur" ] \
   && [ "$(printf '%s\n%s\n' "$cur" "$new" | sort -V | tail -1)" = "$cur" ]; then
    echo "CURRENT $cur"
    exit 0
fi
# Stage under a temporary name and rename: a Container starting concurrently
# must never relink onto a half-copied 280 MB binary.
tmp=$(mktemp "$vol/.sync.XXXXXX")
cp "$img/$new" "$tmp"
chmod 0755 "$tmp"
mv -f "$tmp" "$vol/$new"
echo "UPDATED $new"
SYNC

# Skip the probe entirely while the image has not moved since the last
# successful sync — the volume can then only be ahead (a `claude update` inside
# a Container), which the sync would leave alone anyway.
_boxa::mac_claude_bin_marker() {
    printf '%s\n' "${HOME}/.config/boxa/mac-claude-bin-image"
}

# Never fatal: a stale binary is a degraded Container, an aborted start is a
# broken one.
refresh_mac_claude_bin_volume() {
    [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ] || return 0
    # A missing volume is the fresh-install path — Docker seeds it correctly
    # from the image on first mount, and syncing here would pre-create it.
    docker volume inspect "$MAC_CLAUDE_BIN_VOLUME" >/dev/null 2>&1 || return 0

    local image_id marker out
    image_id="$(docker image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null)" || return 0
    [ -n "$image_id" ] || return 0
    marker="$(_boxa::mac_claude_bin_marker)"
    [ "$(cat "$marker" 2>/dev/null || true)" = "$image_id" ] && return 0

    if ! out="$(docker run --rm --pull=never --network none \
            --entrypoint bash \
            -v "$MAC_CLAUDE_BIN_VOLUME:/mnt/boxa-claude-bin" \
            "$IMAGE" -c "$_BOXA_MAC_CLAUDE_BIN_SYNC" 2>&1)"; then
        echo "Warning: could not refresh the shared Claude binary volume" \
             "($MAC_CLAUDE_BIN_VOLUME) — Containers keep their current version." >&2
        [ -z "$out" ] || printf '%s\n' "$out" >&2
        return 0
    fi
    case "$out" in
        UPDATED\ *) echo "Claude binary volume updated to ${out#UPDATED }" ;;
    esac
    # The marker is an optimisation, not state anything depends on: an
    # unwritable ~/.config/boxa (or a full disk) must not abort the start under
    # the script's `set -e` after the volume was already refreshed — it just
    # costs one more probe on the next start.
    { mkdir -p "$(dirname "$marker")" \
        && printf '%s\n' "$image_id" > "$marker"; } 2>/dev/null || true
}

# Remember every successfully created or started Project independently of its
# disposable Container. MCP activation uses this registry to offer stopped
# Projects whose persistent volumes remain after `boxa stop` removes Docker's
# only copy of BOXA_PROJECT_HOST_PATH.
_boxa::record_project() {
    local project_path="$1" project_name="$2"
    local config_dir registry lockfile
    [ -n "$project_path" ] && [ -n "$project_name" ] || return 0
    project_path="$(realpath "$project_path")" || return 0
    config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/boxa"
    registry="$config_dir/projects.json"
    lockfile="$registry.lock"
    if ! mkdir -p "$config_dir"; then
        echo "boxa: WARNING: could not update Project registry at $registry" >&2
        return 0
    fi

    (
        local tmp now
        if command -v flock >/dev/null 2>&1; then
            if ! { exec 9>"$lockfile"; } 2>/dev/null; then
                echo "boxa: WARNING: could not open Project registry lock at $lockfile; continuing without locking" >&2
            elif ! flock -x -w 10 9; then
                echo "boxa: WARNING: could not lock Project registry at $lockfile within 10 seconds; registry was not updated" >&2
                return 0
            fi
        else
            echo "boxa: WARNING: flock is unavailable; Project registry update is not protected from concurrent starts" >&2
        fi

        tmp="$(mktemp "$config_dir/.projects.json.XXXXXX")" || {
            echo "boxa: WARNING: could not update Project registry at $registry" >&2
            return 0
        }
        now="$(date -u +'%Y-%m-%dT%H:%M:%SZ')"
        if [ -f "$registry" ] \
                && jq -e '.version == 1 and (.projects | type == "object")' \
                    "$registry" >/dev/null 2>&1; then
            if ! jq --arg path "$project_path" --arg name "$project_name" \
                    --arg last_seen "$now" \
                    '.projects[$path] = {name: $name, lastSeen: $last_seen}' \
                    "$registry" > "$tmp"; then
                rm -f "$tmp"
                echo "boxa: WARNING: could not update Project registry at $registry" >&2
                return 0
            fi
        elif ! jq -n --arg path "$project_path" --arg name "$project_name" \
                --arg last_seen "$now" \
                '{version: 1, projects: {($path): {name: $name, lastSeen: $last_seen}}}' \
                > "$tmp"; then
            rm -f "$tmp"
            echo "boxa: WARNING: could not update Project registry at $registry" >&2
            return 0
        fi
        chmod 0600 "$tmp"
        if cmp -s "$tmp" "$registry" 2>/dev/null; then
            rm -f "$tmp"
        elif ! mv -f "$tmp" "$registry"; then
            rm -f "$tmp"
            echo "boxa: WARNING: could not update Project registry at $registry" >&2
        fi
    )
}

_boxa::project_registry_rows() {
    local registry="${XDG_CONFIG_HOME:-$HOME/.config}/boxa/projects.json"

    [ -f "$registry" ] || return 0
    jq -sr '
        select(length == 1 and .[0].version == 1
            and (.[0].projects | type) == "object")
        | .[0].projects | to_entries[]
        | select((.key | type) == "string"
            and (.value.name | type) == "string")
        | [.value.name, .key] | @json
    ' "$registry" 2>/dev/null || true
}

_boxa::decode_project_registry_row() {
    local row="$1"

    IFS= read -r -d '' _BOXA_PROJECT_REGISTRY_NAME \
        < <(jq -j '.[0], "\u0000"' <<< "$row") || return 1
    IFS= read -r -d '' _BOXA_PROJECT_REGISTRY_PATH \
        < <(jq -j '.[1], "\u0000"' <<< "$row") || return 1
}

_boxa::decode_project_registry_path_token() {
    local token="$1"

    IFS= read -r -d '' _BOXA_PROJECT_REGISTRY_PATH \
        < <(jq -j '., "\u0000"' <<< "$token")
}

_boxa::validate_project_registry() {
    local registry="${XDG_CONFIG_HOME:-$HOME/.config}/boxa/projects.json"

    [ -f "$registry" ] || return 0
    jq -se 'length == 1 and .[0].version == 1
            and (.[0].projects | type) == "object"' \
        "$registry" >/dev/null 2>&1
}

# Remove one exact path under the same lock and schema checks used when
# recording Projects. Returns 2 when the registry or path is absent.
_boxa::remove_recorded_project_path() {
    local project_path="$1" config_dir registry lockfile

    config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/boxa"
    registry="$config_dir/projects.json"
    lockfile="$registry.lock"
    if ! mkdir -p "$config_dir"; then
        echo "boxa: WARNING: could not access Project registry at $registry" >&2
        return 1
    fi
    (
        local tmp
        if command -v flock >/dev/null 2>&1; then
            if ! { exec 9>"$lockfile"; } 2>/dev/null; then
                echo "boxa: WARNING: could not open Project registry lock at $lockfile" >&2
                return 1
            elif ! flock -x -w 10 9; then
                echo "boxa: WARNING: could not lock Project registry at $lockfile within 10 seconds" >&2
                return 1
            fi
        else
            echo "boxa: WARNING: flock is unavailable; Project registry removal is not protected from concurrent starts" >&2
        fi
        [ -f "$registry" ] || return 2
        jq -se 'length == 1 and .[0].version == 1
                and (.[0].projects | type) == "object"' \
            "$registry" >/dev/null 2>&1 || return 1
        jq -e --arg path "$project_path" '.projects | has($path)' \
            "$registry" >/dev/null 2>&1 || return 2
        tmp="$(mktemp "$config_dir/.projects.json.XXXXXX")" || return 1
        if ! jq --arg path "$project_path" 'del(.projects[$path])' \
                "$registry" > "$tmp"; then
            rm -f "$tmp"
            return 1
        fi
        chmod 0600 "$tmp"
        if ! mv -f "$tmp" "$registry"; then
            rm -f "$tmp"
            return 1
        fi
    )
}

# Restart an exited boxa container and re-run init scripts
# Returns 1 if restart fails (stale mounts after reboot) — caller should recreate
reevaluate_pending_mcp() {
    local project_path="$1"
    [ -n "$project_path" ] || return 0
    if ! host_python::resolve; then
        # Nothing can be pending on a host where MCP was never used.
        [ ! -d "$HOME/.config/boxa/mcp" ] || host_python::require "the MCP check at Container start" || true
        return 0
    fi
    if ! host_python::mcp "$BOXA_DIR/scripts" reevaluate-pending --project "$project_path"; then
        echo "boxa: WARNING: pending MCP activations could not be re-evaluated; they remain excluded from new sessions." >&2
    fi
}

restart_exited_container() {
    local name="$1" project_path="${2:-}" cli_memory="${3:-}" cli_memory_swap="${4:-}"
    local mcp_project_path="$project_path"
    if [ -z "$mcp_project_path" ]; then
        mcp_project_path="$(_boxa::container_project_path "$name")"
    fi
    echo "Restarting exited container: $name"
    # Containers created before the shared-config directory mount existed
    # would retain legacy or missing file mounts after a plain `docker start`.
    # Detect the missing directory mount and fall back to recreation (rm +
    # return 1), the same contract the caller already handles for stale mounts.
    if ! docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$name" 2>/dev/null \
            | grep -qxF "$SHARED_CONFIG_CONTAINER_DIR"; then
        echo "Recreating container to add the shared-config directory mount (ADR 0036)..."
        _boxa::remove_container_after_oom_sweep "$name"
        return 1
    fi
    # A Container created before HTTPS was enabled has no CA mount. Recreate
    # it once the host has a public mkcert root so the entrypoint can install
    # that CA and every inherited ecosystem trust variable is present.
    if _boxa::mkcert_root_ca >/dev/null 2>&1 \
            && ! docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$name" 2>/dev/null \
                | grep -qxF "$BOXA_MKCERT_CA_MOUNT_PATH"; then
        echo "Recreating container to add the mkcert root CA mount..."
        _boxa::remove_container_after_oom_sweep "$name"
        return 1
    fi
    # A stopped Container of a Project with the Git protection (ADR 0040)
    # that lacks its mounts would start unprotected: recreate it. No-op
    # without a review policy; a refused opt-in stops here with its reason.
    protection::plan "$mcp_project_path" || exit 1
    if ! protection::container_complete "$name"; then
        echo "Recreating container to add the Git protection mounts (ADR 0040)..."
        _boxa::remove_container_after_oom_sweep "$name"
        return 1
    fi
    # Refresh the DNS upstream file before start: the entrypoint re-runs
    # init-firewall on every start, so a daemon-DNS change since create is
    # picked up here without recreating the container (ADR 0015).
    write_dns_upstream_file
    # Before start, so setup-claude.sh's relink (run right after) already sees
    # the refreshed version instead of needing one more restart.
    refresh_mac_claude_bin_volume
    _boxa::converge_container_resources "$name" "$project_path" \
        "$cli_memory" "$cli_memory_swap" stopped || exit 1
    if ! docker start "$name" 2>/dev/null; then
        echo "Restart failed (stale mounts?), removing dead container..."
        _boxa::remove_container_after_oom_sweep "$name"
        return 1
    fi
    # The entrypoint re-runs the root setup (firewall verification included) on
    # every start; if it aborts, the container exits detached. Surface the cause
    # instead of failing cryptically on the node-mode exec below. A firewall
    # failure is fatal and recreating would not fix it, so stop outright.
    if ! wait_for_boxa_ready "$name"; then
        exit 1
    fi
    protection::after_start "$name" "$mcp_project_path" || exit 1
    _boxa::record_project "$mcp_project_path" "${name#boxa-}"
    # Root-context setup (firewall, gitconfig, host-home symlink) is handled by
    # the entrypoint on every container start. Here we only run the user-mode
    # setup as node. 75 from setup-claude.sh means that a step failed, was
    # reported and is tried again at the next start: the start goes on.
    docker exec -u node "$name" bash -c \
        '/usr/local/bin/start-rootless-docker.sh && /usr/local/bin/setup-chezmoi.sh && { /usr/local/bin/setup-claude.sh || [ "$?" -eq 75 ]; }'
    reevaluate_pending_mcp "$mcp_project_path"
    warn_if_dns_broken "$name"
    # Re-apply port routes
    apply_port_routes "$name"
    start_boxa_connections "$name"
}

# Read the absolute host Project path recorded in a Container's environment.
# Inspecting Config.Env avoids an exec and works during early startup too.
_boxa::container_project_path() {
    local name="$1"
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" 2>/dev/null \
        | awk 'index($0, "BOXA_PROJECT_HOST_PATH=") == 1 && !found {
            sub(/^BOXA_PROJECT_HOST_PATH=/, "")
            print
            found=1
        }'
}

# Union the durable Project registry with running boxa Containers. Registry
# names win for duplicate absolute paths; the picker moves the current Project
# to its first/default row.
_boxa::forge_project_targets() {
    local registry name path container existing duplicate
    local -a names=() paths=()

    registry="${XDG_CONFIG_HOME:-$HOME/.config}/boxa/projects.json"
    if [ -f "$registry" ]; then
        while IFS=$'\t' read -r name path; do
            [[ "$path" == /* ]] || continue
            names+=("$name")
            paths+=("$path")
        done < <(jq -r '
            select(.version == 1 and (.projects | type == "object"))
            | .projects | to_entries[]
            | select((.key | type) == "string"
                and (.value.name | type) == "string")
            | [.value.name, .key] | @tsv
        ' "$registry" 2>/dev/null || true)
    fi

    while IFS= read -r container; do
        [ -n "$container" ] || continue
        path="$(_boxa::container_project_path "$container" 2>/dev/null || true)"
        [[ "$path" == /* ]] || continue
        duplicate=false
        for existing in ${paths[@]+"${paths[@]}"}; do
            if [ "$existing" = "$path" ]; then
                duplicate=true
                break
            fi
        done
        [ "$duplicate" = false ] || continue
        names+=("${container#boxa-}")
        paths+=("$path")
    done < <(docker ps --filter 'name=^boxa-' --format '{{.Names}}' \
        2>/dev/null | filter_user_containers || true)

    for existing in "${!paths[@]}"; do
        printf '%s\t%s\n' "${names[$existing]}" "${paths[$existing]}"
    done
}

# Read current effective cgroup usage (memory.current minus reclaimable cache
# per _boxa::effective_usage_bytes), so a warm page cache does not trip the
# shrink-safety warning — the kernel evicts it before an OOM. The probe's
# first line is memory.current; the rest is memory.stat (absent on error, which
# degrades to raw usage). BOXA_MEMORY_USAGE_FILE is the no-Docker unit-test
# seam and already holds the final effective value.
_boxa::container_memory_usage_bytes() {
    local name="$1" probe current stat
    if [ -n "${BOXA_MEMORY_USAGE_FILE:-}" ]; then
        cat "$BOXA_MEMORY_USAGE_FILE"
        return
    fi
    probe=$(docker exec "$name" sh -c \
        'cat /sys/fs/cgroup/memory.current &&
         { cat /sys/fs/cgroup/memory.stat 2>/dev/null || :; }' \
        2>/dev/null) || return "$?"
    current="${probe%%$'\n'*}"
    stat="${probe#*$'\n'}"
    _boxa::effective_usage_bytes "$current" "$stat"
}

# Converge one existing Container. Config/CLI validation errors are returned to
# touched-container callers; Docker/race failures are silent and non-fatal here.
# _BOXA_CONVERGE_RC keeps the status of the step that ended the work early and
# _BOXA_CONVERGE_STEP names it (config, check or update), so that `boxa ls` can
# report what was left undone.
# <name> is for messages. Docker is asked about [target], by default the name.
# A caller that read the Project path from a Container passes its full ID, so
# the limit of that Project never lands on a replacement with the same name.
# Usage: _boxa::converge_container_resources <name> [project_path] [memory]
#        [memory_swap] [running|stopped] [target]
_boxa::converge_container_resources() {
    local name="$1" project_path="${2:-}" cli_memory="${3:-}" cli_memory_swap="${4:-}"
    local container_state="${5:-running}" target="${6:-$1}"
    local desired_memory desired_memory_swap live live_memory live_memory_swap extra usage="" one_shot=""

    _BOXA_CONVERGE_RC=0
    _BOXA_CONVERGE_STEP=config
    if [ -z "$project_path" ]; then
        project_path="$(_boxa::container_project_path "$target" 2>/dev/null || true)"
    fi
    [ -n "$project_path" ] || return 0

    _boxa::resolve_resources "$project_path" "$cli_memory" "$cli_memory_swap" || {
        _BOXA_CONVERGE_RC=$?
        return 1
    }
    desired_memory="$_BOXA_MEMORY_BYTES"
    desired_memory_swap="$_BOXA_MEMORY_SWAP_BYTES"

    _BOXA_CONVERGE_STEP=check
    live="$(docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}' "$target" 2>/dev/null)" \
        || { _BOXA_CONVERGE_RC=$?; return 0; }
    read -r live_memory live_memory_swap extra <<< "$live"
    [[ "$live_memory" =~ ^[0-9]+$ ]] || return 0
    [[ "$live_memory_swap" =~ ^-?[0-9]+$ ]] || return 0
    [ -z "$extra" ] || return 0

    if [ "$container_state" != stopped ] \
        && { [ "$live_memory" -eq 0 ] || [ "$desired_memory" -lt "$live_memory" ]; } \
        && [ "$live_memory" -ne "$desired_memory" ]; then
        usage="$(_boxa::container_memory_usage_bytes "$target" 2>/dev/null)" \
            || _BOXA_CONVERGE_RC=$?
        # A Container that does not answer may be frozen at its limit. Do not
        # lower the limit without the warning that depends on its usage.
        if _boxa::bounded_gap "$_BOXA_CONVERGE_RC"; then
            return 0
        fi
        # Any other failure costs only the warning, not the update.
        _BOXA_CONVERGE_RC=0
    fi
    [ -z "$cli_memory$cli_memory_swap" ] || one_shot=1
    _boxa::plan_resource_convergence "$name" "$live_memory" "$live_memory_swap" \
        "$desired_memory" "$desired_memory_swap" "$usage" "$one_shot" \
        "$_BOXA_HOST_MEMTOTAL_BYTES"
    [ -n "$_BOXA_RESOURCE_UPDATE_NEEDED" ] || return 0

    _boxa::sweep_oom_before_resource_update \
        || { _BOXA_CONVERGE_RC=$?; return 0; }
    _BOXA_CONVERGE_STEP=update
    if docker update --memory "$desired_memory" --memory-swap "$desired_memory_swap" \
            "$target" >/dev/null 2>&1; then
        printf '%s\n' "$_BOXA_RESOURCE_UPDATE_NOTICE"
        [ -z "$_BOXA_RESOURCE_UPDATE_WARNING" ] || printf '%s\n' "$_BOXA_RESOURCE_UPDATE_WARNING"
    else
        _BOXA_CONVERGE_RC=$?
    fi
}

# Converge every running user Container except an optional one being handled
# later with a one-shot override. Per-Container failures never block the CLI.
# What the sweep could not finish is left for `boxa ls` to report:
#   _BOXA_SWEEP_LIST_RC      status of the listing
#   _BOXA_SWEEP_DEFERRED     no time or no answer before the update
#   _BOXA_SWEEP_UNCONFIRMED  update sent, no answer in time
#   _BOXA_SWEEP_UNCHECKED    Docker failed to show the path or the limits
#   _BOXA_SWEEP_FAILED       Docker failed the update
#   _BOXA_SWEEP_DELETING     left alone, a deletion holds the Project lock or it
#                            cannot be verified
_boxa::reset_sweep_result() {
    _BOXA_SWEEP_LIST_RC=0
    _BOXA_SWEEP_DEFERRED=()
    _BOXA_SWEEP_UNCONFIRMED=()
    _BOXA_SWEEP_UNCHECKED=()
    _BOXA_SWEEP_FAILED=()
    _BOXA_SWEEP_DELETING=()
}
_boxa::reset_sweep_result

_boxa::sweep_running_resource_limits() {
    local exclude="${1:-}" containers name id project_path rc
    _boxa::reset_sweep_result
    # The path, the limits and the update must all belong to one Container, so
    # every call takes the ID from this listing.
    containers="$(docker ps --no-trunc --filter 'name=^boxa-' \
        --format '{{.Names}}\t{{.ID}}' 2>/dev/null \
        | filter_user_containers)" || { _BOXA_SWEEP_LIST_RC=$?; return 0; }
    while IFS=$'\t' read -r name id; do
        [ -n "$id" ] || continue
        [ "$name" != "$exclude" ] || continue
        # The same look as before a new shell, see refuse_entry_during_deletion. A
        # refused entry must not change the Container either.
        if boxa::project_lock_deleting "${name#boxa-}"; then
            _BOXA_SWEEP_DELETING+=("$name")
            continue
        fi
        _boxa::deadline_sample
        rc=0
        project_path="$(_boxa::container_project_path "$id" 2>/dev/null)" || rc=$?
        if _boxa::bounded_gap "$rc"; then
            _BOXA_SWEEP_DEFERRED+=("$name")
            continue
        elif [ "$rc" -ne 0 ]; then
            _BOXA_SWEEP_UNCHECKED+=("$name")
            continue
        fi
        [ -n "$project_path" ] || continue
        _boxa::converge_container_resources "$name" "$project_path" '' '' running "$id" \
            2>/dev/null || true
        [ "$_BOXA_CONVERGE_RC" -ne 0 ] || continue
        if _boxa::bounded_gap "$_BOXA_CONVERGE_RC"; then
            if [ "$_BOXA_CONVERGE_STEP" = update ] \
                && [ "$_BOXA_CONVERGE_RC" -eq "$BOXA_BOUNDED_TIMED_OUT" ]; then
                _BOXA_SWEEP_UNCONFIRMED+=("$name")
            else
                _BOXA_SWEEP_DEFERRED+=("$name")
            fi
        elif [ "$_BOXA_CONVERGE_STEP" = update ]; then
            _BOXA_SWEEP_FAILED+=("$name")
        elif [ "$_BOXA_CONVERGE_STEP" = check ]; then
            _BOXA_SWEEP_UNCHECKED+=("$name")
        fi
    done <<< "$containers"
}

# Identify the auto-mode Container only when raw arguments contain a one-shot
# override. The real parser below still owns validation and consumes argv.
_boxa::cli_override_container() {
    local has_override=false target
    while [[ "${1:-}" == --* ]]; do
        case "$1" in
            --memory|--memory-swap)
                has_override=true
                [ "$#" -ge 2 ] || return 1
                shift 2
                ;;
            --ssh-config) shift ;;
            *) return 1 ;;
        esac
    done
    [ "$has_override" = true ] || return 1
    target="${1:-.}"
    if [ -d "$target" ]; then
        boxa::names_from_path "$(realpath "$target")"
    else
        boxa::names_from_token "$target"
    fi
    printf '%s' "$BOXA_CONTAINER_NAME"
}

# Run the invocation-time convergence sweep unless this invocation will mutate
# durable resource limits. Those mutations sweep once after writing the config.
_boxa::sweep_invocation_resource_limits() {
    local exclude
    if [ "${1:-}" = mem ] \
        && { [ "${2:-}" = set ] || [ "${2:-}" = unset ]; }; then
        return 0
    fi

    exclude="$(_boxa::cli_override_container "$@" 2>/dev/null || true)"
    _boxa::sweep_running_resource_limits "$exclude" || true
}

# Print "<text><name>, <name>" on stderr.
_boxa::note_containers() {
    local text="$1" names
    shift
    printf -v names '%s, ' "$@"
    printf '%s%s\n' "$text" "${names%, }" >&2
}

# The convergence sweep in front of `boxa ls`: the same work in the same order,
# but only within its share of the command's deadline. What did not fit or
# failed is named here and is due again at every later boxa command. The list
# is still useful then, so none of this changes the exit status.
_boxa::sweep_limits_before_list() {
    local _BOXA_DEADLINE_END_MS="$BOXA_LIST_SWEEP_SHARE_MS"
    _boxa::sweep_invocation_resource_limits "$@"

    if [ "$_BOXA_SWEEP_LIST_RC" -eq "$BOXA_BOUNDED_TIMED_OUT" ]; then
        echo "Memory limits were not checked, Docker did not answer in time. The next boxa command checks them again." >&2
    elif [ "$_BOXA_SWEEP_LIST_RC" -eq "$BOXA_BOUNDED_NOT_STARTED" ]; then
        echo "Memory limits were not checked, no time was left to ask Docker for the running Containers. The next boxa command checks them again." >&2
    elif [ "$_BOXA_SWEEP_LIST_RC" -ne 0 ]; then
        echo "Memory limits were not checked, Docker failed to list the running Containers. The next boxa command checks them again." >&2
    fi
    if [ "${#_BOXA_SWEEP_DEFERRED[@]}" -gt 0 ]; then
        _boxa::note_containers "Memory limits were not checked or updated in the time for this list, the next boxa command tries again: " \
            "${_BOXA_SWEEP_DEFERRED[@]}"
    fi
    if [ "${#_BOXA_SWEEP_UNCONFIRMED[@]}" -gt 0 ]; then
        _boxa::note_containers "Docker got a Memory limit update but did not confirm it in time, it may still take effect and the next boxa command checks it: " \
            "${_BOXA_SWEEP_UNCONFIRMED[@]}"
    fi
    if [ "${#_BOXA_SWEEP_UNCHECKED[@]}" -gt 0 ]; then
        _boxa::note_containers "Memory limits were not checked, Docker reported an error or the Container was removed or replaced meanwhile, the next boxa command checks again: " \
            "${_BOXA_SWEEP_UNCHECKED[@]}"
    fi
    if [ "${#_BOXA_SWEEP_FAILED[@]}" -gt 0 ]; then
        _boxa::note_containers "Docker failed to update the Memory limits, the next boxa command tries again: " \
            "${_BOXA_SWEEP_FAILED[@]}"
    fi
    if [ "${#_BOXA_SWEEP_DELETING[@]}" -gt 0 ]; then
        _boxa::note_containers "Memory limits were not checked, another boxa command is deleting the data of the Project or its lock cannot be read, the next boxa command checks again: " \
            "${_BOXA_SWEEP_DELETING[@]}"
    fi
}

# The same in front of `boxa stop`. Only what Docker gave no answer about is
# named, a failed check stays silent as in front of other commands.
_boxa::sweep_limits_before_stop() {
    local _BOXA_DEADLINE_END_MS="$BOXA_STOP_SWEEP_SHARE_MS"
    _boxa::sweep_invocation_resource_limits "$@"

    if [ "$_BOXA_SWEEP_LIST_RC" -eq "$BOXA_BOUNDED_TIMED_OUT" ]; then
        echo "Memory limits were not checked, Docker did not answer in time. The next boxa command checks them again." >&2
    elif [ "$_BOXA_SWEEP_LIST_RC" -eq "$BOXA_BOUNDED_NOT_STARTED" ]; then
        echo "Memory limits were not checked, no time was left to ask Docker for the running Containers. The next boxa command checks them again." >&2
    fi
    if [ "${#_BOXA_SWEEP_DEFERRED[@]}" -gt 0 ]; then
        _boxa::note_containers "Memory limits were not checked or updated in the $((BOXA_STOP_SWEEP_SHARE_MS / 1000)) s before the stop, the next boxa command tries again: " \
            "${_BOXA_SWEEP_DEFERRED[@]}"
    fi
    if [ "${#_BOXA_SWEEP_UNCONFIRMED[@]}" -gt 0 ]; then
        _boxa::note_containers "Docker got a Memory limit update but did not confirm it in time, it may still take effect and the next boxa command checks it: " \
            "${_BOXA_SWEEP_UNCONFIRMED[@]}"
    fi
}

_boxa::validate_auto_mode_args() {
    [ "$#" -gt 1 ] || return 0

    local target="$1" subcommand="$2"
    shift 2

    printf "Unexpected arguments after '%s': %s" "$target" "$subcommand" >&2
    [ "$#" -eq 0 ] || printf ' %s' "$@" >&2
    printf '\n' >&2

    case "$subcommand" in
        ls|mem|ssh|forge|stop|remove|port|ports|connect|connections|allow|deny|blocked|allow-for|agent-browser|mcp|cursor|code|t3|ssh-config|clip|claude-token|build|update|doctor|keep-awake|dns-install|dns-status|dns-uninstall|uninstall|prune|sync-skills|help)
            printf 'Did you mean: boxa %s' "$subcommand" >&2
            [ "$#" -eq 0 ] || printf ' %s' "$@" >&2
            printf ' %s\n' "$target" >&2
            ;;
    esac
    return 1
}

# Read the MEM cell of one listed Container into _BOXA_LIST_MEM_CELL and the
# reason for a missing value into _BOXA_LIST_MEM_STATE: ok, timeout, skipped
# (no time left), failed, unexplained (failed, no time left to ask why),
# stopped, gone or engine, which puts Docker's status in _BOXA_LIST_ENGINE_RC.
#
# Memory posture costs one read-only exec per running container, only when ls
# runs: the private cgroup namespace exposes the container's own memcg at the
# cgroup root (ADR 0020). The exec takes the immutable ID from the listing, so
# a Container recreated under the same name since then is never measured in
# place of the listed one.
_boxa::list_mem_probe() {
    local id="$1" probe rc=0 status
    _boxa::deadline_sample
    probe="$(docker exec -u root "$id" sh -c \
        'cat /sys/fs/cgroup/memory.current /sys/fs/cgroup/memory.max &&
         awk '\''$1 == "oom_kill" { print $2 }'\'' /sys/fs/cgroup/memory.events &&
         { awk '\''$1 == "inactive_file" || $1 == "active_file" ||
               $1 == "slab_reclaimable" { r += $2 } END { print r + 0 }'\'' \
             /sys/fs/cgroup/memory.stat 2>/dev/null || echo 0; }' \
        2>/dev/null)" || rc=$?

    if [ "$rc" -eq 0 ]; then
        _BOXA_LIST_MEM_STATE=ok
        _BOXA_LIST_MEM_CELL="$(_boxa::mem_cell "$probe")"
        [ "$_BOXA_LIST_MEM_CELL" = - ] || return 0
        _BOXA_LIST_MEM_STATE=failed
    elif [ "$rc" -eq "$BOXA_BOUNDED_TIMED_OUT" ]; then
        _BOXA_LIST_MEM_STATE=timeout
    elif [ "$rc" -eq "$BOXA_BOUNDED_NOT_STARTED" ]; then
        _BOXA_LIST_MEM_STATE=skipped
    else
        # The exec was refused. Ask what became of exactly this Container.
        rc=0
        status="$(docker ps -a --no-trunc --filter "id=$id" \
            --format '{{.Status}}' 2>/dev/null)" || rc=$?
        if [ "$rc" -eq "$BOXA_BOUNDED_NOT_STARTED" ]; then
            _BOXA_LIST_MEM_STATE=unexplained
        elif [ "$rc" -ne 0 ]; then
            _BOXA_LIST_MEM_STATE=engine
            _BOXA_LIST_ENGINE_RC="$rc"
        else
            case "$status" in
                '') _BOXA_LIST_MEM_STATE=gone ;;
                Up*) _BOXA_LIST_MEM_STATE=failed ;;
                *) _BOXA_LIST_MEM_STATE=stopped ;;
            esac
        fi
    fi

    case "$_BOXA_LIST_MEM_STATE" in
        timeout) _BOXA_LIST_MEM_CELL="unknown (no answer)" ;;
        skipped) _BOXA_LIST_MEM_CELL="unknown (not checked)" ;;
        failed|unexplained) _BOXA_LIST_MEM_CELL="unknown (read failed)" ;;
        stopped) _BOXA_LIST_MEM_CELL="not running now" ;;
        gone) _BOXA_LIST_MEM_CELL="removed meanwhile" ;;
        engine) _BOXA_LIST_MEM_CELL="unknown (Docker unavailable)" ;;
    esac
}

# Say on stderr that Docker gave no list. Docker's own error, if any, is
# already on the terminal.
_boxa::note_engine_unavailable() {
    local rc="$1" what="$2"
    if _boxa::bounded_gap "$rc"; then
        echo "Docker did not answer in time. $what" >&2
    else
        echo "Docker is not available. $what" >&2
    fi
}

# `boxa ls`. Runs under the deadline started at CLI entry, with every docker
# call bounded. The lists come first and the per-Container probes last, so
# slow probes can cost memory values but never a row. Fails when Docker itself
# gives no answer. A missing memory value is no failure, but it is named.
list_running_containers() {
    local running exited='' rc=0 exited_rc=0 result=0
    # Listing the ID in full gives later calls an identity that cannot be reused.
    running=$(docker ps --no-trunc --filter "name=^boxa-" \
        --format '{{.Names}}\t{{.Status}}\t{{.ID}}' | filter_user_containers) || rc=$?
    if [ "$rc" -ne 0 ]; then
        _boxa::note_engine_unavailable "$rc" "The state of your Projects is unknown."
        _boxa::bounded_gap "$rc" && rc=1
        return "$rc"
    fi
    exited=$(docker ps -a --no-trunc --filter "name=^boxa-" --filter "status=exited" \
        --format '{{.Names}}\t{{.Status}}\t{{.ID}}' | filter_user_containers) || exited_rc=$?

    # Lifetime OOM flags for the whole exited section in one batched inspect —
    # no exec on exited containers. A container removed between the ps
    # snapshot and the inspect just misses from the map (no marker);
    # the inspect still reports the survivors.
    local -A exited_oom=()
    local -a exited_ids=()
    local name status id flags='' flags_unknown='' iid iflag
    if [ "$exited_rc" -eq 0 ] && [ -n "$exited" ]; then
        while IFS=$'\t' read -r name status id; do
            exited_ids+=("$id")
        done <<< "$exited"
        rc=0
        flags=$(docker inspect --format $'{{.Id}}\t{{.State.OOMKilled}}' \
            "${exited_ids[@]}" 2>/dev/null) || rc=$?
        if _boxa::bounded_gap "$rc"; then
            flags_unknown=1
        fi
        while IFS=$'\t' read -r iid iflag; do
            [ -n "$iid" ] && exited_oom["$iid"]="$iflag"
        done <<< "$flags"
    fi

    local -a no_answer=() skipped=() unreadable=() unexplained=()
    local engine_lost='' scheme_unknown=''
    if [ -z "$running" ]; then
        echo "No running boxa containers."
    else
        local scheme="http://" project url
        # Same rule as boxa::url_scheme, plus the case without an answer.
        if boxa::https_active; then
            rc=0
            _boxa::traefik_has_https || rc=$?
            if [ "$rc" -eq 0 ]; then
                scheme="https://"
            elif _boxa::bounded_gap "$rc"; then
                scheme=''
                scheme_unknown=1
            fi
        fi
        printf '%-25s %-50s %-20s %s\n' "NAME" "URL" "STATUS" "MEM"
        while IFS=$'\t' read -r name status id; do
            project="${name#boxa-}"
            url="${scheme}$(boxa::route_host_display "$project" '<port>')"
            # Without an engine every further probe would fail the same way.
            [ -n "$engine_lost" ] || _boxa::list_mem_probe "$id"
            case "$_BOXA_LIST_MEM_STATE" in
                timeout) no_answer+=("$name") ;;
                skipped) skipped+=("$name") ;;
                failed) unreadable+=("$name") ;;
                unexplained) unexplained+=("$name") ;;
                engine) engine_lost="$_BOXA_LIST_ENGINE_RC" ;;
            esac
            # MEM sits last: the OOM marker's "×" is multibyte and would skew
            # printf's byte-counted padding of any column after it.
            printf '%-25s %-50s %-20s %s\n' "$name" "$url" "$status" \
                "$_BOXA_LIST_MEM_CELL"
        done <<< "$running"
    fi

    if [ -n "$exited" ]; then
        local marker
        echo ""
        echo "Exited (use 'boxa <name>' to restart):"
        while IFS=$'\t' read -r name status id; do
            marker="$(_boxa::exited_oom_marker "${exited_oom[$id]:-}" "${name#boxa-}")"
            if [ -n "$marker" ]; then
                printf '  %-25s %-28s %s\n' "$name" "$status" "$marker"
            else
                printf '  %-25s %s\n' "$name" "$status"
            fi
        done <<< "$exited"
    fi

    # What the list could not show. Values above are marked, never guessed.
    if [ "${#no_answer[@]}" -gt 0 ]; then
        _boxa::note_containers "Incomplete: no answer within $((BOXA_DOCKER_PROBE_LIMIT_MS / 1000)) s, the Container may be frozen by memory pressure: " \
            "${no_answer[@]}"
    fi
    if [ "${#skipped[@]}" -gt 0 ]; then
        _boxa::note_containers "Incomplete: memory not checked, the $((BOXA_LIST_TOTAL_MS / 1000)) s for the whole list ran out: " \
            "${skipped[@]}"
    fi
    if [ "${#unreadable[@]}" -gt 0 ]; then
        _boxa::note_containers "Incomplete: memory could not be read: " "${unreadable[@]}"
    fi
    if [ "${#unexplained[@]}" -gt 0 ]; then
        _boxa::note_containers "Incomplete: memory could not be read and no time was left to ask Docker why: " \
            "${unexplained[@]}"
    fi
    if [ -n "$scheme_unknown" ]; then
        echo "Incomplete: URLs have no http:// or https://, Docker did not say in time whether HTTPS is running." >&2
    fi
    if [ -n "$flags_unknown" ]; then
        echo "Incomplete: exited Containers were not checked for OOM kills." >&2
    fi
    if [ "$exited_rc" -ne 0 ]; then
        _boxa::note_engine_unavailable "$exited_rc" "Exited Containers are not listed."
        result=1
    fi
    if [ -n "$engine_lost" ]; then
        _boxa::note_engine_unavailable "$engine_lost" "It stopped answering during the list, the rows show the last known state."
        result=1
    fi
    return "$result"
}

# Print a heads-up when an allow-for window is currently live in any
# running boxa container. Called from MODE=allow and MODE=deny so the
# user knows the allowlist edit they just made interacts with the
# transient harvest pool (ADR 0009).
#
# $1 = the affected domain  (just for the message body)
# $2 = action — "allow" or "deny"
#
# Cost: one `docker exec` per running container. Acceptable: allow/deny is
# a single human-driven operation; nobody runs it in a hot loop. The probe
# is read-only (`-u node`, `test -f`, `cut`).
warn_if_allow_for_active() {
    local domain="$1" action="$2"
    local containers
    containers=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
    [ -z "$containers" ] && return 0

    local c exp_iso exp_hhmm
    while IFS= read -r c; do
        [ -z "$c" ] && continue
        exp_iso=$(docker exec -u node "$c" bash -c '
            f=/etc/boxa-shared/.allow-for.state
            [ -f "$f" ] || exit 1
            exp=$(grep -E "^expires_at=" "$f" | head -1 | cut -d= -f2-)
            [ -n "$exp" ] || exit 1
            now=$(date +%s)
            target=$(date -d "$exp" +%s 2>/dev/null) || exit 1
            [ "$now" -lt "$target" ] || exit 1
            echo "$exp"
        ' 2>/dev/null) || continue
        exp_hhmm=$(date -d "$exp_iso" +%H:%M 2>/dev/null || echo "$exp_iso")
        case "$action" in
            allow)
                echo "Note: allow-for window is active in ${c} until ${exp_hhmm}."
                echo "  ${domain} is being permanently allowed; effect is identical after the window closes."
                ;;
            deny)
                echo "Note: allow-for window is active in ${c} until ${exp_hhmm}."
                echo "  ${domain} remains accepted via harvest-pool until the window closes."
                echo "  Use 'boxa allow-for --stop' to close the window immediately."
                ;;
        esac
    done <<< "$containers"
}

# Trigger dnsmasq config reload in all running boxa containers.
# Implementation lives in /usr/local/bin/boxa-firewall-reload (in the image);
# this is just the per-container fan-out.
#
# Usage:
#   reload_firewall_in_containers                  # plain reload
#   reload_firewall_in_containers allow <domain>   # warm DNS cache for new domain
#   reload_firewall_in_containers deny  "<doms>"   # space-separated domains to drop from ipset
reload_firewall_in_containers() {
    local action="${1:-}"
    local domains="${2:-}"
    local containers
    containers=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
    [ -z "$containers" ] && return 0
    while IFS= read -r container; do
        if docker exec -u root "$container" /usr/local/bin/boxa-firewall-reload "$action" "$domains"; then
            echo "  Reloaded: $container"
        else
            echo "  Failed: $container" >&2
        fi
    done <<< "$containers"
}

# Thin wrapper around picker::one for boxa containers.
# $1 = prompt text, $2 = optionally "with_all" to add the "stop all" sentinel
# at the end, so that Enter alone never stops everything,
# $3 = optional text above the choices.
# Returns selected name on stdout, 1 on cancel/empty.
# Usage: pick_container <prompt> [with_all] [header] [names]
# With [names], also empty ones, Docker is not asked.
pick_container() {
    local prompt="$1" with_all="${2:-}" header="${3:-}"
    local running
    if [ "$#" -ge 4 ]; then
        running="$4"
    else
        running=$(docker ps -a --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
    fi

    if [ -z "$running" ]; then
        echo "No boxa containers." >&2
        return 1
    fi

    local args=(--prompt "$prompt")
    [ "$with_all" = "with_all" ] && args+=(--last-option "* Stop all")
    [ -n "$header" ] && args+=(--header "$header")
    printf '%s\n' "$running" | picker::one "${args[@]}"
}

# List the data that `boxa stop --clean` and `boxa remove` delete, one item per
# line, for the question before it.
project_data_list() {
    local suffix
    for suffix in "${BOXA_PROJECT_VOLUME_SUFFIXES[@]}"; do
        case "$suffix" in
            history) echo "  - shell history" ;;
            docker)  echo "  - the inner Docker: images and volumes, also databases in them" ;;
            gh)      echo "  - the gh login" ;;
            glab)    echo "  - the glab login" ;;
            jobs)    echo "  - Jobs" ;;
            t3)      echo "  - T3 data: threads, settings, worktrees" ;;
            *)       echo "  - $suffix" ;;
        esac
    done
    echo "  - routes and HTTPS files"
}

# Open an IDE attached to a boxa container ($1 = cursor|code, $2 = optional target).
attach_ide() {
    local ide="$1" target="${2:-}"
    local binary display_name install_hint
    case "$ide" in
        cursor)
            binary=cursor
            display_name="Cursor"
            install_hint="Cursor → Cmd+Shift+P → 'Install cursor command in PATH'"
            ;;
        code)
            binary=code
            display_name="VS Code"
            install_hint="VS Code → Cmd+Shift+P → 'Install code command in PATH'"
            ;;
        *)
            echo "Unknown IDE: $ide" >&2
            exit 1
            ;;
    esac

    if ! command -v "$binary" &>/dev/null; then
        echo "Error: '$binary' CLI not found in PATH." >&2
        echo "Install it: $install_hint" >&2
        exit 1
    fi

    if [ -n "$target" ]; then
        boxa::names_from_token "$target"
    else
        boxa::names_from_path "$(pwd)"
    fi
    local container="$BOXA_CONTAINER_NAME"

    if ! docker ps --filter "name=^${container}$" --format '{{.Names}}' | grep -q .; then
        echo "Container $container is not running." >&2
        container=$(pick_container "Select container: ") || exit 1
    fi

    local hostpath
    hostpath=$(docker exec "$container" sh -c 'printf %s "$BOXA_PROJECT_HOST_PATH"' 2>/dev/null || true)
    if [ -z "$hostpath" ]; then
        echo "Container $container predates Phase 2 layout (ADR 0004)." >&2
        echo "Restart it to pick up the new mount: boxa stop $container && boxa" >&2
        exit 1
    fi
    protection::refuse_unprotected_running "$container" "$hostpath" || exit 1
    protection::ensure_server

    local attach_json="{\"containerName\":\"/${container}\"}"
    local hex
    if command -v xxd &>/dev/null; then
        hex=$(printf '%s' "$attach_json" | xxd -p | tr -d '\n')
    else
        hex=$(printf '%s' "$attach_json" | od -A n -t x1 | tr -d ' \n')
    fi
    local encoded_path folder_uri
    encoded_path=$(url_encode_path "$hostpath")
    folder_uri="vscode-remote://attached-container+${hex}${encoded_path}"

    echo "Opening $display_name attached to $container..."
    "$binary" --folder-uri "$folder_uri"
}

# --- Emergency stop (ADR 0035, fifth amendment) ------------------------------
# `boxa stop <project> --force` is the last resort for the Container of one
# Project that does not answer. It does none of the work of the ordinary stop:
# no exec, no closeout, no inner cleanup, no removal, no cleanup of files. A
# person types the name of the Project on a terminal, then Docker gets one
# `docker stop` by the full ID. The Container and all volumes stay. The only
# Docker calls are at most three queries and that one stop, under one total
# limit that leaves out the time of the person.
#
# _boxa::stop_force runs in the main shell. The functions that call Docker run
# guarded and read its variables:
#   force_project    name of the Project, as typed
#   force_container  boxa-<project>
#   force_answer     the whole answer to the first query, state `running`
#   force_id         full ID from it
#   force_started    start time from it
#   force_path       Project path from it
#   force_alias      where this distribution has the mount that Docker Desktop in
#                    WSL2 made for the Project path, empty for a direct mount
#   force_look       the directory that the first look found there, as
#                    `<major>:<minor> <inode>`, or `direct` for a direct mount

# What a query prints, one value in a line:
#
#   id <full ID>
#   name /boxa-<project>
#   started <time>
#   state <state>
#   hostname <JSON string>
#   env <JSON string>       only BOXA_PROJECT_NAME and BOXA_PROJECT_HOST_PATH
#   bind <JSON string>      every -v of the Container
#   auto <true or false>    does Docker remove the Container when it ends, --rm
#   end
#
# The filter runs in the Docker client, so no other variable reaches this
# process. JSON keeps a newline in a value from looking like a line of its own.
# `json`, `split` and `println` are functions of Docker's --format, not of Go.
# The template was run on the Docker CLI and engine 29.10.2 inside a Boxa
# Container, on an offline inner container, by its name and by its full ID. On
# Docker Desktop 29.10.1 in WSL2 it showed all marks of real Containers, but the
# source of the Project path was translated, see _boxa::stop_force_read. Not
# checked: other installations, native Linux, macOS, and an engine that really
# hangs.
_BOXA_STOP_FORCE_TEMPLATE='{{println "id" .Id}}{{println "name" .Name}}'
_BOXA_STOP_FORCE_TEMPLATE+='{{println "started" .State.StartedAt}}{{println "state" .State.Status}}'
_BOXA_STOP_FORCE_TEMPLATE+='{{println "hostname" (json .Config.Hostname)}}'
_BOXA_STOP_FORCE_TEMPLATE+='{{range .Config.Env}}{{if eq (index (split . "=") 0) "BOXA_PROJECT_NAME" "BOXA_PROJECT_HOST_PATH"}}{{println "env" (json .)}}{{end}}{{end}}'
_BOXA_STOP_FORCE_TEMPLATE+='{{range .HostConfig.Binds}}{{println "bind" (json .)}}{{end}}'
_BOXA_STOP_FORCE_TEMPLATE+='{{println "auto" (json (index .HostConfig "AutoRemove"))}}end'

# A directory as a look at the Project path gives it, `<major>:<minor> <inode>`.
_BOXA_STOP_FORCE_DIRECTORY='[0-9]{1,10}:[0-9]{1,10} [0-9]{1,20}'

# Refuse before any Docker call.
# Usage: _boxa::stop_force_refuse <reason>
_boxa::stop_force_refuse() {
    printf 'ERROR: %s Nothing was stopped.\n  Usage: boxa stop <project> --force\n' "$1" >&2
    exit 1
}

# Print the command that reads the state of <Container>.
_boxa::stop_force_check() {
    printf "docker inspect --type container -f '{{.State.Status}}' %s" "$1"
}

# Say why there is no confirmed end, what was not done and how to check it.
# Usage: _boxa::stop_force_note <label> <reason> <what was not done> [Container]
_boxa::stop_force_note() {
    printf '%s: %s\n  %s\n  Check: %s\n' "$1" "$2" "$3" \
        "$(_boxa::stop_force_check "${4:-$force_id}")" >&2
}

# Put what is left of the total limit into force_left_ms. Returns 1 when that
# is not enough for any call.
_boxa::stop_force_left() {
    _boxa::deadline_sample
    force_left_ms=$((_BOXA_DEADLINE_END_MS - _BOXA_DEADLINE_ELAPSED_MS - BOXA_BOUNDED_GRACE_MS))
    [ "$force_left_ms" -gt 0 ]
}

# Run one Docker call with the smaller of <limit_ms> and what is left of the
# total. Its errors go to the terminal.
# Usage: _boxa::stop_force_docker <limit_ms> <docker arguments>...
_boxa::stop_force_docker() {
    local limit_ms="$1" force_left_ms
    shift
    _boxa::stop_force_left || return "$BOXA_BOUNDED_NOT_STARTED"
    [ "$limit_ms" -le "$force_left_ms" ] || limit_ms="$force_left_ms"
    # The limit fits. A second look at the deadline a moment later would refuse
    # a call that uses all of the rest.
    local _BOXA_DEADLINE_END_MS=''
    _boxa::bounded_call "$limit_ms" docker "$@"
}

# Usage: _boxa::stop_force_query <Container name or full ID>
_boxa::stop_force_query() {
    _boxa::stop_force_docker "$BOXA_DOCKER_QUERY_LIMIT_MS" \
        inspect --type container -f "$_BOXA_STOP_FORCE_TEMPLATE" "$1"
}

# Is <answer> the Container of $force_project? The name alone proves nothing, so
# the marks that `docker run` below gives to every such Container must agree with
# it and with each other. Sets force_id, force_started, force_state, force_path
# and force_alias, or force_reason and returns 1. Anything unexpected is a no.
#
# Docker Desktop in WSL2 gives the Project path as the source of its mount in a
# translated form. This reads only text, so it takes exactly that form and sets
# force_alias. Then the answer alone proves nothing about the path:
# _boxa::stop_force_prove_alias must agree too.
#
# With `exact` the directory of the Project path must have the name as it is. Only
# _boxa::stop_prove_legacy asks for that, for a name that boxa::sanitize changes.
# Usage: _boxa::stop_force_read <answer> [exact]
_boxa::stop_force_read() {
    local line index last name_marks=0 other_name=0 path_marks=0 path_binds=0 data_binds=0
    local text='([^"\\[:cntrl:]]|\\["\\])*' docker_volume backslash=$'\\' path_project
    local zero='^0001-01-01T00:00:00(\.0+)?(Z|[+-]00:00)$'
    local states='^state (created|running|paused|restarting|removing|exited|dead)$'
    local shared=wsl/docker-desktop-bind-mounts
    local translated="^bind \"/run/desktop/mnt/host/$shared/([A-Za-z0-9_-][A-Za-z0-9._-]*/[0-9a-f]{64}):"
    local -a lines=()
    docker_volume="$(boxa::volume_name "$force_project" docker)"
    mapfile -t lines <<< "$1"
    last=$((${#lines[@]} - 1))
    force_reason="the answer of Docker is incomplete or has an unexpected form"
    [ "$last" -ge 6 ] && [ "${lines[last]}" = end ] || return 1
    [[ "${lines[last - 1]}" =~ ^auto\ (true|false)$ ]] || return 1
    [[ "${lines[0]}" =~ ^id\ ([0-9a-f]{64})$ ]] || return 1
    force_id="${BASH_REMATCH[1]}"
    [[ "${lines[2]}" == "started "* ]] || return 1
    force_started="${lines[2]#started }"
    _boxa::stop_valid_time "$force_started" || return 1
    [[ "${lines[3]}" =~ $states ]] || return 1
    force_state="${BASH_REMATCH[1]}"
    force_path='' force_alias=''
    for ((index = 5; index < last - 1; index++)); do
        line="${lines[index]}"
        [[ "$line" =~ ^(env|bind)\ \"$text\"$ ]] || return 1
        case "$line" in
            'env "BOXA_PROJECT_NAME='*)
                name_marks=$((name_marks + 1))
                [ "$line" = "env \"BOXA_PROJECT_NAME=$force_project\"" ] || other_name=1
                ;;
            'env "BOXA_PROJECT_HOST_PATH='*)
                path_marks=$((path_marks + 1))
                force_path="${line#*=}"
                force_path="${force_path%\"}"
                ;;
            env*) return 1 ;;
            # The template prints the path before the binds.
            "bind \"$force_path:$force_path\"") path_binds=$((path_binds + 1)) ;;
            "bind \"$docker_volume:/home/node/.local/share/docker\"") data_binds=$((data_binds + 1)) ;;
            *)
                if [[ "$line" =~ $translated ]] \
                    && [ "$line" = "${BASH_REMATCH[0]}$force_path\"" ]; then
                    path_binds=$((path_binds + 1))
                    force_alias="/mnt/$shared/${BASH_REMATCH[1]}"
                fi
                ;;
        esac
    done
    force_reason="Docker gave another name for it"
    [ "${lines[1]}" = "name /$force_container" ] || return 1
    force_reason="its hostname is not $force_project"
    [ "${lines[4]}" = "hostname \"$force_project\"" ] || return 1
    force_reason="it does not have exactly one BOXA_PROJECT_NAME=$force_project"
    [ "$name_marks:$other_name" = 1:0 ] || return 1
    force_reason="it does not have exactly one BOXA_PROJECT_HOST_PATH with an absolute path"
    [ "$path_marks" -eq 1 ] && [[ "$force_path" == /* ]] || return 1
    # The escapes that $text lets through are \\ and \". No newline gets here.
    force_path=${force_path//"$backslash$backslash"/$'\n'}
    force_path=${force_path//"$backslash\""/'"'}
    force_path=${force_path//$'\n'/"$backslash"}
    force_reason="its Project path does not belong to the Project $force_project"
    if [ "${2:-}" = exact ]; then
        path_project="${force_path##*/}"
    else
        path_project="$(boxa::names_from_path "$force_path" && printf '%s' "$BOXA_PROJECT_NAME")"
    fi
    [ "$path_project" = "$force_project" ] || return 1
    force_reason="the Project path is not mounted at the same path"
    [ "$path_binds" -eq 1 ] || return 1
    force_reason="the volume $docker_volume is not mounted for its inner Docker"
    [ "$data_binds" -eq 1 ] || return 1
    force_reason="it has no start time, so it was never started"
    [[ ! "$force_started" =~ $zero ]] || return 1
    force_reason="Docker removes it when it ends (--rm), so it would not be kept"
    [ "${lines[last - 1]}" = "auto false" ] || return 1
    force_reason=''
}

# Is $force_alias a mount of the directory $force_path in this distribution?
# Called only when the answer of Docker has the translated form. The whole look is
# lib/stop-force-proof.sh in a process of its own, so nothing of it can wait past
# the limit. Its output is only compared. Returns 0 with the directory in
# force_look, or 1 with force_reason. Anything unexpected is a no.
_boxa::stop_force_prove_alias() {
    local proof='' rc=0
    force_look=''
    proof="$(_boxa::bounded_call "$BOXA_STOP_FORCE_PROOF_LIMIT_MS" \
        "$BASH" "$BOXA_DIR/lib/stop-force-proof.sh" "$force_alias" "$force_path" 2>/dev/null)" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        force_reason="the translated source of its Project path could not be verified in time"
        return 1
    fi
    if [ "$rc" -eq 0 ] && [[ "$proof" =~ ^same\ ($_BOXA_STOP_FORCE_DIRECTORY)$ ]]; then
        force_look="${BASH_REMATCH[1]}"
        force_reason=''
        return 0
    fi
    case "$rc:$proof" in
        "0:no platform")
            force_reason="Docker gave a translated source for its Project path, and that can be verified only in WSL2" ;;
        "0:no table")
            force_reason="the mount table of this WSL distribution is not readable or has an unexpected form" ;;
        "0:no mixed")
            force_reason="this WSL distribution has different mounts at the translated source of its Project path" ;;
        "0:no unmounted")
            force_reason="the translated source of its Project path is not a mount in this WSL distribution" ;;
        "0:no other")
            force_reason="the translated source of its Project path is a mount of something else" ;;
        "0:no unread")
            force_reason="the translated source of its Project path or the path itself could not be read" ;;
        "0:no differ")
            force_reason="the translated source of its Project path is not the same directory as that path" ;;
        "0:no device")
            force_reason="the translated source of its Project path is not on the device that the mount table gives for it" ;;
        *)
            force_reason="the check of the translated source of its Project path gave no usable answer" ;;
    esac
    return 1
}

# The second look: is it still the directory of the first one, in $force_look?
# Another directory can be behind both paths by now, and Docker says the same.
# Returns 0, or 1 with force_reason.
_boxa::stop_force_prove_again() {
    local first="$force_look"
    _boxa::stop_force_prove_alias || return 1
    [ "$force_look" != "$first" ] || return 0
    force_reason="the translated source of its Project path is not the directory of the first look any more"
    return 1
}

# Is <answer> the confirmed run of the confirmed Container, with nothing but its
# state changed? Then the state goes into force_state.
# Usage: _boxa::stop_force_same_run <answer>
_boxa::stop_force_same_run() {
    local running=$'\nstate running\n' now expected
    for force_state in running exited dead paused restarting removing created; do
        now=$'\nstate '"$force_state"$'\n'
        expected=${force_answer/"$running"/"$now"}
        [ "$1" != "$expected" ] || return 0
    done
    force_state=''
    return 1
}

# The first query, by name. Only when it is a running Container that is verified
# as the one of the Project, this prints `look <force_look>` and below it the
# answer. The first line is always ours, so no text of Docker can be taken for it.
_boxa::stop_force_identify() {
    local answer='' rc=0 undone="No stop was sent." force_reason
    local force_id='' force_started force_state force_path force_alias force_look=direct
    answer="$(_boxa::stop_force_query "$force_container")" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        _boxa::stop_force_note UNKNOWN \
            "Docker did not answer in time about $force_container." "$undone" "$force_container"
        return 1
    elif [ "$rc" -ne 0 ]; then
        _boxa::stop_force_note ERROR \
            "Docker answered with an error about $force_container. Its message is above. Either there is no such Container or Docker cannot say." \
            "$undone" "$force_container"
        return 1
    elif ! _boxa::stop_force_read "$answer" \
        || { [ -n "$force_alias" ] && ! _boxa::stop_force_prove_alias; }; then
        _boxa::stop_force_note UNVERIFIED \
            "$force_container is not verified as the Container of the Project $force_project: $force_reason." \
            "$undone" "$force_container"
        return 1
    fi
    case "$force_state" in
        running) printf 'look %s\n%s\n' "$force_look" "$answer" ;;
        exited|dead)
            _boxa::stop_force_note ERROR \
                "$force_container has already ended, its state is $force_state." \
                "Nothing was done. To remove it: boxa stop $force_project"
            return 1
            ;;
        *)
            _boxa::stop_force_note ERROR \
                "$force_container is not running, its state is $force_state. The emergency stop is only for a running Container." \
                "$undone"
            return 1
            ;;
    esac
}

# After the confirmation: check the target again, send the one stop and look
# once at what became of it. Returns 0 only for a confirmed end. The recovery of
# an ordinary stop ends here too, see _boxa::recover_act. The report lines are for
# that one only.
#
# Docker has no "stop this ID only if it is still this run". A Container that is
# started again between the check and the stop is stopped.
_boxa::stop_force_confirmed() {
    local answer='' rc=0 stopped=answered reason='' undone="No stop was sent."
    local force_state force_left_ms
    answer="$(_boxa::stop_force_query "$force_id")" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        _boxa::stop_force_note UNKNOWN \
            "Docker did not answer in time whether $force_container is still the Container shown above." "$undone"
        return 1
    elif [ "$rc" -ne 0 ]; then
        _boxa::stop_force_note UNVERIFIED \
            "Docker answered with an error when asked again about $force_container. It may be gone." "$undone"
        return 1
    elif ! _boxa::stop_force_same_run "$answer"; then
        _boxa::stop_force_note UNVERIFIED \
            "$force_container is not as shown above any more. It was started again or changed, or the answer of Docker is unusable." "$undone"
        return 1
    fi
    case "$force_state" in
        running) ;;
        exited|dead)
            _boxa::stop_force_note ERROR \
                "$force_container has ended meanwhile, its state is $force_state." \
                "Nothing was done. $undone"
            return 1
            ;;
        *)
            _boxa::stop_force_note ERROR \
                "$force_container is not running any more, its state is $force_state." "$undone"
            return 1
            ;;
    esac
    # The answer of Docker does not show a change of the mount in this distribution.
    # So look again, it must be the directory that was confirmed. This is only about
    # the target of the stop. What the stop did is judged from Docker's answer alone.
    if [ -n "$force_alias" ] && ! _boxa::stop_force_prove_again; then
        _boxa::stop_force_note UNVERIFIED \
            "$force_container is not verified any more as the Container of the Project $force_project: $force_reason." "$undone"
        return 1
    fi
    if ! _boxa::main_runs; then
        reason="The boxa process was ended meanwhile."
    elif ! _boxa::stop_force_left; then
        reason="The time limit of all Docker calls of this command is used up."
    fi
    if [ -n "$reason" ]; then
        _boxa::stop_force_note UNKNOWN "$reason" "$undone"
        return 1
    fi

    # From here on the stop may have reached Docker, whatever happens to its client.
    _boxa::stop_report "$force_id" emergency sent
    # Said before the stop, because nothing can be said after an interrupt.
    printf 'Sending one docker stop with a grace of %s s to %s. An interrupt does not take it back.\n  Check after an interrupt: %s\n' \
        "$BOXA_STOP_FORCE_GRACE_S" "$force_container" "$(_boxa::stop_force_check "$force_id")" >&2
    _boxa::stop_force_docker "$BOXA_STOP_FORCE_LIMIT_MS" \
        stop -t "$BOXA_STOP_FORCE_GRACE_S" "$force_id" > /dev/null || rc=$?
    if _boxa::bounded_gap "$rc"; then
        stopped=silent
    elif [ "$rc" -ne 0 ]; then
        stopped=error
    fi
    undone="No second stop and no kill was sent. The Container was not removed."

    rc=0 answer=''
    answer="$(_boxa::stop_force_query "$force_id")" || rc=$?
    if _boxa::bounded_gap "$rc"; then
        _boxa::stop_report "$force_id" emergency unknown
        case "$stopped" in
            silent)
                _boxa::stop_force_note UNKNOWN \
                    "Docker did not confirm in time that $force_container stopped, and it does not say its state. It may still stop later." "$undone"
                ;;
            error)
                _boxa::stop_force_note UNVERIFIED \
                    "Docker answered the stop of $force_container with an error and did not say in time whether it has ended." "$undone"
                ;;
            *)
                _boxa::stop_force_note UNVERIFIED \
                    "Docker answered the stop of $force_container, but did not say in time whether it has ended." "$undone"
                ;;
        esac
        return 1
    elif [ "$rc" -ne 0 ] || ! _boxa::stop_force_same_run "$answer"; then
        _boxa::stop_report "$force_id" emergency unknown
        _boxa::stop_force_note UNVERIFIED \
            "The end of $force_container is not verified. After the stop Docker does not show the same run of it any more: it is gone, started again or changed, or the answer is unusable." "$undone"
        return 1
    fi
    case "$force_state:$stopped" in
        exited:error|dead:error)
            _boxa::stop_report "$force_id" emergency unknown
            _boxa::stop_force_note ERROR \
                "$force_container has ended, but Docker answered its stop with an error. So it is not confirmed that this stop ended it." "$undone"
            ;;
        exited:*|dead:*)
            if _boxa::main_runs; then
                _boxa::stop_report "$force_id" emergency stopped
                _boxa::stop_force_report "$stopped"
                return 0
            fi
            _boxa::stop_force_note UNKNOWN "The boxa process was ended meanwhile." "$undone"
            ;;
        *:silent)
            _boxa::stop_report "$force_id" emergency pending
            _boxa::stop_force_note UNKNOWN \
                "Docker did not confirm in time that $force_container stopped. Its state is still $force_state. It may still stop later." "$undone"
            ;;
        *:error)
            _boxa::stop_report "$force_id" emergency refused
            _boxa::stop_force_note ERROR \
                "Docker refused the stop of $force_container. Its message is above. The state is still $force_state." "$undone"
            ;;
        *)
            _boxa::stop_report "$force_id" emergency unknown
            _boxa::stop_force_note UNVERIFIED \
                "Docker answered the stop of $force_container without an error, but its state is still $force_state." "$undone"
            ;;
    esac
    return 1
}

# The confirmed end. `boxa` starts only a Container in the state `exited`
# again, see restart_exited_container. The advice never has the name of the
# Project as the first argument of `boxa`, because a Project can have the name of
# a command, like `uninstall`. It has no command with the Project path either.
# The caller gives in force_skipped what was not done.
# Usage: _boxa::stop_force_report <answered|silent>
_boxa::stop_force_report() {
    local folder="check that the Project path shown above is still the folder
    of this Project, open that folder and only there run plain \`boxa\`, with no
    argument."
    echo "Stopped by force: $force_container. The Container and all volumes were kept."
    [ "$1" != silent ] \
        || echo "  Docker did not confirm the stop in time, but the Container has ended."
    cat <<EOF
$force_skipped
  Look at it first:
    docker inspect --type container -f '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}} {{.State.FinishedAt}}' $force_id
    docker logs --tail 200 $force_id
  Then go on. The volumes are kept:
EOF
    if [ "$force_state" = exited ]; then
        cat <<EOF
  - To start it again, $folder
    If it lacks a mount or Docker cannot start it, Boxa removes it and creates a
    new one.
EOF
    else
        cat <<EOF
  - Its state is $force_state, so it cannot be started again. For a new one, first
    remove it as shown below. Then $folder
EOF
    fi
    cat <<EOF
  - boxa stop $force_project
    Archives OOM events, closes an Agent-browser session that is left on the host
    and removes the Container, without the inner cleanup.
  The Inner containers were not shut down cleanly. After the next start look at
  them and at their data in the Container: docker ps -a
EOF
}

# True in a Boxa Container. The variables can be gone there, the identity file
# (ADR 0011) stays. boxa itself uses these variables later, so ask this first.
_boxa::stop_in_box() {
    [ -n "${BOXA_PROJECT_HOST_PATH+set}${BOXA_PROJECT_NAME+set}" ] \
        || [ -e /etc/boxa/identity.json ] || [ -L /etc/boxa/identity.json ]
}

# Read what _boxa::stop_force_identify printed into force_answer, force_look and
# the values of the answer. Returns 1 with force_reason.
# Usage: _boxa::stop_force_take <its output>
_boxa::stop_force_take() {
    # The first line is the look, the rest is the answer of Docker as it was. A
    # translated path must come with a directory and a direct one without.
    force_look="${1%%$'\n'*}"
    force_answer="${1#*$'\n'}"
    _boxa::stop_force_read "$force_answer" || return 1
    if [ -z "$force_alias" ] && [ "$force_look" = "look direct" ]; then
        force_look=direct
    elif [ -n "$force_alias" ] && [[ "$force_look" =~ ^look\ ($_BOXA_STOP_FORCE_DIRECTORY)$ ]]; then
        force_look="${BASH_REMATCH[1]}"
    else
        force_reason="the result of the first look at its Project path is missing or has an unexpected form"
        return 1
    fi
}

# The whole command. Always ends the process.
# Usage: _boxa::stop_force <arguments after `stop`>
_boxa::stop_force() {
    local arg flags=0 spent_ms shown header
    local force_project force_container force_answer force_reason
    local force_id force_started force_state force_path force_alias force_look
    local force_skipped="  Skipped: the inner cleanup, the closeout of Allow-for and Agent-browser, the
  archive of OOM events, and the cleanup of routes and of idle Traefik and DNS."
    local -a typed=()

    for arg in "$@"; do
        case "$arg" in -h|--help) show_command_help stop ;; esac
    done
    for arg in "$@"; do
        case "$arg" in
            --force) flags=$((flags + 1)) ;;
            -*)
                printf -v shown '%q' "$arg"
                _boxa::stop_force_refuse "The emergency stop does not take $shown."
                ;;
            *) typed+=("$arg") ;;
        esac
    done
    [ "$flags" -eq 1 ] || _boxa::stop_force_refuse "The emergency stop takes --force only once."
    [ "${#typed[@]}" -ne 0 ] \
        || _boxa::stop_force_refuse "The emergency stop needs the name of the Project."
    [ "${#typed[@]}" -eq 1 ] || _boxa::stop_force_refuse "The emergency stop takes only one Project."
    force_project="${typed[0]}"
    if ! boxa::is_project_name "$force_project"; then
        printf -v shown '%q' "$force_project"
        _boxa::stop_force_refuse "$shown is not the exact name of a Project."
    fi
    if _boxa::stop_in_box; then
        _boxa::stop_force_refuse "The emergency stop works only on the host, not in a Boxa Container."
    fi
    if [ ! -t 1 ] || ! picker::has_terminal; then
        _boxa::stop_force_refuse "The emergency stop needs a terminal, because a person must confirm it."
    fi
    force_container="$(boxa::names_from_token "$force_project" && printf '%s' "$BOXA_CONTAINER_NAME")"

    _boxa::deadline_start "$BOXA_STOP_FORCE_TOTAL_MS"
    _boxa::capture_guarded _boxa::stop_force_identify
    [ "$_BOXA_GUARDED_RC" -eq 0 ] || exit 1
    if ! _boxa::stop_force_take "$_BOXA_GUARDED_OUT"; then
        _boxa::stop_force_note UNVERIFIED \
            "$force_container is not verified as the Container of the Project $force_project: $force_reason." \
            "No stop was sent." "$force_container"
        exit 1
    fi
    _boxa::deadline_sample
    spent_ms="$_BOXA_DEADLINE_ELAPSED_MS"

    header="Emergency stop of the Project $force_project
  Container:    $force_container
  Full ID:      $force_id
  Started:      $force_started
  Project path: $force_path

This is a last resort for a Container that does not answer.
All agents and terminals in it end.
Services and Inner containers are ended without their Compose shutdown and
without their own stop grace. Docker ends everything after $BOXA_STOP_FORCE_GRACE_S s.
Writes in progress and unsaved work can be lost.
Skipped: the inner cleanup, the closeout of Allow-for and Agent-browser, the
archive of OOM events, the removal of the Container, and the cleanup of routes
and of idle Traefik and DNS.
The Container and all volumes are kept."
    # Ctrl-C is a cancel like the others and ends with 1.
    trap 'exit 1' INT
    picker::confirm --header "$header" \
        --prompt "Type the name of the Project ($force_project) to stop it by force. Anything else cancels:" \
        --expect "$force_project" \
        --refusal "Cancelled. No stop was sent."$'\n'"  Check: $(_boxa::stop_force_check "$force_id")" \
        || exit 1
    trap - INT

    # The time of the person does not count.
    _boxa::deadline_start "$((BOXA_STOP_FORCE_TOTAL_MS - spent_ms))"
    _boxa::run_guarded _boxa::stop_force_confirmed
    exit "$_BOXA_GUARDED_RC"
}

# The gate. Everything above only defines functions and values, and everything
# below has an effect: the sweeps, the parser, the shared config. A `stop` with
# --force among its arguments never gets there, so a refusal cannot become an
# ordinary stop or a picker.
if [ "${1:-}" = stop ]; then
    # All arguments, `stop` too: "${@:2}" is never expanded when it is empty.
    for _stop_force_arg in "$@"; do
        if [ "$_stop_force_arg" = --force ]; then
            _boxa::stop_force "${@:2}"
        fi
    done
    unset _stop_force_arg
    STOP_ON_HOST=true
    ! _boxa::stop_in_box || STOP_ON_HOST=false
fi

# --- Internal forms of `stop` for T3 Lab (ADR 0035, seventh amendment) -------
#
#   stop <project> --expect-id <full ID> --expect-started <start time> [--report-stalls]
#   stop <project> --expect-id <full ID> --expect-started <start time> <recovery step>
#   stop --shared-if-idle
#
# The first one stops one Container only when it is still the start that the
# caller has read. It leaves the shared Traefik and DNS alone. The last one
# stops only these two, when no Container of a Project runs. None is in the
# help. Exactly these shapes are taken. Everything else with one of the flags is
# refused here, before any Docker call, so it can never become a stop by name or
# a picker. The sweeps below read and change also other Projects, so all forms
# skip them; the OOM events are archived before the removal anyway.
#
# --report-stalls only adds the `stalled` line to the report. The stop itself is
# the same: it never waits for a recovery and never becomes an emergency stop.
#
# The recovery steps (eleventh amendment) are for a stop that stalled. T3 Lab has
# the window, the countdown and the consent of its user, and runs one step at a time:
#   --recovery-check                       may the emergency stop be offered? only reads
#   --recovery-look <reason> <number of the file with a late result> <by hand>  only reads
#   --recovery-resume <ready|ended|done-<status>>       go on with the ordinary stop
#   --recovery-emergency <directory of the check>       the one emergency stop
# Nothing here proves that a person agreed, and nothing claims to. A process that can
# run this can also run `docker stop` itself. What the last step adds are its checks.
STOP_VERIFIED=false STOP_SHARED_ONLY=false
STOP_EXPECT_NAME='' STOP_EXPECT_ID='' STOP_EXPECT_STARTED=''
STOP_RECOVERY=()

# Set STOP_RECOVERY from the last arguments. Returns 1 for any other shape.
# Usage: _boxa::stop_recovery_args <--recovery-*> [values]...
_boxa::stop_recovery_args() {
    local reason='^((probe|helper|cleanup)-(silent|lost)|grace-unreadable|helper-(unusable|missing|failed))$'
    local state='^(ready|ended|done-(0|[1-9][0-9]{0,2}))$'
    local directory='^(direct|[0-9]{1,10}:[0-9]{1,10}/[0-9]{1,20})$'
    # Only the host has the Docker of the Containers.
    [ "$STOP_ON_HOST" = true ] || return 1
    case "$#:$1" in
        1:--recovery-check) ;;
        4:--recovery-look)
            [[ "$2" =~ $reason ]] && [[ "$3" =~ ^[0-9]{1,40}$ ]] && [[ "$4" =~ ^(true|false)$ ]] || return 1 ;;
        2:--recovery-resume) [[ "$2" =~ $state ]] || return 1 ;;
        2:--recovery-emergency) [[ "$2" =~ $directory ]] || return 1 ;;
        *) return 1 ;;
    esac
    STOP_RECOVERY=("${1#--recovery-}" "${@:2}")
}

# Usage: _boxa::stop_verified_args <arguments after `stop`>
_boxa::stop_verified_args() {
    if [ "$#" -eq 6 ] && [ "$6" = --report-stalls ]; then
        _BOXA_STOP_STALLS=report
        set -- "${@:1:5}"
    elif [ "$#" -gt 5 ] && [[ "$6" == --recovery-* ]] && _boxa::stop_recovery_args "${@:6}"; then
        _BOXA_STOP_STALLS=report
        set -- "${@:1:5}"
    fi
    if [ "$#" -eq 1 ] && [ "$1" = --shared-if-idle ]; then
        STOP_SHARED_ONLY=true
    elif [ "$#" -eq 5 ] && [ "$2" = --expect-id ] && [ "$4" = --expect-started ] \
        && boxa::is_project_name "$1" && [[ "$3" =~ ^[0-9a-f]{64}$ ]] \
        && [[ "$5" != 0001-* ]] && _boxa::stop_valid_time "$5"; then
        STOP_EXPECT_NAME="$1" STOP_EXPECT_ID="$3" STOP_EXPECT_STARTED="$5"
    else
        echo "ERROR: a verified stop takes exactly one Project, its full Container ID and its start time. Nothing was stopped." >&2
        exit 2
    fi
    STOP_VERIFIED=true
}

if [ "${1:-}" = stop ]; then
    for _stop_verified_arg in "$@"; do
        case "$_stop_verified_arg" in
            --expect-id*|--expect-started*|--shared-if-idle*|--report-stalls*|--recovery-*)
                _boxa::stop_verified_args "${@:2}"
                # Stdout is the report from here on.
                exec {_BOXA_BOUNDED_REPORT_FD}>&1 1>&2
                set -- stop
                break
                ;;
        esac
    done
    unset _stop_verified_arg
fi

# --- Allow-for notification sweep (ADR 0009, Phase 3) ------------------------
# Every `boxa` invocation kicks a background sweep of pending notification
# files left by the in-container teardown daemon. Fire-and-forget: detached
# via setsid, output redirected, errors swallowed so it never interferes
# with the user's actual command. Gated on the pending subdir existing —
# pre-Phase-3 installs lack the subdir until `boxa update` runs the
# self-heal; skipping in that window is correct (no pending files can
# exist yet).
#
# Cost when there's nothing to do: one fork + a `find -mmin +N` over an
# empty directory, single-digit ms. Worth paying for the "user reboots
# host, then runs any boxa command" case where pending files from a
# pre-reboot window finally get a chance to render.
if [ "$STOP_VERIFIED" = false ] && [ -d /var/log/boxa/allow-for/pending ] \
    && [ -x "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" ]; then
    detach_bg "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" --sweep
fi

# --- OOM archive sweep -------------------------------------------------------
# Read the shared kernel ring buffer after every boxa invocation and archive
# newly observed boxa memcg OOM kills. The detached worker owns all parsing,
# correlation, dedup, and notification work; this path stays one cheap guard
# plus one fire-and-forget fork. If the VM dies before a sweep, its memory-only
# dmesg evidence is irretrievably lost.
if [ "$STOP_VERIFIED" = false ] && [ -x "$BOXA_DIR/scripts/sweep-oom-events.sh" ]; then
    detach_bg "$BOXA_DIR/scripts/sweep-oom-events.sh"
fi

# --- Memory-limit convergence sweep -----------------------------------------
# Synchronous because changed Containers must be visible to the user. The
# sweep is deferred for durable mutations until after their config write. The
# touched Container is skipped for a one-shot override and converged on its
# attach/restart path; every other running user Container is checked here.
if [ "${1:-}" = t3 ]; then
    shift
    host_python::require T3 || exit 1
    host_python::exec -I "$BOXA_DIR/scripts/t3.py" "$@"
fi
# Host review of Protected changes (ADR 0040, issue 03). Host-only and inert:
# nothing is created until the user runs one of its commands, and no
# Container mounts its outbox yet. See docs/review.md.
if [ "${1:-}" = review ]; then
    shift
    exec "$BOXA_DIR/scripts/review.sh" "$@"
fi
if [ "$STOP_VERIFIED" = true ]; then
    :
elif [ "${1:-}" = ls ]; then
    _boxa::sweep_limits_before_list "$@"
elif [ "${1:-}" = stop ]; then
    _boxa::run_guarded _boxa::sweep_limits_before_stop "$@"
else
    _boxa::sweep_invocation_resource_limits "$@"
fi

# --- Subcommand parsing ------------------------------------------------------

CLEAN_VOLUMES=false
STOP_ALL=false
STOP_REASON=""
SSH_CONFIG_MOUNT=false
CLI_MEMORY=
CLI_MEMORY_SWAP=

case "${2:-}" in
    -h|--help) show_command_help "${1:-}" ;;
esac

case "${1:-}" in
    -h|--help) show_help ;;
    help)     shift; show_command_help "${1:-}" ;;
    ls)      MODE="ls";      shift ;;
    mem)     MODE="mem";     shift
             if [ "${1:-}" = set ]; then
                 MODE="mem-set"
                 shift
                 MEM_SET_GLOBAL=false
                 MEM_SET_SIZE=
                 MEM_SET_SWAP=
                 MEM_SET_TARGET=
                 while [ "$#" -gt 0 ]; do
                     case "$1" in
                         --global)
                             MEM_SET_GLOBAL=true
                             shift
                             ;;
                         --swap)
                             if [ "$#" -lt 2 ] || [[ "$2" == --* ]]; then
                                 echo "--swap requires a size value." >&2
                                 exit 1
                             fi
                             MEM_SET_SWAP="$2"
                             shift 2
                             ;;
                         -* )
                             echo "Unknown flag for mem set: $1" >&2
                             exit 1
                             ;;
                         *)
                             if [ -z "$MEM_SET_SIZE" ]; then
                                 MEM_SET_SIZE="$1"
                             elif [ -z "$MEM_SET_TARGET" ]; then
                                 MEM_SET_TARGET="$1"
                             else
                                 echo "Unexpected positional for mem set: $1" >&2
                                 exit 1
                             fi
                             shift
                             ;;
                     esac
                 done
                 if [ -z "$MEM_SET_SIZE" ]; then
                     echo "Usage: boxa mem set <size> [project|path] [--swap <size>]" >&2
                     echo "       boxa mem set --global <size> [--swap <size>]" >&2
                     exit 1
                 fi
                 if [ "$MEM_SET_GLOBAL" = true ] && [ -n "$MEM_SET_TARGET" ]; then
                     echo "boxa mem set --global does not accept a project or path." >&2
                     exit 1
                 fi
             elif [ "${1:-}" = unset ]; then
                 MODE="mem-unset"
                 shift
                 MEM_UNSET_GLOBAL=false
                 MEM_UNSET_TARGET=
                 while [ "$#" -gt 0 ]; do
                     case "$1" in
                         --global)
                             MEM_UNSET_GLOBAL=true
                             ;;
                         -* )
                             echo "Unknown flag for mem unset: $1" >&2
                             exit 1
                             ;;
                         *)
                             if [ -n "$MEM_UNSET_TARGET" ]; then
                                 echo "Unexpected positional for mem unset: $1" >&2
                                 exit 1
                             fi
                             MEM_UNSET_TARGET="$1"
                             ;;
                     esac
                     shift
                 done
                 if [ "$MEM_UNSET_GLOBAL" = true ] && [ -n "$MEM_UNSET_TARGET" ]; then
                     echo "boxa mem unset --global does not accept a project or path." >&2
                     exit 1
                 fi
             else
                 MEM_TARGET="${1:-}"
             fi
             ;;
    ssh)     MODE="ssh";     shift
             SSH_ACTION="${1:-}"
             SSH_GLOBAL=false
             SSH_PICK=false
             SSH_TARGET=
             if [ -n "$SSH_ACTION" ]; then
                 case "$SSH_ACTION" in
                     on|off) shift ;;
                     add)
                         shift
                         [ "$#" -eq 0 ] || {
                             echo "Usage: boxa ssh add" >&2
                             exit 1
                         }
                         ;;
                     *)
                         echo "Usage: boxa ssh [add|off|on [project|path] [--global|--pick]]" >&2
                         exit 1
                         ;;
                 esac
                 if [ "$SSH_ACTION" = add ]; then
                     :
                 else
                     while [ "$#" -gt 0 ]; do
                         case "$1" in
                             --global)
                                 SSH_GLOBAL=true
                                 ;;
                             --pick)
                                 SSH_PICK=true
                                 ;;
                             -* )
                                 echo "Unknown flag for ssh $SSH_ACTION: $1" >&2
                                 exit 1
                                 ;;
                             *)
                                 if [ -n "$SSH_TARGET" ]; then
                                     echo "Unexpected positional for ssh $SSH_ACTION: $1" >&2
                                     exit 1
                                 fi
                                 SSH_TARGET="$1"
                                 ;;
                         esac
                         shift
                     done
                     if [ "$SSH_GLOBAL" = true ] && [ -n "$SSH_TARGET" ]; then
                         echo "boxa ssh $SSH_ACTION --global does not accept a project or path." >&2
                         exit 1
                     fi
                     if [ "$SSH_PICK" = true ] && [ -n "$SSH_TARGET" ]; then
                         echo "boxa ssh $SSH_ACTION --pick does not accept a project or path." >&2
                         exit 1
                     fi
                     if [ "$SSH_PICK" = true ] && [ "$SSH_GLOBAL" = true ]; then
                         echo "boxa ssh $SSH_ACTION --pick cannot be combined with --global." >&2
                         exit 1
                     fi
                 fi
             elif [ "$#" -gt 0 ]; then
                 echo "Usage: boxa ssh [add|off|on [project|path] [--global|--pick]]" >&2
                 exit 1
             fi
             ;;
    forge)   MODE="forge";   shift
             FORGE_ACTION="${1:-}"
             FORGE_GLOBAL=false
             FORGE_TARGET=
             FORGE_NAME=
             FORGE_IDENTITY=
             FORGE_FORCE=false
             if [ -n "$FORGE_ACTION" ]; then
                 case "$FORGE_ACTION" in
                     on|off)
                         shift
                         while [ "$#" -gt 0 ]; do
                             case "$1" in
                                 --global)
                                     FORGE_GLOBAL=true
                                     ;;
                                 -* )
                                     echo "Unknown flag for forge $FORGE_ACTION: $1" >&2
                                     exit 1
                                     ;;
                                 *)
                                     if [ -n "$FORGE_TARGET" ]; then
                                         echo "Unexpected positional for forge $FORGE_ACTION: $1" >&2
                                         exit 1
                                     fi
                                     FORGE_TARGET="$1"
                                     ;;
                             esac
                             shift
                         done
                         if [ "$FORGE_GLOBAL" = true ] && [ -n "$FORGE_TARGET" ]; then
                             echo "boxa forge $FORGE_ACTION --global does not accept a project or path." >&2
                             exit 1
                         fi
                         ;;
                     set|unset|checklist|adopt)
                         shift
                         FORGE_NAME="${1:-}"
                         if [ "$#" -ne 1 ] \
                             || { [ "$FORGE_NAME" != github ] \
                                 && [ "$FORGE_NAME" != gitlab ]; }; then
                             echo "Usage: boxa forge $FORGE_ACTION github|gitlab" >&2
                             exit 1
                         fi
                         shift
                         ;;
                     add|setup)
                         shift
                         FORGE_NAME="${1:-}"
                         if [ "$#" -gt 1 ] \
                             || { [ -n "$FORGE_NAME" ] \
                                 && [ "$FORGE_NAME" != github ] \
                                 && [ "$FORGE_NAME" != gitlab ]; }; then
                             echo "Usage: boxa forge $FORGE_ACTION [github|gitlab]" >&2
                             exit 1
                         fi
                         [ "$#" -eq 0 ] || shift
                         ;;
                     use)
                         shift
                         if [ "$#" -gt 1 ]; then
                             echo "Usage: boxa forge use [<name>]" >&2
                             exit 1
                         fi
                         FORGE_IDENTITY="${1:-}"
                         [ "$#" -eq 0 ] || shift
                         ;;
                     default|keys)
                         shift
                         if [ "$#" -ne 1 ]; then
                             echo "Usage: boxa forge $FORGE_ACTION <name>" >&2
                             exit 1
                         fi
                         FORGE_IDENTITY="$1"
                         shift
                         ;;
                     remove)
                         shift
                         if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
                             echo "Usage: boxa forge remove <name> [--force]" >&2
                             exit 1
                         fi
                         FORGE_IDENTITY="$1"
                         shift
                         if [ "$#" -eq 1 ]; then
                             if [ "$1" != --force ]; then
                                 echo "Usage: boxa forge remove <name> [--force]" >&2
                                 exit 1
                             fi
                             FORGE_FORCE=true
                             shift
                         fi
                         ;;
                     list)
                         shift
                         if [ "$#" -ne 0 ]; then
                             echo "Usage: boxa forge list" >&2
                             exit 1
                         fi
                         ;;
                     status)
                         shift
                         if [ "$#" -ne 0 ]; then
                             echo "Usage: boxa forge status" >&2
                             exit 1
                         fi
                         ;;
                     *)
                         echo "Usage: boxa forge [status|add [github|gitlab]|list|keys <name>|use [<name>]|default <name>|remove <name> [--force]|on|off [project|path] [--global]|set|unset|checklist|adopt github|gitlab|setup [github|gitlab]]" >&2
                         exit 1
                         ;;
                 esac
             elif [ "$#" -gt 0 ]; then
                 echo "Usage: boxa forge [status|add [github|gitlab]|list|keys <name>|use [<name>]|default <name>|remove <name> [--force]|on|off [project|path] [--global]|set|unset|checklist|adopt github|gitlab|setup [github|gitlab]]" >&2
                 exit 1
             fi
             ;;
    stop)    MODE="stop";    shift; PROJECT_FILTER=""
             # Parse flags and optional project name (any order).
             while [ "$#" -gt 0 ]; do
                 case "$1" in
                     --clean)
                         CLEAN_VOLUMES=true
                         shift
                         ;;
                     --all)
                         STOP_ALL=true
                         shift
                         ;;
                     --reason)
                         if [ "$#" -lt 2 ] || [[ "$2" == --* ]]; then
                             echo "--reason requires a token." >&2
                             exit 1
                         fi
                         STOP_REASON="$2"
                         shift 2
                         ;;
                     -* )
                         echo "Unknown flag for stop: $1" >&2
                         exit 1
                         ;;
                     *)
                         if [ -n "$PROJECT_FILTER" ]; then
                             echo "Unexpected positional for stop: $1" >&2
                             exit 1
                         fi
                         PROJECT_FILTER="$1"
                         shift
                         ;;
                 esac
             done
             if [ "$STOP_ALL" = true ] && [ -n "$PROJECT_FILTER" ]; then
                 echo "boxa stop --all does not accept a project name." >&2
                 exit 1
             fi
             if [ "$STOP_ALL" = true ] && [ "$CLEAN_VOLUMES" = true ]; then
                 echo "boxa stop --all does not support --clean." >&2
                 exit 1
             fi
             if [ "$STOP_ALL" != true ] && [ -n "$STOP_REASON" ]; then
                 echo "boxa stop --reason requires --all." >&2
                 exit 1
             fi
             ;;
    remove)  MODE="remove";  shift; PROJECT_FILTER="${1:-}" ;;
    port)    MODE="port";    shift; PORT_NUM="${1:-}" ;;
    ports)   MODE="ports";   shift ;;
    connect) MODE="connect"; shift ;;
    connections) MODE="connections"; shift ;;
    allow)   MODE="allow";   shift; DOMAIN="${1:-}" ;;
    deny)    MODE="deny";    shift; DOMAIN="${1:-}" ;;
    blocked)   MODE="blocked";   shift ;;
    allow-for) MODE="allow-for"; shift
             # Positionals can come in either order: a numeric token is the
             # window length in minutes, a non-numeric token is the project
             # target. --stop is a flag that swaps start → stop.
             ALLOW_FOR_MINUTES=""
             ALLOW_FOR_TARGET=""
             ALLOW_FOR_STOP=false
             for arg in "$@"; do
                 case "$arg" in
                     --stop)         ALLOW_FOR_STOP=true ;;
                     ''|*[!0-9]*)    ALLOW_FOR_TARGET="$arg" ;;
                     *)              ALLOW_FOR_MINUTES="$arg" ;;
                 esac
             done
             ;;
    agent-browser) MODE="agent-browser"; shift
             AGENT_BROWSER_SUB="${1:-}"
             [ -n "$AGENT_BROWSER_SUB" ] && shift
             # `allow-for` carries an extra positional: either <minutes>
             # or `--stop`, with an optional trailing project token.
             # `open` carries one or more URL positionals after an
             # optional project token. All other subcommands take just
             # an optional project token in AGENT_BROWSER_TARGET. The
             # broker performs final argument validation; this layer
             # only collects the tokens.
             AGENT_BROWSER_MINUTES=""
             AGENT_BROWSER_STOP=false
             AGENT_BROWSER_TARGET=""
             AGENT_BROWSER_URLS=()
             AGENT_BROWSER_START_FLAGS=()
             AGENT_BROWSER_DOMAIN=""
             AGENT_BROWSER_DOMAIN_SET=false
             if [ "$AGENT_BROWSER_SUB" = "allow-for" ]; then
                 # Position-disambiguated parse so a project name that
                 # happens to be all digits (`boxa-123`) is not
                 # mistaken for a minutes argument. --stop is a flag;
                 # other positionals fill the minutes slot first (only
                 # when numeric, to keep the `allow-for 30 myapp` shape)
                 # and then fall through to the project-name slot.
                 ab_first_positional=true
                 for arg in "$@"; do
                     case "$arg" in
                         --stop)
                             AGENT_BROWSER_STOP=true
                             ;;
                         '')
                             ;;
                         *)
                             if [ "$ab_first_positional" = true ] \
                                 && [ -z "$AGENT_BROWSER_MINUTES" ] \
                                 && [ "$AGENT_BROWSER_STOP" != true ] \
                                 && case "$arg" in *[!0-9]*) false ;; *) true ;; esac
                             then
                                 AGENT_BROWSER_MINUTES="$arg"
                             else
                                 AGENT_BROWSER_TARGET="$arg"
                             fi
                             ab_first_positional=false
                             ;;
                     esac
                 done
                 unset ab_first_positional
             elif [ "$AGENT_BROWSER_SUB" = "open" ]; then
                 # `open` shape: [--project|-p NAME] <url> [<url>...].
                 # All positionals are URLs — bare hostnames like
                 # `localhost`, `example.com`, or `about:blank` are
                 # valid browser targets and indistinguishable from a
                 # project token by syntax alone. Explicit `--project`
                 # (`-p`) overrides the default CWD-derived container.
                 ab_expect_project=false
                 for arg in "$@"; do
                     case "$arg" in
                         '') ;;
                         --project|-p)
                             ab_expect_project=true
                             ;;
                         --project=*)
                             AGENT_BROWSER_TARGET="${arg#--project=}"
                             ;;
                         -p=*)
                             AGENT_BROWSER_TARGET="${arg#-p=}"
                             ;;
                         *)
                             if [ "$ab_expect_project" = true ]; then
                                 AGENT_BROWSER_TARGET="$arg"
                                 ab_expect_project=false
                             else
                                 AGENT_BROWSER_URLS+=("$arg")
                             fi
                             ;;
                     esac
                 done
                 if [ "$ab_expect_project" = true ]; then
                     echo "agent-browser open: --project/-p requires an argument" >&2
                     exit 2
                 fi
                 unset ab_expect_project
             elif [ "$AGENT_BROWSER_SUB" = "allow" ] || [ "$AGENT_BROWSER_SUB" = "deny" ]; then
                 # `allow [<domain>]` / `deny <domain>`. No container
                 # resolution: edits are global (one Agent-browser
                 # allowlist file shared across containers). Accept at
                 # most one positional; broker validates the shape.
                 for arg in "$@"; do
                     case "$arg" in
                         '') ;;
                         *)
                             if [ "$AGENT_BROWSER_DOMAIN_SET" = true ]; then
                                 echo "Unexpected positional for agent-browser ${AGENT_BROWSER_SUB}: $arg" >&2
                                 exit 2
                             fi
                             AGENT_BROWSER_DOMAIN="$arg"
                             AGENT_BROWSER_DOMAIN_SET=true
                             ;;
                     esac
                 done
             elif [ "$AGENT_BROWSER_SUB" = "blocked" ]; then
                 # `blocked` shape: [--project|-p NAME]. No positionals
                 # — the source of denials is per-container and resolves
                 # via -p → CWD basename → picker (broker side). Mirrors
                 # the `-p` flag from `open` so users only need to learn
                 # one shape.
                 ab_expect_project=false
                 for arg in "$@"; do
                     case "$arg" in
                         '') ;;
                         --project|-p)
                             ab_expect_project=true
                             ;;
                         --project=*)
                             AGENT_BROWSER_TARGET="${arg#--project=}"
                             ;;
                         -p=*)
                             AGENT_BROWSER_TARGET="${arg#-p=}"
                             ;;
                         *)
                             if [ "$ab_expect_project" = true ]; then
                                 AGENT_BROWSER_TARGET="$arg"
                                 ab_expect_project=false
                             else
                                 echo "Unexpected positional for agent-browser blocked: $arg" >&2
                                 exit 2
                             fi
                             ;;
                     esac
                 done
                 if [ "$ab_expect_project" = true ]; then
                     echo "agent-browser blocked: --project/-p requires an argument" >&2
                     exit 2
                 fi
                 unset ab_expect_project
             elif [ "$AGENT_BROWSER_SUB" = "start" ]; then
                 # `start` shape: [--no-open] [--no-clipboard] [project].
                 # Known flags plus an optional project token; anything
                 # else is an error so we don't silently forward typos
                 # to the broker.
                 for arg in "$@"; do
                     case "$arg" in
                         '') ;;
                         --no-open)
                             AGENT_BROWSER_START_FLAGS+=(--no-open)
                             ;;
                         --no-clipboard)
                             AGENT_BROWSER_START_FLAGS+=(--no-clipboard)
                             ;;
                         -*)
                             echo "Unknown flag for agent-browser start: $arg" >&2
                             exit 2
                             ;;
                         *)
                             if [ -z "$AGENT_BROWSER_TARGET" ]; then
                                 AGENT_BROWSER_TARGET="$arg"
                             else
                                 echo "Unexpected positional for agent-browser start: $arg" >&2
                                 exit 2
                             fi
                             ;;
                     esac
                 done
             else
                 AGENT_BROWSER_TARGET="${1:-}"
             fi
             ;;
    mcp)       MODE="mcp"; shift
             # Capture the subcommand and forward all remaining args verbatim
             # to scripts/mcp-cli.sh, which owns final validation. boxa mcp
             # is a host-side command and must not resolve a container here —
             # read-only commands run without Docker.
             MCP_SUB="${1:-}"
             [ -n "$MCP_SUB" ] && shift
             MCP_ARGS=("$@")
             ;;
    cursor)    MODE="cursor";     shift; CURSOR_TARGET="${1:-}" ;;
    code)      MODE="code";       shift; CODE_TARGET="${1:-}" ;;
    --t3-start)
        # Internal entry from scripts/t3.py. Use the same startup and readiness
        # checks as a normal Boxa session, without a picker or terminal attach.
        MODE=t3-start
        shift
        if [[ $# != 2 || $1 != /* || $2 != /* || ! -x $1/t3 || ! -d $2 ]]; then
            echo "Invalid T3 runtime or project directory" >&2
            exit 2
        fi
        T3_RUNTIME="$1"
        shift
        ;;
    ssh-config) MODE="ssh-config"; shift; SSH_CONFIG_ACTION="${1:-}" ;;
    clip)      MODE="clip";      shift ;;
    claude-token) MODE="claude-token"; shift ;;
    build)     MODE="build";     shift ;;
    update)    MODE="update";    shift ;;
    doctor)    MODE="doctor";    shift; DOCTOR_ARGS=("$@") ;;
    keep-awake) MODE="keep-awake"; shift; KEEP_AWAKE_ARGS=("$@") ;;
    dns-install)   MODE="dns-install";   shift ;;
    dns-status)    MODE="dns-status";    shift ;;
    dns-uninstall) MODE="dns-uninstall"; shift ;;
    uninstall) MODE="uninstall"; shift ;;
    prune)     MODE="prune";     shift; PRUNE_ALL=false
               [[ "${1:-}" == "--all" ]] && PRUNE_ALL=true
               ;;
    sync-skills) MODE="sync-skills"; shift ;;
    *)         MODE="auto" ;;
esac

# Every normal invocation converges the host layout before any command reads
# or writes shared config. Help exits during parsing and intentionally has no
# host-side effects.
if [ "$STOP_VERIFIED" = true ]; then
    :
elif [ "$MODE" = stop ]; then
    _boxa::run_guarded prepare_shared_config stop
    [ "$_BOXA_GUARDED_RC" -eq 0 ] || exit "$_BOXA_GUARDED_RC"
else
    prepare_shared_config
fi

# --- boxa ls ---------------------------------------------------------------

if [ "$MODE" = "ls" ]; then
    list_running_containers || exit "$?"
    exit 0
fi

# --- boxa keep-awake -------------------------------------------------------

if [ "$MODE" = "keep-awake" ]; then
    keep_awake_command="${KEEP_AWAKE_ARGS[0]:-}"
    if [[ "$keep_awake_command" != enable && "$keep_awake_command" != refresh \
        && "$keep_awake_command" != disable && "$keep_awake_command" != status ]] \
        || { [ "$keep_awake_command" != enable ] && [ "${#KEEP_AWAKE_ARGS[@]}" -ne 1 ]; } \
        || { [ "$keep_awake_command" = enable ] \
            && [ "${#KEEP_AWAKE_ARGS[@]}" -ne 1 ] \
            && [ "${#KEEP_AWAKE_ARGS[@]}" -ne 3 ]; }; then
        echo "Usage: boxa keep-awake <enable|refresh|disable|status> [options]" >&2
        exit 2
    fi
    exec "$BOXA_DIR/scripts/ensure-keep-awake.sh" "${KEEP_AWAKE_ARGS[@]}"
fi

# --- boxa mem [project|path] -----------------------------------------------

if [ "$MODE" = "mem" ]; then
    _boxa::mem_report "${MEM_TARGET:-}"
    exit $?
fi

# --- boxa mem set -----------------------------------------------------------

if [ "$MODE" = "mem-set" ]; then
    mem_set_scope=project
    mem_set_path=
    if [ "$MEM_SET_GLOBAL" = true ]; then
        mem_set_scope=global
    else
        _boxa::mem_resolve_target "$MEM_SET_TARGET" "$PWD" || exit 1
        mem_set_path="$_BOXA_MEM_PROJECT_PATH"
        if [ -z "$mem_set_path" ]; then
            mem_set_path="$(_boxa::container_project_path "$_BOXA_MEM_CONTAINER" 2>/dev/null || true)"
        fi
        if [[ "$mem_set_path" != /* ]]; then
            echo "Cannot determine the absolute host path for Project $_BOXA_MEM_PROJECT." >&2
            echo "Pass an existing project path or start the Project once before setting its limit by name." >&2
            exit 1
        fi
    fi

    _boxa::write_resources_conf "$mem_set_scope" "$mem_set_path" \
        "$MEM_SET_SIZE" "$MEM_SET_SWAP" || exit 1
    mem_set_bytes="$(_boxa::parse_size "$MEM_SET_SIZE")"
    mem_set_host_total="$(_boxa::host_memtotal_bytes 2>/dev/null || true)"
    _boxa::memory_limit_host_warning "$mem_set_bytes" "$mem_set_host_total"
    if [ "$mem_set_scope" = global ]; then
        _boxa::joint_exhaustion_warning 0 "$mem_set_host_total" effective
    else
        _boxa::project_joint_exhaustion_warning \
            "$mem_set_bytes" "$mem_set_path" "$mem_set_host_total"
    fi
    _boxa::sweep_running_resource_limits || true
    if [ "$mem_set_scope" = global ]; then
        echo "Memory limit saved in the global resources.conf scope."
    else
        echo "Memory limit saved for $mem_set_path."
    fi
    exit 0
fi

# --- boxa mem unset ---------------------------------------------------------

if [ "$MODE" = "mem-unset" ]; then
    mem_unset_scope=project
    mem_unset_path=
    if [ "$MEM_UNSET_GLOBAL" = true ]; then
        mem_unset_scope=global
    else
        _boxa::mem_resolve_target "$MEM_UNSET_TARGET" "$PWD" || exit 1
        mem_unset_path="$_BOXA_MEM_PROJECT_PATH"
        if [ -z "$mem_unset_path" ]; then
            mem_unset_path="$(_boxa::container_project_path "$_BOXA_MEM_CONTAINER" 2>/dev/null || true)"
        fi
        if [[ "$mem_unset_path" != /* ]]; then
            echo "Cannot determine the absolute host path for Project $_BOXA_MEM_PROJECT." >&2
            echo "Pass an existing project path or start the Project once before unsetting its limit by name." >&2
            exit 1
        fi
    fi

    _boxa::write_resources_conf "$mem_unset_scope" "$mem_unset_path" "" || exit 1
    if [ -z "$_BOXA_RESOURCES_CONF_CHANGED" ]; then
        if [ "$mem_unset_scope" = global ]; then
            echo "No global Memory limits are set."
        else
            echo "No Memory limits are set for $mem_unset_path."
        fi
        exit 0
    fi

    mem_unset_host_total="$(_boxa::host_memtotal_bytes 2>/dev/null || true)"
    _boxa::effective_scope_joint_exhaustion_warning \
        "$mem_unset_scope" "$mem_unset_path" "$mem_unset_host_total" || true
    _boxa::sweep_running_resource_limits || true
    if [ "$mem_unset_scope" = global ]; then
        echo "Global Memory limits removed."
    else
        echo "Memory limits removed for $mem_unset_path."
    fi
    exit 0
fi

# --- boxa ssh [add|off|on [project|path] [--global|--pick]] -----------------

_boxa::ssh_clear_unassigned_project_registry_locked() {
    local project_path="$1"

    _boxa::ssh_registry_replace_project "$project_path" "" || return 1
    _boxa::ssh_reconcile_running_project_agent "$project_path"
}

_boxa::ssh_clear_unassigned_project_locked() {
    local project_path="$1"

    _boxa::resolve_forge_identity "$project_path" || return 1
    # Status 2 tells the caller that a catalog-locked recheck found an
    # assignment, so neither cleanup nor the stale no-persona note applies.
    [ -z "$_BOXA_FORGE_RESOLVED_IDENTITY_ID" ] || return 2
    _boxa::ssh_with_registry_lock \
        _boxa::ssh_clear_unassigned_project_registry_locked "$project_path"
}

_boxa::ssh_on_project_follow_up() {
    local project_path="$1" status=0 identity_id assignment_completed=
    local cleanup_status=0

    _boxa::resolve_forge_identity "$project_path" || return 1
    identity_id="$_BOXA_FORGE_RESOLVED_IDENTITY_ID"
    if [ -z "$identity_id" ]; then
        if _boxa::forge_offer_missing_persona_assignment "$project_path"; then
            # Assignment derives the normal persona-based gate. This explicit
            # command still owns the requested on state, including keyless
            # personas.
            _boxa::write_ssh_conf project "$project_path" on || return 1
            assignment_completed=1
            _boxa::resolve_forge_identity "$project_path" || return 1
            identity_id="$_BOXA_FORGE_RESOLVED_IDENTITY_ID"
        fi
        if [ -z "$identity_id" ]; then
            _boxa::forge_with_catalog_lock \
                _boxa::ssh_clear_unassigned_project_locked "$project_path" \
                || cleanup_status=$?
            [ "$cleanup_status" -ne 2 ] || return 0
            [ "$cleanup_status" -eq 0 ] || return "$cleanup_status"
            _boxa::forge_missing_persona_note "$project_path" on
            return 0
        fi
    fi

    if [ -z "$assignment_completed" ]; then
        _boxa::ssh_add_project_keys_if_agent_unready "$project_path" \
            || status=$?
        [ "$status" -ne 0 ] || return 0
        [ "$status" -eq 2 ] || return "$status"
    fi

    _boxa::forge_load_persona "$identity_id" || return 1
    if [ -z "$_BOXA_FORGE_PERSONA_KEYS" ]; then
        _boxa::forge_keyless_persona_note "$identity_id" on
        return 0
    fi
    [ -z "$assignment_completed" ] || return 0
    printf "Could not reapply the SSH keys attached to persona '%s'. Run 'boxa forge' and verify its attached keys.\n" \
        "$identity_id" >&2
    return 1
}

_boxa::ssh_apply_project_gate_cli() {
    local action="$1" project_path="$2" container

    if [ "$action" = on ]; then
        _boxa::resolve_forge_gate "$project_path"
        if [ "$_BOXA_FORGE_GATE" = off ]; then
            printf "Forge access is off for %s. Run 'boxa forge on %s' before enabling SSH forwarding.\n" \
                "$project_path" "$project_path" >&2
            return 2
        fi
    fi
    boxa::names_from_path "$project_path"
    container="$BOXA_CONTAINER_NAME"
    _boxa::write_ssh_conf project "$project_path" "$action" || return 1
    printf 'SSH agent forwarding set to %s for %s.\n' "$action" "$project_path"
    if docker ps --filter "name=^${container}$" --format '{{.ID}}' \
            2>/dev/null | grep -q .; then
        printf 'WARNING: SSH forwarding change takes effect after boxa stop && boxa.\n'
    fi
    [ "$action" != on ] || _boxa::ssh_on_project_follow_up "$project_path"
}

_boxa::ssh_report_global_project_overrides() {
    local action="$1" project_path
    local -a unaffected_paths=()
    local -A seen_paths=()

    while IFS= read -r project_path; do
        [[ "$project_path" == /* ]] || continue
        [ -z "${seen_paths[$project_path]:-}" ] || continue
        seen_paths["$project_path"]=1
        _boxa::resolve_ssh_gate "$project_path"
        if [ "$_BOXA_SSH_SOURCE" = project ] \
                && [ "$_BOXA_SSH_GATE" != "$action" ]; then
            unaffected_paths+=("$project_path")
        fi
    done < <(_boxa::forge_known_project_paths)
    [ "${#unaffected_paths[@]}" -gt 0 ] || return 0
    echo "Note: these Projects keep their own explicit SSH setting and are unaffected:" >&2
    printf '  %s\n' "${unaffected_paths[@]}" >&2
    printf "Change them with 'boxa ssh %s --pick'.\n" "$action" >&2
}

if [ "$MODE" = "ssh" ]; then
    if [ -z "$SSH_ACTION" ]; then
        _boxa::mem_resolve_target "" "$PWD" || exit 1
        _boxa::ssh_status "$_BOXA_MEM_PROJECT_PATH"
        exit 0
    fi

    if [ "$SSH_ACTION" = add ]; then
        _boxa::mem_resolve_target "" "$PWD" || exit 1
        _boxa::resolve_ssh_gate "$_BOXA_MEM_PROJECT_PATH"
        case "$_BOXA_SSH_GATE" in
            on)
                _boxa::resolve_forge_identity "$_BOXA_MEM_PROJECT_PATH" \
                    || exit 1
                if [ -z "$_BOXA_FORGE_RESOLVED_IDENTITY_ID" ]; then
                    echo "No persona is assigned to this Project. Run 'boxa forge use' first." >&2
                    exit 1
                fi
                _boxa::forge_keys "$_BOXA_FORGE_RESOLVED_IDENTITY_ID"
                exit $?
                ;;
            off)
                echo "SSH forwarding is off. Enable this Project with 'boxa ssh on' before adding keys."
                exit 1
                ;;
        esac
    fi

    if [ "$SSH_GLOBAL" = true ]; then
        _boxa::write_ssh_conf global "" "$SSH_ACTION" || exit 1
        echo "SSH agent forwarding set to $SSH_ACTION in the global ssh.conf scope."
        _boxa::ssh_report_global_project_overrides "$SSH_ACTION"
        ssh_running_containers="$(docker ps --filter 'name=^boxa-' \
            --format '{{.Names}}' 2>/dev/null | filter_user_containers || true)"
        while IFS= read -r ssh_running_container; do
            [ -n "$ssh_running_container" ] || continue
            ssh_running_path="$(_boxa::container_project_path \
                "$ssh_running_container" 2>/dev/null || true)"
            [ -n "$ssh_running_path" ] || continue
            _boxa::resolve_ssh_gate "$ssh_running_path"
            if [ "$_BOXA_SSH_SOURCE" = global ]; then
                ssh_restart_needed=1
                break
            fi
        done <<< "$ssh_running_containers"
        if [ -n "${ssh_restart_needed:-}" ]; then
            echo "WARNING: SSH forwarding change takes effect after boxa stop && boxa."
        fi
        exit 0
    fi

    if [ "$SSH_PICK" = true ]; then
        ssh_paths="$(_boxa::forge_known_project_picker "$SSH_ACTION")" || exit 1
    else
        _boxa::mem_resolve_target "$SSH_TARGET" "$PWD" || exit 1
        ssh_path="$_BOXA_MEM_PROJECT_PATH"
        if [ -z "$ssh_path" ]; then
            ssh_path="$(_boxa::container_project_path \
                "$_BOXA_MEM_CONTAINER" 2>/dev/null || true)"
        fi
        if [[ "$ssh_path" != /* ]]; then
            echo "Cannot determine the absolute host path for Project $_BOXA_MEM_PROJECT." >&2
            echo "Pass an existing project path or start the Project once before changing its SSH gate by name." >&2
            exit 1
        fi
        ssh_paths="$ssh_path"
    fi

    ssh_apply_failed=
    while IFS= read -r ssh_path; do
        [ -n "$ssh_path" ] || continue
        ssh_apply_status=0
        _boxa::ssh_apply_project_gate_cli "$SSH_ACTION" "$ssh_path" \
            || ssh_apply_status=$?
        [ "$ssh_apply_status" -eq 0 ] && continue
        if [ "$SSH_PICK" = true ] && [ "$ssh_apply_status" -eq 2 ]; then
            ssh_apply_failed=1
            continue
        fi
        exit 1
    done <<< "$ssh_paths"
    [ -z "$ssh_apply_failed" ] || exit 1
    exit 0
fi

# --- boxa forge credentials, checklists, and gate ---------------------------

if [ "$MODE" = "forge" ]; then
    if [ -z "$FORGE_ACTION" ] || [ "$FORGE_ACTION" = status ] \
            || [ "$FORGE_ACTION" = setup ]; then
        _boxa::mem_resolve_target "" "$PWD" || exit 1
        forge_current_path="$_BOXA_MEM_PROJECT_PATH"
        _boxa::forge_dashboard "$forge_current_path" "$FORGE_NAME"
        exit $?
    fi

    _boxa::forge_migrate_legacy_credentials || exit 1

    case "$FORGE_ACTION" in
        list)
            _boxa::forge_list
            exit $?
            ;;
        keys)
            _boxa::forge_keys "$FORGE_IDENTITY"
            exit $?
            ;;
        use)
            _boxa::mem_resolve_target "" "$PWD" || exit 1
            forge_current_path="$_BOXA_MEM_PROJECT_PATH"
            if [[ "$forge_current_path" != /* ]]; then
                echo "Cannot determine the absolute host path for the current Project." >&2
                exit 1
            fi
            _boxa::forge_use "$FORGE_IDENTITY" "$forge_current_path"
            exit $?
            ;;
        default)
            _boxa::forge_default "$FORGE_IDENTITY"
            exit $?
            ;;
        remove)
            _boxa::forge_remove "$FORGE_IDENTITY" "$FORGE_FORCE"
            exit $?
            ;;
        add)
            _boxa::forge_add "$FORGE_NAME"
            exit $?
            ;;
        set)
            _boxa::forge_set "$FORGE_NAME"
            exit $?
            ;;
        unset)
            _boxa::forge_unset "$FORGE_NAME"
            exit $?
            ;;
        checklist)
            _boxa::forge_checklist "$FORGE_NAME"
            exit $?
            ;;
        adopt)
            _boxa::forge_adopt_existing "$FORGE_NAME"
            exit $?
            ;;
    esac

    forge_scope=project
    forge_path=
    forge_container=
    if [ "$FORGE_GLOBAL" = true ]; then
        forge_scope=global
    else
        _boxa::mem_resolve_target "$FORGE_TARGET" "$PWD" || exit 1
        forge_path="$_BOXA_MEM_PROJECT_PATH"
        forge_container="$_BOXA_MEM_CONTAINER"
        if [ -z "$forge_path" ]; then
            forge_path="$(_boxa::container_project_path \
                "$forge_container" 2>/dev/null || true)"
        fi
        if [[ "$forge_path" != /* ]]; then
            echo "Cannot determine the absolute host path for Project $_BOXA_MEM_PROJECT." >&2
            echo "Pass an existing project path or start the Project once before changing its forge gate by name." >&2
            exit 1
        fi
    fi

    _boxa::forge_set_gate "$forge_scope" "$forge_path" "$FORGE_ACTION" \
        || exit 1
    if [ "$forge_scope" = global ]; then
        echo "Forge access set to $FORGE_ACTION in the global forge.conf scope."
        forge_running_containers="$(docker ps --filter 'name=^boxa-' \
            --format '{{.Names}}' 2>/dev/null | filter_user_containers || true)"
        while IFS= read -r forge_running_container; do
            [ -n "$forge_running_container" ] || continue
            forge_running_path="$(_boxa::container_project_path \
                "$forge_running_container" 2>/dev/null || true)"
            [ -n "$forge_running_path" ] || continue
            _boxa::resolve_forge_gate "$forge_running_path"
            if [ "$_BOXA_FORGE_SOURCE" = global ]; then
                forge_restart_needed=1
                break
            fi
        done <<< "$forge_running_containers"
    else
        echo "Forge access set to $FORGE_ACTION for $forge_path."
        if docker ps --filter "name=^${forge_container}$" --format '{{.ID}}' \
            2>/dev/null | grep -q .; then
            forge_restart_needed=1
        fi
    fi
    if [ -n "${forge_restart_needed:-}" ]; then
        echo "WARNING: Forge access change takes effect after boxa stop && boxa."
    fi
    exit 0
fi

# --- boxa build [flags] ----------------------------------------------------

# --- boxa clip -- grab clipboard image for container use -------------------

if [ "$MODE" = "clip" ]; then
    exec "$BOXA_DIR/scripts/clip-image.sh"
fi

# --- boxa sync-skills -- sync host skills to all running containers --------

if [ "$MODE" = "sync-skills" ]; then
    # Obsolete: ~/.claude is now bind-mounted directly into every container
    # (see docs/adr/0002), so host-side changes to skills/ are immediately
    # visible without any sync step.
    echo "Skills are now live-shared via the host bind mount — no sync needed."
    echo "Drop new skills into ~/.claude/skills/ and they appear in every running boxa instantly."
    exit 0
fi

if [ "$MODE" = "build" ]; then
    exec "$BOXA_DIR/build.sh" "$@"
fi

# --- boxa claude-token -----------------------------------------------------

if [ "$MODE" = "claude-token" ]; then
    claude_token_file="$HOME/.config/boxa/claude-token"
    if ! command -v claude &>/dev/null; then
        echo "Error: 'claude' command not found. Install Claude Code first:"
        echo "  curl -fsSL https://claude.ai/install.sh | bash"
        exit 1
    fi
    if [ -f "$claude_token_file" ]; then
        printf '\033[1;33m==> Token already exists at %s. Regenerate? [y/N] \033[0m' "$claude_token_file"
        read -r answer
        if [[ ! "$answer" =~ ^[Yy]$ ]]; then
            echo "Kept existing token."
            exit 0
        fi
    fi
    mkdir -p "$HOME/.config/boxa"
    echo ""
    echo "This will open an interactive Claude setup-token session."
    echo "After authentication, the token will be printed to the screen."
    echo "Copy the token value, then paste it when prompted."
    echo ""
    echo "Press Enter to launch claude setup-token..."
    read -r
    claude setup-token
    echo ""
    printf "Paste the token value here: "
    read -r token_value
    if [ -n "$token_value" ]; then
        (umask 077 && printf '%s\n' "$token_value" > "$claude_token_file")
        chmod 600 "$claude_token_file"
        echo "Claude token saved to $claude_token_file"
        echo "Restart your boxa containers to use the new token."
    else
        echo "No token provided. Run 'boxa claude-token' to try again."
        exit 1
    fi
    exit 0
fi

# --- boxa update -----------------------------------------------------------

if [ "$MODE" = "update" ]; then
    # Re-exec with updated script after pull (skip pull on second run)
    if [ "${BOXA_UPDATE_PULLED:-}" != "1" ]; then
        echo "Updating boxa..."
        # Capture rc explicitly. Under `set -euo pipefail`, a failing command
        # substitution in an assignment aborts the script *before* the echo
        # below — so a failed `git pull` (diverged local commits that --ff-only
        # refuses to merge, a dirty tree, or no network to the remote) would
        # exit 1 with git's message captured into $pull_output and then thrown
        # away, printing nothing. `|| pull_rc=$?` keeps us alive so the error
        # always reaches the user.
        update_prev_head="$(git -C "$BOXA_DIR" rev-parse HEAD)"
        pull_rc=0
        pull_output=$(git -C "$BOXA_DIR" pull --ff-only origin main 2>&1) || pull_rc=$?
        echo "$pull_output"
        if [ "$pull_rc" -ne 0 ]; then
            printf '\033[1;31m==> ERROR: git pull failed (rc=%s) — see the message above.\033[0m\n' "$pull_rc" >&2
            echo "    Common causes: local commits diverged from origin/main (--ff-only refuses to" >&2
            echo "    merge), a dirty working tree, or no network to the git remote." >&2
            echo "    Fix the repo at $BOXA_DIR, then re-run 'boxa update'." >&2
            exit "$pull_rc"
        fi
        if ! echo "$pull_output" | grep -q "Already up to date"; then
            echo "Re-running with updated script..."
            BOXA_UPDATE_PULLED=1 BOXA_UPDATE_PREV_HEAD="$update_prev_head" \
                exec "$BOXA_DIR/docker-run.sh" update "$@"
        fi
    fi

    # The daemon is elective, but an enabled installation must follow source
    # changes from the pull. The pre-pull revision crosses the re-exec boundary
    # so unrelated updates retain the fast no-build path. A pre-refresh script
    # re-execs without BOXA_UPDATE_PREV_HEAD; git pull leaves ORIG_HEAD at the
    # pre-pull revision, so fall back to it rather than skipping the refresh.
    if [ "${BOXA_UPDATE_PULLED:-}" = "1" ]; then
        update_prev_head="${BOXA_UPDATE_PREV_HEAD:-$(git -C "$BOXA_DIR" \
            rev-parse -q --verify ORIG_HEAD || true)}"
        if [ -n "$update_prev_head" ]; then
            keep_awake_changes="$(git -C "$BOXA_DIR" diff --name-only \
                "$update_prev_head..HEAD" -- \
                keep-awake scripts/ensure-keep-awake.sh)"
            if [ -n "$keep_awake_changes" ]; then
                "$BOXA_DIR/scripts/ensure-keep-awake.sh" refresh
            fi
        fi
    fi

    # Offer Claude token setup only if neither host OAuth credentials nor a token file exist
    claude_token_file="$HOME/.config/boxa/claude-token"
    if [ ! -f "$claude_token_file" ] \
       && [ ! -f "$HOME/.claude/.credentials.json" ] \
       && command -v claude &>/dev/null; then
        echo ""
        printf '\033[1;33m==> Claude Code token not configured. Run "boxa claude-token" to avoid daily re-login. \033[0m\n'
    fi

    # Resolver drop-in self-heal — idempotent; brings the host resolver
    # drop-in forward on every update, including the "already up to date" path.
    _boxa::self_heal_resolver_drop_in

    # Host-provisioning self-heal (ADR 0017). install.sh is the canonical
    # creator; `boxa update` brings existing installs forward by running the
    # SAME shared registry of unconditional (category-A) provisioning steps on
    # EVERY invocation — allow-for host state, the agent-browser helpers /
    # host-state / upstream skill, the boxa skill, the mkcert binary, the
    # allowlist example, and shell completions. `--quiet-if-noop` keeps a
    # steady-state run silent: only a real provisioning action or a warning
    # surfaces in the update log. This single shared seam is what keeps install
    # / update / `boxa doctor` from drifting (the bug ADR 0017 fixes).
    # shellcheck source=lib/provisioning.sh
    source "$BOXA_DIR/lib/provisioning.sh"
    # First, because the steps below use it: Python for the host commands.
    # Asks once per build; an update of Boxa that brings a newer one asks again.
    if [ -x "$BOXA_DIR/scripts/ensure-host-python.sh" ]; then
        "$BOXA_DIR/scripts/ensure-host-python.sh" offer || true
        HOST_PYTHON=""
    fi
    boxa::run_provisioning repair-a || true
    if [ "$(boxa::provisioning_probe t3-lab)" = missing ]; then
        echo "Boxa T3 Lab needs a refresh. Run boxa doctor --fix t3-lab."
    fi
    if [ "$(boxa::provisioning_probe t3-web)" = missing ]; then
        echo "Boxa T3 web needs a refresh. Run boxa doctor --fix t3-web."
    fi
    if [ "$(boxa::provisioning_probe git-guard)" = missing ]; then
        echo "The Git guard of protected Projects needs an install or refresh. Run boxa doctor --fix git-guard."
    fi
    if [ "${#BOXA_PROVISIONING_FAILED[@]}" -gt 0 ]; then
        printf '\033[1;33m==> Some provisioning steps need attention: %s. Run "boxa doctor" for details.\033[0m\n' \
            "${BOXA_PROVISIONING_FAILED[*]}"
    fi

    # MCP onboarding (ADR 0013) — an elective (category-B) step, now run on
    # EVERY update (moved out of the post-pull gate, ADR 0017 § 4). Its
    # seen/dismissed marker keeps it quiet once decided, so always-running it
    # never re-nags; a fresh eligible install still gets the one-time offer
    # regardless of whether the repo changed.
    if [ -x "$BOXA_DIR/scripts/ensure-mcp-onboarding.sh" ]; then
        "$BOXA_DIR/scripts/ensure-mcp-onboarding.sh" --quiet-if-noop || true
    fi

    # Agent identity (ADR 0032) — one-time elective offer. Run it before the
    # SSH gate migration so choosing the dedicated Agent gate suppresses the
    # older personal-agent forwarding offer.
    if [ -x "$BOXA_DIR/scripts/ensure-agent-identity.sh" ]; then
        "$BOXA_DIR/scripts/ensure-agent-identity.sh" offer || true
    fi

    # SSH gate migration (ADR 0026) — one-time elective offer. A global gate
    # choice or the separate dismissed marker suppresses later update prompts.
    if [ -x "$BOXA_DIR/scripts/ensure-ssh-gate.sh" ]; then
        "$BOXA_DIR/scripts/ensure-ssh-gate.sh" offer || true
    fi

    if [ "${BOXA_UPDATE_PULLED:-}" = "1" ]; then
        # HTTPS upgrade prompt (ADR 0008 Phase 6). Offered exactly once per
        # install: a user who declines flips `optout=true` in https.conf and
        # the prompt never fires again. A user who accepts ends up with
        # `active=true`, all running projects' routes rewritten to websecure,
        # and `boxa_traefik` recreated with the HTTPS entrypoints — every
        # state change is gated on a single UAC (Windows trust install).
        #
        # We only prompt on an interactive TTY: non-interactive `boxa update`
        # (e.g. from a CI cron) leaves https.conf untouched so a later
        # interactive update still gets the chance to ask.
        if ! boxa::https_active \
            && ! boxa::https_optout \
            && [ -t 0 ] && [ -t 1 ]; then
            echo ""
            echo -e "\033[1;36m==> Boxa can now serve every project over HTTPS with a locally-trusted cert.\033[0m"
            echo "    Enabling this:"
            echo "      - installs a mkcert-managed root CA into your host trust stores"
            echo "        (Linux/macOS native, plus Windows on WSL2 — fires UAC once)"
            echo "      - re-emits every existing route file with the websecure entrypoint"
            echo "      - recreates boxa_traefik with the HTTPS listener on :443"
            echo "    Declining keeps boxa HTTP-only; you won't be asked again on subsequent updates."
            echo "    (Run 'boxa dns-install --enable-https' later to opt in.)"
            echo ""
            ans=""
            read -r -p "Run HTTPS upgrade now? [Y/n] " ans || ans=""
            case "$ans" in
                ""|y|Y|yes|YES)
                    # Single source of truth for the upgrade sequence —
                    # see _boxa::run_https_upgrade. Both this prompt and
                    # the standalone `boxa dns-install --enable-https`
                    # command call it, so the user lands in the same
                    # consistent state regardless of how the upgrade got
                    # triggered.
                    _boxa::run_https_upgrade || true
                    ;;
                *)
                    echo "Skipping HTTPS upgrade. Run 'boxa dns-install --enable-https' later if you change your mind."
                    if ! boxa::write_https_field optout true; then
                        echo -e "\033[1;33mWARN: failed persisting opt-out to https.conf; next update may ask again.\033[0m"
                    fi
                    ;;
            esac
        fi
        # (MCP onboarding moved to the always-run self-heal section above,
        # ADR 0017 § 4 — it no longer depends on a repo change.)
        if [ "$#" -eq 0 ] && boxa::agent_text_only_update "${update_prev_head:-}"; then
            if [[ " ${BOXA_PROVISIONING_REPAIRED[*]} ${BOXA_PROVISIONING_OK[*]} " != *" boxa-skill "* ]]; then
                echo "Agent text refresh failed. Run boxa doctor --fix boxa-skill." >&2
                exit 1
            fi
            echo "Only agent instructions changed. Skipping image rebuild."
            exit 0
        fi
        echo "Rebuilding image..."
        exec "$BOXA_DIR/build.sh" "$@"
    else
        echo "No changes, skipping rebuild."
    fi
    exit 0
fi

# --- boxa doctor -----------------------------------------------------------

if [ "$MODE" = "doctor" ]; then
    _doctor_ownership_project_from_cwd() {
        local cwd name candidate best=""

        cwd=$(realpath -e -- .) || return 1
        while IFS=$'\t' read -r name candidate; do
            [ -n "$candidate" ] || continue
            candidate=$(realpath -e -- "$candidate" 2>/dev/null) || continue
            if { [ "$cwd" = "$candidate" ] || [[ "$cwd" == "$candidate/"* ]]; } \
                && ((${#candidate} > ${#best})); then
                best=$candidate
            fi
        done < <(_boxa::forge_project_targets)
        [ -n "$best" ] || best=$cwd
        printf '%s\n' "$best"
    }

    _doctor_fix_ownership() {
        local target="${1:-}" requested_path="" project_root container mode rc=0

        if [ -z "$target" ]; then
            requested_path=$(_doctor_ownership_project_from_cwd) || return 1
            boxa::names_from_path "$requested_path"
        elif [ -d "$target" ]; then
            requested_path=$(realpath -e -- "$target") || return 1
            boxa::names_from_path "$requested_path"
        else
            boxa::names_from_token "$target"
        fi
        container=$BOXA_CONTAINER_NAME
        if ! docker ps --filter "name=^${container}$" --format '{{.Names}}' \
                | grep -qxF "$container"; then
            printf 'boxa doctor: Container %s is not running; start the Project first.\n' \
                "$container" >&2
            return 1
        fi
        project_root=$(_boxa::container_project_path "$container" 2>/dev/null || true)
        if [ -z "$project_root" ]; then
            printf 'boxa doctor: Cannot resolve the Project root from Container %s.\n' \
                "$container" >&2
            return 1
        fi
        if [ -n "$requested_path" ] && [ "$requested_path" != "$project_root" ]; then
            printf 'boxa doctor: Refusing path outside Container %s Project root: %s\n' \
                "$container" "$requested_path" >&2
            return 1
        fi
        mode=auto
        if ! mode=$(ownership_config_read "$OWNERSHIP_CONFIG_HOST_FILE"); then
            echo "boxa doctor: WARNING: Invalid ownership_fix value; using auto." >&2
            mode=auto
        fi
        printf 'Running boxa doctor --fix ownership for %s (mode: %s)...\n\n' \
            "$project_root" "$mode"
        docker exec -u 0 "$container" bash -c '
            source /usr/local/lib/boxa/ownership.sh
            boxa_ownership_run "$1" "$(id -u node)" "$2" unlimited doctor
        ' _ "$project_root" "$mode" || rc=$?
        return "$rc"
    }

    # Ownership is Project-scoped and takes an optional Project argument, so
    # it bypasses ADR 0017's host-wide provisioning-step registry.
    if [ "${DOCTOR_ARGS[0]:-}" = --fix ] \
        && [ "${DOCTOR_ARGS[1]:-}" = ownership ]; then
        if [ "${#DOCTOR_ARGS[@]}" -gt 3 ] || [[ "${DOCTOR_ARGS[2]:-}" == --* ]]; then
            echo "Usage: boxa doctor --fix ownership [project|path]" >&2
            exit 2
        fi
        ownership_doctor_rc=0
        _doctor_fix_ownership "${DOCTOR_ARGS[2]:-}" || ownership_doctor_rc=$?
        exit "$ownership_doctor_rc"
    fi

    # Repeatable host-provisioning repair, independent of any repo change
    # (ADR 0017 § 3). Default: silently repair every unconditional (category-A)
    # step and REPORT every elective (category-B) step that is missing or was
    # declined — never mutating an elective. Bare `--fix` repairs missing
    # electives; declined electives require naming the step explicitly. Steps
    # request sudo only at the moment they need it (the ensure-*.sh scripts use
    # `sudo -n` internally), so there is no upfront prompt.
    # shellcheck source=lib/provisioning.sh
    source "$BOXA_DIR/lib/provisioning.sh"

    # shellcheck source=lib/windows-host-state.sh
    source "$BOXA_DIR/lib/windows-host-state.sh"

    # Functional DNS path probing applies only on WSL2. The DNS script owns
    # the reusable probe helpers and exposes this stable key=value report so
    # doctor need not duplicate either platform detection or verdict logic.
    DOCTOR_DNS_APPLICABLE=false
    DOCTOR_DNS_STATE=""
    DOCTOR_DNS_WSL=""
    DOCTOR_DNS_WINDOWS=""
    DOCTOR_DNS_CAUSE=""
    _doctor_probe_dns_path() {
        local key value
        [ -x "$BOXA_DIR/scripts/dns-install.sh" ] || return 0
        while IFS='=' read -r key value; do
            case "$key" in
                applicable) DOCTOR_DNS_APPLICABLE="$value" ;;
                state)      DOCTOR_DNS_STATE="$value" ;;
                wsl)        DOCTOR_DNS_WSL="$value" ;;
                windows)    DOCTOR_DNS_WINDOWS="$value" ;;
                cause)      DOCTOR_DNS_CAUSE="$value" ;;
            esac
        done < <("$BOXA_DIR/scripts/dns-install.sh" probe 2>/dev/null || true)
        if [ "$DOCTOR_DNS_APPLICABLE" = "true" ] \
            && { [ "$DOCTOR_DNS_STATE" = "wsl-broken" ] \
                || [ "$DOCTOR_DNS_STATE" = "windows-broken" ]; }; then
            BOXA_PROVISIONING_PREREQ_MISSING+=("dns-path")
        fi
    }

    _doctor_print_dns_path() {
        [ "$DOCTOR_DNS_APPLICABLE" = "true" ] || return 0
        echo ""
        echo "DNS path probes:"
        printf '  WSL side:      %s\n' "$DOCTOR_DNS_WSL"
        printf '  Windows side:  %s\n' "$DOCTOR_DNS_WINDOWS"
        printf '  Verdict:       %s\n' "$DOCTOR_DNS_STATE"
        if [ -n "$DOCTOR_DNS_CAUSE" ]; then
            printf '  Cause:         %s\n' "$DOCTOR_DNS_CAUSE"
        fi
    }

    # What boxa installed on the Windows host and what is there now. Read-only;
    # the report is empty outside WSL2.
    _doctor_read_windows_host_state() {
        [ -x "$BOXA_DIR/scripts/dns-install.sh" ] || return 0
        windows_host_state::read \
            < <("$BOXA_DIR/scripts/dns-install.sh" drift 2>/dev/null || true)
    }

    # Repairs of the Windows side. They are not provisioning steps: they have no
    # remembered choice, and their state can be `unknown` or `conflict`.
    DOCTOR_WINDOWS_ITEMS=(windows-dns windows-ca windows-firewall)
    DOCTOR_WINDOWS_TRIED=()
    DOCTOR_WINDOWS_REFUSED=()
    BOXA_PROVISIONING_HOLD_KEEP_AWAKE=false

    # Repair every item that the drift report calls missing. Arguments: the items
    # asked for by name; none means all. Each writer says itself what it changes
    # and that Windows will ask (UAC). Whether a repair worked is decided by the
    # next drift report, not by exit codes.
    _doctor_repair_windows_items() {
        local item state detail rc
        for item in "${DOCTOR_WINDOWS_ITEMS[@]}"; do
            [ "$#" -eq 0 ] || [[ " $* " == *" $item "* ]] || continue
            state="$(windows_host_state::get "$item")"
            detail="$(windows_host_state::get "$item-detail")"
            [ -n "$state" ] || { state="n/a"; detail="not a WSL2 host"; }
            case "$state" in
                missing) ;;
                unknown|conflict)
                    echo "$item: $state, not repaired: $detail"
                    [ "$#" -eq 0 ] || DOCTOR_WINDOWS_REFUSED+=("$item")
                    continue
                    ;;
                *)
                    [ "$#" -eq 0 ] \
                        || echo "$item: $state${detail:+ ($detail)}, nothing to repair."
                    continue
                    ;;
            esac
            DOCTOR_WINDOWS_TRIED+=("$item")
            case "$item" in
                windows-dns)
                    if [ "$DOCTOR_NRPT_ASKED" = true ]; then
                        echo "windows-dns: not asked for again in this run. Try again with: boxa doctor --fix windows-dns"
                    else
                        "$BOXA_DIR/scripts/dns-install.sh" repair-windows-dns || true
                    fi
                    ;;
                windows-ca)
                    "$BOXA_DIR/scripts/dns-install.sh" repair-windows-ca || true
                    ;;
                windows-firewall)
                    rc=0
                    "$BOXA_DIR/scripts/ensure-keep-awake.sh" heal-firewall || rc=$?
                    # shellcheck disable=SC2034  # HOLD is read by lib/provisioning.sh
                    case "$rc" in
                        0) ;;
                        3)
                            # No daemon and nobody was asked yet: the usual state
                            # after a move to another Windows. The keep-awake step
                            # starts it and adds the rule with one prompt.
                            if [ "${#DOCTOR_FIX_STEPS[@]}" -eq 0 ] \
                                || [[ " ${DOCTOR_FIX_STEPS[*]} " == *" keep-awake "* ]]; then
                                echo "windows-firewall: the keep-awake daemon is not running, left to the keep-awake step."
                            else
                                echo "windows-firewall: not repaired, the keep-awake daemon is not running. Start it and add the rule with: boxa doctor --fix keep-awake"
                            fi
                            ;;
                        *) BOXA_PROVISIONING_HOLD_KEEP_AWAKE=true ;;
                    esac
                    ;;
            esac
        done
    }

    # Parse `[--fix [step…]]`.
    DOCTOR_FIX=false
    DOCTOR_FIX_STEPS=()
    for _arg in "${DOCTOR_ARGS[@]:-}"; do
        [ -z "$_arg" ] && continue
        case "$_arg" in
            --fix) DOCTOR_FIX=true ;;
            -*)
                echo "boxa doctor: unknown flag '$_arg'" >&2
                echo "Usage: boxa doctor [--fix [step…]]" >&2
                exit 2 ;;
            *)
                if $DOCTOR_FIX; then
                    DOCTOR_FIX_STEPS+=("$_arg")
                else
                    echo "boxa doctor: unexpected argument '$_arg' (step ids require --fix)" >&2
                    exit 2
                fi ;;
        esac
    done

    # Check every name before anything runs, and split the Windows items from the
    # steps of the registry.
    DOCTOR_WINDOWS_STEPS=()
    DOCTOR_REGISTRY_STEPS=()
    _valid_ids=("${BOXA_PROVISIONING_STEPS[@]%%|*}" "${DOCTOR_WINDOWS_ITEMS[@]}")
    for _step in "${DOCTOR_FIX_STEPS[@]}"; do
        if [[ " ${DOCTOR_WINDOWS_ITEMS[*]} " == *" $_step "* ]]; then
            DOCTOR_WINDOWS_STEPS+=("$_step")
        elif [[ " ${_valid_ids[*]} " == *" $_step "* ]]; then
            DOCTOR_REGISTRY_STEPS+=("$_step")
        else
            echo "boxa doctor: unknown step '$_step'" >&2
            echo "" >&2
            echo "Valid step ids:" >&2
            printf '  - %s\n' "${_valid_ids[@]}" >&2
            exit 3
        fi
    done

    # DNS host artifacts are unconditional once a sticky local preference is
    # present. The shared dns-install path probes WSL2 before writing either
    # artifact, so doctor repairs skipped artifacts only after the functional
    # path heals and never removes or re-prompts for them while it is broken.
    # Not for a repair of named Windows items only: it would add its own UAC
    # prompt. The file tells whether it asked for the NRPT rule.
    DOCTOR_NRPT_ASKED=false
    if [ "${#DOCTOR_WINDOWS_STEPS[@]}" -eq 0 ] \
        || [ "${#DOCTOR_REGISTRY_STEPS[@]}" -gt 0 ]; then
        _nrpt_attempt="$(mktemp)" || _nrpt_attempt=""
        _BOXA_NRPT_ATTEMPT_FILE="$_nrpt_attempt" _boxa::self_heal_resolver_drop_in
        [ ! -s "$_nrpt_attempt" ] || DOCTOR_NRPT_ASKED=true
        rm -f "$_nrpt_attempt"
    fi

    _doctor_print_step() {
        case "$1" in
            ssh-gate)   echo "  - ssh-gate    (disable: boxa ssh off --global)" ;;
            keep-awake) echo "  - keep-awake    (disable: boxa keep-awake disable)" ;;
            *)          echo "  - $1" ;;
        esac
    }

    _doctor_print_summary() {
        local -a ok_steps=()
        # The Windows host state above already names the firewall rule.
        local firewall_state hidden_line='^$'
        firewall_state="$(windows_host_state::get windows-firewall)"
        [ -z "$firewall_state" ] || hidden_line='^Windows firewall rule:'
        for _step in "${BOXA_PROVISIONING_OK[@]}"; do
            # Reachable today, but not as installed: no "Already OK".
            [ "$_step:$firewall_state" != keep-awake:missing ] || continue
            ok_steps+=("$_step")
        done
        echo ""
        echo "=== boxa doctor summary ==="
        if [ "${#BOXA_PROVISIONING_REPAIRED[@]}" -gt 0 ]; then
            echo "Repaired:"
            for _step in "${BOXA_PROVISIONING_REPAIRED[@]}"; do
                _doctor_print_step "$_step"
            done
        fi
        if [ "${#ok_steps[@]}" -gt 0 ]; then
            echo "Already OK:"
            for _step in "${ok_steps[@]}"; do
                _doctor_print_step "$_step"
            done
        fi
        if printf '%s\n' "${BOXA_PROVISIONING_OK[@]}" \
            "${BOXA_PROVISIONING_REPAIRED[@]}" | grep -qx agent-identity; then
            "$BOXA_DIR/scripts/ensure-agent-identity.sh" summary 2>/dev/null \
                || true
        fi
        if [ "${#BOXA_PROVISIONING_SKIPPED[@]}" -gt 0 ]; then
            echo "Skipped (no runnable script):"
            for _step in "${BOXA_PROVISIONING_SKIPPED[@]}"; do echo "  - $_step"; done
        fi
        # Environment prerequisites are diagnose-only (ADR 0017 § 2, category C):
        # report what is missing with the exact remediation command; never fix.
        if [ "${#BOXA_PROVISIONING_PREREQ_MISSING[@]}" -gt 0 ]; then
            echo "Missing prerequisites (boxa cannot fix these for you):"
            for _step in "${BOXA_PROVISIONING_PREREQ_MISSING[@]}"; do
                echo "  - $_step"
                if [ "$_step" = "dns-path" ]; then
                    echo "      Environment prerequisite: make the WSL2 loopback DNS path reachable."
                    echo '      In %UserProfile%\.wslconfig:'
                    echo '        - remove networkingMode=mirrored'
                    echo '        - set localhostForwarding=true'
                    echo '      Then run in Windows PowerShell: wsl --shutdown'
                    echo '      Still degraded afterwards? Reboot Windows — a service started by'
                    echo '      the old mode (Internet Connection Sharing) can keep holding port 53.'
                else
                    echo "      $(boxa::prereq_remedy "$_step")"
                fi
            done
        fi
        if printf '%s\n' "${BOXA_PROVISIONING_OK[@]}" \
            "${BOXA_PROVISIONING_REPAIRED[@]}" | grep -qx keep-awake; then
            "$BOXA_DIR/scripts/ensure-keep-awake.sh" status 2>/dev/null \
                | grep -E '^(Relay target:|Windows firewall rule:|Diagnosis:)' \
                | grep -v "$hidden_line" || true
        elif printf '%s\n' "${BOXA_PROVISIONING_MISSING[@]}" | grep -qx keep-awake; then
            "$BOXA_DIR/scripts/ensure-keep-awake.sh" doctor 2>/dev/null \
                | grep -v "$hidden_line" || true
        fi
        # Which Python the host commands use (issue 21); always one line.
        if [ -x "$BOXA_DIR/scripts/ensure-host-python.sh" ]; then
            "$BOXA_DIR/scripts/ensure-host-python.sh" doctor || true
        fi
        # What keeps plain `git` from being guarded (ADR 0040, issue 17);
        # silent while no Project is protected and nothing is installed.
        if [ -x "$BOXA_DIR/scripts/ensure-git-guard.sh" ]; then
            "$BOXA_DIR/scripts/ensure-git-guard.sh" doctor || true
        fi
    }

    if $DOCTOR_FIX; then
        # Repair mode. With step ids: repair exactly those. Without: repair all
        # unconditional steps plus every elective that was never decided.
        #
        # The Windows side goes first: without the firewall rule keep-awake looks
        # broken, and its repair would reinstall it only because of the rule.
        _windows_state_read=false
        if [ "${#DOCTOR_FIX_STEPS[@]}" -gt 0 ]; then
            echo "Running boxa doctor --fix ${DOCTOR_FIX_STEPS[*]}..."
            echo ""
            if [ "${#DOCTOR_WINDOWS_STEPS[@]}" -gt 0 ]; then
                _doctor_read_windows_host_state
                _windows_state_read=true
                _doctor_repair_windows_items "${DOCTOR_WINDOWS_STEPS[@]}"
            fi
            if [ "${#DOCTOR_REGISTRY_STEPS[@]}" -gt 0 ]; then
                boxa::run_provisioning fix "${DOCTOR_REGISTRY_STEPS[@]}"
            else
                # Without ids it would repair everything.
                BOXA_PROVISIONING_REPAIRED=()
                BOXA_PROVISIONING_OK=()
                BOXA_PROVISIONING_FAILED=()
                BOXA_PROVISIONING_SKIPPED=()
                BOXA_PROVISIONING_MISSING=()
                BOXA_PROVISIONING_DECLINED=()
                BOXA_PROVISIONING_PREREQ_MISSING=()
            fi
        else
            echo "Running boxa doctor --fix (unconditional + missing elective steps)..."
            echo ""
            _doctor_read_windows_host_state
            _windows_state_read=true
            _doctor_repair_windows_items
            boxa::run_provisioning fix
        fi
        _doctor_probe_dns_path
        _doctor_print_dns_path
        # The first report still holds when no repair ran after it.
        if [ "$_windows_state_read" = false ] \
            || [ "${#DOCTOR_WINDOWS_TRIED[@]}" -gt 0 ] \
            || [ "${#BOXA_PROVISIONING_REPAIRED[@]}" -gt 0 ] \
            || [ "${#BOXA_PROVISIONING_FAILED[@]}" -gt 0 ] \
            || [ "${#BOXA_PROVISIONING_MISSING[@]}" -gt 0 ]; then
            _doctor_read_windows_host_state
        fi
        windows_host_state::print
        for _step in "${DOCTOR_WINDOWS_TRIED[@]}"; do
            if [ "$(windows_host_state::get "$_step")" = ok ]; then
                BOXA_PROVISIONING_REPAIRED+=("$_step")
            else
                BOXA_PROVISIONING_FAILED+=("$_step")
            fi
        done
        BOXA_PROVISIONING_FAILED+=("${DOCTOR_WINDOWS_REFUSED[@]}")
        _doctor_print_summary
        if [ "${#BOXA_PROVISIONING_MISSING[@]}" -gt 0 ]; then
            echo "Still not configured after --fix (the repair did not resolve these):"
            for _step in "${BOXA_PROVISIONING_MISSING[@]}"; do echo "  - $_step"; done
        fi
        if [ "${#BOXA_PROVISIONING_DECLINED[@]}" -gt 0 ]; then
            echo "Declined earlier — left untouched (enable explicitly with 'boxa doctor --fix <step>'):"
            for _step in "${BOXA_PROVISIONING_DECLINED[@]}"; do echo "  - $_step"; done
        fi
    else
        # Default: repair unconditional steps + report electives in one pass.
        echo "Running boxa doctor (repairing unconditional host provisioning)..."
        echo ""
        boxa::run_provisioning default
        _doctor_probe_dns_path
        _doctor_print_dns_path
        _doctor_read_windows_host_state
        windows_host_state::print
        _doctor_print_summary
        if [ "${#BOXA_PROVISIONING_MISSING[@]}" -gt 0 ]; then
            echo "Not configured (elective — run the command to set up):"
            for _step in "${BOXA_PROVISIONING_MISSING[@]}"; do
                echo "  - $_step    →  boxa doctor --fix $_step"
            done
        fi
        if [ "${#BOXA_PROVISIONING_DECLINED[@]}" -gt 0 ]; then
            echo "Declined earlier (run the command to enable):"
            for _step in "${BOXA_PROVISIONING_DECLINED[@]}"; do
                echo "  - $_step    →  boxa doctor --fix $_step"
            done
        fi
    fi

    report_broken_host_connections

    report_retired_codex_delegate_entries

    unexpected_shared_config="$(shared_config_unexpected_files)"
    if [ -n "$unexpected_shared_config" ]; then
        echo ""
        echo "WARNING: Unexpected files in ~/.config/boxa/shared/:"
        while IFS= read -r unexpected_file; do
            [ -n "$unexpected_file" ] && echo "  - $unexpected_file"
        done <<< "$unexpected_shared_config"
        echo "Only SHARED_CONFIG_FILES manifest entries are permitted there."
    fi

    if [ "${#BOXA_PROVISIONING_FAILED[@]}" -gt 0 ]; then
        echo ""
        echo "Failed:"
        for _step in "${BOXA_PROVISIONING_FAILED[@]}"; do echo "  - $_step"; done
        echo ""
        echo "One or more provisioning steps failed; see output above."
        exit 1
    fi
    if windows_host_state::drifted; then
        echo ""
        echo "The Windows host state above needs your action."
        exit 1
    fi
    # A missing prerequisite is a non-zero signal even though doctor cannot fix
    # it — scripts/CI should notice the host is not ready.
    if [ "${#BOXA_PROVISIONING_PREREQ_MISSING[@]}" -gt 0 ]; then
        echo ""
        echo "Host provisioning is OK, but prerequisites above need your action."
        exit 1
    fi
    # Under --fix, an elective that is STILL missing after its repair ran means
    # the requested fix did not take effect (e.g. non-interactive MCP onboarding)
    # — surface it as a failure. A missing elective in the default (report) flow
    # is expected and stays exit 0.
    if $DOCTOR_FIX && [ "${#BOXA_PROVISIONING_MISSING[@]}" -gt 0 ]; then
        echo ""
        echo "Some requested fixes did not take effect; see above."
        exit 1
    fi
    echo ""
    echo "Host provisioning is healthy."
    exit 0
fi

# --- boxa uninstall --------------------------------------------------------

if [ "$MODE" = "uninstall" ]; then
    # Forward any flags (currently just --purge-ca) through to build.sh,
    # which owns the actual uninstall lifecycle (full_reset + dns-install
    # uninstall + optional CA purge + image / network / config cleanup).
    # Ordering invariant: archive OOM evidence synchronously before build.sh
    # stops and removes the Containers needed to correlate those events.
    if [ -x "$BOXA_DIR/scripts/sweep-oom-events.sh" ]; then
        "$BOXA_DIR/scripts/sweep-oom-events.sh" || true
    fi
    # Keep-awake owns host autostart outside Docker. Tear it down before the
    # existing Host connection sweep and leave that connection to the sweep's
    # canonical removal path.
    if [ -x "$BOXA_DIR/scripts/ensure-keep-awake.sh" ]; then
        "$BOXA_DIR/scripts/ensure-keep-awake.sh" teardown \
            --keep-connection --remove-state || true
    fi
    # The Git guard is a root-owned file outside Docker (ADR 0040, issue 17).
    if [ -x "$BOXA_DIR/scripts/ensure-git-guard.sh" ]; then
        "$BOXA_DIR/scripts/ensure-git-guard.sh" remove --if-installed || true
    fi
    sweep_host_connections
    exec "$BOXA_DIR/build.sh" --uninstall "$@"
fi

# --- boxa dns-install / dns-status / dns-uninstall -------------------------

if [ "$MODE" = "dns-install" ]; then
    # Special-case the HTTPS state changes — they need Traefik + route
    # file orchestration that lives in docker-run.sh (bootstrap_traefik,
    # apply_port_routes). Routing through the orchestration helpers makes
    # the standalone `boxa dns-install --enable-https` end in the same
    # consistent state as the `boxa update` prompt path. The default DNS
    # resolver setup still execs through unchanged.
    case " $* " in
        *' --enable-https '*)
            _boxa::run_https_upgrade
            exit $?
            ;;
        *' --disable-https '*)
            _boxa::run_https_downgrade
            exit $?
            ;;
    esac
    exec "$BOXA_DIR/scripts/dns-install.sh" install "$@"
fi

if [ "$MODE" = "dns-status" ]; then
    exec "$BOXA_DIR/scripts/dns-install.sh" status "$@"
fi

if [ "$MODE" = "dns-uninstall" ]; then
    exec "$BOXA_DIR/scripts/dns-install.sh" uninstall "$@"
fi

# --- boxa prune ------------------------------------------------------------

if [ "$MODE" = "prune" ]; then
    if [ "${PRUNE_ALL:-false}" = true ]; then
        echo "=== Pruning ALL Docker build cache ==="
        docker builder prune --all -f
    else
        # Calculate reserve from image size + 2GB margin
        IMAGE="$BRAND_IMAGE"
        RESERVE="10gb"
        if docker image inspect "$IMAGE" >/dev/null 2>&1; then
            SIZE_STR=$(docker images "$IMAGE" --format '{{.Size}}')
            SIZE_NUM=$(echo "$SIZE_STR" | grep -oP '^[\d.]+')
            SIZE_UNIT=$(echo "$SIZE_STR" | grep -oP '[A-Z]+$')
            if [ "$SIZE_UNIT" = "GB" ]; then
                RESERVE="$(echo "$SIZE_NUM + 2" | bc | awk '{printf "%d\n", $1 + ($1 != int($1))}')gb"
            elif [ "$SIZE_UNIT" = "MB" ]; then
                RESERVE="$(echo "$SIZE_NUM / 1024 + 2" | bc | awk '{printf "%d\n", $1 + ($1 != int($1))}')gb"
            fi
        fi
        echo "=== Pruning old Docker build cache (reserving $RESERVE) ==="
        docker buildx prune --reserved-space "$RESERVE" -f
    fi
    docker image prune -f
    exit 0
fi

# --- boxa cursor [name] ---------------------------------------------------

if [ "$MODE" = "cursor" ]; then
    attach_ide cursor "${CURSOR_TARGET:-}"
    exit 0
fi

# --- boxa code [name] ----------------------------------------------------

if [ "$MODE" = "code" ]; then
    attach_ide code "${CODE_TARGET:-}"
    exit 0
fi

# --- boxa port <port> ------------------------------------------------------

if [ "$MODE" = "port" ]; then
    if [ -z "${PORT_NUM:-}" ]; then
        echo "Usage: boxa port <port>" >&2
        exit 1
    fi

    if ! [[ "$PORT_NUM" =~ ^[0-9]+$ ]]; then
        echo "Port must be a number." >&2
        exit 1
    fi

    # Persist to default-ports.conf (deduplicated)
    ports_file="$HOME/.config/boxa/default-ports.conf"
    mkdir -p "$HOME/.config/boxa"
    touch "$ports_file"
    grep -qxF "$PORT_NUM" "$ports_file" 2>/dev/null || echo "$PORT_NUM" >> "$ports_file"

    # Apply to all running containers
    running=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
    if [ -z "$running" ]; then
        echo "Port saved to default-ports.conf. No running containers."
        _boxa::dns_degradation_reminder
        exit 0
    fi

    mkdir -p "$TRAEFIK_CONFIG_DIR"
    while IFS= read -r container; do
        [ -z "$container" ] && continue
        apply_port_routes "$container"
    done <<< "$running"

    # Print summary
    echo "Route added to all running containers:"
    scheme="$(boxa::url_scheme)"
    while IFS= read -r container; do
        [ -z "$container" ] && continue
        local_project="${container#boxa-}"
        echo "  ${scheme}://$(boxa::route_host_display "$local_project" "$PORT_NUM") → ${container}:${PORT_NUM}"
    done <<< "$running"
    _boxa::dns_degradation_reminder
    exit 0
fi

# --- boxa ports ------------------------------------------------------------

if [ "$MODE" = "ports" ]; then
    PORTS_SHOW_ALL=false
    PORTS_SHOW_EXTERNAL=false
    PORTS_MACHINE=false
    for arg in "$@"; do
        case "$arg" in
            --all)      PORTS_SHOW_ALL=true ;;
            --external) PORTS_SHOW_EXTERNAL=true ;;
            -m|--machine-readable) PORTS_MACHINE=true ;;
            -h|--help) show_command_help ports ;;
            *) echo "Unknown flag: $arg" >&2; exit 2 ;;
        esac
    done

    if [ ! -d "$TRAEFIK_CONFIG_DIR" ] || [ -z "$(ls -A "$TRAEFIK_CONFIG_DIR" 2>/dev/null)" ]; then
        [ "$PORTS_MACHINE" = false ] && echo "No active port routes."
        _boxa::dns_degradation_reminder "$PORTS_MACHINE"
        exit 0
    fi

    # Bucket registered route filenames by container. Filename format is
    # `<container>-<port>.yml` (see apply_port_routes); split off the
    # trailing -<port>.
    declare -A PORTS_BY_CONTAINER=()
    for f in "$TRAEFIK_CONFIG_DIR"/*.yml; do
        [ -f "$f" ] || continue
        base="$(basename "$f" .yml)"
        port="${base##*-}"
        container="${base%-*}"
        { [ -n "$container" ] && [ -n "$port" ]; } || continue
        PORTS_BY_CONTAINER["$container"]+="$port "
    done

    if [ "${#PORTS_BY_CONTAINER[@]}" -eq 0 ]; then
        [ "$PORTS_MACHINE" = false ] && echo "No active port routes."
        _boxa::dns_degradation_reminder "$PORTS_MACHINE"
        exit 0
    fi

    any_output=false
    scheme="$(boxa::url_scheme)"
    for container in $(printf '%s\n' "${!PORTS_BY_CONTAINER[@]}" | sort); do
        running=false
        if docker ps --filter "name=^${container}$" --format '{{.ID}}' | grep -q .; then
            running=true
        fi
        if [ "$running" = false ] && [ "$PORTS_SHOW_ALL" = false ]; then
            continue
        fi

        # shellcheck disable=SC2206  # intentional word-split: space-joined ports
        routed_ports=(${PORTS_BY_CONTAINER[$container]})
        mapfile -t routed_ports < <(printf '%s\n' "${routed_ports[@]}" | sort -un)

        probe_failed=false
        if [ "$running" = true ] && [ "$PORTS_SHOW_ALL" = false ]; then
            if listening_output=$(list_listening_ports_in_container "$container"); then
                if [ -n "$listening_output" ]; then
                    mapfile -t listening_ports <<< "$listening_output"
                    declare -A listen_set=()
                    for p in "${listening_ports[@]}"; do listen_set["$p"]=1; done
                    filtered=()
                    for p in "${routed_ports[@]}"; do
                        [ "${listen_set[$p]:-0}" = 1 ] && filtered+=("$p")
                    done
                    routed_ports=("${filtered[@]}")
                    unset listen_set
                else
                    # Probe succeeded, container has zero LISTEN ports.
                    # Hide the empty group so the default view stays honest
                    # about "nothing reachable right now".
                    routed_ports=()
                fi
            else
                # Probe failed (docker exec hung/erroreded). Falling back
                # to "show all registered routes" so we never silently
                # suppress URLs the user might still reach — the header is
                # annotated below so the listing's unfiltered status is
                # visible.
                probe_failed=true
            fi
        fi

        [ "${#routed_ports[@]}" -eq 0 ] && continue

        any_output=true
        project="${container#boxa-}"

        if [ "$PORTS_MACHINE" = true ]; then
            for p in "${routed_ports[@]}"; do
                local_url="${scheme}://$(boxa::route_host_display "$project" "$p")"
                if [ "$PORTS_SHOW_EXTERNAL" = true ]; then
                    ext_url="${scheme}://${p}.${project}.127.0.0.1.$(boxa::external_provider)"
                    printf '%s\t%s\t%s\t%s\n' "$container" "$p" "$local_url" "$ext_url"
                else
                    printf '%s\t%s\t%s\n' "$container" "$p" "$local_url"
                fi
            done
            continue
        fi

        echo
        if [ "$running" = false ]; then
            echo "=== ${container} (not running) ==="
        elif [ "$probe_failed" = true ]; then
            echo "=== ${container} (probe failed — listening filter skipped) ==="
        else
            echo "=== ${container} ==="
        fi

        {
            if [ "$PORTS_SHOW_EXTERNAL" = true ]; then
                printf 'PORT\tURL\tEXTERNAL URL\n'
            else
                printf 'PORT\tURL\n'
            fi
            for p in "${routed_ports[@]}"; do
                local_url="${scheme}://$(boxa::route_host_display "$project" "$p")"
                if [ "$PORTS_SHOW_EXTERNAL" = true ]; then
                    ext_url="${scheme}://${p}.${project}.127.0.0.1.$(boxa::external_provider)"
                    printf '%s\t%s\t%s\n' "$p" "$local_url" "$ext_url"
                else
                    printf '%s\t%s\n' "$p" "$local_url"
                fi
            done
        } | column -t -s "$(printf '\t')"
    done

    if [ "$any_output" = false ] && [ "$PORTS_MACHINE" = false ]; then
        if [ "$PORTS_SHOW_ALL" = false ]; then
            echo "No listening ports on running boxa containers."
            echo "Use 'boxa ports --all' to list every registered route."
        else
            echo "No active port routes."
        fi
    fi
    _boxa::dns_degradation_reminder "$PORTS_MACHINE"
    exit 0
fi

# --- boxa connect <target> <port> [local-port] [--from source] -------------

if [ "$MODE" = "connect" ]; then
    if [ "$#" -eq 0 ]; then
        running="$(list_boxa_container_names)"
        if [ -z "$running" ]; then
            echo "No running boxa containers." >&2
            exit 1
        fi

        SOURCE_CONTAINER=$(printf '%s\n' "$running" | picker::one --prompt "Source boxa: ") || exit 1
        SOURCE_PROJECT="${SOURCE_CONTAINER#boxa-}"

        target_candidates=$(printf '%s\n' "$running" | grep -vx "$SOURCE_CONTAINER" || true)
        if [ -z "$target_candidates" ]; then
            echo "No other running boxa containers to connect." >&2
            exit 1
        fi

        TARGET_CONTAINERS=$(printf '%s\n' "$target_candidates" | picker::many --prompt "Target boxaes: ") || exit 1

        service_rows=""
        while IFS= read -r target_container; do
            [ -n "$target_container" ] || continue
            discovered=$(discover_published_tcp_services "$target_container")
            [ -n "$discovered" ] && service_rows=$(printf '%s\n%s' "$service_rows" "$discovered")
        done <<< "$TARGET_CONTAINERS"
        service_rows=$(printf '%s\n' "$service_rows" | grep -v '^$' | sort -u || true)

        if [ -z "$service_rows" ]; then
            echo "No published TCP ports found in selected target boxaes." >&2
            echo "Only compose services with 'ports:' can be connected across boxaes." >&2
            exit 1
        fi

        service_choices=$(while IFS=$'\t' read -r target_project _target_container inner_name host_port private_port; do
            printf '%s / %s  %s->%s/tcp\n' \
                "$target_project" "$inner_name" "$host_port" "$private_port"
        done <<< "$service_rows")

        SELECTED_SERVICES=$(printf '%s\n' "$service_choices" | picker::many --prompt "Services to connect: ") || exit 1

        mkdir -p "$CONNECT_CONFIG_DIR"
        config_file="$(connection_config_file "$SOURCE_PROJECT")"
        touch "$config_file"

        echo "Connections for ${SOURCE_CONTAINER}:"
        while IFS= read -r display; do
            [ -n "${display:-}" ] || continue
            matched=$(while IFS=$'\t' read -r row_target_project row_target_container row_inner_name row_host_port row_private_port; do
                row_display=$(printf '%s / %s  %s->%s/tcp' "$row_target_project" "$row_inner_name" "$row_host_port" "$row_private_port")
                if [ "$row_display" = "$display" ]; then
                    printf '%s\t%s\t%s\t%s\t%s\n' "$row_target_project" "$row_target_container" "$row_inner_name" "$row_host_port" "$row_private_port"
                    break
                fi
            done <<< "$service_rows")
            [ -n "$matched" ] || continue
            IFS=$'\t' read -r target_project target_container inner_name host_port private_port <<< "$matched"
            existing=$(awk -F '\t' -v t="$target_container" -v p="$host_port" '$2 == t && $3 == p { print $4; exit }' "$config_file")
            if [ -n "$existing" ]; then
                local_port="$existing"
            else
                local_port="$(allocate_connection_port "$SOURCE_PROJECT" "$target_container" "$host_port" "$config_file")"
            fi
            alias="${inner_name}.${target_project}.boxa"
            upsert_connection_record "$SOURCE_PROJECT" "$alias" "$target_container" \
                "$host_port" "$local_port" || exit 1
            start_container_connection "$SOURCE_CONTAINER" "$target_container" "$host_port" "$local_port" "$alias"
            printf '  %-32s 10.0.2.2:%s -> %s:%s\n' "${inner_name}.${target_project}.boxa" "$local_port" "$target_container" "$host_port"
        done <<< "$SELECTED_SERVICES"

        echo "Persisted in: $config_file"
        exit 0
    fi

    CONNECT_ACTION="add"
    if [ "${1:-}" = rm ]; then
        CONNECT_ACTION="rm"
        shift
    fi

    SOURCE_TOKEN=""
    CONNECTION_NAME=""
    ALL_CONNECTIONS=false
    POSITIONAL=()
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --from)
                shift
                SOURCE_TOKEN="${1:-}"
                [ -n "$SOURCE_TOKEN" ] || { echo "Usage: boxa connect <target> <port> [local-port] [--from source]" >&2; exit 1; }
                ;;
            --from=*)
                SOURCE_TOKEN="${1#--from=}"
                ;;
            --name)
                shift
                CONNECTION_NAME="${1:-}"
                [ -n "$CONNECTION_NAME" ] || { echo "--name requires a label." >&2; exit 1; }
                ;;
            --name=*)
                CONNECTION_NAME="${1#--name=}"
                [ -n "$CONNECTION_NAME" ] || { echo "--name requires a label." >&2; exit 1; }
                ;;
            --all)
                ALL_CONNECTIONS=true
                ;;
            -h|--help) show_command_help connect ;;
            --*)
                echo "Unknown flag: $1" >&2
                exit 2
                ;;
            *)
                POSITIONAL+=("$1")
                ;;
        esac
        shift || true
    done

    TARGET_TOKEN="${POSITIONAL[0]:-}"
    TARGET_PORT="${POSITIONAL[1]:-}"
    LOCAL_PORT="${POSITIONAL[2]:-}"
    LOCAL_PORT_WAS_EXPLICIT=false
    [ -z "$LOCAL_PORT" ] || LOCAL_PORT_WAS_EXPLICIT=true

    if [ -z "$TARGET_TOKEN" ] || [ -z "$TARGET_PORT" ]; then
        echo "Usage: boxa connect host <port> [local-port] [--name <label>] [--from source | --all]" >&2
        exit 1
    fi
    if [ "${#POSITIONAL[@]}" -gt 3 ]; then
        echo "Too many positional arguments for boxa connect." >&2
        exit 1
    fi
    if ! [[ "$TARGET_PORT" =~ ^[0-9]+$ ]] || [ "$TARGET_PORT" -lt 1 ] || [ "$TARGET_PORT" -gt 65535 ]; then
        echo "Target port must be a number from 1 to 65535." >&2
        exit 1
    fi
    if [ -n "$LOCAL_PORT" ] && { ! [[ "$LOCAL_PORT" =~ ^[0-9]+$ ]] || [ "$LOCAL_PORT" -lt 1 ] || [ "$LOCAL_PORT" -gt 65535 ]; }; then
        echo "Local port must be a number from 1 to 65535." >&2
        exit 1
    fi

    if [ "$ALL_CONNECTIONS" = true ] && [ -n "$SOURCE_TOKEN" ]; then
        echo "--all cannot be combined with --from." >&2
        exit 1
    fi
    if [ "$ALL_CONNECTIONS" = true ] && [ "$TARGET_TOKEN" != host ]; then
        echo "--all is supported only for the reserved target 'host'." >&2
        exit 1
    fi

    if [ "$ALL_CONNECTIONS" = true ]; then
        SOURCE_PROJECT=""
        SOURCE_CONTAINER=""
    elif [ -n "$SOURCE_TOKEN" ]; then
        boxa::names_from_token "$SOURCE_TOKEN"
        SOURCE_PROJECT="$BOXA_PROJECT_NAME"
        SOURCE_CONTAINER="$BOXA_CONTAINER_NAME"
    else
        boxa::names_from_path "$(pwd)"
        SOURCE_PROJECT="$BOXA_PROJECT_NAME"
        SOURCE_CONTAINER="$BOXA_CONTAINER_NAME"
    fi

    if [ "$TARGET_TOKEN" = host ]; then
        TARGET_PROJECT=host
        TARGET_CONTAINER=host
    else
        boxa::names_from_token "$TARGET_TOKEN"
        TARGET_PROJECT="$BOXA_PROJECT_NAME"
        TARGET_CONTAINER="$BOXA_CONTAINER_NAME"
    fi

    if [ "$CONNECT_ACTION" = rm ]; then
        if [ "$TARGET_CONTAINER" != host ]; then
            echo "This slice supports removal only for the reserved target 'host'." >&2
            exit 1
        fi
        if [ -n "$LOCAL_PORT" ] || [ -n "$CONNECTION_NAME" ]; then
            echo "Usage: boxa connect rm host <port> [--from source | --all]" >&2
            exit 1
        fi

        remove_host_connection "$SOURCE_PROJECT" "$SOURCE_CONTAINER" \
            "$ALL_CONNECTIONS" "$TARGET_PORT" || exit 1
        exit 0
    fi

    if [ "$TARGET_CONTAINER" != host ] && [ -n "$CONNECTION_NAME" ]; then
        echo "--name is supported only for the reserved target 'host'." >&2
        exit 1
    fi

    if [ "$ALL_CONNECTIONS" = false ] \
        && ! docker ps --filter "name=^${SOURCE_CONTAINER}$" --format '{{.Names}}' | grep -qx "$SOURCE_CONTAINER"; then
        echo "Source container is not running: $SOURCE_CONTAINER" >&2
        echo "Use --from <source> when running outside the source project directory." >&2
        exit 1
    fi
    if [ "$TARGET_CONTAINER" != host ] && ! docker ps --filter "name=^${TARGET_CONTAINER}$" --format '{{.Names}}' | grep -qx "$TARGET_CONTAINER"; then
        echo "Target container is not running: $TARGET_CONTAINER" >&2
        exit 1
    fi
    GLOBAL_CONFIG_FILE="$(global_connection_config_file)"
    if [ "$ALL_CONNECTIONS" = true ]; then
        if host_connection_target_is_persisted_per_box "$TARGET_PORT"; then
            echo "Host port ${TARGET_PORT} already has a per-box connection; remove it before using --all." >&2
            exit 1
        fi
        if [ -n "$LOCAL_PORT" ] && connection_port_is_persisted_per_box "$LOCAL_PORT"; then
            echo "Local port ${LOCAL_PORT} is already used by a per-box persisted connection." >&2
            exit 1
        fi
        CONFIG_FILE="$GLOBAL_CONFIG_FILE"
    else
        if awk -F '\t' -v p="$TARGET_PORT" \
            '$2 == "host" && $3 == p { found=1 } END { exit found ? 0 : 1 }' "$GLOBAL_CONFIG_FILE" 2>/dev/null; then
            echo "Host port ${TARGET_PORT} already has a global connection; remove it with rm --all first." >&2
            exit 1
        fi
        if [ -n "$LOCAL_PORT" ] && connection_port_is_persisted "$LOCAL_PORT" "$GLOBAL_CONFIG_FILE"; then
            echo "Local port ${LOCAL_PORT} is already used by a global persisted connection." >&2
            exit 1
        fi
        CONFIG_FILE="$(connection_config_file "$SOURCE_PROJECT")"
    fi
    mkdir -p "$CONNECT_CONFIG_DIR"
    touch "$CONFIG_FILE"

    EXISTING_LOCAL_PORT="$(awk -F '\t' -v t="$TARGET_CONTAINER" -v p="$TARGET_PORT" \
        '$2 == t && $3 == p { print $4; exit }' "$CONFIG_FILE")"
    if [ -z "$LOCAL_PORT" ]; then
        if [ -n "$EXISTING_LOCAL_PORT" ]; then
            LOCAL_PORT="$EXISTING_LOCAL_PORT"
        elif [ "$ALL_CONNECTIONS" = true ]; then
            LOCAL_PORT="$(select_global_host_connection_port "$TARGET_PORT" "$CONFIG_FILE")"
        elif [ "$TARGET_CONTAINER" = host ]; then
            LOCAL_PORT="$(select_host_connection_port "$SOURCE_PROJECT" "$SOURCE_CONTAINER" "$TARGET_PORT" "$CONFIG_FILE")"
        else
            LOCAL_PORT="$(allocate_connection_port "$SOURCE_PROJECT" "$TARGET_CONTAINER" "$TARGET_PORT" "$CONFIG_FILE")"
        fi
    fi

    if connection_record_local_port_conflicts "$CONFIG_FILE" "$TARGET_CONTAINER" \
        "$TARGET_PORT" "$LOCAL_PORT"; then
        echo "Local port ${LOCAL_PORT} is already used by another persisted connection." >&2
        exit 1
    fi

    if [ "$TARGET_CONTAINER" = host ] \
        && [ "$LOCAL_PORT_WAS_EXPLICIT" = true ] \
        && [ -n "$EXISTING_LOCAL_PORT" ] \
        && [ "$EXISTING_LOCAL_PORT" != "$LOCAL_PORT" ]; then
        remove_host_connection "$SOURCE_PROJECT" "$SOURCE_CONTAINER" \
            "$ALL_CONNECTIONS" "$TARGET_PORT" || exit 1
    fi

    ALIAS="${CONNECTION_NAME:-${TARGET_PROJECT}-${TARGET_PORT}}"
    if [ "$ALL_CONNECTIONS" = true ]; then
        upsert_global_connection_record "$ALIAS" "$TARGET_CONTAINER" \
            "$TARGET_PORT" "$LOCAL_PORT" || exit 1
        global_start_failed=false
        while IFS= read -r running_container; do
            [ -n "$running_container" ] || continue
            if ! start_host_connection "$running_container" "$TARGET_PORT" "$LOCAL_PORT" "$ALIAS"; then
                echo "Failed to start global Host connection in ${running_container}." >&2
                global_start_failed=true
            fi
        done < <(list_boxa_container_names)
        [ "$global_start_failed" = false ] || exit 1
    else
        upsert_connection_record "$SOURCE_PROJECT" "$ALIAS" "$TARGET_CONTAINER" \
            "$TARGET_PORT" "$LOCAL_PORT" || exit 1
    fi

    if [ "$ALL_CONNECTIONS" = true ]; then
        echo "Connected globally: all boxes -> ${TARGET_CONTAINER}:${TARGET_PORT}"
    elif [ "$TARGET_CONTAINER" = host ]; then
        start_host_connection "$SOURCE_CONTAINER" "$TARGET_PORT" "$LOCAL_PORT" "$ALIAS"
    else
        start_container_connection "$SOURCE_CONTAINER" "$TARGET_CONTAINER" "$TARGET_PORT" "$LOCAL_PORT" "$ALIAS"
    fi

    if [ "$ALL_CONNECTIONS" = false ]; then
        echo "Connected: ${SOURCE_CONTAINER} -> ${TARGET_CONTAINER}:${TARGET_PORT}"
    fi
    echo "Use from inner Docker containers: 10.0.2.2:${LOCAL_PORT}"
    echo "Persisted in: $CONFIG_FILE"
    exit 0
fi

# --- boxa connections ------------------------------------------------------

if [ "$MODE" = "connections" ]; then
    if [ ! -d "$CONNECT_CONFIG_DIR" ] || [ -z "$(ls -A "$CONNECT_CONFIG_DIR" 2>/dev/null)" ]; then
        echo "No boxa connections."
        exit 0
    fi

    global_config_file="$(global_connection_config_file)"
    source_projects=""
    for f in "$CONNECT_CONFIG_DIR"/*.tsv; do
        [ -f "$f" ] || continue
        [ "$f" != "$global_config_file" ] || continue
        source_projects="$(printf '%s\n%s' "$source_projects" "$(basename "$f" .tsv)")"
    done
    while IFS= read -r running_container; do
        [ -n "$running_container" ] || continue
        source_projects="$(printf '%s\n%s' "$source_projects" "${running_container#boxa-}")"
    done < <(list_boxa_container_names)
    source_projects="$(printf '%s\n' "$source_projects" | grep -v '^$' | sort -u)"
    if [ -z "$source_projects" ] && [ -f "$global_config_file" ]; then
        source_projects="*"
    fi

    printf '%-25s %-28s %-16s %-12s %-7s %s\n' \
        "SOURCE" "TARGET" "INNER ENDPOINT" "STATUS" "SCOPE" "ALIAS"
    while IFS= read -r source_project; do
        [ -n "$source_project" ] || continue
        if [ "$source_project" = '*' ]; then
            source_container="all boxes"
            per_box_config_file=""
        else
            source_container="boxa-${source_project}"
            per_box_config_file="$(connection_config_file "$source_project")"
        fi

        # Probe the source container once and reuse the result for its per-box
        # records and every global record applied there.
        source_running=false
        if [ "$source_project" != '*' ] \
            && docker ps --filter "name=^${source_container}$" --format '{{.ID}}' | grep -q .; then
            source_running=true
        fi

        declare -A listen_set=()
        declare -A running_forward_set=()
        probe_failed=false
        if [ "$source_running" = true ]; then
            if listening_output=$(list_listening_ports_in_container "$source_container"); then
                if [ -n "$listening_output" ]; then
                    while IFS= read -r listening_port; do
                        listen_set["$listening_port"]=1
                    done <<< "$listening_output"
                fi
            else
                # Probe failed (docker exec hung/errored). Surface it rather than
                # silently claiming the forward is up; records fall back to
                # "down" ("forward down" for Host records) below since
                # liveness could not be confirmed.
                probe_failed=true
                echo "WARNING: could not probe listeners in ${source_container}; STATUS shown as 'down'/'forward down'." >&2
            fi
            if running_forward_output=$(list_running_connection_ports_in_container "$source_container"); then
                if [ -n "$running_forward_output" ]; then
                    while IFS= read -r running_forward_port; do
                        running_forward_set["$running_forward_port"]=1
                    done <<< "$running_forward_output"
                fi
            else
                probe_failed=true
                echo "WARNING: could not probe connection processes in ${source_container}; STATUS shown as 'down'/'forward down'." >&2
            fi
        fi

        for scoped_config_file in "$global_config_file" "$per_box_config_file"; do
            if [ -z "$scoped_config_file" ] || [ ! -f "$scoped_config_file" ]; then
                continue
            fi
            if [ "$scoped_config_file" = "$global_config_file" ]; then
                connection_scope="all"
            else
                connection_scope="box"
            fi
            while IFS=$'\t' read -r alias target_container target_port local_port; do
                [ -n "${alias:-}" ] || continue
                case "$alias" in \#*) continue ;; esac

                # STATUS reflects the real state of the forward:
                #   stopped — source container is not running
                #   up      — source running and a listener holds the local port
                #   down    — source running but no listener (dead forward, or
                #             the liveness probe could not confirm it)
                if [ "$source_running" = false ]; then
                    status="stopped"
                elif [ "$probe_failed" = false ] && [ -n "$local_port" ] \
                    && [ "${listen_set[$local_port]:-0}" = 1 ] \
                    && [ "${running_forward_set[$local_port]:-0}" = 1 ]; then
                    if [ "$target_container" = host ]; then
                        if host_connection_support_finding \
                            "$source_container" "$target_port" >/dev/null; then
                            status="forward down"
                        elif host_connection_tcp_touch "$source_container" "$local_port"; then
                            status="up"
                        else
                            status="host down"
                        fi
                    else
                        status="up"
                    fi
                elif [ "$target_container" = host ]; then
                    status="forward down"
                else
                    status="down"
                fi

                printf '%-25s %-28s %-16s %-12s %-7s %s\n' \
                    "$source_container" "${target_container}:${target_port}" \
                    "10.0.2.2:${local_port}" "$status" "$connection_scope" "$alias"
            done < "$scoped_config_file"
        done
    done <<< "$source_projects"
    exit 0
fi

# --- boxa stop [nazev] -----------------------------------------------------

if [ "$MODE" = "stop" ]; then
    if [ "$CLEAN_VOLUMES" = true ]; then
        stop_untouched="Nothing was stopped or deleted."
    else
        stop_untouched="Nothing was stopped."
    fi

    # Print `<name><TAB><full ID>` for every user Container, or for the ones
    # with that name or those two, asked in one question. Only an answered list
    # may be empty: without one, or with anything else than what was asked for, it
    # says so and returns 1. The list of all can have names that Boxa does not give
    # to a Project. They stay exactly as they are: made into a valid one, it would
    # be the name of another Project. A valid name does not prove that Boxa made
    # the Container.
    # Usage: list_stop_targets [name] [other name]
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    list_stop_targets() {
        local filter="^boxa-" names="^boxa-" rc=0
        if [ "$#" -gt 0 ]; then
            filter="${1//./\\.}"
            [ "$#" -eq 1 ] || filter="($filter|${2//./\\.})"
            filter="^$filter\$"
            names="$filter"
        fi
        _boxa::stop_list "name=$filter" "$names" || rc=$?
        if [ "$rc" -eq "$BOXA_STOP_UNKNOWN" ]; then
            _boxa::note_engine_unavailable "$BOXA_BOUNDED_TIMED_OUT" "$stop_untouched"
            echo "  Check: docker ps -a --filter 'name=$filter'" >&2
            return 1
        elif [ "$rc" -ne 0 ]; then
            echo "Docker answered with an error or with unusable data, so it is not known which Containers there are. $stop_untouched" >&2
            return 1
        fi
        [ "${#_BOXA_STOP_ROWS[@]}" -eq 0 ] \
            || printf '%s\n' "${_BOXA_STOP_ROWS[@]}" | filter_user_containers
    }

    # Print the target record of every listed Container. The identity is read
    # by the full ID of the listing, in parallel and right after it, so a
    # Container that takes over a name later is another target. In the list of
    # all, one with a name that Boxa does not give to a Project gets
    # BOXA_STOP_LEFT_ALONE, unless it is proven to be a Boxa of exactly that name.
    # Usage: pin_stop_targets [name] [other name]
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    pin_stop_targets() {
        local listing index fd record
        local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why
        local -a rows=() fds=()
        listing=$(list_stop_targets "$@") || return 1
        [ -n "$listing" ] || return 0
        mapfile -t rows <<< "$listing"
        for index in "${!rows[@]}"; do
            stop_name="${rows[$index]%%$'\t'*}" stop_id="${rows[$index]#*$'\t'}"
            exec {fd}< <(
                stop_outcome=0 stop_state='' stop_why=''
                _boxa::stop_inspect "$stop_id" || stop_outcome=$?
                stop_started="$_BOXA_STOP_SEEN_STARTED" stop_timeout="$_BOXA_STOP_SEEN_TIMEOUT"
                if [ "$#" -eq 0 ] && ! boxa::is_project_name "${stop_name#boxa-}" \
                    && { [ "$stop_outcome" -eq 0 ] || [ "$CLEAN_VOLUMES" = true ]; } \
                    && ! _boxa::stop_prove_legacy; then
                    stop_outcome="$BOXA_STOP_LEFT_ALONE"
                    stop_state="${_BOXA_STOP_SEEN_STATUS:-unknown}"
                # Docker would wait without an end, and a limit of our own would
                # cut that short. One that has ended is only removed.
                elif [ "$stop_timeout" = unlimited ] && ! _boxa::stop_seen_ended; then
                    stop_outcome="$BOXA_STOP_NO_GRACE"
                fi
                _boxa::stop_target_record
            )
            fds[index]="$fd"
        done
        for index in "${!rows[@]}"; do
            fd="${fds[$index]}" record=''
            read -r record <&"$fd" || true
            exec {fd}<&-
            # An answer that got lost is no answer.
            [ -n "$record" ] \
                || record="$BOXA_STOP_UNKNOWN|${rows[$index]%%$'\t'*}|${rows[$index]#*$'\t'}||||"
            printf '%s\n' "$record"
        done
    }

    # Set stop_records to the targets of this command, before any wait for a
    # person. Ends the command when Docker does not say which there are.
    # Usage: pin_targets [name] [other name]
    pin_targets() {
        stop_records=()
        _boxa::capture_guarded pin_stop_targets "$@"
        [ "$_BOXA_GUARDED_RC" -eq 0 ] || exit 1
        [ -z "$_BOXA_GUARDED_OUT" ] || mapfile -t stop_records <<< "$_BOXA_GUARDED_OUT"
    }

    # Say that a typed name fits two Containers and how to stop each one.
    # Usage: note_two_containers <typed name> <Container of the Project>
    note_two_containers() {
        local stop_name again
        echo "ERROR: The name $1 fits two Containers, boxa-$1 and $2. $stop_untouched"
        for stop_name in "$2" "boxa-$1"; do
            again="$(_boxa::stop_again)"
            if boxa::is_project_name "${stop_name#boxa-}"; then
                [ "$CLEAN_VOLUMES" = false ] || again+=" --clean (deletes its data too)"
                echo "  For $stop_name, the Project ${stop_name#boxa-}: $again"
            elif [ "$CLEAN_VOLUMES" = true ]; then
                echo "  For $stop_name, not a name of a Project, --clean cannot be used for it: $again"
            else
                echo "  For $stop_name, not a name of a Project: $again"
            fi
        done
        echo "  The list offers a name that is not one of a Project only when all marks prove that it is a Boxa."
    }

    # Returns 1 when anything failed or is not verified.
    # Usage: stop_single_container <target record> <gap in the message>
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    stop_single_container() {
        local message_gap="$2" stop_clean="$CLEAN_VOLUMES" stop_failed=false shared_failed=false
        local stop_stalled=false
        local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why
        _boxa::stop_load_target "$1"

        if [ "$stop_outcome" -ne 0 ]; then
            _boxa::stop_note_pinned
            _boxa::stop_settle "$stop_outcome"
            if [ "$stop_outcome" -ne "$BOXA_STOP_GONE" ]; then
                _boxa::stop_report_result
                return 1
            fi
        fi
        # Only the deletion of data excludes a start. This guarded process holds
        # the lock itself, because it can outlive the main one.
        if [ "$stop_outcome" -eq 0 ] && [ "$stop_clean" = true ] \
                && ! boxa::project_lock_acquire clean "${stop_name#boxa-}"; then
            boxa::project_lock_explain "Nothing was stopped or deleted." \
                boxa stop "${stop_name#boxa-}" --clean
            return 1
        fi
        _boxa::stop_phase prepare_container_for_stop
        # Nothing is over yet. The recovery goes on with the target and does the rest.
        [ "$stop_outcome" -ne "$BOXA_STOP_STALLED" ] || return "$BOXA_STOP_STALLED"
        _boxa::stop_phase stop_outer_container single
        _boxa::stop_phase remove_outer_container
        if [ "$stop_clean" = true ]; then
            _boxa::stop_phase delete_stopped_project_data
            boxa::project_lock_release
        fi
        _boxa::stop_owner_runs "$stop_name" || return 1
        if [ "$stop_outcome" -eq 0 ] && [ "$stop_clean" = true ]; then
            echo "Stopped + data removed:${message_gap}${stop_name}"
            _boxa::stop_note_browser_left "$stop_name"
        elif [ "$stop_outcome" -eq 0 ] || [ "$stop_outcome" -eq "$BOXA_STOP_DATA_LEFT" ]; then
            echo "Stopped:${message_gap}${stop_name}"
            _boxa::stop_note_browser_left "$stop_name"
        fi

        _boxa::stop_report_result
        [ "$STOP_VERIFIED" = true ] || stop_idle_shared_containers || shared_failed=true
        if [ "$stop_failed" = true ] && [ "$stop_outcome" -eq 0 ]; then
            echo "ERROR: $stop_name had shutdown or inner cleanup errors." >&2
        fi
        [ "$stop_failed" = false ] && [ "$shared_failed" = false ]
    }

    # Stop the Container of the Project only when it is the start that the caller
    # expects. The record has the expected values and not the ones that Docker
    # says now, so every later check compares with them too.
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    stop_expected_container() {
        local rc=0 stop_name="boxa-$STOP_EXPECT_NAME" stop_outcome stop_timeout
        local stop_state='' stop_why=''
        local stop_id="$STOP_EXPECT_ID" stop_started="$STOP_EXPECT_STARTED"
        _boxa::stop_report "$stop_id" step check
        _boxa::stop_inspect "$stop_name" || rc=$?
        stop_timeout="$_BOXA_STOP_SEEN_TIMEOUT"
        if [ "$rc" -eq 0 ] && ! _boxa::stop_seen_same_run; then
            rc="$BOXA_STOP_CHANGED"
        elif [ "$stop_timeout" = unlimited ] && ! _boxa::stop_seen_ended; then
            rc="$BOXA_STOP_NO_GRACE"
        fi
        stop_outcome="$rc"
        stop_single_container "$(_boxa::stop_target_record)" ""
    }

    # The one cleanup of Traefik and DNS after the stops of T3 Lab.
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    stop_shared_only() {
        # In a subshell, because an error of Docker ends it with an `exit`.
        if ( stop_idle_shared_containers ) && _boxa::main_runs; then
            _boxa::stop_report shared ok
        else
            _boxa::stop_report shared unclear
            return 1
        fi
    }

    # Run a step for every target that still goes on, each in a worker of its
    # own. The results are settled only after every worker has ended, so one
    # broken or silent Container cannot strand the fleet.
    # Usage: run_stop_workers <step> [args...]
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    run_stop_workers() {
        local index rc
        local -a pids=()
        for index in "${!stop_targets[@]}"; do
            _boxa::stop_load_target "${stop_targets[$index]}"
            [ "$stop_outcome" -eq 0 ] || continue
            "$@" &
            pids[index]=$!
        done
        for index in "${!pids[@]}"; do
            rc=0
            wait "${pids[$index]}" || rc=$?
            _boxa::stop_load_target "${stop_targets[$index]}"
            _boxa::stop_settle "$rc"
            stop_targets[index]="$(_boxa::stop_target_record)"
        done
    }

    # Stop and remove the given targets. The docker CLI stops a multi-name
    # `docker stop` one Container at a time, so one stop per Container is what
    # lets each use its configured stop timeout in parallel.
    # Usage: stop_every_container [target record]...
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    stop_every_container() {
        local index rc going_on=false shared_failed=false stop_clean=false stop_failed=false
        local stop_outcome stop_name stop_id stop_started stop_timeout stop_state stop_why
        local stopped_list="" left_list="" notification_body="" stop_stalled=false
        local -a stop_targets=("$@")

        for index in "${!stop_targets[@]}"; do
            _boxa::stop_load_target "${stop_targets[$index]}"
            if [ "$stop_outcome" -eq "$BOXA_STOP_LEFT_ALONE" ]; then
                [ "$stop_left_shown" = true ] || _boxa::stop_note_left_alone
                _boxa::stop_left_ended || left_list+="${left_list:+, }$stop_name"
                continue
            fi
            stopped_list+="${stopped_list:+, }${stop_name#boxa-}"
            [ "$stop_outcome" -ne 0 ] || continue
            _boxa::stop_note_pinned
            _boxa::stop_settle "$stop_outcome"
        done

        run_stop_workers prepare_container_for_stop
        for index in "${!stop_targets[@]}"; do
            _boxa::stop_load_target "${stop_targets[$index]}"
            [ "$stop_outcome" -ne 0 ] || going_on=true
        done
        [ "$going_on" = false ] || echo "Stopping containers (using configured stop timeout)..."
        run_stop_workers stop_outer_container batch

        for index in "${!stop_targets[@]}"; do
            _boxa::stop_load_target "${stop_targets[$index]}"
            [ "$stop_outcome" -eq 0 ] || continue
            _boxa::stop_phase remove_outer_container
            _boxa::stop_owner_runs "${stopped_list:-the Containers}" || return 1
            [ "$stop_outcome" -eq 0 ] || continue
            echo "Stopped:$stop_name"
            _boxa::stop_report "$stop_id" result stopped
            _boxa::stop_note_browser_left "$stop_name"
        done

        _boxa::stop_owner_runs "${stopped_list:-the Containers}" || return 1
        # With a stalled target the recovery does this at its end.
        [ "$stop_stalled" = true ] || stop_idle_shared_containers || shared_failed=true

        if [ -n "$STOP_REASON" ] && [ -n "$stopped_list$left_list" ] \
            && [ -x "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" ]; then
            if [ -z "$stopped_list" ]; then
                notification_body="No Box was stopped"
            elif [ "$stop_failed" = true ]; then
                notification_body="Boxes $stopped_list processed; shutdown or inner cleanup was incomplete"
            else
                notification_body="Boxes $stopped_list stopped before shutdown"
            fi
            [ -z "$left_list" ] || notification_body+="; left alone: $left_list"
            rc=0
            _boxa::bounded_call "$BOXA_STOP_NOTIFY_LIMIT_MS" \
                "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" --notification \
                "Boxa closeout: $STOP_REASON" "$notification_body" \
                "/var/log/boxa" >/dev/null 2>&1 || rc=$?
            if _boxa::bounded_gap "$rc"; then
                echo "NOTE: the Closeout notification was not confirmed in time." >&2
            fi
        fi
        if [ "$stop_failed" = true ]; then
            echo "ERROR: one or more Containers had shutdown or inner cleanup errors." >&2
        fi
        if [ -n "$left_list" ]; then
            echo "INCOMPLETE: left alone and not stopped, see above: $left_list" >&2
        fi
        if [ "$stop_failed" = true ] || [ "$shared_failed" = true ] || [ -n "$left_list" ]; then
            return 1
        fi
        [ "$stop_stalled" = false ] || return "$BOXA_STOP_STALLED"
    }

    # Run the work apart from this shell. Only when the owner typed this command at
    # the prompt of a terminal can a target that stalls get a recovery window, see
    # lib/stop-recovery.sh. A deletion of data, a run with a reason, which is a
    # closeout without a person, and a verified stop never do.
    # Usage: run_stop <function> [args...]
    run_stop() {
        if [ "$STOP_ON_HOST" = true ] && [ "$CLEAN_VOLUMES" = false ] \
            && [ -z "$STOP_REASON" ] && _boxa::recover_allowed; then
            _boxa::recover_run "$@"
        else
            _boxa::run_guarded "$@"
        fi
    }

    # No picker, no listing and no name of its own choice behind this point.
    if [ "$STOP_VERIFIED" = true ]; then
        if [ "$STOP_SHARED_ONLY" = true ]; then
            _boxa::run_guarded stop_shared_only
        elif [ "${#STOP_RECOVERY[@]}" -gt 0 ]; then
            _boxa::run_guarded _boxa::recover_step "$STOP_EXPECT_NAME" "$STOP_EXPECT_ID" \
                "$STOP_EXPECT_STARTED" "${STOP_RECOVERY[@]}"
        else
            _boxa::run_guarded stop_expected_container
        fi
        exit "$_BOXA_GUARDED_RC"
    fi

    # The order in the main shell: pin the targets, then everything that waits
    # for a person, then the guarded work, which starts with a check that the
    # targets are still the pinned ones.
    stop_left_shown=false # did the picker already name the ones that are no target
    if [ "$STOP_ALL" = true ]; then
        pin_targets
        run_stop stop_every_container ${stop_records[@]+"${stop_records[@]}"}
        exit "$_BOXA_GUARDED_RC"
    fi

    stop_header=""
    if [ -n "$PROJECT_FILTER" ]; then
        boxa::names_from_token "$PROJECT_FILTER"
        name="$BOXA_CONTAINER_NAME"
        stop_names=("$name")
        # The conversion can hide a Container that has exactly the typed name, so ask
        # about it too. Other characters cannot be in the name of a Container.
        if [ "boxa-$PROJECT_FILTER" != "$name" ] && [[ "$PROJECT_FILTER" =~ ^[a-zA-Z0-9_.-]+$ ]]; then
            stop_names+=("boxa-$PROJECT_FILTER")
        fi
        pin_targets "${stop_names[@]}"
        chosen=""
        for record in ${stop_records[@]+"${stop_records[@]}"}; do
            IFS='|' read -r _ other _ <<< "$record"
            [ "$other" != "$name" ] || chosen="$record"
        done
        if [ -n "$chosen" ]; then
            if [ "${#stop_records[@]}" -gt 1 ]; then
                note_two_containers "$PROJECT_FILTER" "$name" >&2
                exit 1
            fi
            run_stop stop_single_container "$chosen" ""
            exit "$_BOXA_GUARDED_RC"
        fi
        # Data is deleted only for a Project named in full, so no picker here.
        if [ "$CLEAN_VOLUMES" = true ]; then
            echo "ERROR: There is no Container $name. Nothing was stopped or deleted." >&2
            _boxa::capture_guarded list_stop_targets
            [ "$_BOXA_GUARDED_RC" -eq 0 ] || exit 1
            if [ -n "$_BOXA_GUARDED_OUT" ]; then
                echo "Existing Containers:" >&2
                while IFS=$'\t' read -r other _; do
                    boxa::is_project_name "${other#boxa-}" \
                        || other+=" (not a name of a Project, --clean cannot be used for it)"
                    echo "  $other"
                done <<< "$_BOXA_GUARDED_OUT" >&2
            else
                echo "There are no boxa Containers." >&2
            fi
            echo "For a Project without a Container: boxa remove $BOXA_PROJECT_NAME" >&2
            echo "(deletes its data, and its forge and SSH settings too)" >&2
            exit 1
        fi
        # Another box is stopped only when a person chooses it.
        if ! picker::has_terminal; then
            echo "ERROR: There is no Container $name. Nothing was stopped." >&2
            echo "List the Containers: boxa ls (running), docker ps -a --filter name=boxa- (all)" >&2
            exit 1
        fi
        stop_header="There is no Container $name. Nothing is stopped before you choose."
    fi
    # No argument or container not found → interactive selection
    stop_with_all=with_all
    if [ "$CLEAN_VOLUMES" = true ]; then
        if ! picker::has_terminal; then
            echo "ERROR: boxa stop --clean needs the name of the Project without a terminal." >&2
            echo "Nothing was stopped or deleted." >&2
            exit 1
        fi
        # Data is never deleted for all Projects at once.
        stop_with_all=""
        stop_header="--clean: the data of the Project you choose is deleted too, after you type its name."
    fi
    # The picker shows names. What is stopped is the target that had the chosen
    # name before the picker opened. One that is no target is named above the list
    # and cannot be chosen, and it does not matter for the result of a choice.
    pin_targets
    stop_choices=""
    for record in ${stop_records[@]+"${stop_records[@]}"}; do
        _boxa::stop_load_target "$record"
        if [ "$stop_outcome" -eq "$BOXA_STOP_LEFT_ALONE" ]; then
            _boxa::stop_note_left_alone
            stop_left_shown=true
            continue
        fi
        stop_choices+="${stop_choices:+$'\n'}$stop_name"
    done
    if [ -z "$stop_choices" ] && [ "$stop_left_shown" = true ]; then
        echo "There is no other Container to choose. $stop_untouched" >&2
        exit 1
    fi
    # Ctrl-C is a cancel like the others and ends with 1.
    trap 'exit 1' INT
    selected=$(pick_container "Stop container: " "$stop_with_all" "$stop_header" \
        "$stop_choices") || exit 1
    if [ "$selected" = "* Stop all" ]; then
        trap - INT
        run_stop stop_every_container "${stop_records[@]}"
    else
        proj="${selected#boxa-}"
        if [ "$CLEAN_VOLUMES" = true ]; then
            clean_header="$selected is stopped and this data of the Project $proj is deleted:"
            clean_header+=$'\n'"$(project_data_list)"
            clean_header+=$'\n'"The files of the Project stay."
            picker::confirm --header "$clean_header" \
                --prompt "Type the name of the Project ($proj) to go on:" \
                --expect "$proj" \
                --refusal "Nothing was stopped or deleted." || exit 1
        fi
        trap - INT
        chosen=""
        for record in "${stop_records[@]}"; do
            IFS='|' read -r _ name _ <<< "$record"
            [ "$name" != "$selected" ] || chosen="$record"
        done
        run_stop stop_single_container "$chosen" " "
    fi
    exit "$_BOXA_GUARDED_RC"
fi

# --- boxa remove [nazev] ----------------------------------------------------

if [ "$MODE" = "remove" ]; then
    # The work that deletes runs in a process group of its own, see
    # remove_guarded. It starts no step when this process is gone.
    _BOXA_BOUNDED_MAIN_PID="$$"

    # shellcheck disable=SC2317 # Called by name through a guarded run.
    removal_goes_on() {
        _boxa::main_runs && return 0
        echo "  ERROR: the boxa process was ended meanwhile. The rest was not deleted, run the removal again." >&2
        return 1
    }

    # Print `running` or `stopped` for the Container of a name, nothing when
    # there is none. A paused or restarting Container counts as running: Docker
    # lists it without `-a`. Fails when Docker does not answer.
    project_container_state() {
        local container="boxa-$1" listed
        listed="$(docker ps --filter "name=^${container}$" --format '{{.Names}}')" \
            || return 1
        if grep -qxF -- "$container" <<< "$listed"; then
            echo running
            return 0
        fi
        listed="$(docker ps -a --filter "name=^${container}$" --format '{{.Names}}')" \
            || return 1
        ! grep -qxF -- "$container" <<< "$listed" || echo stopped
    }

    # Can a Container, a volume or a file of Boxa have this name? A typed name or
    # one of projects.json can also lead to another directory. The same characters
    # as in boxa::project_lock_acquire.
    is_object_name() { [[ "$1" != *[!A-Za-z0-9_.-]* ]]; }

    # Set _BOXA_REMOVE_VOLUMES to the names of all volumes of Boxa. Fails when
    # Docker does not answer, so that no missing answer looks like no volume.
    read_removal_volumes() {
        _BOXA_REMOVE_VOLUMES="$(docker volume ls -q --filter "name=boxa-")"
    }

    # Print the volumes of a name that are in _BOXA_REMOVE_VOLUMES.
    project_volumes() {
        local suffix volume
        is_object_name "$1" || return 0
        for suffix in "${BOXA_PROJECT_VOLUME_SUFFIXES[@]}"; do
            volume="$(boxa::volume_name "$1" "$suffix")"
            ! grep -qxF -- "$volume" <<< "$_BOXA_REMOVE_VOLUMES" || printf '%s\n' "$volume"
        done
    }

    project_route_yamls() {
        local project="$1" f base suffix prefix
        is_object_name "$project" || return 0
        for f in "$TRAEFIK_CONFIG_DIR/boxa-${project}-"*.yml \
                "$TRAEFIK_CONFIG_DIR/boxa-${project}-"*.yml.pre-https-backup; do
            [ -f "$f" ] || continue
            base="$(basename "$f")"
            base="${base%.pre-https-backup}"
            base="${base%.yml}"
            suffix="${base##*-}"
            case "$suffix" in ''|*[!0-9]*) continue ;; esac
            prefix="${base%-*}"
            [ "$prefix" != "boxa-${project}" ] || printf '%s\n' "$f"
        done
    }

    project_https_artifacts() {
        local project="$1" artifact
        is_object_name "$project" || return 0
        for artifact in "$BOXA_CERTS_DIR/${project}.pem" \
                "$BOXA_CERTS_DIR/${project}.key" \
                "$BOXA_CERTS_DIR/${project}.meta" \
                "$BOXA_CERT_TLS_DIR/${project}-tls.yml"; do
            [ ! -e "$artifact" ] || printf '%s\n' "$artifact"
        done
    }

    # Run read_removal_volumes first.
    project_has_data() {
        [ -n "$(project_volumes "$1"; project_route_yamls "$1"; project_https_artifacts "$1")" ]
    }

    # Remove a Container that was stopped when it was checked. Never by force:
    # Docker refuses one that has started since.
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    remove_stopped_container() {
        local container="$1" reason state
        removal_goes_on || return 1
        if reason="$(_boxa::remove_container_after_oom_sweep "$container" 2>&1)"; then
            echo "  Removed Container: $container"
            return 0
        fi
        removal_goes_on || return 1
        state="$(project_container_state "${container#boxa-}" 2>/dev/null)" \
            || state=unknown
        case "$state" in
            "")
                echo "  Note: Container $container is already gone."
                return 0
                ;;
            running)
                echo "  ERROR: Container $container was started meanwhile — stop it first." >&2
                ;;
            *)
                echo "  ERROR: Container $container could not be removed: ${reason#Error response from daemon: }" >&2
                ;;
        esac
        echo "  No data of the Project was deleted." >&2
        return 1
    }

    # Delete the volumes in _BOXA_REMOVE_VOLUMES and the files of a name.
    # Fails when a volume could not be deleted, and then leaves the rest of the
    # Project as it is, so that the removal can be run again.
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    remove_project_artifacts() {
        local proj="$1" vol reason volume_count=0 archive_output
        local volume_failed=false archive_rc
        _BOXA_REMOVE_ARTIFACT_FOUND=false
        _BOXA_REMOVE_LOGS_UNKNOWN=false
        if ! is_object_name "$proj"; then
            echo "  Note: no volumes and files for $proj, they cannot have this name."
            return 0
        fi
        while IFS= read -r vol; do
            [ -n "$vol" ] || continue
            removal_goes_on || return 1
            if reason="$(docker volume rm "$vol" 2>&1)"; then
                echo "  Removed volume: $vol"
                volume_count=$((volume_count + 1))
                _BOXA_REMOVE_ARTIFACT_FOUND=true
            else
                echo "  ERROR: volume $vol could not be deleted: ${reason#Error response from daemon: }" >&2
                volume_failed=true
            fi
        done <<< "$(project_volumes "$proj")"
        if [ "$volume_failed" = true ]; then
            echo "  The settings of the Project stay. Run the removal again when the cause is gone." >&2
            return 1
        fi
        [ "$volume_count" -gt 0 ] \
            || echo "  Note: no volumes for project $proj."
        removal_goes_on || return 1
        if [ -n "$(project_route_yamls "$proj")" ]; then
            _BOXA_REMOVE_ARTIFACT_FOUND=true
            echo "  Removed Traefik route files"
        else
            echo "  Note: no Traefik route files."
        fi
        _boxa::remove_project_route_yamls "$proj" || true
        removal_goes_on || return 1
        if [ -n "$(project_https_artifacts "$proj")" ]; then
            _BOXA_REMOVE_ARTIFACT_FOUND=true
            echo "  Removed HTTPS artifacts"
        else
            echo "  Note: no HTTPS artifacts."
        fi
        _boxa::remove_project_https_artifacts "$proj" || true
        removal_goes_on || return 1
        archive_rc=0
        archive_output="$(_boxa::remove_project_agent_browser_archives "$proj")" || archive_rc=$?
        if [ -n "$archive_output" ]; then
            _BOXA_REMOVE_ARTIFACT_FOUND=true
            printf '%s\n' "$archive_output"
        fi
        # Anything else than 0 has said on stderr what is left or not known.
        case "$archive_rc" in
            0) [ -n "$archive_output" ] || echo "  Note: no agent-browser archives." ;;
            2) _BOXA_REMOVE_LOGS_UNKNOWN=true ;;
            3) _BOXA_REMOVE_ARTIFACT_FOUND=true ;;
        esac
    }

    # Print the names that _BOXA_REMOVE_VOLUMES has volumes of. Both the match and the
    # suffix strip are derived from BOXA_PROJECT_VOLUME_SUFFIXES, so adding a
    # suffix (e.g. ADR 0037's `jobs`) needs no edit here.
    list_projects_with_volumes() {
        local suffix_alternation
        suffix_alternation="$(
            IFS='|'
            printf '%s' "${BOXA_PROJECT_VOLUME_SUFFIXES[*]}"
        )"
        printf '%s\n' "$_BOXA_REMOVE_VOLUMES" \
            | grep -E -- "$(boxa::project_volume_regex)" \
            | sed -E "s/^boxa-//;s/-($suffix_alternation)\$//" \
            | sort -u || true
    }

    # Fails when Docker does not answer: a list with a gap looks complete.
    list_removal_targets() {
        local name path row containers container what=""
        local -A registered_paths=() targets=()

        if ! read_removal_volumes; then
            what="the volumes"
        elif ! containers="$(docker ps --filter 'name=^boxa-' --format '{{.Names}}')"; then
            what="the running Containers"
        fi
        if [ -n "$what" ]; then
            echo "ERROR: Docker did not list $what, so it is not known which Projects there are. Nothing was deleted." >&2
            echo "  When Docker answers, run again: boxa remove" >&2
            return 1
        fi
        while IFS= read -r name; do
            [ -n "$name" ] && targets["$name"]=1
        done < <(list_projects_with_volumes)
        while IFS= read -r row; do
            _boxa::decode_project_registry_row "$row" || continue
            name="$_BOXA_PROJECT_REGISTRY_NAME"
            path="$_BOXA_PROJECT_REGISTRY_PATH"
            [ -n "$name" ] && targets["$name"]=1
            [[ "$path" == /* ]] && registered_paths["$path"]=1
        done < <(_boxa::project_registry_rows)
        while IFS= read -r container; do
            [ -n "$container" ] || continue
            if ! path="$(_boxa::container_project_path "$container")"; then
                echo "ERROR: Docker did not say which Project $container belongs to. Nothing was deleted." >&2
                echo "  When Docker answers, run again: boxa remove" >&2
                return 1
            fi
            [[ "$path" != /* ]] || [ -n "${registered_paths[$path]:-}" ] || targets["$path"]=1
        done <<< "$(filter_user_containers <<< "$containers")"
        while IFS= read -r path; do
            [[ "$path" == /* ]] || continue
            [ -n "${registered_paths[$path]:-}" ] || targets["$path"]=1
        done < <(
            # The running Containers are read above, where a missing answer counts.
            unset -f _boxa::forge_project_targets
            _boxa::forge_known_project_paths
        )
        printf '%s\n' "${!targets[@]}" | sed '/^$/d' | sort
    }

    registry_path_tokens_for_name() {
        local target_name="$1" name row
        while IFS= read -r row; do
            _boxa::decode_project_registry_row "$row" || continue
            name="$_BOXA_PROJECT_REGISTRY_NAME"
            [ "$name" != "$target_name" ] \
                || jq -c '.[1]' <<< "$row"
        done < <(_boxa::project_registry_rows)
    }

    registry_name_for_path() {
        local target_path="$1" name path row
        while IFS= read -r row; do
            _boxa::decode_project_registry_row "$row" || continue
            name="$_BOXA_PROJECT_REGISTRY_NAME"
            path="$_BOXA_PROJECT_REGISTRY_PATH"
            if [ "$path" = "$target_path" ]; then
                printf '%s\n' "$name"
                return 0
            fi
        done < <(_boxa::project_registry_rows)
        return 1
    }

    # shellcheck disable=SC2317 # Called by name through a guarded run.
    purge_project_path_config() {
        local project_path="$1" status purge_result forge_status
        local ssh_status registry_status project_status row
        local forge_conf="${BOXA_FORGE_CONF:-$HOME/.config/boxa/forge.conf}"
        local ssh_conf="${BOXA_SSH_CONF:-$HOME/.config/boxa/ssh.conf}"
        local key_registry
        _BOXA_REMOVE_CONFIG_FOUND=false

        key_registry="$(_boxa::ssh_key_registry_path)"
        while IFS= read -r row; do
            _boxa::decode_project_registry_row "$row" || continue
            if [ "$_BOXA_PROJECT_REGISTRY_PATH" = "$project_path" ]; then
                _BOXA_REMOVE_CONFIG_FOUND=true
                break
            fi
        done < <(_boxa::project_registry_rows)
        _boxa::conf_has_section "$project_path" "$forge_conf" \
            && _BOXA_REMOVE_CONFIG_FOUND=true
        _boxa::conf_has_section "$project_path" "$ssh_conf" \
            && _BOXA_REMOVE_CONFIG_FOUND=true
        _boxa::conf_has_section "$project_path" "$key_registry" \
            && _BOXA_REMOVE_CONFIG_FOUND=true

        # Remove all four-store state present while these locks are held.
        # A (re)registration starting after this critical section is a new
        # Project start and out of scope; live Containers fail the earlier guard.
        if purge_result="$(_boxa::forge_purge_project_state \
                "$project_path" _boxa::remove_recorded_project_path)"; then
            status=0
        else
            status=$?
            echo "  ERROR: could not atomically purge path-keyed config state for $project_path." >&2
            return "$status"
        fi
        IFS=$'\t' read -r forge_status ssh_status registry_status project_status \
            <<< "$purge_result"
        if [ "$forge_status" = removed ]; then
            echo "  Removed forge.conf section: $project_path"
            _BOXA_REMOVE_CONFIG_FOUND=true
        else
            echo "  Note: no forge.conf section for $project_path."
        fi
        if [ "$ssh_status" = removed ]; then
            echo "  Removed ssh.conf section: $project_path"
            _BOXA_REMOVE_CONFIG_FOUND=true
        else
            echo "  Note: no ssh.conf section for $project_path."
        fi
        if [ "$registry_status" = removed ]; then
            echo "  Removed SSH key registry section: $project_path"
            _BOXA_REMOVE_CONFIG_FOUND=true
        else
            echo "  Note: no SSH key registry section for $project_path."
        fi

        if [ "$project_status" = removed ]; then
            echo "  Removed projects.json entry: $project_path"
            _BOXA_REMOVE_CONFIG_FOUND=true
        else
            echo "  Note: no projects.json entry for $project_path."
        fi
    }

    # A path on one line, for lists and messages.
    printable_path() {
        case "$1" in
            *$'\n'*|*$'\r'*) printf '%q\n' "$1" ;;
            *) printf '%s\n' "$1" ;;
        esac
    }

    # Set _BOXA_REMOVE_SIGNS to what exists for exactly this name, one item each,
    # _BOXA_REMOVE_ROWS to the registered paths among it, _BOXA_REMOVE_HAS_DATA to true
    # when there is anything else, and _BOXA_REMOVE_LISTED to true when the list of
    # `boxa remove` has the name.
    # Agent-browser logs do not count: to list them can need sudo. Fails with a
    # message when Docker does not answer.
    # Usage: find_removal_signs <name> <what was typed>
    find_removal_signs() {
        local name="$1" state item unanswered=""
        _BOXA_REMOVE_SIGNS=()
        _BOXA_REMOVE_ROWS=()
        _BOXA_REMOVE_LISTED=false
        if is_object_name "$name"; then
            if ! state="$(project_container_state "$name")"; then
                unanswered=Containers
            elif ! read_removal_volumes; then
                unanswered=volumes
            fi
            if [ -n "$unanswered" ]; then
                echo "ERROR: Docker did not say which $unanswered exist for $name, so it is not known what the name $2 stands for. Nothing was deleted." >&2
                echo "  When Docker answers, run the same command again." >&2
                return 1
            fi
            [ -z "$state" ] || _BOXA_REMOVE_SIGNS+=("the Container boxa-$name")
            while IFS= read -r item; do
                [ -n "$item" ] || continue
                _BOXA_REMOVE_SIGNS+=("the volume $item")
                _BOXA_REMOVE_LISTED=true
            done <<< "$(project_volumes "$name")"
        fi
        while IFS= read -r item; do
            [ -z "$item" ] || _BOXA_REMOVE_SIGNS+=("the route file $item")
        done <<< "$(project_route_yamls "$name")"
        while IFS= read -r item; do
            [ -z "$item" ] || _BOXA_REMOVE_SIGNS+=("the HTTPS file $item")
        done <<< "$(project_https_artifacts "$name")"
        _BOXA_REMOVE_HAS_DATA=false
        [ "${#_BOXA_REMOVE_SIGNS[@]}" -eq 0 ] || _BOXA_REMOVE_HAS_DATA=true
        while IFS= read -r item; do
            _boxa::decode_project_registry_path_token "$item" || return 1
            _BOXA_REMOVE_ROWS+=("$_BOXA_PROJECT_REGISTRY_PATH")
            _BOXA_REMOVE_SIGNS+=("the registered path $(printable_path "$_BOXA_PROJECT_REGISTRY_PATH")")
            _BOXA_REMOVE_LISTED=true
        done < <(registry_path_tokens_for_name "$name")
    }

    # `boxa remove a_b` can mean the Project a-b, whose folder is a_b, or old data
    # that has exactly the typed name. Set _BOXA_REMOVE_TARGET to the only one that
    # has something, or to the Project when the typed name has nothing. Fails with
    # a message when both have something or Docker does not answer.
    #
    # One case is not two owners: a folder a_b whose data has the old name, while
    # the later start registered the folder as a-b. Then _BOXA_REMOVE_SAME_FOLDER is
    # true and the target is the typed name. The proof is that a-b has nothing but
    # rows of projects.json and the folder of each is named exactly a_b.
    # Usage: resolve_converted_name <typed name> <converted name>
    resolve_converted_name() {
        local given="$1" converted="$2" listed same_folder path
        local -a typed_signs=()

        _BOXA_REMOVE_TARGET="$converted"
        _BOXA_REMOVE_SAME_FOLDER=false
        find_removal_signs "$given" "$given" || return 1
        [ "${#_BOXA_REMOVE_SIGNS[@]}" -gt 0 ] || return 0
        typed_signs=("${_BOXA_REMOVE_SIGNS[@]}")
        listed="$_BOXA_REMOVE_LISTED"
        same_folder="$_BOXA_REMOVE_HAS_DATA"
        find_removal_signs "$converted" "$given" || return 1
        if [ "${#_BOXA_REMOVE_SIGNS[@]}" -eq 0 ]; then
            _BOXA_REMOVE_TARGET="$given"
            return 0
        fi
        [ "$_BOXA_REMOVE_HAS_DATA" = false ] || same_folder=false
        for path in "${_BOXA_REMOVE_ROWS[@]}"; do
            [ "${path##*/}" = "$given" ] || same_folder=false
        done
        if [ "$same_folder" = true ]; then
            _BOXA_REMOVE_TARGET="$given"
            _BOXA_REMOVE_SAME_FOLDER=true
            return 0
        fi
        {
            echo "ERROR: The name $given fits two names, $given and $converted, and both have something to delete. Nothing was deleted."
            echo "  $given, exactly as typed, has:"
            printf '    - %s\n' "${typed_signs[@]}"
            echo "  $converted, the name of the Project in a folder $given, has:"
            printf '    - %s\n' "${_BOXA_REMOVE_SIGNS[@]}"
            echo "  To remove the Project $converted: boxa remove $converted"
            if [ "$listed" = true ]; then
                echo "  To remove only $given: boxa remove, and choose $given in the list"
            else
                echo "  The list of boxa remove does not have $given, because it has no volume and no registered path."
                echo "  To remove only $given: look at what is named above for it and delete that yourself."
            fi
        } >&2
        return 1
    }

    # Find what a name or a path stands for. Sets _BOXA_REMOVE_TARGET (the name
    # that owns the data), _BOXA_REMOVE_NAMES (the names that the lock covers: that
    # one, or the typed and the converted name), _BOXA_REMOVE_PATHS and
    # _BOXA_REMOVE_AGAIN (the command to repeat). Only a typed name is converted. An
    # entry of the list is exactly that name. Deletes nothing.
    resolve_removal_target() {
        local requested="$1" target path_token
        local -a names=() paths=() path_tokens=()

        _BOXA_REMOVE_AGAIN=(boxa remove "$requested")
        _BOXA_REMOVE_SAME_FOLDER=false
        if [[ "$requested" == /* ]]; then
            target="$(registry_name_for_path "$requested" 2>/dev/null || true)"
            if [ -z "$target" ]; then
                boxa::names_from_path "$requested"
                target="$BOXA_PROJECT_NAME"
            fi
            names=("$target")
            paths=("$requested")
        else
            boxa::names_from_token "$requested"
            target="$requested"
            names=("$requested")
            if [ "$BOXA_PROJECT_NAME" != "$requested" ]; then
                # Typed again, it could be converted to another target by then.
                _BOXA_REMOVE_AGAIN=(boxa remove)
                if [ "$removal_from_list" = false ]; then
                    names+=("$BOXA_PROJECT_NAME")
                    resolve_converted_name "$requested" "$BOXA_PROJECT_NAME" || return 1
                    target="$_BOXA_REMOVE_TARGET"
                fi
            fi
            mapfile -t path_tokens < <(
                [ "$_BOXA_REMOVE_SAME_FOLDER" = false ] \
                    || registry_path_tokens_for_name "$BOXA_PROJECT_NAME"
                registry_path_tokens_for_name "$target"
            )
            for path_token in "${path_tokens[@]}"; do
                _boxa::decode_project_registry_path_token "$path_token" \
                    || return 1
                paths+=("$_BOXA_PROJECT_REGISTRY_PATH")
            done
        fi
        _BOXA_REMOVE_TARGET="$target"
        _BOXA_REMOVE_NAMES=("${names[@]}")
        _BOXA_REMOVE_PATHS=("${paths[@]}")
    }

    # Look up the Container of the resolved Project. Sets _BOXA_REMOVE_RUNNING or
    # _BOXA_REMOVE_STOPPED to it, when there is one.
    find_removal_containers() {
        local name="$_BOXA_REMOVE_TARGET" state
        _BOXA_REMOVE_RUNNING=()
        _BOXA_REMOVE_STOPPED=()
        # No Container can have such a name.
        is_object_name "$name" || return 0
        if ! state="$(project_container_state "$name")"; then
            echo "ERROR: Docker did not say whether Container boxa-$name is running. No data of the Project was deleted." >&2
            return 1
        fi
        case "$state" in
            running) _BOXA_REMOVE_RUNNING=("boxa-$name") ;;
            stopped) _BOXA_REMOVE_STOPPED=("boxa-$name") ;;
        esac
    }

    # Resolve a name or a path and set _BOXA_REMOVE_SNAPSHOT to all it stands for
    # now, one item in a line: the owner of the data, the names, the paths and the
    # Containers with their ID and start.
    # Usage: read_removal <name or path>
    read_removal() {
        local item found
        _BOXA_REMOVE_SNAPSHOT=''
        resolve_removal_target "$1" || return 1
        find_removal_containers || return 1
        _BOXA_REMOVE_SNAPSHOT="$(
            printf 'data %q\n' "$_BOXA_REMOVE_TARGET"
            printf 'name %q\n' "${_BOXA_REMOVE_NAMES[@]}"
            [ "${#_BOXA_REMOVE_PATHS[@]}" -eq 0 ] || printf 'path %q\n' "${_BOXA_REMOVE_PATHS[@]}"
        )"
        for item in "${_BOXA_REMOVE_RUNNING[@]}" "${_BOXA_REMOVE_STOPPED[@]}"; do
            if ! found="$(docker inspect -f '{{.Id}} {{.State.StartedAt}}' "$item" 2>/dev/null)"; then
                echo "ERROR: Docker did not say which Container $item is. No data of the Project was deleted." >&2
                return 1
            fi
            _BOXA_REMOVE_SNAPSHOT+=$'\n'"container $item $found"
        done
    }

    # Is everything the name stands for now also in the earlier snapshot? Less is
    # fine, another command may have deleted it.
    # Usage: removal_confirmed <earlier snapshot>
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    removal_confirmed() {
        local item
        while IFS= read -r item; do
            grep -qxF -- "$item" <<< "$1" || return 1
        done <<< "$_BOXA_REMOVE_SNAPSHOT"
    }

    # Say what remove_target deletes for an entry of the picker. The caller has
    # run read_removal for it.
    describe_removal() {
        local entry="$1" path container

        if [[ "$entry" != /* ]]; then
            echo "This data of the Project $entry is deleted:"
            project_data_list
        elif ! read_removal_volumes; then
            echo "ERROR: Docker did not list the volumes, so it is not known what is deleted for $(printable_path "$entry"). Nothing was deleted." >&2
            return 1
        elif project_has_data "$_BOXA_REMOVE_TARGET"; then
            # Data is kept by name, so another path can have the same.
            echo "This is deleted for $entry, with the data of the Project $_BOXA_REMOVE_TARGET:"
            project_data_list
        else
            echo "This is deleted for $entry:"
        fi
        for container in "${_BOXA_REMOVE_STOPPED[@]}"; do
            echo "  - the stopped Container $container"
        done
        echo "  - agent-browser logs of boxa-$_BOXA_REMOVE_TARGET"
        if [ "${#_BOXA_REMOVE_PATHS[@]}" -gt 1 ]; then
            echo "  - registered paths with their forge and SSH settings and ssh-agents;"
            echo "    you choose one or all of them next:"
            for path in "${_BOXA_REMOVE_PATHS[@]}"; do
                echo "      $(printable_path "$path")"
            done
        elif [ "${#_BOXA_REMOVE_PATHS[@]}" -eq 1 ]; then
            [[ "$entry" == /* ]] \
                || echo "  - the registered path $(printable_path "${_BOXA_REMOVE_PATHS[0]}")"
            echo "  - its forge and SSH settings"
            echo "  - its ssh-agent"
        fi
        echo "The files of the Project stay."
    }

    check_project_registry() {
        _boxa::validate_project_registry && return 0
        echo "  ERROR: malformed or unsupported projects.json; removal aborted." >&2
        return 1
    }

    # Choose what is deleted for a name or a path. Sets _BOXA_REMOVE_CONFIRMED to
    # the snapshot it holds for, _BOXA_REMOVE_CHOSEN to the paths, and leaves
    # _BOXA_REMOVE_NAMES for remove_chosen. Asks when there are more paths.
    # Usage: choose_removal <name or path> [all paths: true] [confirmed snapshot]
    choose_removal() {
        local requested="$1" purge_all_mappings="${2:-false}"
        local path selected index
        local -a paths=() path_choices=()

        check_project_registry || return 1
        read_removal "$requested" || return 1
        _BOXA_REMOVE_CONFIRMED="${3:-$_BOXA_REMOVE_SNAPSHOT}"
        paths=("${_BOXA_REMOVE_PATHS[@]}")
        if [ "${#paths[@]}" -gt 1 ] && [ "$purge_all_mappings" != true ]; then
            for path in "${paths[@]}"; do
                path_choices+=("$(printable_path "$path")")
            done
            selected="$(printf '%s\n' "${path_choices[@]}" | picker::one \
                --prompt "Purge Project path:" \
                --last-option "* Purge all paths")" || return 1
            if [ "$selected" != "* Purge all paths" ]; then
                for index in "${!path_choices[@]}"; do
                    if [ "${path_choices[$index]}" = "$selected" ]; then
                        paths=("${paths[$index]}")
                        break
                    fi
                done
            fi
        fi
        _BOXA_REMOVE_CHOSEN=("${paths[@]}")
    }

    # Take the lock of the Project, so that no start and no `boxa stop --clean` of
    # it runs meanwhile, and delete what choose_removal chose. The lock covers
    # every name whose data or settings are deleted, and for a name that was typed
    # and converted both names.
    #
    # Returns 2 when there is nothing to remove, 1 for every other failure.
    # `set -e` is off in here, because the callers look at the result: every
    # step that can fail is checked.
    # Usage: remove_chosen <name or path>
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    remove_chosen() {
        local requested="$1" name path status=0
        local -a lock_names=()

        for name in "${_BOXA_REMOVE_NAMES[@]}"; do
            # Only settings can have another name, and a start never locks it.
            is_object_name "$name" || name="$(boxa::sanitize "$name")"
            lock_names+=("$name")
        done
        for path in "${_BOXA_REMOVE_CHOSEN[@]}"; do
            lock_names+=("$(boxa::sanitize "$(basename -- "$path")")")
        done
        removal_goes_on || return 1
        if ! boxa::project_lock_acquire remove "${lock_names[@]}"; then
            boxa::project_lock_explain "Nothing was deleted." "${_BOXA_REMOVE_AGAIN[@]}"
            return 1
        fi
        remove_locked_target "$requested" "$_BOXA_REMOVE_CONFIRMED" "${_BOXA_REMOVE_CHOSEN[@]}" \
            || status=$?
        boxa::project_lock_release
        return "$status"
    }

    # Every target of the picker, without more questions.
    # Usage: remove_all_targets <name or path>...
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    remove_all_targets() {
        local proj status
        local -a failed_targets=()
        for proj in "$@"; do
            status=0
            choose_removal "$proj" true "${removal_snapshots[$proj]}" \
                && remove_chosen "$proj" || status=$?
            # 2: an entry before it had the same data, and nothing is left.
            case "$status" in
                0|2) ;;
                *) failed_targets+=("$proj") ;;
            esac
            removal_goes_on || return 1
        done
        if [ "${#failed_targets[@]}" -gt 0 ]; then
            echo "ERROR: these Projects were not removed, or only in part:" >&2
            printf '  %s\n' "${failed_targets[@]}" >&2
            return 1
        fi
    }

    # Run the work that takes the lock and deletes. It leads a process group of
    # its own, so the lock knows it, and holds as long as any part of it works,
    # also when this process was killed alone. Does not return.
    # Usage: remove_guarded <function> [args...]
    remove_guarded() {
        # shellcheck disable=SC2317 # Called through _boxa::run_guarded.
        removal_work() { "$@" || return; }
        _boxa::run_guarded removal_work "$@"
        [ "$_BOXA_GUARDED_RC" -eq 0 ] || exit 1
        exit 0
    }

    # The removal under the lock. What was found or confirmed before it can have
    # changed until the lock was taken, so it is looked up again.
    # Usage: remove_locked_target <name or path> <confirmed snapshot> [path]...
    # shellcheck disable=SC2317 # Called by name through a guarded run.
    remove_locked_target() {
        local requested="$1" confirmed="$2"
        local target path found=false container
        local agent_status agent_failed=false
        local -a paths=("${@:3}")

        check_project_registry || return 1
        read_removal "$requested" || return 1
        target="$_BOXA_REMOVE_TARGET"
        if [ "${#_BOXA_REMOVE_RUNNING[@]}" -gt 0 ]; then
            echo "Container ${_BOXA_REMOVE_RUNNING[0]} is running — stop it first." >&2
            return 1
        fi
        for path in "${paths[@]}"; do
            [[ " ${_BOXA_REMOVE_PATHS[*]@Q} " == *" ${path@Q} "* ]] || confirmed=''
        done
        if ! removal_confirmed "$confirmed"; then
            echo "ERROR: $(printable_path "$requested") stands for another Container, name or path than before. Nothing was deleted." >&2
            echo "  Look at it and run again:$(printf ' %q' "${_BOXA_REMOVE_AGAIN[@]}")" >&2
            return 1
        fi
        # The same names and paths can have new data by now.
        if ! boxa::project_lock_unchanged; then
            echo "ERROR: another boxa command worked with $(printable_path "$requested") after you chose it, so its data can be new. Nothing was deleted." >&2
            echo "  Look at it and choose again:$(printf ' %q' "${_BOXA_REMOVE_AGAIN[@]}")" >&2
            return 1
        fi
        for path in "${paths[@]}"; do
            if ! _boxa::forge_validate_project_purge_state "$path"; then
                echo "  ERROR: invalid path-keyed state prevents removal of $path." >&2
                return 1
            fi
        done
        echo "Removing data for project: $target"
        if ! read_removal_volumes; then
            echo "  ERROR: Docker did not list the volumes. No data of the Project was deleted." >&2
            return 1
        fi
        # The Container holds the volumes, so it goes first.
        for container in "${_BOXA_REMOVE_STOPPED[@]}"; do
            remove_stopped_container "$container" || return 1
            found=true
        done
        remove_project_artifacts "$target" || return 1
        [ "$_BOXA_REMOVE_ARTIFACT_FOUND" = false ] || found=true
        if [ "${#paths[@]}" -eq 0 ]; then
            echo "  Note: no projects.json path mapping for $target; config purge skipped."
        else
            for path in "${paths[@]}"; do
                removal_goes_on || return 1
                purge_project_path_config "$path" || return 1
                [ "$_BOXA_REMOVE_CONFIG_FOUND" = false ] || found=true
                removal_goes_on || return 1
                agent_status=0
                _boxa::ssh_remove_project_agent "$path" || agent_status=$?
                case "$agent_status" in
                    0) echo "  Removed ssh-agent: $path"; found=true ;;
                    2) echo "  Note: no ssh-agent for $path." ;;
                    *) agent_failed=true; found=true ;;
                esac
            done
        fi
        if [ "$found" = false ]; then
            if [ "$_BOXA_REMOVE_LOGS_UNKNOWN" = true ]; then
                echo "nothing to remove for $requested, except agent-browser logs that could not be checked" >&2
                return 2
            fi
            echo "nothing to remove for $requested" >&2
            return 2
        fi
        [ "$agent_failed" = false ]
    }

    # Before anything is looked up: see remove_locked_target.
    boxa::project_lock_look

    # A name of the list below is never converted.
    removal_from_list=false
    if [ -n "$PROJECT_FILTER" ]; then
        choose_removal "$PROJECT_FILTER" || exit 1
        remove_guarded remove_chosen "$PROJECT_FILTER"
    fi

    # Interactive: union volume-backed Projects with every path-keyed store.
    removal_from_list=true
    removal_targets=$(list_removal_targets) || exit 1
    if [ -z "$removal_targets" ]; then
        echo "No boxa project data."
        exit 0
    fi

    if ! picker::has_terminal; then
        echo "ERROR: boxa remove needs the name or the path of the Project without a terminal." >&2
        echo "Nothing was deleted." >&2
        exit 1
    fi
    # Ctrl-C is a cancel like the others and ends with 1.
    trap 'exit 1' INT
    selected=$(printf '%s\n' "$removal_targets" \
        | picker::one --prompt "Remove project:" --last-option "* Remove all") || exit 1

    # Data is deleted only after the person types what they chose.
    if [ "$selected" = "* Remove all" ]; then
        removal_answer="remove all"
        removal_prompt="Type \"remove all\" to go on:"
        removal_header="These Projects are removed:"
        removal_header+=$'\n'"$(printf '%s\n' "$removal_targets" | sed 's/^/  /')"
        removal_header+=$'\n'"For each of them this is deleted:"
        removal_header+=$'\n'"  - its Container, when it is stopped"
        removal_header+=$'\n'"$(project_data_list)"
        removal_header+=$'\n'"  - agent-browser logs"
        removal_header+=$'\n'"  - its registered paths, forge and SSH settings"
        removal_header+=$'\n'"  - its ssh-agent"
        removal_header+=$'\n'"The files of the Projects stay."
        # What each of them stands for now, so that nothing else is deleted after
        # the answer.
        declare -A removal_snapshots=()
        mapfile -t removal_target_list <<< "$removal_targets"
        for proj in "${removal_target_list[@]}"; do
            read_removal "$proj" || exit 1
            removal_snapshots["$proj"]="$_BOXA_REMOVE_SNAPSHOT"
        done
    else
        removal_answer="$selected"
        removal_prompt="Type the name of the Project ($selected) to go on:"
        [[ "$selected" != /* ]] \
            || removal_prompt="Type the path of the Project ($selected) to go on:"
        read_removal "$selected" || exit 1
        removal_snapshot="$_BOXA_REMOVE_SNAPSHOT"
        removal_header="$(describe_removal "$selected")" || exit 1
    fi
    picker::confirm --header "$removal_header" --prompt "$removal_prompt" \
        --expect "$removal_answer" --refusal "Nothing was deleted." || exit 1
    trap - INT

    if [ "$selected" = "* Remove all" ]; then
        remove_guarded remove_all_targets "${removal_target_list[@]}"
    fi
    choose_removal "$selected" false "$removal_snapshot" || exit 1
    remove_guarded remove_chosen "$selected"
fi

# --- boxa blocked -----------------------------------------------------------

# Print queried domains that are not covered by dnsmasq ipset or address
# rules. Address rules route dev URLs locally, so those queries are not
# firewall denials and must not be offered for the Allowlist. dnsmasq answers
# names from the Container's /etc/hosts only for the matching address family;
# an A query for an IPv6-only hosts entry (or vice versa) is forwarded upstream
# and must not be blanket-excluded. domain-needed cannot suppress all
# single-label forwarding because boxa-<name> resolution must reach Docker's
# embedded DNS server at 127.0.0.11.
blocked_domains_from_dnsmasq() {
    local dnsmasq_rules="$1" queried_domains="$2" hosts_entries="$3"
    local rule covered qtype domain hosts_qtype hosts_name hosts_entry
    local is_covered is_local
    local -a covered_domains=() local_entries=()

    while IFS= read -r rule; do
        case "$rule" in
            ipset=/*|address=/*)
                covered="${rule#*=/}"
                covered="${covered%%/*}"
                [ -n "$covered" ] && covered_domains+=("$covered")
                ;;
        esac
    done <<< "$dnsmasq_rules"

    while read -r hosts_qtype hosts_name; do
        [ -n "$hosts_qtype" ] && [ -n "$hosts_name" ] \
            && local_entries+=("$hosts_qtype"$'\t'"$hosts_name")
    done <<< "$hosts_entries"

    while read -r qtype domain; do
        if [ -z "$qtype" ] || [ -z "$domain" ]; then
            continue
        fi
        is_local=false
        for hosts_entry in "${local_entries[@]}"; do
            if [ "$qtype"$'\t'"$domain" = "$hosts_entry" ]; then
                is_local=true
                break
            fi
        done
        [ "$is_local" = true ] && continue
        is_covered=false
        for covered in "${covered_domains[@]}"; do
            # dnsmasq covers the named domain and all of its subdomains.
            if [ "$domain" = "$covered" ] || [[ "$domain" == *."$covered" ]]; then
                is_covered=true
                break
            fi
        done
        [ "$is_covered" = false ] && printf '%s\n' "$domain"
    done <<< "$queried_domains"
}

if [ "$MODE" = "blocked" ]; then
    containers=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
    # NOTE: the agent-browser side (denied-hosts-global) is scoped to LIVE
    # sessions only, matching this view's current-state semantics (the
    # firewall dnsmasq log is wiped when `boxa stop` removes the container).
    # So browser_domains can be non-empty only when a container is running;
    # archived (closed-session) denials are reachable via
    # `boxa agent-browser blocked` instead.
    declare -a fw_domains=()
    if [ -n "$containers" ]; then
        # Filter each Container's queries against that same Container's
        # runtime rules, then union the per-Container blocked sets.
        all_blocked=""
        while IFS= read -r container; do
            # Preserve each query's address family: /etc/hosts answers are
            # family-specific, so the filter must compare A with IPv4 and
            # AAAA with IPv6 entries.
            queried=$(docker exec -u root "$container" bash -c '
                [ -f /var/log/dnsmasq-queries.log ] || exit 0
                sed -nE "s/^.*query\[(A|AAAA)\] ([^ ]+).*/\1\\t\2/p" \
                    /var/log/dnsmasq-queries.log \
                    | sort -u
            ' 2>/dev/null || true)
            dnsmasq_rules=$(docker exec -u node "$container" bash -c '
                grep -hE "^(ipset|address)=" /etc/dnsmasq.d/*.conf 2>/dev/null \
                    | sort -u || true
            ' 2>/dev/null || true)
            hosts_entries=$(docker exec -u root "$container" bash -c '
                awk '\''
                function ipv4_literal(ip, octets, count, i) {
                    count = split(ip, octets, ".")
                    if (count != 4) return 0
                    for (i = 1; i <= 4; i++) {
                        if (octets[i] !~ /^[0-9]+$/ || octets[i] > 255) return 0
                    }
                    return 1
                }
                !/^[[:space:]]*#/ && NF >= 2 {
                    if ($1 ~ /:/) qtype = "AAAA"
                    else if (ipv4_literal($1)) qtype = "A"
                    else next
                    for (i = 2; i <= NF && $i !~ /^#/; i++) {
                        print qtype "\t" $i
                    }
                }'\'' /etc/hosts
            ' 2>/dev/null || true)

            [ -z "$queried" ] && continue
            blocked=$(blocked_domains_from_dnsmasq "$dnsmasq_rules" "$queried" "$hosts_entries")
            [ -n "$blocked" ] && all_blocked=$(printf '%s\n%s' "$all_blocked" "$blocked")
        done <<< "$containers"

        if [ -n "$all_blocked" ]; then
            while IFS= read -r d; do
                [ -z "$d" ] && continue
                fw_domains+=("$d")
            done < <(printf '%s\n' "$all_blocked" | grep -v '^$' | sort -u)
        fi
    fi

    # Agent-browser side: globally denied hosts across (live ∪ archived).
    # The broker emits nothing when no proxy logs exist anywhere, which is
    # the silent-fallback property ADR 0012 § acceptance #4 requires.
    declare -a browser_domains=()
    browser_global=$("$BOXA_DIR/scripts/agent-browser-broker.sh" denied-hosts-global 2>/dev/null || true)
    if [ -n "$browser_global" ]; then
        while IFS= read -r d; do
            [ -z "$d" ] && continue
            browser_domains+=("$d")
        done <<< "$browser_global"
    fi

    if [ "${#fw_domains[@]}" -eq 0 ] && [ "${#browser_domains[@]}" -eq 0 ]; then
        if [ -z "$containers" ]; then
            # Preserve today's behaviour: nothing to scan, nothing to show.
            echo "No running boxa containers."
        else
            echo "No blocked domains."
        fi
        exit 0
    fi

    # Build the unified row set: `[fw]     <host>` and `[browser] <host>`.
    # Fixed-width tag column so the two layers line up — `[browser]` is
    # 9 chars, `[fw]` pads to the same width via printf's `%-9s`. The
    # tag prefix renders even when only one layer has rows (it's part of
    # the unified-view design); the silent-fallback property required by
    # ADR 0012 § acceptance #4 is satisfied by NOT emitting an empty
    # browser section or a "agent-browser: none" header — never by
    # changing per-row formatting.
    declare -a unified_rows=()
    for d in "${fw_domains[@]}"; do
        unified_rows+=("$(printf '%-9s %s' '[fw]' "$d")")
    done
    for d in "${browser_domains[@]}"; do
        unified_rows+=("$(printf '%-9s %s' '[browser]' "$d")")
    done

    # Sort tag-then-host: the fixed-width prefix means a plain sort already
    # clusters by layer (`[browser]` < `[fw]` lexically), then by host
    # within each cluster.
    mapfile -t unified_rows < <(printf '%s\n' "${unified_rows[@]}" | sort)

    # First-options are per-layer (ADR 0012 § acceptance #3): only render
    # `* Allow all firewall` when fw has rows, only render
    # `* Allow all browser` when browser has rows. Both render when both
    # do; one when one does; neither in the both-empty case (already
    # short-circuited above).
    declare -a first_opts=()
    [ "${#fw_domains[@]}"     -gt 0 ] && first_opts+=(--first-option "* Allow all firewall")
    [ "${#browser_domains[@]}" -gt 0 ] && first_opts+=(--first-option "* Allow all browser")

    selected=$(printf '%s\n' "${unified_rows[@]}" \
        | picker::many \
            --prompt "Allow domain:" \
            --header "Tab/Shift-Tab to mark · Enter to confirm   (or \"1,3,5\" without fzf)" \
            "${first_opts[@]}") || exit 1

    # Route each pick by its tag. Mixed multi-pick is fine — each row
    # invokes the broker for its own layer (ADR 0012 § acceptance #2).
    while IFS= read -r sel; do
        [ -z "$sel" ] && continue
        case "$sel" in
            "* Allow all firewall")
                for d in "${fw_domains[@]}"; do
                    "$0" allow "$d"
                done
                ;;
            "* Allow all browser")
                for d in "${browser_domains[@]}"; do
                    "$0" agent-browser allow "$d"
                done
                ;;
            "[fw]"*)
                # Strip the tag + padding whitespace; the remainder is the host.
                host="${sel#"[fw]"}"
                host="${host#"${host%%[![:space:]]*}"}"
                "$0" allow "$host"
                ;;
            "[browser]"*)
                host="${sel#"[browser]"}"
                host="${host#"${host%%[![:space:]]*}"}"
                "$0" agent-browser allow "$host"
                ;;
            *)
                echo "blocked: unrecognised picker selection: $sel" >&2
                ;;
        esac
    done <<< "$selected"
    exit 0
fi

# --- boxa allow-for [N] [project] [--stop] ---------------------------------
# Opens, queries, or closes an Allow-for window in one container (ADR 0009).
# In-container heavy lifting lives in /usr/local/bin/start-allow-for-window,
# teardown-allow-for-window, and show-allow-for-status; this handler is just
# argument resolution and the right docker exec.

if [ "$MODE" = "allow-for" ]; then
    # Resolve target container. Precedence: explicit token → CWD basename →
    # interactive picker. Token resolution can yield a name whose container
    # is not running (typo, stopped); fall back to the picker rather than
    # erroring, mirroring how `cursor` / `code` recover.
    if [ -n "$ALLOW_FOR_TARGET" ]; then
        boxa::names_from_token "$ALLOW_FOR_TARGET"
    else
        boxa::names_from_path "$(pwd)"
    fi
    container="$BOXA_CONTAINER_NAME"

    if ! docker ps --filter "name=^${container}$" --format '{{.Names}}' | grep -q .; then
        if [ -n "$ALLOW_FOR_TARGET" ]; then
            echo "Container ${container} is not running." >&2
        fi
        # Pick from running containers only — the docker exec below would
        # fail on a stopped one, so offering it is just a confusing dead
        # end. `pick_container` uses `docker ps -a` (legacy quirk, not in
        # scope to change), so list running containers inline instead.
        running=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
        if [ -z "$running" ]; then
            echo "No running boxa containers." >&2
            exit 1
        fi
        container=$(printf '%s\n' "$running" | picker::one --prompt "Pick a container for allow-for: ") || exit 1
    fi

    # Probe sentinel + runtime state in one docker exec. Three outcomes:
    #
    #   absent  — no sentinel file. No window ever opened (or already
    #             cleanly torn down).
    #   exists  — sentinel present but not genuinely live: either expired
    #             (daemon never ran or died) or runtime state was wiped by
    #             `docker restart` while the timestamp is still future-dated.
    #             Either way the firewall does NOT have the harvest pool
    #             ACCEPT installed, so any "active" message would mislead.
    #   active  — future-dated AND ipset+iptables rule both present.
    #
    # The probe needs root because `ipset list -n` and `iptables -C` both
    # require CAP_NET_ADMIN. The sentinel file alone is 0644-readable, but
    # we'd still need root for the runtime check, so consolidate into one
    # exec.
    state=$(docker exec -u root "$container" sh -c '
        f=/etc/boxa-shared/.allow-for.state
        if [ ! -f "$f" ]; then
            echo absent; exit 0
        fi
        exp=$(grep -E "^expires_at=" "$f" | head -1 | cut -d= -f2-)
        if [ -z "$exp" ]; then echo exists; exit 0; fi
        now=$(date +%s)
        target=$(date -d "$exp" +%s 2>/dev/null) || { echo exists; exit 0; }
        if [ "$now" -ge "$target" ]; then echo exists; exit 0; fi
        if ipset list -n harvest-pool >/dev/null 2>&1 \
           && iptables -C OUTPUT -m set --match-set harvest-pool dst -j ACCEPT 2>/dev/null; then
            echo active
        else
            echo exists
        fi
    ' 2>/dev/null || echo absent)

    sentinel_exists=false
    sentinel_active=false
    case "$state" in
        active) sentinel_exists=true; sentinel_active=true ;;
        exists) sentinel_exists=true ;;
    esac

    # --- --stop ------------------------------------------------------------
    # `--stop` cleans up whenever any sentinel exists, including the
    # stale/expired case where the daemon failed to run. The teardown
    # script is idempotent (no-ops on missing pieces) so it's safe to
    # invoke when only some of the runtime state remains.
    if [ "$ALLOW_FOR_STOP" = true ]; then
        if [ "$sentinel_exists" != true ]; then
            echo "No allow-for window active in ${container}."
            exit 0
        fi
        docker exec -u root "$container" /usr/local/bin/teardown-allow-for-window --now
        exit $?
    fi

    # --- status ------------------------------------------------------------
    # No minutes given AND a *genuinely* live window → show status. The
    # runtime check inside `sentinel_active` is what prevents this branch
    # from lying to the user after a `docker restart` cleared the firewall
    # but the sentinel file (a bind-mount) survived. Falling through to
    # the start branch in that case is the right recovery —
    # start-allow-for-window's own runtime_state_intact() will see the
    # missing pieces and rebuild from scratch.
    if [ -z "$ALLOW_FOR_MINUTES" ] && [ "$sentinel_active" = true ]; then
        docker exec -u node "$container" /usr/local/bin/show-allow-for-status
        exit $?
    fi

    # --- start / reset-clock ----------------------------------------------
    # Default duration when none specified. start-allow-for-window
    # handles the reset-clock case (live sentinel + intact runtime) by
    # rewriting expires_at; the runtime-gone case (sentinel survived a
    # container restart) falls through to a fresh rebuild.
    minutes="${ALLOW_FOR_MINUTES:-15}"
    docker exec -u root "$container" /usr/local/bin/start-allow-for-window "$minutes" "$container"
    start_rc=$?

    # Spawn a host-side watcher to catch the pending notification when
    # the window closes (ADR 0009 Phase 3). The watcher polls until a
    # pending matching this container arrives, or until expires_at +
    # grace passes (safety net for dead daemons). On reset-clock we
    # spawn a second watcher; both poll the same glob and the
    # rename-claim in deliver_one serialises delivery.
    #
    # Only attempt this on a successful start (or reset-clock) — a
    # failed start means no sentinel exists and reading expires_at
    # would return empty.
    if [ "$start_rc" -eq 0 ] \
        && [ -d /var/log/boxa/allow-for/pending ] \
        && [ -x "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" ]; then
        # Pull expires_at directly from the sentinel — single source of
        # truth, handles reset-clock (sentinel was rewritten) and fresh
        # start identically. Sentinel is 0644 so `-u node` is enough,
        # avoiding the root exec cost.
        expires_at=$(docker exec -u node "$container" sh -c '
            grep -E "^expires_at=" /etc/boxa-shared/.allow-for.state \
                | head -1 | cut -d= -f2-' 2>/dev/null) || expires_at=""
        if [ -n "$expires_at" ]; then
            detach_bg "$BOXA_DIR/scripts/deliver-allow-for-notification.sh" \
                --watch "$container" "$expires_at"
        fi
    fi
    exit "$start_rc"
fi

# --- boxa agent-browser <cmd> [project] ------------------------------------
# --- boxa mcp <subcommand> -------------------------------------------------

# Thin wrapper over scripts/mcp-cli.sh (ADR 0013). boxa mcp is a host-side
# command: --help, import (empty), list --inherited (empty) and any --json
# path run without Docker and resolve no container here. The dispatcher owns
# subcommand validation and delegates candidate-model / JSON work to the
# Python core in scripts/mcp/.

if [ "$MODE" = "mcp" ]; then
    if [ -n "$MCP_SUB" ]; then
        exec "$BOXA_DIR/scripts/mcp-cli.sh" "$MCP_SUB" "${MCP_ARGS[@]}"
    fi
    exec "$BOXA_DIR/scripts/mcp-cli.sh"
fi

# Thin wrapper over scripts/agent-browser-broker.sh — resolves the target
# container the same way `allow-for` / `cursor` / `code` do (explicit token
# → CWD basename → interactive picker), then dispatches to the broker. The
# broker holds the actual lifecycle logic (ADR 0010 § Actor 1 + Actor 2).

if [ "$MODE" = "agent-browser" ]; then
    if [ -z "$AGENT_BROWSER_SUB" ]; then
        echo "Usage: boxa agent-browser <start|stop|status|open|paste|allow-for|allow|deny|blocked> [args]" >&2
        exit 2
    fi
    case "$AGENT_BROWSER_SUB" in
        start|stop|status|open|paste|allow-for|allow|deny|blocked|-h|--help|help) ;;
        *)
            echo "Unknown agent-browser subcommand: $AGENT_BROWSER_SUB" >&2
            echo "Usage: boxa agent-browser <start|stop|status|open|paste|allow-for|allow|deny|blocked> [args]" >&2
            exit 2
            ;;
    esac

    # Help stays in this dispatcher so both public forms use one text.
    case "$AGENT_BROWSER_SUB" in
        -h|--help|help)
            show_command_help agent-browser
            ;;
    esac

    # `allow [<domain>]` / `deny <domain>` are global — no container
    # resolution. Edits write to the single shared Agent-browser
    # allowlist file; the broker SIGHUPs every live proxy.
    if [ "$AGENT_BROWSER_SUB" = "allow" ] || [ "$AGENT_BROWSER_SUB" = "deny" ]; then
        if [ "$AGENT_BROWSER_SUB" = "deny" ] && [ "$AGENT_BROWSER_DOMAIN_SET" != true ]; then
            echo "Usage: boxa agent-browser deny <domain>" >&2
            exit 2
        fi
        if [ "$AGENT_BROWSER_DOMAIN_SET" = true ]; then
            exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "$AGENT_BROWSER_SUB" "$AGENT_BROWSER_DOMAIN"
        fi
        exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "$AGENT_BROWSER_SUB"
    fi

    # `blocked` carries its own resolution rule: explicit -p → CWD
    # basename → broker-side picker. Unlike `start`/`open`, the source
    # data (live or archived proxy.log) is meaningful even for stopped
    # containers, so we never reject on "container not running" here —
    # the broker is the gate.
    if [ "$AGENT_BROWSER_SUB" = "blocked" ]; then
        if [ -n "$AGENT_BROWSER_TARGET" ]; then
            boxa::names_from_token "$AGENT_BROWSER_TARGET"
            exec "$BOXA_DIR/scripts/agent-browser-broker.sh" blocked "$BOXA_CONTAINER_NAME"
        fi
        boxa::names_from_path "$(pwd)"
        exec "$BOXA_DIR/scripts/agent-browser-broker.sh" blocked --from-cwd "$BOXA_CONTAINER_NAME"
    fi

    if [ -n "$AGENT_BROWSER_TARGET" ]; then
        boxa::names_from_token "$AGENT_BROWSER_TARGET"
    else
        boxa::names_from_path "$(pwd)"
    fi
    container="$BOXA_CONTAINER_NAME"

    # Picker fallback only on `start` — `stop` and `status` must work
    # against a container that has already been stopped or crashed, so the
    # host Chrome and state file can still be cleaned up. The broker
    # itself surfaces "container not running" for `start`; here we only
    # interactively recover for the start path.
    if [ "$AGENT_BROWSER_SUB" = "start" ] \
        && ! docker ps --filter "name=^${container}$" --format '{{.Names}}' | grep -q .; then
        if [ -n "$AGENT_BROWSER_TARGET" ]; then
            echo "Container ${container} is not running." >&2
        fi
        running=$(docker ps --filter "name=^boxa-" --format '{{.Names}}' | filter_user_containers)
        if [ -z "$running" ]; then
            echo "No running boxa containers." >&2
            exit 1
        fi
        container=$(printf '%s\n' "$running" | picker::one --prompt "Pick a container for agent-browser: ") || exit 1
    fi

    # `allow-for` carries an extra positional (minutes or --stop) ahead
    # of the resolved container. The broker accepts both shapes; we
    # forward the captured token in the order it expects.
    if [ "$AGENT_BROWSER_SUB" = "allow-for" ]; then
        if [ "$AGENT_BROWSER_STOP" = true ]; then
            exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "$AGENT_BROWSER_SUB" --stop "$container"
        fi
        if [ -z "$AGENT_BROWSER_MINUTES" ]; then
            echo "Usage: boxa agent-browser allow-for <minutes> [name]" >&2
            echo "       boxa agent-browser allow-for --stop [name]" >&2
            exit 2
        fi
        exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "$AGENT_BROWSER_SUB" "$AGENT_BROWSER_MINUTES" "$container"
    fi

    if [ "$AGENT_BROWSER_SUB" = "open" ]; then
        if [ "${#AGENT_BROWSER_URLS[@]}" -eq 0 ]; then
            echo "Usage: boxa agent-browser open [--project|-p NAME] <url> [<url>...]" >&2
            exit 2
        fi
        exec "$BOXA_DIR/scripts/agent-browser-broker.sh" open "$container" "${AGENT_BROWSER_URLS[@]}"
    fi

    if [ "$AGENT_BROWSER_SUB" = "start" ]; then
        # Assemble the full argv first so the conditional flag block
        # stays out of the exec line. Avoids the `${arr[@]+...}` guard
        # gymnastics that `set -u` otherwise demands for empty arrays.
        agent_start_argv=(start)
        if [ "${#AGENT_BROWSER_START_FLAGS[@]}" -gt 0 ]; then
            agent_start_argv+=("${AGENT_BROWSER_START_FLAGS[@]}")
        fi
        agent_start_argv+=("$container")
        exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "${agent_start_argv[@]}"
    fi

    exec "$BOXA_DIR/scripts/agent-browser-broker.sh" "$AGENT_BROWSER_SUB" "$container"
fi

# --- boxa allow <domain> ----------------------------------------------------

if [ "$MODE" = "allow" ]; then
    # No domain specified → list allowed domains
    if [ -z "${DOMAIN:-}" ]; then
        echo "Allowed domains (~/.config/boxa/shared/allowed-domains.conf):"
        allowed_list=$(allowlist::read "$ALLOWLIST_HOST_FILE" | sort)
        if [ -n "$allowed_list" ]; then
            echo "$allowed_list" | while read -r d; do echo "  $d"; done
        else
            echo "  (none)"
        fi
        echo ""
        echo "Usage: boxa allow <domain>  |  boxa deny <domain>"
        echo "Note: An entry matches the domain and all of its subdomains."
        exit 0
    fi

    if allowlist::add "$ALLOWLIST_HOST_FILE" "$DOMAIN"; then
        echo "Allowed: $DOMAIN (and all subdomains)"
    else
        echo "Already allowed: $DOMAIN"
    fi

    warn_if_allow_for_active "$DOMAIN" allow
    reload_firewall_in_containers allow "$DOMAIN"
    exit 0
fi

# --- boxa deny [domain] ----------------------------------------------------

if [ "$MODE" = "deny" ]; then
    if [ ! -f "$ALLOWLIST_HOST_FILE" ] || [ -z "$(allowlist::read "$ALLOWLIST_HOST_FILE")" ]; then
        echo "No domains to remove."
        exit 0
    fi

    DENIED=""

    if [ -z "${DOMAIN:-}" ]; then
        runtime=$(allowlist::read "$ALLOWLIST_HOST_FILE" | sort)
        selected=$(printf '%s\n' "$runtime" \
            | picker::many --prompt "Remove domain:") || exit 1

        while IFS= read -r sel; do
            [ -z "$sel" ] && continue
            if allowlist::remove "$ALLOWLIST_HOST_FILE" "$sel"; then
                echo "Removed: $sel"
                DENIED+="$sel "
            fi
        done <<< "$selected"
    else
        if allowlist::remove "$ALLOWLIST_HOST_FILE" "$DOMAIN"; then
            echo "Removed: $DOMAIN"
            DENIED="$DOMAIN"
        else
            echo "Domain $DOMAIN is not in the list." >&2
            exit 1
        fi
    fi

    warn_if_allow_for_active "$DENIED" deny
    reload_firewall_in_containers deny "$DENIED"
    exit 0
fi

# --- boxa ssh-config [add|edit] ---------------------------------------------

if [ "$MODE" = "ssh-config" ]; then
    SSH_CONFIG_FILE="$HOME/.config/boxa/ssh_config"
    mkdir -p "$HOME/.config/boxa"

    case "${SSH_CONFIG_ACTION:-}" in
        add)
            printf "Host alias (e.g. rep): "
            read -r host_alias
            [ -z "$host_alias" ] && { echo "Host alias is required." >&2; exit 1; }

            printf "HostName (server address): "
            read -r hostname
            [ -z "$hostname" ] && { echo "HostName is required." >&2; exit 1; }

            printf "Port (default 22): "
            read -r port
            port="${port:-22}"

            printf "User (optional): "
            read -r ssh_user

            {
                echo ""
                echo "Host $host_alias"
                echo "    HostName $hostname"
                [ "$port" != "22" ] && echo "    Port $port"
                [ -n "$ssh_user" ] && echo "    User $ssh_user"
            } >> "$SSH_CONFIG_FILE"

            echo "Added to $SSH_CONFIG_FILE:"
            echo "  Host $host_alias → $hostname${port:+ :$port}"
            ;;
        edit)
            if [ ! -f "$SSH_CONFIG_FILE" ]; then
                touch "$SSH_CONFIG_FILE"
            fi
            "${EDITOR:-vi}" "$SSH_CONFIG_FILE"
            ;;
        *)
            # No action → show current config
            if [ -f "$SSH_CONFIG_FILE" ] && [ -s "$SSH_CONFIG_FILE" ]; then
                echo "Boxa SSH config (~/.config/boxa/ssh_config):"
                echo ""
                cat "$SSH_CONFIG_FILE"
            else
                echo "Boxa SSH config is empty."
            fi
            echo ""
            echo "Usage:"
            echo "  boxa ssh-config          Show config"
            echo "  boxa ssh-config add      Add a host interactively"
            echo "  boxa ssh-config edit     Open in \$EDITOR"
            ;;
    esac
    exit 0
fi

# --- Hook source-file mounts (approval-gated) --------------------------------
# ~/.claude and ~/.codex are bind-mounted, so hook scripts and anything stored
# next to them travel into containers by themselves. But a hook that `source`s
# a file OUTSIDE those trees — typically a machine-local env file with
# notification credentials — finds nothing at that path in-container and goes
# silently dead. Discover such paths by statically resolving `source` / `.`
# statements: parameter expansion only, command substitution is refused, so no
# hook code ever runs on the host.
#
# Approval is the security boundary. ~/.claude is writable from EVERY
# container, so an agent-edited hook could otherwise pull arbitrary host files
# (~/.ssh keys, ~/.config/gh tokens) into the fleet on the next start. A
# discovered path is therefore mounted read-only ONLY after an interactive
# per-path yes/no whose answer persists in ~/.config/boxa/hook-mounts.conf —
# host-side state that no bind mount exposes, so a container cannot
# self-approve. A plain line is an approved path; "# <path>" is a denied one
# that is never asked about again (and doubles as the manual escape hatch for
# paths the static resolver cannot reach). See ADR 0025.

# resolve_hook_word <word> [depth]
# Expand $VAR / ${VAR} / ${VAR:-default} (nested) / leading ~ in a sourced
# word without executing anything. Assignments seen earlier in the same hook
# (HOOK_SRC_VARS) win over the host environment, mirroring how the hook would
# resolve at runtime. Prints the result; returns 1 for anything static
# resolution cannot honour: command substitution, pattern/offset expansions,
# unterminated braces, runaway recursion. Set-but-empty variables take the
# `-` default like the `:-` one — for locating a file the distinction never
# matters, both outcomes are "not this machine's path".
resolve_hook_word() {
    local word="$1" depth="${2:-0}" out="" name inner op def val rest i c brace_depth
    [ "$depth" -lt 6 ] || return 1
    # shellcheck disable=SC2016  # matching a literal '$(' is the whole point
    case "$word" in *'$('* | *'`'*) return 1 ;; esac
    if [ "${word:0:1}" = "~" ]; then
        out="$HOME"
        word="${word:1}"
    fi
    while [ -n "$word" ]; do
        c="${word:0:1}"
        if [ "$c" != '$' ]; then
            out+="$c"
            word="${word:1}"
            continue
        fi
        if [ "${word:1:1}" = "{" ]; then
            rest="${word:2}"
            brace_depth=1
            i=0
            while [ "$i" -lt "${#rest}" ]; do
                c="${rest:$i:1}"
                [ "$c" = "{" ] && brace_depth=$((brace_depth + 1))
                if [ "$c" = "}" ]; then
                    brace_depth=$((brace_depth - 1))
                    [ "$brace_depth" -eq 0 ] && break
                fi
                i=$((i + 1))
            done
            [ "$brace_depth" -eq 0 ] || return 1
            inner="${rest:0:$i}"
            word="${rest:$((i + 1))}"
            if [[ "$inner" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
                name="$inner" op="" def=""
            elif [[ "$inner" =~ ^([A-Za-z_][A-Za-z0-9_]*)(:?[-=])(.*)$ ]]; then
                name="${BASH_REMATCH[1]}" op="${BASH_REMATCH[2]}" def="${BASH_REMATCH[3]}"
            else
                return 1
            fi
            val="$(lookup_hook_var "$name" "$depth")" || return 1
            if [ -n "$val" ]; then
                out+="$val"
            elif [ -n "$op" ]; then
                val="$(resolve_hook_word "$def" $((depth + 1)))" || return 1
                out+="$val"
            fi
        elif [[ "${word:1}" =~ ^[A-Za-z_][A-Za-z0-9_]* ]]; then
            name="${BASH_REMATCH[0]}"
            word="${word:$((1 + ${#name}))}"
            val="$(lookup_hook_var "$name" "$depth")" || return 1
            out+="$val"
        else
            return 1    # positional/special parameter ($0, $?, ...) — no static value
        fi
    done
    printf '%s' "$out"
}

# lookup_hook_var <name> <depth> — hook-local assignment first (resolved
# recursively, it may itself contain expansions), host environment second.
lookup_hook_var() {
    local name="$1" depth="$2"
    if [ -n "${HOOK_SRC_VARS[$name]+x}" ]; then
        resolve_hook_word "${HOOK_SRC_VARS[$name]}" $((depth + 1))
        return
    fi
    printf '%s' "${!name-}"
}

# extract_hook_word <text> — first shell word, surrounding quotes stripped.
# Single-quoted spans are treated like double-quoted ones; a wrongly expanded
# literal resolves to a path that does not exist and is dropped later, and an
# existing path still sits behind the approval prompt, so the shortcut cannot
# mount anything unseen.
extract_hook_word() {
    local raw="$1" out="" q="" c i
    for ((i = 0; i < ${#raw}; i++)); do
        c="${raw:$i:1}"
        if [ -n "$q" ]; then
            if [ "$c" = "$q" ]; then q=""; else out+="$c"; fi
        elif [ "$c" = '"' ] || [ "$c" = "'" ]; then
            q="$c"
        elif [[ "$c" == [[:space:]\;\&\|] ]]; then
            break    # whitespace or a shell operator ends the word
        else
            out+="$c"
        fi
    done
    [ -z "$q" ] || return 1    # unterminated quote
    printf '%s' "$out"
}

# discover_hook_source_files — one "<canonical>\t<resolved>" pair per line,
# deduped, for every source statement in the hook trees that resolves to an
# existing file OUTSIDE them. The canonical path is what approval names and
# what is mounted; the as-resolved spelling determines the container-side
# target (it is the path the in-container hook will look at). Non-files,
# relative results and unresolvable expressions are skipped; the failure
# mode is always "no mount", never a wrong one.
discover_hook_source_files() {
    local f line rest_line raw word resolved canonical
    local asn_re='^[[:space:]]*((local|readonly|export)[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$'
    local src_re='(^|;|&&)[[:space:]]*(source|[.])[[:space:]]+(.+)$'
    declare -A seen=()
    declare -A HOOK_SRC_VARS=()
    while IFS= read -r -d '' f; do
        # Any regular file in the hook trees may be a registered hook —
        # extensionless executables and nested layouts included. Non-shell
        # files are skipped by shebang; nothing here executes the file.
        [ -f "$f" ] || continue    # drops dangling/directory symlinks
        case "$f" in
            *.sh) ;;
            *) [ "$(head -c 2 -- "$f" 2>/dev/null)" = '#!' ] || continue ;;
        esac
        HOOK_SRC_VARS=()
        while IFS= read -r line; do
            # Track simple assignments so the common `cfg=...; . "$cfg"`
            # two-step resolves. Garbage captures (compound commands after
            # the value, test expressions) resolve to nonsense paths that
            # the existence filter drops.
            if [[ "$line" =~ $asn_re ]]; then
                if raw="$(extract_hook_word "${BASH_REMATCH[4]}")"; then
                    HOOK_SRC_VARS["${BASH_REMATCH[3]}"]="$raw"
                fi
                # No `continue`: `cfg=...; source "$cfg"` keeps its source
                # statement on the same line — the `;` branch of src_re
                # picks it up below.
            fi
            # A line may chain several source commands; src_re's capture
            # includes everything after the first one, so re-matching on it
            # walks them left to right (the remainder strictly shrinks).
            rest_line="$line"
            while [[ "$rest_line" =~ $src_re ]]; do
                raw="${BASH_REMATCH[3]}"
                rest_line="$raw"
                word="$(extract_hook_word "$raw")" || continue
                [ -n "$word" ] || continue
                resolved="$(resolve_hook_word "$word")" || continue
                case "$resolved" in /*) ;; *) continue ;; esac
                [ -f "$resolved" ] || continue
                # Canonicalise so the approval names the real file: a
                # symlink in an agent-writable location (e.g. the mounted
                # project) could otherwise be repointed at a host secret
                # after approval. A repointed target changes the canonical
                # path and lands back behind the prompt.
                canonical="$(realpath "$resolved" 2>/dev/null)" || continue
                [ -f "$canonical" ] || continue
                case "$canonical" in
                    "$HOME/.claude/"* | "$HOME/.codex/"*) continue ;;  # already mounted
                esac
                [ -n "${seen["$canonical|$resolved"]+x}" ] && continue
                seen["$canonical|$resolved"]=1
                printf '%s\t%s\n' "$canonical" "$resolved"
            done
        done < "$f"
    done < <(find "$HOME/.claude/hooks" "$HOME/.codex/hooks" \
                  \( -type f -o -type l \) -print0 2>/dev/null)
}

hook_mounts_conf="$HOME/.config/boxa/hook-mounts.conf"

# The approval boundary (ADR 0025) holds only while no bind mount exposes
# the conf. If the selected project contains it (the project IS ~/.config,
# ~/.config/boxa or an ancestor), a container could self-approve arbitrary
# host paths — disable the feature for such a start. Canonicalised for the
# comparison: PROJECT_PATH is realpath'd, and a symlinked $HOME must not
# slip the conf inside the project unnoticed.
hook_mounts_exposed() {
    local real
    real="$(realpath -m -- "$hook_mounts_conf" 2>/dev/null \
        || realpath -- "$hook_mounts_conf" 2>/dev/null \
        || printf '%s' "$hook_mounts_conf")"
    [[ "$real" == "$PROJECT_PATH" || "$real" == "$PROJECT_PATH"/* ]]
}

# Set hook_src_label and hook_src_decision (approved, denied or open) of a
# discovered file. Approval names the canonical file — that is what gets
# exposed. Conf entries are $HOME-relative so one conf keeps working across
# host-username changes.
read_hook_source_decision() {
    case "$1" in
        "$HOME"/*) hook_src_label="~${1#"$HOME"}" ;;
        *)         hook_src_label="$1" ;;
    esac
    hook_src_decision=open
    [ -f "$hook_mounts_conf" ] || return 0
    if grep -qxF "$hook_src_label" "$hook_mounts_conf"; then
        hook_src_decision=approved
    elif grep -qxF "# $hook_src_label" "$hook_mounts_conf"; then
        hook_src_decision=denied
    fi
}

# Ask about the file in hook_src_label and remember the answer.
ask_hook_source() {
    local answer
    echo -e "\033[1;33m==> A Claude/Codex hook sources a host file outside the shared config trees:\033[0m"
    echo -e "\033[1;33m    $hook_src_label\033[0m"
    printf 'Mount it read-only into containers so the hook keeps working there? [y/N] '
    IFS= read -r answer || answer=""
    mkdir -p "$(dirname "$hook_mounts_conf")"
    if [ ! -f "$hook_mounts_conf" ]; then
        printf '%s\n' \
            "# Host files that Claude/Codex hooks source inside containers." \
            "# Plain line = approved (mounted read-only), '# <path>' = denied." \
            > "$hook_mounts_conf"
    fi
    case "$answer" in
        [Yy]*) printf '%s\n' "$hook_src_label" >> "$hook_mounts_conf" ;;
        *) printf '# %s\n' "$hook_src_label" >> "$hook_mounts_conf" ;;
    esac
}

# --- Lock of the Project during its start -------------------------------------
# A start holds the lock (lib/project-lock.sh) from its first change to its last
# one: the restart or the creation of the Container, the routes, the HTTPS files
# and the registry. It does not hold it while it waits for an answer, nor in the
# shell of the Project. An attach to a running Container takes no lock. It looks once
# whether a deletion holds it.

# Is the Container of this name, in any state, the one of this path? The name alone
# does not say, two checkouts can have the same last part of their path. Refuses,
# before anything is changed or connected, another path and one that cannot be
# verified. Sets _BOXA_ATTACH_ID, so that the shell opens in this Container and in
# no later one.
#
# Every published boxa records the path in the environment and binds it at the same
# path. The bind counts when the record is missing, also the one at /workspace/<name>
# of the layout before ADR 0004.
# Usage: check_container_path <project path>
check_container_path() {
    local found id='' line path='' bound=''
    found="$(docker inspect -f '{{.Id}}{{range .Config.Env}}{{println}}env {{.}}{{end}}{{range .HostConfig.Binds}}{{println}}bind {{.}}{{end}}' \
        "$CONTAINER_NAME" 2>/dev/null)" || found=''
    while IFS= read -r line; do
        [ -n "$id" ] || id="$line"
        case "$line" in
            "env BOXA_PROJECT_HOST_PATH="*) path="${path:-${line#*=}}" ;;
            "bind $1:$1"|"bind $1:$1:"*|"bind $1:/workspace/$BOXA_PROJECT_NAME"|"bind $1:/workspace/$BOXA_PROJECT_NAME:"*)
                bound="$1" ;;
        esac
    done <<< "$found"
    path="${path:-$bound}"
    # -ef: one directory can have two spellings where the case does not matter.
    if [ -n "$id" ] && { [ "$path" = "$1" ] || [ "$path" -ef "$1" ]; }; then
        _BOXA_ATTACH_ID="$id"
        return 0
    fi
    if [ -n "$path" ]; then
        echo "ERROR: Container $CONTAINER_NAME belongs to another path: $path. Nothing was started." >&2
        echo "  Both directories have the name $BOXA_PROJECT_NAME, so they share one Container and its data." >&2
        echo "  Open that one:$(printf ' %q' boxa "$path")" >&2
        echo "  To use this one, end the work there, then run: boxa stop $BOXA_PROJECT_NAME (the data stays)" >&2
    else
        echo "ERROR: Docker did not say which path Container $CONTAINER_NAME is for. Nothing was started." >&2
        # Not the name after boxa: a Project can be called update or remove.
        echo "  Check that this is the directory you mean and that Docker answers." >&2
        echo "  Then start it again from there:$(printf ' cd %q && boxa' "$1")" >&2
    fi
    exit 1
}

# A confirmed deletion shuts the Inner services down first, and the Container still
# runs then. Refuse a new shell in it, before anything is changed or connected. This
# is one look and no lock: a deletion that begins later stops the Container with the
# new shell in it, like any stop.
# Usage: refuse_entry_during_deletion <Container name>
refuse_entry_during_deletion() {
    boxa::project_lock_deleting "${1#boxa-}" || return 0
    boxa::project_lock_explain "Nothing was opened." "${START_COMMAND[@]}"
    # As in take_start_lock.
    [ "$MODE" != t3-start ] || exit 75
    exit 1
}

start_container_runs() {
    docker ps --filter "name=^${CONTAINER_NAME}$" --format '{{.ID}}' | grep -q .
}

# Attach to the running Container of this start, when it is the one of the path. Does
# not return.
# Usage: attach_running_start [project path]
attach_running_start() {
    local project_path="${1:-}"
    [ -z "$project_path" ] || check_container_path "$project_path"
    refuse_entry_during_deletion "$CONTAINER_NAME"
    if [ -n "$project_path" ] && [ "$SSH_CONFIG_MOUNT" = true ]; then
        echo "WARNING: --ssh-config ignored — container is already running."
        echo "  To change mounts: boxa stop && boxa --ssh-config"
    fi
    # Self-heal cross-boxa forwards on attach. The connection restore
    # runs on create and on exited→restart, but not when attaching to an
    # already-running container — so a forward killed by a crashed create
    # (or a restore that never completed) would stay dead. Re-running it
    # here is idempotent: start_container_connection exits early when the
    # listener is already present, so live forwards are untouched and only
    # the dead ones are re-established.
    _boxa::converge_container_resources "$CONTAINER_NAME" "$project_path" \
        "$CLI_MEMORY" "$CLI_MEMORY_SWAP" || exit 1
    start_boxa_connections "$CONTAINER_NAME"
    _boxa::print_existing_container_ssh_status "$CONTAINER_NAME"
    attach_to_container "$CONTAINER_NAME" ${project_path:+"$project_path"}
}

# Take the lock for this start, or end the command. A Container that runs by
# then is attached to, also when another start still holds the lock.
# Usage: take_start_lock [project path]
take_start_lock() {
    if boxa::project_lock_acquire start "$BOXA_PROJECT_NAME"; then
        trap boxa::project_lock_release_at_exit EXIT
        start_container_runs || return 0
        release_start_lock
        attach_running_start "$@"
    elif [ "$_BOXA_PROJECT_LOCK_REASON" = busy ] \
            && [ "$_BOXA_PROJECT_LOCK_HOLDER" = start ] && start_container_runs; then
        attach_running_start "$@"
    fi
    boxa::project_lock_explain "Nothing was started." "${START_COMMAND[@]}"
    # scripts/t3.py tells this refusal from a failed start.
    [ "$MODE" != t3-start ] || exit 75
    exit 1
}

release_start_lock() {
    boxa::project_lock_release
    trap - EXIT
}

# Does the start have to let the person choose the SSH keys again (legacy mode
# `user`)? Not when the default persona is about to replace that mode.
start_asks_ssh_keys() {
    _boxa::resolve_ssh_gate "$PROJECT_PATH"
    [ "$_BOXA_SSH_GATE" = on ] && [ "$_BOXA_SSH_LEGACY_MODE" = user ] || return 1
    _boxa::resolve_forge_identity "$PROJECT_PATH" || return 1
    [ -z "$_BOXA_FORGE_GLOBAL_IDENTITY" ] || [ -n "$_BOXA_FORGE_PROJECT_IDENTITY" ]
}

# Ask everything that the creation of a Container needs to know, with the lock
# released, then take it again. A deletion that a person confirmed meanwhile
# wins, and nothing found out before the questions is relied on.
ask_start_questions() {
    local pair listed
    local -a open=()
    ssh_legacy_asked=''
    { [ -t 0 ] && [ -t 1 ]; } || return 0
    if ! hook_mounts_exposed; then
        while IFS= read -r pair; do
            read_hook_source_decision "${pair%%$'\t'*}"
            [ "$hook_src_decision" != open ] || open+=("${pair%%$'\t'*}")
        done < <(discover_hook_source_files)
    fi
    ! start_asks_ssh_keys || ssh_legacy_asked=yes
    [ -n "$ssh_legacy_asked" ] || [ "${#open[@]}" -gt 0 ] || return 0

    release_start_lock
    if [ -n "$ssh_legacy_asked" ]; then
        _boxa::ssh_apply_legacy_keys "$PROJECT_PATH" user || ssh_legacy_asked=failed
    fi
    for pair in ${open[@]+"${open[@]}"}; do
        # One file can be there twice, under two spellings.
        read_hook_source_decision "$pair"
        [ "$hook_src_decision" != open ] || ask_hook_source
    done

    take_start_lock "$PROJECT_PATH"
    if ! listed="$(docker ps -a --filter "name=^${CONTAINER_NAME}$" --format '{{.Names}}')"; then
        echo "ERROR: Docker did not say whether Container $CONTAINER_NAME was created meanwhile. Nothing was started." >&2
        exit 1
    fi
    if [ -n "$listed" ]; then
        echo "ERROR: Container $CONTAINER_NAME was created while this start waited for an answer. Nothing was started." >&2
        echo "  Run again:$(printf ' %q' "${START_COMMAND[@]}")" >&2
        exit 1
    fi
    if [ "$(realpath "$PROJECT_PATH" 2>/dev/null)" != "$PROJECT_PATH" ]; then
        echo "ERROR: $PROJECT_PATH is gone or is another directory now. Nothing was started." >&2
        exit 1
    fi
    PROTECTION_STATE=''
    protection::plan "$PROJECT_PATH" || exit 1
}

# Create the volume with the T3 history with the label of this path, and refuse
# one of another path. scripts/t3.py reads the same label. A Container that is
# only replaced keeps the volume it had.
# Usage: prepare_t3_history <true when an old Container is replaced>
prepare_t3_history() {
    local label=io.boxa.t3.project key found
    local -a sha256=(sha256sum)
    if ! command -v sha256sum >/dev/null 2>&1; then
        sha256=(shasum -a 256)    # macOS
        command -v shasum >/dev/null 2>&1 || {
            echo "ERROR: T3 needs sha256sum or shasum to mark its history with the Project path. Nothing was started." >&2
            return 1
        }
    fi
    key="$(printf '%s' "$PROJECT_PATH" | "${sha256[@]}")" || return 1
    key="${key%% *}"
    if ! docker volume inspect "$BOXA_VOL_T3" >/dev/null 2>&1; then
        docker volume create --label "$label=$key" "$BOXA_VOL_T3" >/dev/null || return 1
    fi
    [ "$1" != true ] || return 0
    found="$(docker volume inspect --format "{{index .Labels \"$label\"}}" "$BOXA_VOL_T3")" || return 1
    [ "$found" = "$key" ] || {
        echo "T3 history belongs to another path or has no Project label." >&2
        return 1
    }
}

# --- Auto mode: create or attach ---------------------------------------------

START_COMMAND=(boxa "$@")
START_REPLACES=false
_BOXA_ATTACH_ID=''

# Parse optional flags before path
while [[ "${1:-}" == --* ]]; do
    case "$1" in
        --ssh-config) SSH_CONFIG_MOUNT=true; shift ;;
        --memory|--memory-swap)
            flag="$1"
            if [ "$#" -lt 2 ] || [[ "$2" == --* ]]; then
                echo "$flag requires a size value." >&2
                exit 1
            fi
            _boxa::parse_size "$2" >/dev/null || exit 1
            if [ "$flag" = "--memory" ]; then
                CLI_MEMORY="$2"
            else
                CLI_MEMORY_SWAP="$2"
            fi
            shift 2
            ;;
        *) echo "Unknown flag: $1" >&2; exit 1 ;;
    esac
done
unset flag

_boxa::validate_auto_mode_args "$@" || exit 1

if [ -d "${1:-.}" ]; then
    # Argument is a directory (or none → CWD) → create/attach mode
    PROJECT_PATH="$(realpath "${1:-.}")"
    boxa::names_from_path "$PROJECT_PATH"
    PROJECT_NAME="$BOXA_PROJECT_NAME"
    CONTAINER_NAME="$BOXA_CONTAINER_NAME"
    [ "$MODE" != t3-start ] || START_COMMAND=(boxa t3 "$PROJECT_PATH")
    # Git protection (ADR 0040): a refused opt-in stops before anything starts.
    protection::plan "$PROJECT_PATH" || exit 1

    if docker ps --filter "name=^${CONTAINER_NAME}$" --format '{{.ID}}' | grep -q .; then
        attach_running_start "$PROJECT_PATH"
        # exec → script ends here
    fi
    take_start_lock "$PROJECT_PATH"

    # One that does not run is not restarted, replaced or deleted unverified.
    if docker ps -a --filter "name=^${CONTAINER_NAME}$" --format '{{.ID}}' | grep -q .; then
        check_container_path "$PROJECT_PATH"
    fi

    # If container exists but is exited, restart it
    if [ -n "$_BOXA_ATTACH_ID" ] && docker ps -a --filter "name=^${CONTAINER_NAME}$" --filter "status=exited" --format '{{.ID}}' | grep -q .; then
        bootstrap_traefik
        bootstrap_dns
        if restart_exited_container "$CONTAINER_NAME" "$PROJECT_PATH" \
                "$CLI_MEMORY" "$CLI_MEMORY_SWAP"; then
            release_start_lock
            _boxa::print_existing_container_ssh_status "$CONTAINER_NAME"
            attach_to_container "$CONTAINER_NAME" "$PROJECT_PATH"
            # exec → script ends here
        fi
        # restart failed → container removed, fall through to creation
        START_REPLACES=true
    fi

    ask_start_questions

    # Container not running → create new one (detached) below
else
    # Argument is not a directory → attach by name (idempotent sanitize)
    boxa::names_from_token "$1"
    CONTAINER_NAME="$BOXA_CONTAINER_NAME"
    if docker ps --filter "name=^${CONTAINER_NAME}$" --format '{{.ID}}' | grep -q .; then
        refuse_entry_during_deletion "$CONTAINER_NAME"
        _boxa::converge_container_resources "$CONTAINER_NAME" "" \
            "$CLI_MEMORY" "$CLI_MEMORY_SWAP" || exit 1
        start_boxa_connections "$CONTAINER_NAME"   # self-heal forwards (idempotent)
        _boxa::print_existing_container_ssh_status "$CONTAINER_NAME"
        attach_to_container "$CONTAINER_NAME"
    elif docker ps -a --filter "name=^${CONTAINER_NAME}$" --filter "status=exited" --format '{{.ID}}' | grep -q .; then
        take_start_lock
        # A removal can have been faster than the lock.
        if docker ps -a --filter "name=^${CONTAINER_NAME}$" --filter "status=exited" --format '{{.ID}}' | grep -q .; then
            bootstrap_traefik
            bootstrap_dns
            if restart_exited_container "$CONTAINER_NAME" "" \
                    "$CLI_MEMORY" "$CLI_MEMORY_SWAP"; then
                release_start_lock
                _boxa::print_existing_container_ssh_status "$CONTAINER_NAME"
                attach_to_container "$CONTAINER_NAME"
            else
                echo "Container $CONTAINER_NAME removed. Run again to create a new one." >&2
                exit 1
            fi
        fi
        release_start_lock
    fi
    echo "Container $CONTAINER_NAME is not running." >&2
    selected=$(pick_container "Pick a container: ") || exit 1
    # Before Docker is asked, a missing answer must not lead past the refusal.
    refuse_entry_during_deletion "$selected"
    # pick_container also lists exited containers (docker ps -a); only
    # self-heal forwards when the picked container is actually running,
    # otherwise start_boxa_connections would print a misleading
    # "Failed to start connection" for a container that simply isn't up.
    if docker ps --filter "name=^${selected}$" --format '{{.ID}}' | grep -q .; then
        _boxa::converge_container_resources "$selected" "" \
            "$CLI_MEMORY" "$CLI_MEMORY_SWAP" || exit 1
        start_boxa_connections "$selected"   # self-heal forwards (idempotent)
    fi
    _boxa::print_existing_container_ssh_status "$selected"
    attach_to_container "$selected"
fi

# --- Bootstrap Traefik, DNS resolver & devproxy network ---------------------

bootstrap_traefik
bootstrap_dns

# Refresh the bind-mounted Docker DNS upstream file before building docker args
# (helpers defined up top, near restart_exited_container which also calls it).
write_dns_upstream_file

# --- Build docker arguments -------------------------------------------------

_boxa::resolve_resources "$PROJECT_PATH" "$CLI_MEMORY" "$CLI_MEMORY_SWAP"

memory_display="$(_boxa::format_size "$_BOXA_MEMORY_BYTES")"
if [ "$_BOXA_MEMORY_SOURCE" = "derived" ]; then
    host_memory_display="$(_boxa::format_size "$_BOXA_HOST_MEMTOTAL_BYTES")"
    memory_source="derived from $host_memory_display host RAM"
else
    memory_source="$_BOXA_MEMORY_SOURCE"
fi
if [ -n "$CLI_MEMORY" ] || [ -n "$CLI_MEMORY_SWAP" ]; then
    echo "Memory limit: $memory_display ($memory_source; one-shot only; set ~/.config/boxa/resources.conf for a durable setting)"
else
    echo "Memory limit: $memory_display ($memory_source; override in ~/.config/boxa/resources.conf)"
fi

_boxa::memory_limit_host_warning "$_BOXA_MEMORY_BYTES" "$_BOXA_HOST_MEMTOTAL_BYTES"
_boxa::joint_exhaustion_warning "$_BOXA_MEMORY_BYTES" "$_BOXA_HOST_MEMTOTAL_BYTES"

DOCKER_ARGS=(
    --hostname "$BOXA_HOSTNAME"
    --network devproxy
    --memory "$_BOXA_MEMORY_BYTES"
    --memory-swap "$_BOXA_MEMORY_SWAP_BYTES"
    # `host.docker.internal` resolution for the in-container Agent-browser
    # bridge socat (ADR 0010). No-op on Docker Desktop (the hostname is
    # built-in), required on native Linux (no built-in mapping). Uniform
    # always — keeps the bridge command identical across platforms.
    --add-host=host.docker.internal:host-gateway
    # Entrypoint needs root to set up firewall + symlinks, then drops to node
    # via runuser. See scripts/boxa-entrypoint.sh and docs/adr/0003.
    --user 0
    --cap-add=SYS_ADMIN
    --cap-add=NET_ADMIN
    --cap-add=NET_RAW
    --security-opt seccomp=unconfined
    --security-opt apparmor=unconfined
    --security-opt systempaths=unconfined
    --device=/dev/net/tun
    --device=/dev/fuse
    # Per-project volumes
    -v "${BOXA_VOL_HISTORY}:/home/node/.local/share/atuin"
    -v "${BOXA_VOL_DOCKER}:/home/node/.local/share/docker"
    # Forge-gate environment variables take precedence over these config files
    # (gh semantics).
    -v "${BOXA_VOL_GH}:/home/node/.config/gh"
    -v "${BOXA_VOL_GLAB}:/home/node/.config/glab-cli"
    # Container-owned Job state (ADR 0037 "State and retention"): records,
    # key reservations and logs of this Project's Jobs, at the XDG state path
    # `boxa-job` derives. Per-Project so a Job key means one thing, and so it
    # is removed with the Project by `boxa remove` / `boxa stop --clean`.
    -v "${BOXA_VOL_JOBS}:/home/node/.local/state/boxa/jobs"
    # Shared volumes
    -v boxa-nvim-data:/home/node/.local/share/nvim
    -v boxa-npm-global:/usr/local/share/npm-global
    # Verified immutable Codex runtime copies Jobs run from (ADR 0037 "Codex
    # runtime"). Shared across Containers: one copy+probe per new version for
    # the whole host. Nothing is downloaded or copied at start — `boxa-job`
    # fills it lazily on the first Codex job after a version change.
    -v boxa-codex-versions:/usr/local/share/boxa-codex-versions
    -v boxa-cursor-server:/home/node/.cursor-server
    -v boxa-vscode-server:/home/node/.vscode-server
    -e CLAUDE_CONFIG_DIR=/home/node/.claude
    -e "BOXA_PROJECT_NAME=$BOXA_PROJECT_NAME"
    -e DOCKERD_ROOTLESS_ROOTLESSKIT_DISABLE_HOST_LOOPBACK=false
)

if [ "$MODE" = t3-start ]; then
    DOCKER_ARGS+=(
        -v "$T3_RUNTIME:/opt/t3:ro"
        -v "$BOXA_VOL_T3:/home/node/.t3"
    )
fi

_boxa::append_mkcert_ca_args

# Git config from host (staging path — copied to /etc/gitconfig by entrypoint
# so VS Code/Cursor can write credential helpers without "Device busy" error)
[ -f "$HOME/.gitconfig" ] && DOCKER_ARGS+=(-v "$HOME/.gitconfig:/home/node/.gitconfig-host:ro")

# Global gitignore from host
GIT_GLOBAL_IGNORE="$HOME/.config/git/ignore"
[ -f "$GIT_GLOBAL_IGNORE" ] && DOCKER_ARGS+=(-v "$GIT_GLOBAL_IGNORE:/home/node/.config/git/ignore:ro")

# Host ~/.claude directory (RW bind mount; full sharing — see docs/adr/0002)
mkdir -p "$HOME/.claude"
DOCKER_ARGS+=(-v "$HOME/.claude:/home/node/.claude")

# Host ~/.agents directory (RO; targets of ~/.claude/skills symlinks)
[ -d "$HOME/.agents" ] && DOCKER_ARGS+=(-v "$HOME/.agents:/home/node/.agents:ro")

# Older images already register this exact hook but still embed its prose.
# Supply only the trusted reader for newly created Containers using those
# images. The changing text itself always travels via the directory above.
if [ "$(docker image inspect -f '{{index .Config.Labels "io.boxa.agent-context"}}' "$IMAGE" 2>/dev/null || true)" != "shared-v1" ]; then
    reader="$BOXA_DIR/scripts/hooks/boxa-identity-context.sh"
    if [ ! -e "$reader" ] && [ ! -L "$reader" ]; then
        echo "Boxa SessionStart reader missing. Keeping the legacy image's built-in instructions." >&2
    elif [ ! -f "$reader" ] || [ ! -x "$reader" ] || [ "$(readlink -f "$reader")" != "$reader" ]; then
        echo "Cannot verify the Boxa SessionStart reader: $reader" >&2
        exit 1
    else
        DOCKER_ARGS+=(-v "$reader:/usr/local/bin/boxa-identity-context.sh:ro")
    fi
fi

# Claude binaries. On Linux/WSL2 the host and container share the same OS/arch,
# so we bind-mount the host-installed Claude Code (RO) and every container
# tracks the host's version live; falls back to the image-baked version if the
# host has no Claude installed. On macOS the host binary is a Mach-O build that
# would shadow the container's Linux ELF and break every `claude` invocation
# with "exec format error", so instead we mount a shared named volume
# (boxa-mac-claude-bin) — a fresh volume auto-populates from the image-baked
# Linux binary, and `claude update` run inside any container updates it for all
# (same shared-volume pattern as boxa-npm-global).
if [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ]; then
    DOCKER_ARGS+=(-v boxa-mac-claude-bin:/home/node/.local/share/claude)
else
    [ -d "$HOME/.local/share/claude" ] && DOCKER_ARGS+=(-v "$HOME/.local/share/claude:/home/node/.local/share/claude:ro")
fi

# Inner rootless Docker (DinD) storage-driver selection.
# On a native Linux host the rootless daemon auto-selects overlay2 (the host
# kernel exposes unprivileged overlay), which is fast — leave it alone. On a
# macOS host the container runs inside Docker Desktop's LinuxKit VM, whose
# kernel does NOT expose unprivileged overlay to the rootless daemon, so it
# falls back to fuse-overlayfs. In that nested VM + rootless configuration
# fuse-overlayfs produces a filesystem runc cannot exec binaries from (kernel
# returns EINVAL), breaking every inner `docker run`/`docker build`. Pin vfs
# there: slower and disk-heavier (no CoW layer dedup) but the only driver that
# works. BOXA_DIND_STORAGE_DRIVER overrides on any host — set it to overlay2 if
# a future Docker Desktop kernel gains unprivileged-overlay support, or to try
# another driver — and it is passed through verbatim to start-rootless-docker.
if [ -n "${BOXA_DIND_STORAGE_DRIVER:-}" ]; then
    DOCKER_ARGS+=(-e "BOXA_DIND_STORAGE_DRIVER=$BOXA_DIND_STORAGE_DRIVER")
elif [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ]; then
    DOCKER_ARGS+=(-e "BOXA_DIND_STORAGE_DRIVER=vfs")
fi

# Host ~/.codex directory (RW; Codex CLI auth + config shared with host)
mkdir -p "$HOME/.codex"
DOCKER_ARGS+=(-v "$HOME/.codex:/home/node/.codex")

# Host @openai/codex package as a Codex runtime SOURCE for Jobs (ADR 0037).
# Interactive `codex` in the Container keeps running from the mutable
# boxa-npm-global volume; Codex jobs run only from a verified immutable copy
# that `boxa-job` takes from the newest version it can find locally. On
# Linux/WSL2 host and Container share OS/arch, so the host's package (usually
# under nvm) is such a source — bind-mounted READ-ONLY, and a host
# `npm install -g @openai/codex` therefore reaches Jobs without an in-box
# install. On macOS the host package carries a Mach-O binary that cannot run
# in a Linux Container (same reasoning as the Claude binary above), so the
# mount is skipped and the npm volume remains the only source. Resolved from
# the host `codex` executable: bin/codex.js → package dir two levels up.
if [ "$(uname -s 2>/dev/null || echo Unknown)" != "Darwin" ]; then
    host_codex_exe="$(command -v codex 2>/dev/null || true)"
    if [ -n "$host_codex_exe" ]; then
        host_codex_entry="$(readlink -f "$host_codex_exe" 2>/dev/null || true)"
        if [ -n "$host_codex_entry" ]; then
            host_codex_pkg="$(cd "$(dirname "$host_codex_entry")/.." 2>/dev/null && pwd)" || host_codex_pkg=""
        else
            host_codex_pkg=""
        fi
        if [ -n "$host_codex_pkg" ] && [ -f "$host_codex_pkg/package.json" ]; then
            DOCKER_ARGS+=(-v "$host_codex_pkg:/run/boxa-codex-host-pkg:ro")
        fi
    fi
fi

# Host MCP store (ADR 0014, issue 16): the canonical boxa MCP profile +
# scoped secret stores live in ~/.config/boxa/mcp. They reach the Container
# read-only under a ROOT/boxa-mcp-gated parent chain (NOT a node-readable
# path): the entrypoint root phase chowns the parent chain to boxa-mcp 0700 so
# node cannot traverse it, the broker reads the (secret-free) profile live from
# this mount, and the root phase stages the in-scope 0600 secret files out of it
# into a boxa-mcp-private 0400 store. A plain node-readable mount would expose
# the secrets to the agent (host 0600 -> node UID), so it MUST stay gated.
# Mounted UNCONDITIONALLY: the host store is created up front (below) so the
# bind-mount is always present. Without it, importing an MCP server into a
# RUNNING Container (boxa mcp import/add creates the host store after start)
# would leave the broker with an empty in-container mount and no way to see the
# new profile until a restart — violating ADR 0014's guarantee that enable/
# disable/add take effect next session with no restart. The store is a live
# read-only mount, so a profile written on the host after start is visible to the
# broker immediately. The host dir is created as the invoking user (matching the
# other ~/.config/boxa dirs above), so no root-owned path appears; the
# entrypoint root phase gates the in-container mount to boxa-mcp 0700 regardless.
BOXA_MCP_HOST_STORE="$HOME/.config/boxa/mcp"
mkdir -p "$BOXA_MCP_HOST_STORE"
# Agent-trusted authorization snapshot: a dedicated SECRET-FREE subdirectory
# mounted separately read-only at a fixed node-readable Container path. The
# directory (not one file) is mounted so host atomic os.replace updates remain
# visible to running Containers. Secret stores are siblings outside this mount.
BOXA_MCP_RUNTIME_STORE="$BOXA_MCP_HOST_STORE/runtime"
mkdir -p "$BOXA_MCP_RUNTIME_STORE"
chmod 0755 "$BOXA_MCP_RUNTIME_STORE"
# Normalize EXISTING store perms to broker-readable BEFORE the mount (host-side).
# save_profile()/ensure_store_dir() only fix NEWLY written profiles; a store dir
# or profile created by an older version (0700/0600) or under a restrictive host
# umask (e.g. 077) would still be untraversable/unreadable by the broker, which
# runs as boxa-mcp (a different UID). The profile is NON-SECRET (ADR 0014:
# world-readable, the broker must read it), so loosening its host metadata is
# intentional. Secret files (*.secrets.json) MUST stay 0600 and are explicitly
# excluded from the file pass. Idempotent and safe when nothing exists yet.
chmod o+rx "$BOXA_MCP_HOST_STORE" 2>/dev/null \
    || echo "WARN: could not make $BOXA_MCP_HOST_STORE broker-traversable; imported MCP servers may be unreadable in the container" >&2
if [ -d "$BOXA_MCP_HOST_STORE/projects" ]; then
    chmod o+rx "$BOXA_MCP_HOST_STORE/projects" 2>/dev/null \
        || echo "WARN: could not make $BOXA_MCP_HOST_STORE/projects broker-traversable; imported project MCP servers may be unreadable in the container" >&2
fi
# Non-secret profile files -> o+r. Match profile.json and projects/*.json but
# NEVER *.secrets.json (those carry credentials and stay 0600). find prunes the
# secret files explicitly so the glob does not loosen them.
while IFS= read -r -d '' mcp_profile_file; do
    chmod o+r "$mcp_profile_file" 2>/dev/null \
        || echo "WARN: could not make $mcp_profile_file broker-readable; that imported MCP server may be unreadable in the container" >&2
done < <(find "$BOXA_MCP_HOST_STORE" -maxdepth 2 -type f \
    \( -name 'profile.json' -o \( -path "$BOXA_MCP_HOST_STORE/projects/*.json" -a ! -name '*.secrets.json' \) \) \
    -print0 2>/dev/null)
DOCKER_ARGS+=(-v "$BOXA_MCP_HOST_STORE:/run/boxa-mcp/host/boxa/mcp:ro")
DOCKER_ARGS+=(-v "$BOXA_MCP_RUNTIME_STORE:/run/boxa-mcp-runtime:ro")

# SSH config: --ssh-config uses full host config, otherwise boxa-specific config
BOXA_SSH_CONFIG="$HOME/.config/boxa/ssh_config"
if [ "$SSH_CONFIG_MOUNT" = true ]; then
    [ -f "$HOME/.ssh/config" ] && DOCKER_ARGS+=(-v "$HOME/.ssh/config:/home/node/.ssh/config:ro")
    [ -f "$HOME/.ssh/known_hosts" ] && DOCKER_ARGS+=(-v "$HOME/.ssh/known_hosts:/home/node/.ssh/known_hosts:ro")
elif [ -f "$BOXA_SSH_CONFIG" ]; then
    DOCKER_ARGS+=(-v "$BOXA_SSH_CONFIG:/home/node/.ssh/config:ro")
fi

# SSH agent forwarding: the gate controls only the signing socket. The Boxa
# SSH config mount above remains independent.
_boxa::forge_apply_default_persona_to_project "$PROJECT_PATH" || exit 1
_boxa::resolve_ssh_gate "$PROJECT_PATH"
ssh_persona="$(_boxa::ssh_project_persona "$PROJECT_PATH")"
ssh_legacy_mode="$_BOXA_SSH_LEGACY_MODE"
if [ "$_BOXA_SSH_GATE" = on ]; then
    ssh_agent_status=2
    ssh_reapply_failed=false
    ssh_reapply_stop_failed=false
    ssh_key_list=""
    # ssh_legacy_asked: ask_start_questions let the person choose the keys.
    if [ "${ssh_legacy_asked:-}" = failed ]; then
        # The choice can have left an ssh-agent that is gone by now.
        [ "${SSH_AUTH_SOCK:-}" != "$(_boxa::ssh_project_agent_socket_path "$PROJECT_PATH")" ] \
            || _boxa::ssh_resolve_project_agent "$PROJECT_PATH" || true
    elif [ "$ssh_legacy_mode" = user ] && [ -z "${ssh_legacy_asked:-}" ]; then
        # Without a terminal it only says how to choose them.
        _boxa::ssh_apply_legacy_keys "$PROJECT_PATH" user < /dev/null || true
    elif [ -n "$ssh_legacy_mode" ] && [ -z "${ssh_legacy_asked:-}" ]; then
        _boxa::ssh_apply_legacy_keys "$PROJECT_PATH" "$ssh_legacy_mode" || true
    else
        if _boxa::ssh_ensure_project_agent "$PROJECT_PATH" \
                && [ -n "$_BOXA_SSH_PROJECT_AGENT_STARTED" ]; then
            ssh_reapply_status=0
            _boxa::ssh_reapply_registry_keys "$PROJECT_PATH" \
                || ssh_reapply_status=$?
            if [ "$ssh_reapply_status" -ne 0 ] \
                    && [ "$ssh_reapply_status" -ne 2 ]; then
                ssh_reapply_failed=true
                if _boxa::ssh_stop_project_agent "$PROJECT_PATH"; then
                    unset SSH_AUTH_SOCK SSH_AGENT_PID
                    SSH_WARNING="WARNING: Could not restore the Project SSH key bundle; the per-project ssh-agent was stopped so the next boxa start will retry"
                else
                    ssh_reapply_stop_failed=true
                    SSH_WARNING="WARNING: Could not restore the Project SSH key bundle; the per-project ssh-agent could not be stopped and is left in a partial, unreliable state. Stop it manually, then re-run 'boxa start'"
                fi
            fi
        fi
    fi
    if [ -n "${SSH_AUTH_SOCK:-}" ] && [ -S "$SSH_AUTH_SOCK" ]; then
        if ssh_key_list="$(ssh-add -l 2>/dev/null)"; then
            ssh_agent_status=0
        else
            ssh_agent_status=$?
        fi
    fi

    if [ "$ssh_agent_status" -le 1 ]; then
        DOCKER_ARGS+=(
            -v "$(_boxa::ssh_project_agent_socket_dir "$PROJECT_PATH"):/tmp/boxa-agent"
            -e SSH_AUTH_SOCK=/tmp/boxa-agent/agent.sock
        )
    else
        if [ -z "$SSH_WARNING" ]; then
            SSH_WARNING="WARNING: Per-project ssh-agent unavailable - SSH forwarding won't work inside boxa
  Ensure the per-project ssh-agent is running, then restart boxa"
        fi
    fi

    if [ "$ssh_reapply_stop_failed" = true ]; then
        SSH_STATUS="SSH: gate on; per-project ssh-agent key restore failed; ssh-agent could not be stopped"
    elif [ "$ssh_agent_status" -eq 0 ]; then
        ssh_key_fingerprints="$(printf '%s\n' "$ssh_key_list" \
            | awk 'NF { values = values (values == "" ? "" : ", ") $2 } END { print values }')"
        SSH_STATUS="SSH: gate on; per-project ssh-agent running (persona '$ssh_persona' keys: $ssh_key_fingerprints)"
    elif [ "$ssh_agent_status" -eq 1 ]; then
        SSH_STATUS="SSH: gate on; per-project ssh-agent running (persona '$ssh_persona', no keys) — run 'boxa ssh add'"
    elif [ "$ssh_reapply_failed" = true ]; then
        SSH_STATUS="SSH: gate on; per-project ssh-agent key restore failed"
    else
        SSH_STATUS="SSH: gate on; per-project ssh-agent unavailable"
    fi
else
    SSH_STATUS="SSH: gate off (enable: boxa ssh on)"
fi

# Pass through API key
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    DOCKER_ARGS+=(-e "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY")
fi

# Forge credential delivery: the gate and per-Project persona assignment are
# resolved and the host persona store is read at every Container creation.
# Export values only into this boxa process and pass variable names to Docker,
# keeping token values out of Docker's argv.
_boxa::resolve_forge_gate "$PROJECT_PATH"
if [ "$_BOXA_FORGE_GATE" = on ]; then
    _boxa::forge_token_expiry_heads_up "$PROJECT_PATH"
    _boxa::resolve_forge_identity "$PROJECT_PATH"
    if [ -n "$_BOXA_FORGE_RESOLVED_IDENTITY_ID" ] \
            && _boxa::forge_load_committer_identity \
                "$_BOXA_FORGE_RESOLVED_IDENTITY_ID"; then
        GIT_COMMITTER_NAME="$_BOXA_FORGE_COMMITTER_NAME"
        GIT_COMMITTER_EMAIL="$_BOXA_FORGE_COMMITTER_EMAIL"
        export GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
        DOCKER_ARGS+=(-e GIT_COMMITTER_NAME -e GIT_COMMITTER_EMAIL)
    fi
    for forge in github gitlab; do
        _boxa::resolve_forge_identity "$PROJECT_PATH" "$forge"
        [ -n "$_BOXA_FORGE_RESOLVED_IDENTITY_ID" ] || continue
        _boxa::forge_load_identity "$_BOXA_FORGE_RESOLVED_IDENTITY_ID" "$forge" \
            || continue
        case "$forge" in
            github)
                GH_TOKEN="$_BOXA_FORGE_TOKEN"
                export GH_TOKEN
                DOCKER_ARGS+=(-e GH_TOKEN)
                ;;
            gitlab)
                GITLAB_TOKEN="$_BOXA_FORGE_TOKEN"
                export GITLAB_TOKEN
                DOCKER_ARGS+=(-e GITLAB_TOKEN)
                if [ -n "$_BOXA_FORGE_HOST" ]; then
                    GITLAB_HOST="$_BOXA_FORGE_HOST"
                    export GITLAB_HOST
                    DOCKER_ARGS+=(-e GITLAB_HOST)
                fi
                ;;
        esac
    done
fi

# Read Claude setup-token from config file (env var wins if already set)
CLAUDE_TOKEN_FILE="$HOME/.config/boxa/claude-token"
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && [ -f "$CLAUDE_TOKEN_FILE" ]; then
    CLAUDE_CODE_OAUTH_TOKEN="$(cat "$CLAUDE_TOKEN_FILE")"
fi
# Decide whether to inject the OAuth token, which differs by host OS:
#   macOS  — token is the PRIMARY/ALWAYS auth path. The macOS Claude app stores
#            credentials in the Keychain and DELETES ~/.claude/.credentials.json
#            on /login (anthropics/claude-code#10039), so live host↔container
#            credential sharing is impossible. ~/.claude stays a full bind mount,
#            but auth must come from the token regardless of any stray
#            .credentials.json (an accidental in-container /login or a leftover).
#   Linux/WSL2 — token is a FALLBACK only: the host's shared .credentials.json
#            wins, so inject the token solely when no host file credentials exist.
if [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
    if [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ] || [ ! -f "$HOME/.claude/.credentials.json" ]; then
        DOCKER_ARGS+=(-e "CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN")
    fi
fi
# macOS first-run hint: host login is never shared into containers there, so a
# missing token means the container fleet has no auth. Non-fatal heads-up.
if [ "$(uname -s 2>/dev/null || echo Unknown)" = "Darwin" ] \
   && [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && [ ! -f "$CLAUDE_TOKEN_FILE" ]; then
    echo -e "\033[1;33m==> macOS: host Claude login is NOT shared into containers. Run 'boxa claude-token' once to authenticate the container fleet.\033[0m" >&2
fi

# --- Hook source-file mounts (approval-gated) --------------------------------
# Discovery, approval and its questions are above the auto mode, because a start
# asks while it does not hold the lock of the Project.

hook_mounts_active=true
if hook_mounts_exposed; then
    hook_mounts_active=false
    echo "==> Hook source mounts disabled: the project mount would expose $hook_mounts_conf read-write" >&2
fi

# add_hook_source_mount <host_source> <as_resolved_path> — one read-only
# mount for an approved file. The source is the canonical host file; the
# container-side target follows the hook's own spelling: under host $HOME it
# lands at the /home/node equivalent (where the in-container hook resolves
# ~/$HOME; a hook hardcoding the host-literal home path reaches it through
# the entrypoint's per-entry $HOST_HOME→/home/node mirror — mounting at the
# literal path instead would pre-create a real $HOST_HOME/<dir> and break
# that mirror), elsewhere at the spelling itself.
declare -A hook_mount_targets=()
add_hook_source_mount() {
    local src="$1" spelled="$2" target
    case "$spelled" in
        "$HOME"/*) target="/home/node${spelled#"$HOME"}" ;;
        *)         target="$spelled" ;;
    esac
    [ -n "${hook_mount_targets[$target]+x}" ] && return 0
    hook_mount_targets[$target]=1
    DOCKER_ARGS+=(-v "$src:$target:ro")
}

mapfile -t hook_src_pairs < <(discover_hook_source_files)
if [ "$hook_mounts_active" = true ] && [ "${#hook_src_pairs[@]}" -gt 0 ]; then
    for hook_src_pair in "${hook_src_pairs[@]}"; do
        hook_src_path="${hook_src_pair%%$'\t'*}"
        hook_src_spelled="${hook_src_pair#*$'\t'}"
        read_hook_source_decision "$hook_src_path"
        case "$hook_src_decision" in
            approved) ;;
            denied) continue ;;    # never ask again
            *)
                # Non-interactive start: never mount unapproved paths, never
                # persist a denial the user did not make. A terminal start
                # asked before it took the lock.
                echo "==> Hook source mount pending approval: $hook_src_label — run boxa interactively once, or add that line to $hook_mounts_conf" >&2
                continue
                ;;
        esac
        add_hook_source_mount "$hook_src_path" "$hook_src_spelled"
    done
fi

# Manual escape hatch (ADR 0025): approved conf lines whose source
# expressions static resolution cannot reach (command substitution, …) are
# mounted too — the user wrote the line on the host, which IS the approval.
# Nonexistent paths degrade to "no mount" like everywhere else.
if [ "$hook_mounts_active" = true ] && [ -f "$hook_mounts_conf" ]; then
    while IFS= read -r hook_conf_line; do
        # shellcheck disable=SC2088  # matching a literal '~/' conf entry
        case "$hook_conf_line" in
            '~/'*) hook_conf_path="$HOME${hook_conf_line#\~}" ;;
            /*)    hook_conf_path="$hook_conf_line" ;;
            *)     continue ;;    # header comments, denials, blanks
        esac
        [ -f "$hook_conf_path" ] || continue
        # Only canonical paths mount: a symlink at (or under) the entry
        # could be repointed at a host secret without a new approval. If
        # $HOME itself contains symlinks, write the canonical path.
        [ "$(realpath "$hook_conf_path" 2>/dev/null)" = "$hook_conf_path" ] || continue
        add_hook_source_mount "$hook_conf_path" "$hook_conf_path"
    done < "$hook_mounts_conf"
fi

# Chezmoi dotfiles repo. Precedence:
#   1. An explicit CHEZMOI_REPO in the environment always wins.
#   2. Otherwise the choice persisted by install.sh's 3-way dotfiles prompt
#      (~/.config/boxa/dotfiles.conf) is honoured — including an empty value,
#      which means the user picked "None — pure bash" and chezmoi is skipped.
#   3. With neither present, fall back to the brand default (BRAND_DOTFILES_REPO,
#      normally the "bundled" sentinel → setup-chezmoi.sh applies the bundled
#      starter locally; a URL takes the remote path; empty skips dotfiles).
# The persisted file is sourced (it sets CHEZMOI_REPO), so the `${X+set}`
# guard distinguishes "unset" from "deliberately empty".
if [ -z "${CHEZMOI_REPO+set}" ]; then
    DOTFILES_CONF="$HOME/.config/$CLI_NAME/dotfiles.conf"
    if [ -f "$DOTFILES_CONF" ]; then
        # shellcheck source=/dev/null  # user config written by install.sh
        source "$DOTFILES_CONF"
    fi
    CHEZMOI_REPO="${CHEZMOI_REPO-$BRAND_DOTFILES_REPO}"
fi
if [ -n "$CHEZMOI_REPO" ]; then
    DOCKER_ARGS+=(-e "CHEZMOI_REPO=$CHEZMOI_REPO")
fi

# Host home directory for WezTerm OSC 7 safe fallback CWD
DOCKER_ARGS+=(-e "HOST_HOME=$HOME")

# Shared firewall configuration (host → all Containers, read-only). The host
# directory was created and populated strictly from SHARED_CONFIG_FILES by
# prepare_shared_config; mount only that dedicated security boundary.
DOCKER_ARGS+=(-v "$SHARED_CONFIG_HOST_DIR:$SHARED_CONFIG_CONTAINER_DIR:ro")

# Harvest log directory for `boxa allow-for` (ADR 0009). Provisioned
# root:root 0755 by install.sh / `boxa update` self-heal. Mounted RW so
# the in-container root daemon can write reports; the node user (host UID
# 1000) can read but cannot delete or overwrite — that's the tamper-proof
# half of the audit invariant. Missing host dir → degrade silently here;
# `boxa allow-for` will refuse with a clear error when invoked.
if [ -d /var/log/boxa/allow-for ]; then
    DOCKER_ARGS+=(-v /var/log/boxa/allow-for:/var/log/boxa/allow-for)
fi

# Clipboard images shared directory (host → container, same ~/.clipboard-images path)
CLIPBOARD_DIR="$HOME/.clipboard-images"
mkdir -p "$CLIPBOARD_DIR"
DOCKER_ARGS+=(-v "$CLIPBOARD_DIR:/home/node/.clipboard-images")

# Mount workspace at the host's absolute path. The entrypoint creates
# $HOST_HOME as a real directory mirroring /home/node, so binding under it
# produces a real subdir whose canonical path (getcwd(2)) matches the host
# path — which is what plugin/session parity hinges on (see docs/adr/0004).
DOCKER_ARGS+=(-v "$PROJECT_PATH:$PROJECT_PATH")
DOCKER_ARGS+=(-e "BOXA_PROJECT_HOST_PATH=$PROJECT_PATH")
# Protection mounts (ADR 0040): the Git layout, the review outbox and the pin
# marker for a protected Project; nothing otherwise.
protection::append_docker_args

# --- Start detached container ------------------------------------------------

# Check that image exists locally
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "Image $IMAGE not found. Build it with: boxa build" >&2
    exit 1
fi

# Print warnings just before starting container (so they're visible)
if [ -n "$SSH_WARNING" ]; then
    echo "$SSH_WARNING"
fi
echo "$SSH_STATUS"

# Auto-cleanup obsolete boxa-claude-bin volume (claude binaries now bind-mounted
# from host ~/.local/share/claude). Safe: docker refuses removal if any container
# still references it, in which case we leave it for the next run.
if docker volume inspect "boxa-claude-bin" >/dev/null 2>&1; then
    if docker volume rm "boxa-claude-bin" >/dev/null 2>&1; then
        echo "Removed obsolete 'boxa-claude-bin' volume (claude now bind-mounted from host)"
    fi
fi

# Auto-cleanup obsolete boxa-codex-bin volume (Codex CLI moved to
# boxa-npm-global). Safe: docker refuses removal if any container still
# references it, in which case we leave it for the next run.
if docker volume inspect "boxa-codex-bin" >/dev/null 2>&1; then
    if docker volume rm "boxa-codex-bin" >/dev/null 2>&1; then
        echo "Removed obsolete 'boxa-codex-bin' volume (Codex now lives in boxa-npm-global)"
    fi
fi

# macOS: advance the shared Claude binary volume to the image-baked version
# before the mount is made (see refresh_mac_claude_bin_volume). No-op elsewhere.
refresh_mac_claude_bin_volume

if [ "$MODE" = t3-start ]; then
    prepare_t3_history "$START_REPLACES" || exit 1
fi

echo "Mounting project: $PROJECT_PATH ($CONTAINER_NAME)"
echo "Starting boxa..."

# Start container in background
docker run -d --name "$CONTAINER_NAME" --stop-timeout 45 "${DOCKER_ARGS[@]}" "$IMAGE" boxa-entrypoint.sh

# Confirm the container actually came up before reporting success. The root
# entrypoint (firewall verification included) runs detached; if it aborts the
# container exits and the ERROR is buried in `docker logs`. Surface it here and
# stop, instead of printing routes as if all is well and then hitting a cryptic
# "container is not running" on the exec below.
if ! wait_for_boxa_ready "$CONTAINER_NAME"; then
    exit 1
fi
protection::after_start "$CONTAINER_NAME" "$PROJECT_PATH" || exit 1

_boxa::record_project "$PROJECT_PATH" "$PROJECT_NAME"

# Apply default port routes
apply_port_routes "$CONTAINER_NAME"

# Show URL info
ports_file="$HOME/.config/boxa/default-ports.conf"
if [ -f "$ports_file" ] && [ -s "$ports_file" ]; then
    echo "Port routes:"
    scheme="$(boxa::url_scheme)"
    while read -r port _rest; do
        port="${port%%#*}"
        [ -z "$port" ] && continue
        echo "  ${scheme}://$(boxa::route_host_display "$PROJECT_NAME" "$port") → ${CONTAINER_NAME}:${port}"
    done < "$ports_file"
else
    echo "  Set port: boxa port <port>"
fi

# Root-context setup (firewall, gitconfig, host-home symlink, IDE server
# ownership) is handled by the entrypoint on every container start.
# 75 from setup-claude.sh: see restart_exited_container.
docker exec -u node "$CONTAINER_NAME" bash -c \
    '/usr/local/bin/start-rootless-docker.sh && /usr/local/bin/setup-chezmoi.sh && { /usr/local/bin/setup-claude.sh || [ "$?" -eq 75 ]; }'
reevaluate_pending_mcp "$PROJECT_PATH"

warn_if_dns_broken "$CONTAINER_NAME"

start_boxa_connections "$CONTAINER_NAME"
release_start_lock

# Attach first interactive session
if [ "$MODE" = t3-start ]; then exit 0; fi
set_tab_title "$PROJECT_NAME"
exec docker exec -it -u node -w "$PROJECT_PATH" "$CONTAINER_NAME" zsh
