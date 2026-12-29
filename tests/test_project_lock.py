"""A start of a Project and a deletion of its data exclude each other.

The whole CLI runs against a stand-in `docker` that stops at a chosen call and
goes on when the test says so. No test waits for a time to pass.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from boxa_pty_support import CLI, BoxaPtyTestCase  # noqa: E402

SUFFIXES = ("history", "docker", "gh", "glab", "jobs", "t3")
LABEL = "io.boxa.t3.project"
TIMEOUT = 25

# Containers are the files containers/NAME with "ID START STATE" and the volumes
# in the lines after it. Volumes are the files volumes/NAME with their label.
# `barrier` holds a pattern: the first call that matches it says so in the FIFO
# `reached` and waits for a line in the FIFO `go`. With `barrier-after` it does so
# when its answer is ready, and gives that answer when it goes on. `probe` holds an
# exit status: the next question whether `boxa-app` runs ends with it and no answer.
# `list-fails` makes the next list of the running Containers of Projects an error.
# `limits` is what Docker says about the Memory limits of every Container.
DOCKER = r"""#!/bin/bash
S="$LOCK_STATE"
call="$*"
if { read -r pattern < "$S/barrier-after"; } 2>/dev/null && [[ "$call" =~ $pattern ]] \
        && mv "$S/barrier-after" "$S/barrier.used" 2>/dev/null; then
    answer="$(bash "$0" "$@")"
    rc=$?
    echo "$pattern" > "$S/reached"
    read -r _ < "$S/go"
    printf '%s\n' "$answer"
    exit "$rc"
fi
printf '%s\n' "${call//$'\n'/ }" >> "$BOXA_PTY_DOCKER_LOG"
if { read -r pattern < "$S/barrier"; } 2>/dev/null && [[ "$call" =~ $pattern ]] \
        && mv "$S/barrier" "$S/barrier.used" 2>/dev/null; then
    echo "$pattern" > "$S/reached"
    read -r _ < "$S/go"
fi
if [ "$call" = 'ps --filter name=^boxa-app$ --format {{.ID}}' ] \
        && mv "$S/probe" "$S/probe.used" 2>/dev/null; then
    exit "$(cat "$S/probe.used")"
fi
if [ "$call" = 'ps --filter name=^boxa- --format {{.Names}}' ] && rm "$S/list-fails" 2>/dev/null; then
    exit 1
fi
find_target() {
    local file arg
    name='' id='' started='' state=''
    for arg in "$@"; do
        for file in "$S"/containers/*; do
            [ -f "$file" ] || continue
            read -r id started state < "$file"
            if [ "$arg" = "${file##*/}" ] || [ "$arg" = "$id" ]; then
                name="${file##*/}"
                return 0
            fi
        done
    done
    id='' started='' state=''
    return 1
}
set_state() { sed -i "1s/.*/$id $2 $1/" "$S/containers/$name"; }
new_id() { printf '%064d' "1$(date +%N)$RANDOM"; }
case "$1" in
    ps)
        shift
        all='' format='{{.ID}}' only='' pattern=.
        while [ "$#" -gt 0 ]; do
            case "$1" in
                -a|-aq) all=1 ;;
                --format) format="$2"; shift ;;
                --filter)
                    case "$2" in
                        name=*) pattern="${2#name=}" ;;
                        id=*) only="${2#id=}" ;;
                        status=*) wanted="${2#status=}" ;;
                    esac
                    shift ;;
            esac
            shift
        done
        for file in "$S"/containers/*; do
            [ -f "$file" ] || continue
            name="${file##*/}"
            read -r id _ state < "$file"
            [[ "$name" =~ $pattern ]] || continue
            [ -z "$only" ] || [ "$only" = "$id" ] || continue
            [ -z "${wanted:-}" ] || [ "$wanted" = "$state" ] || continue
            [ -n "$all" ] || [ "$state" = running ] || continue
            row="${format//'{{.Names}}'/$name}"
            printf '%b\n' "${row//'{{.ID}}'/$id}"
        done ;;
    inspect)
        find_target "${@: -1}" || { echo "Error: No such object" >&2; exit 1; }
        case "$call" in
            *StartedAt*StopTimeout*) echo "$id /$name $started $state 45" ;;
            *.Id*StartedAt*) echo "$id $started" ;;
            *State.Status*) echo "$state" ;;
            *.Id*Config.Env*HostConfig.Binds*)
                [ ! -f "$S/path-check-fails" ] || exit 1
                echo "$id"
                [ ! -s "$S/paths/$name" ] || echo "env BOXA_PROJECT_HOST_PATH=$(cat "$S/paths/$name")"
                [ ! -f "$S/binds" ] || sed 's/^/bind /' "$S/binds" ;;
            *Config.Env*) echo "BOXA_PROJECT_HOST_PATH=$(cat "$S/paths/$name" 2>/dev/null)" ;;
            *HostConfig.MemorySwap*) [ ! -f "$S/limits" ] || cat "$S/limits" ;;
            *.Mounts*Destination*) cat "$S/mounts" ;;
        esac ;;
    start)
        [ ! -f "$S/start-fails" ] || { rm "$S/start-fails"; exit 1; }
        find_target "$2" || exit 1
        set_state running "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"
        echo "$2" ;;
    run)
        volumes=()
        while [ "$#" -gt 0 ]; do
            case "$1" in
                --name) name="$2"; shift ;;
                -v) [[ "$2" == /* ]] || volumes+=("${2%%:*}"); shift ;;
                -e) [[ "$2" != BOXA_PROJECT_HOST_PATH=* ]] || path="${2#*=}"; shift ;;
            esac
            shift
        done
        if [ -e "$S/containers/$name" ]; then
            echo "docker: Error response from daemon: Conflict. The container name \"/$name\" is already in use." >&2
            exit 125
        fi
        for volume in "${volumes[@]}"; do
            [ -e "$S/volumes/$volume" ] || : > "$S/volumes/$volume"
        done
        { echo "$(new_id) $(date -u +%Y-%m-%dT%H:%M:%S.%NZ) running"; printf '%s\n' "${volumes[@]}"; } \
            > "$S/containers/$name"
        printf '%s' "$path" > "$S/paths/$name"
        echo created ;;
    stop) find_target "${@: -1}" && set_state exited "$started" ;;
    rm)
        find_target "${@: -1}" || { echo "Error response from daemon: No such container" >&2; exit 1; }
        [ "$state" != running ] || { echo "container is running" >&2; exit 1; }
        rm "$S/containers/$name" ;;
    exec)
        case "$call" in
            "exec -it"*)
                echo "SHELL"
                ls "$HOME"/.local/state/boxa/project-locks/*/ 2>/dev/null | grep -E '^[0-9]+$' > "$S/locks-at-shell"
                exit 0 ;;
            *"stat -c %U /proc/1"*) echo node ;;
            *" boxa-stop "*)
                while [ "$1" != boxa-stop ]; do shift; done
                case "$3" in
                    probe) result=grace-0 ;;
                    helper) result=present ;;
                    cleanup) result=0 ;;
                esac
                printf '\nboxa-stop-ack %s %s %s end\n' "$2" "$3" "$result" >&2 ;;
        esac ;;
    volume)
        case "$2" in
            ls) ls "$S/volumes" ;;
            inspect)
                [ -e "$S/volumes/${@: -1}" ] || { echo "Error: no such volume" >&2; exit 1; }
                [[ "$call" != *.Labels* ]] || cat "$S/volumes/${@: -1}" ;;
            create) [ -e "$S/volumes/$5" ] || printf '%s\n' "${4#*=}" > "$S/volumes/$5" ;;
            rm)
                if grep -qxF -- "$3" "$S"/containers/* 2>/dev/null; then
                    echo "Error response from daemon: remove $3: volume is in use" >&2
                    exit 1
                fi
                rm "$S/volumes/$3" 2>/dev/null ;;
        esac ;;
    image) echo shared-v1 ;;
esac
"""

# The first deletion of the route of `app` waits like the `docker` above.
RM = r"""#!/bin/bash
if [[ "$*" == *boxa-app-3000.yml* ]] && /bin/mv "$LOCK_STATE/hold-rm" "$LOCK_STATE/hold-rm.used" 2>/dev/null; then
    echo rm > "$LOCK_STATE/reached"
    read -r _ < "$LOCK_STATE/go"
fi
exec /bin/rm "$@"
"""

CHANGES = re.compile(
    r"(run|start|stop|rm|create|update|kill|restart|cp|exec|volume (rm|create)|network create) "
)


class ProjectLockTest(BoxaPtyTestCase):
    docker = DOCKER

    def setUp(self) -> None:
        super().setUp()
        self.config = os.path.join(self.home, ".config", "boxa")
        self.dynamic = os.path.join(self.config, "traefik", "dynamic")
        self.certs = os.path.join(self.config, "certs")
        self.state = os.path.join(self.home, "engine")
        for path in (self.dynamic, self.certs):
            os.makedirs(path)
        for name in ("containers", "volumes", "paths"):
            os.makedirs(os.path.join(self.state, name))
        for name in ("reached", "go"):
            os.mkfifo(os.path.join(self.state, name))
        # Both ends open, so that no side waits for the other to open it.
        self.reached = os.open(os.path.join(self.state, "reached"), os.O_RDWR)
        self.go = os.open(os.path.join(self.state, "go"), os.O_RDWR)
        self.addCleanup(os.close, self.reached)
        self.addCleanup(os.close, self.go)
        self.env.update(LOCK_STATE=self.state, LC_ALL="C.UTF-8")
        self._write(os.path.join(self.config, "dns.conf"),
                    "active_domain=127.0.0.1.sslip.io\nexternal_provider=sslip.io\npreferred=external\n")
        self._write(os.path.join(self.config, "default-ports.conf"), "3000\n")
        self._write(os.path.join(self.config, "dotfiles.conf"), "CHEZMOI_REPO=\n")
        self._write(os.path.join(self.state, "mounts"), "/etc/boxa-shared/config\n")
        self._container("boxa_traefik")
        self._clear_calls()
        self.running: list[subprocess.Popen[str]] = []
        self.addCleanup(self._end_all)

    # --- Start first ----------------------------------------------------------

    def test_a_deletion_is_refused_while_a_start_goes_on(self) -> None:
        project = self._project("app")
        for name, barrier in (
            ("before the first change", r"^network inspect devproxy"),
            ("creation", r"^run -d --name boxa-app "),
            ("setup", r"^exec -u node boxa-app bash -c "),
        ):
            with self.subTest(name):
                self._data("app", project)
                start = self._held(barrier, [project])
                for args in (["stop", "app", "--clean"], ["remove", "app"], ["remove", project]):
                    if name != "setup" and args[0] == "stop":
                        continue    # No Container yet, covered below.
                    code, output = self._refused(args)
                    self.assertEqual(code, 1, output)
                    self.assertIn("another boxa command is starting the Project app right now", output)
                    self.assertIn(f"run again: boxa {' '.join(args)}\n", output)
                self._go_on(start)
                self._assert_complete("app", project)
                self._forget("app")

    def test_a_deletion_is_refused_while_an_ended_container_is_restarted(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        start = self._held(r"^start boxa-app", [project])
        for args in (["stop", "app", "--clean"], ["remove", "app"]):
            code, output = self._refused(args)
            self.assertEqual(code, 1, output)
            self.assertIn("Nothing was " + ("stopped or " if args[0] == "stop" else "") + "deleted.", output)
        self._go_on(start)
        self._assert_complete("app", project)

    def test_a_deletion_is_refused_while_a_replacement_is_created(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        self._write(os.path.join(self.state, "start-fails"), "")
        start = self._held(r"^run -d --name boxa-app ", [project])
        self.assertFalse(os.path.exists(os.path.join(self.state, "containers", "boxa-app")))
        self.assertEqual(self._refused(["remove", "app"])[0], 1)
        self._go_on(start)
        self._assert_complete("app", project)

    # --- Deletion first ---------------------------------------------------------

    def test_a_start_is_refused_while_clean_goes_on(self) -> None:
        project = self._project("app")
        for barrier in (r"^exec .* boxa-stop .* cleanup ", r"^volume rm boxa-app-docker",
                        r"^volume rm boxa-app-t3"):
            with self.subTest(barrier):
                self._data("app", project)
                self._container("boxa-app", "running", project)
                stop = self._held(barrier, ["stop", "app", "--clean"])
                if "volume" in barrier:
                    code, output = self._refused([project])
                    self.assertEqual(code, 1, output)
                    self.assertIn("is stopping the Project app and deleting its data right now", output)
                    self.assertIn(f"Nothing was started.\n  When it has finished, run again: boxa {project}\n", output)
                code, output = self._refused(["remove", "app"])
                self.assertEqual(code, 1, output)
                self.assertIn("Stopped + data removed:boxa-app", self._go_on(stop))
                self._assert_deleted("app")
                # The manual repeat gets everything.
                self.assertIn("SHELL", self._run([project])[1])
                self._assert_complete("app", project)
                self._forget("app")

    def test_a_container_that_clean_shuts_down_is_not_entered(self) -> None:
        # The Inner services go first, the Container itself still runs.
        app, other = self._project("app"), self._project("other")
        for name, path in (("app", app), ("other", other)):
            self._data(name, path)
            self._container(f"boxa-{name}", "running", path)
        stop = self._held(r"^exec .* boxa-stop .* cleanup ", ["stop", "app", "--clean"])
        self.assertTrue(self._read("containers/boxa-app").split("\n")[0].endswith(" running"))
        locks, volumes = self._lock_entries("app"), self._names("volumes")
        self.assertEqual(sorted(locks), ["1", "generation"])
        for args, code, retry in (
            ([app], 1, f"boxa {app}"),
            (["app"], 1, "boxa app"),
            (["--t3-start", self._t3_runtime(), app], 75, f"boxa t3 {app}"),
        ):
            with self.subTest(args=args):
                refused, output = self._refused(args)
                self.assertEqual(refused, code, output)
                self.assertNotIn("SHELL", output)
                self.assertIn("another boxa command is stopping the Project app and deleting its data right now", output)
                self.assertIn(f"Nothing was opened.\n  When it has finished, run again: {retry}\n", output)
        with self.subTest("picked"), self._terminal(["nowhere"]) as (send, wait_for):
            wait_for("/q): ")
            calls = len(self._calls())
            send(b"1\n")
            output, code = wait_for(None)
            self.assertEqual(code, 1, output)
            self.assertIn("is stopping the Project app and deleting its data right now", output)
            self.assertEqual(self._changes(calls), [])
        with self.subTest("T3 and Lab"):
            self._assert_t3_opens(app, False)
        # The look has left no trace, and another Project is open as always.
        self.assertEqual((self._lock_entries("app"), self._names("volumes")), (locks, volumes))
        self.assertIn("SHELL", self._run([other])[1])

        self.assertIn("Stopped + data removed:boxa-app", self._go_on(stop))
        self._assert_deleted("app")
        self.assertIn("SHELL", self._run([app])[1])
        self._assert_complete("app", app)
        self._assert_t3_opens(app, True)

    def test_a_picked_container_is_refused_whatever_docker_says_about_it(self) -> None:
        app = self._project("app")
        self._data("app", app)
        self._container("boxa-app", "running", app)
        with self._terminal(["nosuch"]) as (send, wait_for):
            wait_for("/q): ")
            send(b"1\n")
            output, code = wait_for(None)
        self.assertEqual(code, 0, output)
        self.assertIn("SHELL", output)

        stop = self._held(r"^exec .* boxa-stop .* cleanup ", ["stop", "app", "--clean"])
        locks = self._lock_entries("app")
        probe = os.path.join(self.state, "probe")
        for name, status in (("an answer", None), ("an error", 1), ("an empty answer", 0)):
            with self.subTest(name), self._terminal(["nosuch"]) as (send, wait_for):
                wait_for("/q): ")
                if status is not None:
                    self._write(probe, f"{status}\n")
                calls = len(self._calls())
                send(b"1\n")
                output, code = wait_for(None)
                self.assertEqual(self._changes(calls), [], output)
                self.assertEqual(code, 1, output)
                self.assertNotIn("SHELL", output)
                self.assertIn("is stopping the Project app and deleting its data right now", output)
                self.assertIn("Nothing was opened.\n  When it has finished, run again: boxa nosuch\n", output)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(probe)
            self.assertEqual(self._lock_entries("app"), locks)
            self.assertIsNone(stop.poll())
        self.assertIn("Stopped + data removed:boxa-app", self._go_on(stop))

    def test_a_container_that_clean_shuts_down_keeps_its_memory_limit(self) -> None:
        app, other = self._project("app"), self._project("other")
        for name, path in (("app", app), ("other", other)):
            self._data(name, path)
            self._container(f"boxa-{name}", "running", path)
        app_id, other_id = self._container_id("app"), self._container_id("other")
        stop = self._held(r"^exec .* boxa-stop .* cleanup ", ["stop", "app", "--clean"])
        locks = self._lock_entries("app")
        note = ("Memory limits were not checked, another boxa command is deleting the data of the Project "
                "or its lock cannot be read, the next boxa command checks again: boxa-app\n")
        # The fake never changes its answer, so the difference is there every time.
        self._other_limits(4 << 30)
        for args in ([app], ["app"]):
            with self.subTest(args=args):
                calls = len(self._calls())
                code, output = self._run(args)
                self.assertEqual(code, 1, output)
                self.assertNotIn("SHELL", output)
                changes = self._changes(calls)
                self.assertEqual([call for call in changes if app_id in call or "boxa-app" in call], [])
                self.assertIn(self._limit_update(other_id), changes)
                self.assertNotIn(note, output)
        self._other_limits(1 << 30)
        with self.subTest("ls"):
            calls = len(self._calls())
            output = self._run(["ls"])[1]
            self.assertIn(note, output)
            self.assertEqual([call for call in self._changes(calls) if call.startswith("update ")],
                             [self._limit_update(other_id)])
        with self.subTest("stop"):
            calls = len(self._calls())
            code, output = self._run(["stop", "other"])
            self.assertEqual(code, 0, output)
            self.assertNotIn("Memory limits were not checked", output)
            self.assertEqual([call for call in self._changes(calls) if app_id in call], [])
        self.assertEqual(self._lock_entries("app"), locks)
        self.assertIsNone(stop.poll())
        self.assertIn("Stopped + data removed:boxa-app", self._go_on(stop))

    def test_a_running_container_is_entered_next_to_a_start_or_a_dead_clean(self) -> None:
        project = self._project("app")
        # The start still works in the Container and holds the lock.
        start = self._held(r"^exec -u node boxa-app bash -c ", [project])
        self.assertEqual(len(self._locks("app")), 1)
        # Its Memory limit is checked as always. Only that check takes the ID.
        self._other_limits(4 << 30)
        update = self._limit_update(self._container_id("app"))
        for args in ([project], ["app"]):
            calls = len(self._calls())
            self.assertIn("SHELL", self._run(args)[1])
            self.assertIn(update, self._calls()[calls:])
        self._go_on(start)

        killed = self._held(r"^exec .* boxa-stop .* cleanup ", ["stop", "app", "--clean"])
        self._kill_with_children(killed)
        self.assertEqual(len(self._locks("app")), 1)
        for args in ([project], ["app"]):
            calls = len(self._calls())
            self.assertIn("SHELL", self._run(args)[1])
            self.assertIn(update, self._calls()[calls:])

    def test_a_start_is_refused_while_remove_goes_on(self) -> None:
        project = self._project("app")
        for args in (["remove", "app"], ["remove", project]):
            for barrier in (r"^volume rm boxa-app-history", r"^volume rm boxa-app-t3"):
                with self.subTest(args=args, barrier=barrier):
                    self._data("app", project)
                    self._container("boxa-app", "exited", project)
                    remove = self._held(barrier, args)
                    code, output = self._refused([project])
                    self.assertEqual(code, 1, output)
                    self.assertIn("is deleting the data of the Project app right now", output)
                    self._go_on(remove)
                    self._assert_deleted("app")
                    self.assertEqual(self._registered(), [])

    def test_a_t3_start_is_refused_with_its_own_status(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        remove = self._held(r"^volume rm boxa-app-history", ["remove", "app"])
        code, output = self._refused(["--t3-start", self._t3_runtime(), project])
        self.assertEqual(code, 75, output)
        self.assertIn(f"run again: boxa t3 {project}\n", output)
        self._go_on(remove)

    # --- Two starts, other Projects ------------------------------------------------

    def test_two_starts_make_one_container(self) -> None:
        project = self._project("app")
        first = self._held(r"^run -d --name boxa-app ", [project])
        code, output = self._refused([project])
        self.assertEqual(code, 1, output)
        self.assertIn("another boxa command is starting the Project app", output)
        self._go_on(first)
        self._assert_complete("app", project)
        # A start that comes when the Container runs attaches as before.
        first = self._held(r"^exec -it ", [project])
        self.assertIn("Attaching to running container: boxa-app", self._run([project])[1])
        self._go_on(first)
        self.assertEqual(sum(call.startswith("run ") for call in self._calls()), 1)

    def test_other_projects_are_not_held_up(self) -> None:
        app, other = self._project("app"), self._project("other")
        self._data("app", app)
        self._data("other", other)
        self._container("boxa-app", "running", app)
        stop = self._held(r"^volume rm boxa-app-docker", ["stop", "app", "--clean"])
        code, output = self._run([other])
        self.assertEqual(code, 0, output)
        self._assert_complete("other", other)
        code, output = self._run(["stop", "other", "--clean"])
        self.assertEqual(code, 0, output)
        self._assert_deleted("other")
        self._go_on(stop)

    def test_the_same_data_has_the_same_lock(self) -> None:
        # The same last name in two paths, and an old name in projects.json.
        app, twin = self._project("one/my.app"), self._project("two/my_app")
        self._data("my-app", app)
        start = self._held(r"^run -d --name boxa-my-app ", [app])
        self.assertEqual(self._refused([twin])[0], 1)
        for args in (["remove", "my.app"], ["remove", "my-app"], ["remove", twin]):
            self.assertEqual(self._refused(args)[0], 1, args)
        self._go_on(start)
        self._forget("my-app")

        # `my_app` has volumes under its old name, and its path starts as my-app.
        self._volumes("my_app")
        self._register({twin: "my_app"})
        for args in (["remove", "my_app"], ["remove", twin]):
            with self.subTest(args=args):
                start = self._held(r"^run -d --name boxa-my-app ", [twin])
                self._register({twin: "my_app"})
                self.assertEqual(self._refused(args)[0], 1)
                self._go_on(start)
                self._forget("my-app")
        # The old data alone, without a path and without files of my-app, is
        # another lock.
        self._register({})
        for directory in (self.dynamic, self.certs):
            for name in os.listdir(directory):
                if "my-app" in name:
                    os.unlink(os.path.join(directory, name))
        start = self._held(r"^run -d --name boxa-other ", [self._project("other")])
        code, output = self._run(["remove", "my_app"])
        self.assertEqual(code, 0, output)
        self._go_on(start)

    # --- Killed owners ---------------------------------------------------------------

    def test_a_killed_owner_does_not_block(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "running", project)
        # Entries of dead owners stay, they only do not count.
        for dead, barrier, args in (
            (1, r"^volume rm boxa-app-docker", ["stop", "app", "--clean"]),
            (2, r"^run -d --name boxa-app ", [project]),
        ):
            with self.subTest(args=args):
                killed = self._held(barrier, args)
                self._kill_with_children(killed)
                code, output = self._run([project])
                self.assertEqual(code, 0, output)
                self.assertIn("SHELL", output)
                self._assert_complete("app", project, dead)
                code, output = self._run(["stop", "app", "--clean"])
                self.assertEqual(code, 0, output)

    def test_a_deletion_keeps_the_lock_when_only_its_wrapper_is_killed(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "running", project)
        stop = self._held(r"^volume rm boxa-app-docker", ["stop", "app", "--clean"])
        os.kill(stop.pid, signal.SIGKILL)
        stop.wait(TIMEOUT)
        code, output = self._refused([project])
        self.assertEqual(code, 1, output)
        os.write(self.go, b"\n")

    def test_a_child_of_a_killed_deletion_keeps_the_lock(self) -> None:
        # boxa does not lead its process group here, and only boxa is killed.
        project = self._project("app")
        fake_bin = self.env["PATH"].partition(":")[0]
        self._write_bin(fake_bin, "rm", RM)
        for args, work in ((["remove", "app"], "deleting the data of"), (["stop", "app", "--clean"], "stopping")):
            with self.subTest(args=args):
                self._data("app", project)
                self._container("boxa-app", "running" if args[0] == "stop" else "exited", project)
                self._write(os.path.join(self.state, "hold-rm"), "")
                process = subprocess.Popen(
                    ["bash", CLI, *args], cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                )
                try:
                    self.assertTrue(select.select([self.reached], [], [], TIMEOUT)[0], "no file was deleted")
                    os.read(self.reached, 4096)
                    self.assertNotEqual(os.getpgid(process.pid), process.pid)
                    process.kill()
                    process.wait(TIMEOUT)
                    code, output = self._refused([project])
                finally:
                    process.kill()
                    os.write(self.go, b"\n")
                    # The output ends when the last part of the command has ended.
                    rest = process.communicate(timeout=TIMEOUT)[0]
                self.assertEqual(code, 1, output)
                self.assertIn(f"another boxa command is {work} the Project app", output)
                # It deleted the file it was at, and no other one.
                self.assertIn("process was ended meanwhile", rest)
                self.assertEqual([os.path.exists(file) for file in self._files("app")], [False, True, True, True])
                self.assertEqual(self._locks("app"), [])

                code, output = self._run([project])
                self.assertEqual(code, 0, output)
                self._assert_complete("app", project)
                self.assertEqual(self._run(["stop", "app"])[0], 0)
                code, output = self._run(["remove", "app"])
                self.assertEqual(code, 0, output)
                self._assert_deleted("app")

    def test_a_failed_start_releases(self) -> None:
        project = self._project("app")
        self._container("boxa-app", "created", project)
        code, output = self._run([project])
        self.assertEqual(code, 125, output)
        os.unlink(os.path.join(self.state, "containers", "boxa-app"))
        self.assertEqual(self._locks("app"), [])
        # Also when boxa is not alone in its process group.
        self._container("boxa-app", "created", project)
        piped = subprocess.run(
            ["bash", "-c", 'bash "$0" "$1" 2>&1 | cat', CLI, project], cwd=self.cwd, env=self.env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, timeout=TIMEOUT,
        )
        self.assertIn("already in use", piped.stdout)
        self.assertEqual(self._locks("app"), [])

    def test_a_lock_that_cannot_be_taken_is_never_skipped(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "running", project)
        self._run(["stop", "app"])
        os.makedirs(self._lock_root(), exist_ok=True)
        self._write(os.path.join(self._lock_root(), "p-app"), "")
        for args in ([project], ["remove", "app"]):
            code, output = self._refused(args)
            self.assertEqual(code, 1, output)
            self.assertIn("cannot be taken safely", output)

    # --- What stays as it was -----------------------------------------------------

    def test_ordinary_commands(self) -> None:
        project = self._project("app")
        code, output = self._run([project])
        self.assertEqual(code, 0, output)
        lines = output.splitlines()
        self.assertEqual(
            [line for line in lines[lines.index("Starting boxa...") - 1:] if "8090" not in line],
            [f"Mounting project: {project} (boxa-app)", "Starting boxa...", "created", "Port routes:",
             "  http://3000.app.127.0.0.1.sslip.io \u2192 boxa-app:3000", "\x1b]0;app\x1b\\SHELL"],
        )
        # The lock is free before the shell.
        self.assertEqual(self._read("locks-at-shell"), "")
        code, output = self._run(["stop", "app"])
        self.assertEqual((code, self._locks("app")), (0, []), output)
        self.assertIn("Stopped:boxa-app\n", output)
        # An ordinary stop is not held up by the lock.
        self._data("app", project)
        self._container("boxa-app", "running", project)
        stop = self._held(r"^exec .* boxa-stop .* cleanup ", ["stop", "app", "--clean"])
        code, output = self._run(["stop", "app"])
        self.assertEqual(code, 0, output)
        os.write(self.go, b"\n")
        stop.communicate(timeout=TIMEOUT)
        self.assertEqual(self._names("containers"), [])

    def test_attach_by_name_takes_the_lock_for_a_restart_only(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        remove = self._held(r"^volume rm boxa-app-docker", ["remove", "app"])
        # The Container is gone by now, so make the race: it is back.
        self._container("boxa-app", "exited", project)
        self.assertEqual(self._refused(["app"])[0], 1)
        os.unlink(os.path.join(self.state, "containers", "boxa-app"))
        self._go_on(remove)
        self._container("boxa-app", "exited", project)
        code, output = self._run(["app"])
        self.assertEqual(code, 0, output)
        self.assertIn("Restarting exited container: boxa-app", output)
        self.assertEqual(self._read("locks-at-shell"), "")

    # --- Questions ------------------------------------------------------------------

    def test_a_question_does_not_hold_the_lock(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._hook()
        question = "keeps working there? [y/N] "
        with self._terminal([project]) as (send, wait_for):
            shown, _ = wait_for(question)
            self.assertNotIn("Memory limit: ", shown)
            self.assertEqual(self._changes(0), [])
            code, output = self._run(["remove", "app"])
            self.assertEqual(code, 0, output)
            self._assert_deleted("app")
            send(b"y\n")
            output, code = wait_for(None)
        self.assertEqual(code, 0, output)
        self.assertIn("Memory limit: ", output)
        self._assert_complete("app", project)
        created = next(call for call in self._calls() if call.startswith("run "))
        self.assertIn(f"{self.home}/secret.env:/home/node/secret.env:ro", created)

    def test_a_start_that_asked_is_refused_or_attaches_afterwards(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._hook()
        with self._terminal([project]) as (send, wait_for):
            wait_for("[y/N] ")
            remove = self._held(r"^volume rm boxa-app-docker", ["remove", "app"])
            send(b"n\n")
            output, code = wait_for(None)
            self._go_on(remove)
        self.assertEqual(code, 1, output)
        self.assertIn("is deleting the data of the Project app right now", output)
        self.assertFalse(any(call.startswith("run ") for call in self._calls()))

        os.unlink(os.path.join(self.config, "hook-mounts.conf"))
        with self._terminal([project]) as (send, wait_for):
            wait_for("[y/N] ")
            self.assertEqual(self._run([project])[0], 0)
            send(b"y\n")
            output, code = wait_for(None)
        self.assertEqual(code, 0, output)
        self.assertIn("Attaching to running container: boxa-app", output)
        self.assertEqual(sum(call.startswith("run ") for call in self._calls()), 1)

        # A Container in another state is not taken over.
        self._forget("app")
        os.unlink(os.path.join(self.config, "hook-mounts.conf"))
        with self._terminal([project]) as (send, wait_for):
            wait_for("[y/N] ")
            self._container("boxa-app", "exited", project)
            send(b"y\n")
            output, code = wait_for(None)
        self.assertEqual(code, 1, output)
        self.assertIn("was created while this start waited for an answer. Nothing was started.", output)

    def test_a_start_that_asked_does_not_open_another_checkout(self) -> None:
        one, two = self._project("one/app"), self._project("two/app")
        self._hook()
        runtime = self._t3_runtime()
        for name, args in (("free", [one]), ("held", ["--t3-start", runtime, one]), ("unknown", [one])):
            with self.subTest(name), self._terminal(args) as (send, wait_for):
                wait_for("[y/N] ")
                if name == "held":
                    # The other start still holds the lock when the Container runs.
                    start = self._held(r"^exec -u node boxa-app bash -c ", [two])
                else:
                    self.assertEqual(self._run([two])[0], 0)
                if name == "unknown":
                    self._write(os.path.join(self.state, "paths", "boxa-app"), "")
                calls = len(self._calls())
                send(b"n\n")
                output, code = wait_for(None)
                self.assertEqual(code, 1, output)
                self.assertNotIn("SHELL", output)
                self.assertIn("Docker did not say which path" if name == "unknown"
                              else f"Container boxa-app belongs to another path: {two}. Nothing was started.", output)
                self.assertEqual(self._changes(calls), [])
                if name == "held":
                    self._go_on(start)
            self._forget("app")
            os.unlink(os.path.join(self.config, "hook-mounts.conf"))

    def test_a_start_does_not_take_over_another_checkout(self) -> None:
        one, two = self._project("one/app"), self._project("two/app")
        self._data("app", two)
        # A restart would delete a Container without this mount and replace it.
        self._write(os.path.join(self.state, "mounts"), "")
        for state in ("running", "exited", "created"):
            with self.subTest(state):
                self._container("boxa-app", state, two)
                before = self._read("containers/boxa-app")
                code, output = self._refused([one])
                self.assertEqual(code, 1, output)
                self.assertIn(f"Container boxa-app belongs to another path: {two}. Nothing was started.\n", output)
                self.assertIn(f"  Open that one: boxa {two}\n", output)
                self.assertNotIn("SHELL", output)
                self.assertEqual(self._read("containers/boxa-app"), before)
                self.assertEqual(self._locks("app"), [])
        # Its name still opens it.
        self._container("boxa-app", "running", two)
        self.assertIn("SHELL", self._run(["app"])[1])

    def test_a_container_without_a_recorded_path(self) -> None:
        one, two = self._project("one/app"), self._project("two/app")
        self._data("app", one)
        binds = os.path.join(self.state, "binds")
        for state in ("running", "exited"):
            for bind, works in ((f"{one}:{one}", True), (f"{one}:/workspace/app:rw", True),
                                (f"{two}:{two}", False), (f"{one}:/elsewhere", False)):
                with self.subTest(state=state, bind=bind):
                    self._container("boxa-app", state, one)
                    self._write(os.path.join(self.state, "paths", "boxa-app"), "")
                    self._write(binds, f"/other:/other\n{bind}\n")
                    if works:
                        code, output = self._run([one])
                        self.assertEqual(code, 0, output)
                        self.assertIn("SHELL", output)
                        continue
                    code, output = self._refused([one])
                    self.assertEqual(code, 1, output)
                    self.assertIn("Docker did not say which path Container boxa-app is for.", output)

    def test_an_unverified_path_does_not_advise_a_command_of_boxa(self) -> None:
        # The name of the Project is a command of boxa. The advice is only read.
        self._write(os.path.join(self.state, "path-check-fails"), "")
        for name in ("update", "remove", "uninstall"):
            with self.subTest(name):
                project = self._project(name)
                self._container(f"boxa-{name}", "running", project)
                code, output = self._refused([project])
                self.assertEqual(code, 1, output)
                self.assertIn(
                    f"ERROR: Docker did not say which path Container boxa-{name} is for. Nothing was started.\n"
                    "  Check that this is the directory you mean and that Docker answers.\n"
                    f"  Then start it again from there: cd {project} && boxa\n", output)
                self.assertNotIn("SHELL", output)
                self.assertNotRegex(output, rf"\bboxa +{name}\b")

    def test_an_open_picker_of_remove_holds_no_lock(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        for picker, answers in (("one", (b"1\n", b"app\n")), ("all", (b"a\n", b"remove all\n"))):
            with self.subTest(picker=picker), self._terminal(["remove"]) as (send, wait_for):
                wait_for("/q): ")
                send(answers[0])
                wait_for(" to go on: ")
                # The confirmed Container is started and ends again: another start.
                self.assertEqual(self._run([project])[0], 0)
                name = os.path.join(self.state, "containers", "boxa-app")
                with open(name, encoding="utf-8") as fh:
                    text = fh.read()
                self._write(name, text.replace(" running", " exited"))
                before = self._names("volumes")
                send(answers[1])
                output, code = wait_for(None)
                self.assertEqual(code, 1, output)
                self.assertIn("stands for another Container, name or path than before", output)
                self.assertEqual(self._names("volumes"), before)
                self.assertIn("boxa-app", self._names("containers"))

    def test_an_old_choice_of_remove_does_not_delete_new_data(self) -> None:
        app, other = self._project("app"), self._project("other")
        for picker, answers in (("one", (b"1\n", b"app\n")), ("all", (b"a\n", b"remove all\n"))):
            self._data("app", app)
            self._data("other", other)
            self._register({app: "app", other: "other"})
            with self.subTest(picker=picker), self._terminal(["remove"]) as (send, wait_for):
                wait_for("/q): ")
                send(answers[0])
                wait_for(" to go on: ")
                # The same name and path, no Container before and after, new data.
                for args in (["remove", "app"], [app], ["stop", "app"]):
                    code, output = self._run(args)
                    self.assertEqual(code, 0, output)
                before = self._tree(), [name for name in self._names("volumes") if "app" in name]
                send(answers[1])
                output, code = wait_for(None)
                self.assertEqual(code, 1, output)
                self.assertIn("another boxa command worked with app after you chose it", output)
                self.assertIn("choose again: boxa remove app\n", output)
                self.assertEqual([name for name in self._names("volumes") if "app" in name], before[1])
                self.assertIn(app, self._registered())
                self.assertTrue(os.path.exists(self._files("app")[0]))
                if picker == "one":
                    self.assertEqual(self._tree(), before[0])
                else:
                    self._assert_deleted("other")

    def test_a_choice_made_during_a_start_does_not_count(self) -> None:
        project = self._project("app")
        self._data("app", project)
        start = self._held(r"^exec -u node boxa-app bash -c ", [project])
        with self._terminal(["remove"]) as (send, wait_for):
            wait_for("/q): ")
            send(b"1\n")
            wait_for(" to go on: ")
            self._go_on(start)
            self.assertEqual(self._run(["stop", "app"])[0], 0)
            tree = self._tree()
            send(b"app\n")
            output, code = wait_for(None)
        self.assertEqual(code, 1, output)
        self.assertIn("worked with app after you chose it", output)
        self.assertEqual(self._tree(), tree)

    def test_a_choice_counts_when_only_another_project_changed(self) -> None:
        app, other = self._project("app"), self._project("other")
        self._data("app", app)
        # Marks of earlier commands, one of them killed.
        self._kill_with_children(self._held(r"^run -d --name boxa-app ", [app]))
        with self._terminal(["remove"]) as (send, wait_for):
            wait_for("/q): ")
            send(b"1\n")
            wait_for(" to go on: ")
            self.assertEqual(self._run([other])[0], 0)
            send(b"app\n")
            output, code = wait_for(None)
        self.assertEqual(code, 0, output)
        self._assert_deleted("app")
        self._assert_complete("other", other)

    def test_an_open_picker_of_stop_clean_holds_no_lock(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "running", project)
        with self._terminal(["stop", "--clean"]) as (send, wait_for):
            wait_for("/q): ")
            send(b"1\n")
            wait_for(" to go on: ")
            # The confirmed Container is replaced by a new one.
            self.assertEqual(self._run(["stop", "app"])[0], 0)
            self.assertEqual(self._run([project])[0], 0)
            send(b"app\n")
            output, code = wait_for(None)
        self.assertNotEqual(code, 0, output)
        self._assert_complete("app", project)
        for suffix in SUFFIXES:
            self.assertIn(f"boxa-app-{suffix}", self._names("volumes"))

    def test_the_choice_of_ssh_keys_does_not_hold_the_lock(self) -> None:
        project = self._project("app")
        self._write(os.path.join(self.config, "ssh.conf"), "agent = user\n")
        with self._terminal([project]) as (send, wait_for):
            shown, _ = wait_for("offer keys to add? [y/N] ")
            self.assertNotIn("Memory limit: ", shown)
            self.assertEqual((self._locks("app"), self._changes(0)), ([], []))
            send(b"n\n")
            wait_for("/q): ")
            self.assertEqual(self._locks("app"), [])
            send(b"q\n")
            output, code = wait_for(None)
        self.assertEqual(code, 0, output)
        self.assertIn("SSH: gate on; per-project ssh-agent unavailable", output)
        self.assertNotIn("offer keys", output)
        self._assert_complete("app", project)

    # --- T3 and MCP -------------------------------------------------------------------

    def test_the_t3_history_is_created_under_the_lock(self) -> None:
        project = self._project("app")
        key = hashlib.sha256(project.encode()).hexdigest()
        args = ["--t3-start", self._t3_runtime(), project]
        start = self._held(r"^volume create --label ", args)
        self.assertEqual(self._names("volumes"), [])
        self.assertEqual(self._refused(["remove", project])[0], 1)
        self._go_on(start)
        self.assertEqual(self._read("volumes/boxa-app-t3"), key + "\n")
        self.assertIn("boxa-app", self._names("containers"))
        self.assertEqual(self._locks("app"), [])

        # A second T3 start finds the Container. The history of another path, or
        # without a label, stops a new one before it is created.
        self.assertEqual(self._run(args)[0], 0)
        for label in ("another", ""):
            self._forget("app")
            self._write(os.path.join(self.state, "volumes", "boxa-app-t3"), label + "\n")
            code, output = self._run(args)
            self.assertEqual(code, 1, output)
            self.assertIn("T3 history belongs to another path or has no Project label.", output)
            self.assertNotIn("boxa-app", self._names("containers"))
        # A terminal start uses the volume as before.
        self.assertEqual(self._run([project])[0], 0)

        # A replaced Container keeps its history, a missing one gets its label.
        for label, expected in (("another", "another"), (None, key)):
            self._forget("app")
            if label:
                self._write(os.path.join(self.state, "volumes", "boxa-app-t3"), label + "\n")
            self._container("boxa-app", "exited", project)
            self._write(os.path.join(self.state, "start-fails"), "")
            code, output = self._run(args)
            self.assertEqual(code, 0, output)
            self.assertEqual(self._read("volumes/boxa-app-t3"), expected + "\n")

    def test_the_t3_history_label_without_sha256sum(self) -> None:
        # PATH without sha256sum: links to every other tool of this host.
        tools = os.path.join(self.home, "tools")
        os.makedirs(tools)
        fake_bin, _, rest = self.env["PATH"].partition(":")
        for directory in rest.split(":"):
            for name in os.listdir(directory) if os.path.isdir(directory) else ():
                if name not in ("sha256sum", "shasum") and not os.path.lexists(os.path.join(tools, name)):
                    os.symlink(os.path.join(directory, name), os.path.join(tools, name))
        self.env["PATH"] = f"{fake_bin}:{tools}"
        project = self._project("app")
        args = ["--t3-start", self._t3_runtime(), project]
        code, output = self._run(args)
        self.assertEqual(code, 1, output)
        self.assertIn("T3 needs sha256sum or shasum", output)
        self.assertEqual((self._names("volumes"), self._names("containers")), ([], []))

        self._write_bin(fake_bin, "shasum", f"""#!{sys.executable}
import hashlib, sys
assert sys.argv[1:] == ["-a", "256"]
print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest() + "  -")
""")
        code, output = self._run(args)
        self.assertEqual(code, 0, output)
        self.assertEqual(self._read("volumes/boxa-app-t3"), hashlib.sha256(project.encode()).hexdigest() + "\n")

    def test_an_mcp_install_starts_under_the_lock(self) -> None:
        project = self._project("app")
        self._data("app", project)
        self._container("boxa-app", "exited", project)
        install = ["mcp", "install", "tool", "--global"]
        start = self._held(r"^start boxa-app", install)
        for args in (["remove", "app"], ["stop", "app", "--clean"]):
            code, output = self._refused(args)
            self.assertEqual(code, 1, output)
            self.assertIn("is starting the Container of the Project app for an MCP install", output)
        output = self._go_on(start, code=None)
        self.assertIn("Stopping container 'boxa-app' (started only for the install)", output)
        self.assertNotIn("boxa-app", self._names("containers"))
        self.assertIn("boxa-app-docker", self._names("volumes"))
        # Traefik was not needed any more.
        self.assertNotIn("Note: could not", output)
        self.assertFalse(os.path.exists(os.path.join(self.state, "containers", "boxa_traefik")))
        self._container("boxa_traefik")

        self._container("boxa-app", "exited", project)
        remove = self._held(r"^volume rm boxa-app-docker", ["remove", "app"])
        self._container("boxa-app", "exited", project)
        code, output = self._refused(install)
        self.assertEqual(code, 1, output)
        self.assertIn("Nothing was started or installed.", output)
        self.assertIn("run again: boxa mcp install tool --global\n", output)
        os.unlink(os.path.join(self.state, "containers", "boxa-app"))
        self._go_on(remove)

        # Another start of the Container belongs to somebody else.
        self._container("boxa-app", "exited", project)
        # The first call asks what was started, the second one what runs now.
        ask = r"^inspect .*Id.*StartedAt.* boxa-app$"
        start = self._held(ask, install)
        self._arm(ask)
        os.write(self.go, b"\n")
        self._wait_reached(start, ask)
        self._container("boxa-app", "running", project)
        output = self._go_on(start, code=None)
        self.assertIn("is not verified as the one started for the install, so it was not stopped", output)
        self.assertIn("boxa-app", self._names("containers"))

    def test_an_mcp_install_leaves_a_container_started_before_its_lock_alone(self) -> None:
        project = self._project("app")
        fails = os.path.join(self.state, "list-fails")
        for name in ("an answer", "an error"):
            with self.subTest(name):
                self._container("boxa-app", "exited", project)
                # The Container was not in the list of the running ones. Somebody
                # else starts it before the install asks again under its lock.
                install = self._held(r"^ps -a --filter name=.boxa- --format ",
                                     ["mcp", "install", "tool", "--global"])
                self._container("boxa-app", "running", project)
                other = self._read("containers/boxa-app")
                if name == "an error":
                    self._write(fails, "")
                calls = len(self._calls())
                output = self._go_on(install, code=None)
                self.assertFalse(os.path.exists(fails), output)
                self.assertEqual(self._changes(calls), [], output)
                self.assertEqual(self._read("containers/boxa-app"), other, output)
                self.assertTrue(self._read("containers/boxa_traefik").split("\n")[0].endswith(" running"))
                self.assertNotIn("Stopping container", output)
                self.assertEqual(self._locks("app"), [])
                refusal = "Could not read whether container 'boxa-app' is running. Nothing was started or installed.\n"
                if name == "an error":
                    self.assertEqual(install.returncode, 1, output)
                    self.assertIn(refusal, output)
                    self.assertNotIn("mcp.cli: ", output)
                else:
                    # The install itself was reached, it does not know the server.
                    self.assertIn("mcp.cli: ", output)
                    self.assertNotIn(refusal, output)

    def test_the_end_of_an_mcp_install_leaves_a_later_container_alone(self) -> None:
        project = self._project("app")
        ask = r"^inspect .*Id.*StartedAt.* boxa-app$"
        file = os.path.join(self.state, "containers", "boxa-app")
        for name in ("another Container", "another start"):
            with self.subTest(name):
                self._container("boxa-app", "exited", project)
                install = self._held(ask, ["mcp", "install", "tool", "--global"])
                # Replaced after the check of the stop has its answer, or restarted
                # before it.
                self._write(os.path.join(self.state, "barrier-after" if "Container" in name else "barrier"), ask + "\n")
                os.write(self.go, b"\n")
                self._wait_reached(install, ask)
                before = self._read("containers/boxa-app").split()[0]
                self._container("boxa-app", "running", project)
                if name == "another start":
                    text = self._read("containers/boxa-app")
                    self._write(file, before + text[64:])
                later = self._read("containers/boxa-app")
                output = self._go_on(install, code=None)
                self.assertEqual(self._read("containers/boxa-app"), later, output)
                self.assertTrue(self._read("containers/boxa_traefik").split("\n")[0].endswith(" running"))
                if name == "another start":
                    self.assertIn("is not verified as the one started for the install", output)

    # --- Helpers ------------------------------------------------------------------------

    def _project(self, name: str) -> str:
        path = os.path.join(self.home, "work", name)
        os.makedirs(path, exist_ok=True)
        return os.path.realpath(path)

    def _t3_runtime(self) -> str:
        path = os.path.join(self.home, "t3-runtime")
        os.makedirs(path, exist_ok=True)
        self._write_bin(path, "t3", "#!/bin/sh\n")
        return path

    @staticmethod
    def _write(path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _read(self, name: str) -> str:
        with open(os.path.join(self.state, name), encoding="utf-8") as fh:
            return fh.read()

    def _names(self, kind: str) -> list[str]:
        names = sorted(os.listdir(os.path.join(self.state, kind)))
        return [name for name in names if name != "boxa_traefik"]

    def _container(self, name: str, state: str = "running", path: str = "") -> None:
        self.number = getattr(self, "number", 0) + 1
        volumes = [f"{name}-{suffix}" for suffix in SUFFIXES] if path else []
        self._write(
            os.path.join(self.state, "containers", name),
            "\n".join([f"{self.number:064d} 2026-12-29T10:00:{self.number:02d}.1Z {state}", *volumes]) + "\n",
        )
        self._write(os.path.join(self.state, "paths", name), path)

    def _container_id(self, name: str) -> str:
        return self._read(f"containers/boxa-{name}").split()[0]

    def _other_limits(self, live: int) -> None:
        """Configure 2 GiB, while Docker says that every Container has `live`."""
        self._write(os.path.join(self.config, "resources.conf"), "memory = 2g\nmemory_swap = 2g\n")
        self._write(os.path.join(self.state, "limits"), f"{live} {live}\n")

    @staticmethod
    def _limit_update(container: str) -> str:
        return f"update --memory {2 << 30} --memory-swap {2 << 30} {container}"

    def _volumes(self, name: str) -> None:
        for suffix in SUFFIXES:
            self._write(os.path.join(self.state, "volumes", f"boxa-{name}-{suffix}"), "")

    def _register(self, projects: dict[str, str]) -> None:
        self._write(
            os.path.join(self.config, "projects.json"),
            json.dumps({"version": 1, "projects": {
                path: {"name": name, "lastSeen": "now"} for path, name in projects.items()}}),
        )

    def _registered(self) -> list[str]:
        with open(os.path.join(self.config, "projects.json"), encoding="utf-8") as fh:
            return sorted(json.load(fh)["projects"])

    def _files(self, name: str) -> list[str]:
        return [os.path.join(self.dynamic, f"boxa-{name}-3000.yml"),
                *(os.path.join(self.certs, f"{name}.{end}") for end in ("pem", "key", "meta"))]

    def _data(self, name: str, path: str) -> None:
        self._volumes(name)
        for file in self._files(name):
            self._write(file, "")
        self._register({path: name})

    def _forget(self, name: str) -> None:
        for kind in ("containers", "volumes"):
            for entry in self._names(kind):
                if entry.startswith(f"boxa-{name}"):
                    os.unlink(os.path.join(self.state, kind, entry))

    def _hook(self) -> None:
        """A hook that sources a file of the host, which a start asks about."""
        hooks = os.path.join(self.home, ".claude", "hooks")
        os.makedirs(hooks)
        self._write(os.path.join(self.home, "secret.env"), "")
        self._write(os.path.join(hooks, "note.sh"), '. "$HOME/secret.env"\n')

    def _assert_complete(self, name: str, path: str, entries: int = 0) -> None:
        """The Container runs with its volumes, its route and its entry, and the
        lock is free. `entries` is the number of those of dead owners."""
        self.assertTrue(self._read(f"containers/boxa-{name}").split("\n")[0].endswith(" running"))
        for volume in self._read(f"containers/boxa-{name}").splitlines()[1:]:
            self.assertIn(volume, self._names("volumes") + [f"boxa-{name}-t3"])
        self.assertTrue(os.path.exists(self._files(name)[0]))
        self.assertIn(path, self._registered())
        self.assertEqual(len(self._locks(name)), entries)

    def _assert_deleted(self, name: str) -> None:
        for kind in ("containers", "volumes"):
            self.assertEqual([n for n in self._names(kind) if n.startswith(f"boxa-{name}")], [])
        self.assertEqual([file for file in self._files(name) if os.path.exists(file)], [])

    def _lock_root(self) -> str:
        return os.path.join(self.home, ".local", "state", "boxa", "project-locks")

    def _locks(self, name: str) -> list[str]:
        try:
            return [entry for entry in os.listdir(os.path.join(self._lock_root(), f"p-{name}")) if entry.isdigit()]
        except FileNotFoundError:
            return []

    def _lock_entries(self, name: str) -> dict[str, str]:
        directory = os.path.join(self._lock_root(), f"p-{name}")
        return {entry: os.readlink(os.path.join(directory, entry)) for entry in os.listdir(directory)}

    def _assert_t3_opens(self, path: str, opens: bool) -> None:
        """Ask `boxa t3` and Lab for the running Container, with the real lock files."""
        scripts = os.path.join(os.path.dirname(CLI), "scripts")
        for directory in (scripts, os.path.join(scripts, "t3-host-lab")):
            if directory not in sys.path:
                sys.path.append(directory)
        import projects
        import t3

        volume = "boxa-app-t3"
        mounts = {path: {"Type": "bind", "Source": path, "RW": True},
                  t3.HOME: {"Name": volume}, "/opt/t3": {"RW": False}}
        probes = []

        def output(*args, **_):
            if args[1] == "exec":
                probes.append(args)
                return json.dumps({"projectKey": path, "project": "app"})
            self.assertEqual(args[1:3], ("volume", "inspect"))
            return json.dumps({t3.LABEL: hashlib.sha256(path.encode()).hexdigest()})

        started = Mock()
        with patch.dict(os.environ, self.env), patch.object(t3, "STATE", Path(self.home) / "t3-state"), \
                patch.object(t3, "project_names", return_value=("boxa-app", volume)), \
                patch.object(t3, "inspect_container", return_value=("cid", True, mounts)), \
                patch.object(t3, "ensure_review_server"), patch.object(t3, "output", side_effect=output), \
                patch.object(t3, "start_container", started):
            for ask, error in (
                (lambda: t3.ensure_container(path, "boxa-app", volume), t3.ProjectBusy),
                (lambda: projects.regular_container(Path(path), wake=True, on_start=started), projects.ControlError),
            ):
                if opens:
                    self.assertEqual(ask(), "cid")
                else:
                    self.assertRaises(error, ask)
        self.assertEqual(len(probes), 2 if opens else 0)
        started.assert_not_called()

    def _popen(self, args: list[str]) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            ["bash", CLI, *args], cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, text=True,
        )
        self.running.append(process)
        return process

    def _run(self, args: list[str]) -> tuple[int, str]:
        process = self._popen(args)
        output = process.communicate(timeout=TIMEOUT)[0]
        return process.returncode, output

    def _held(self, pattern: str, args: list[str]) -> subprocess.Popen[str]:
        """Start boxa and return when its `docker` waits at the pattern."""
        self._arm(pattern)
        process = self._popen(args)
        self._wait_reached(process, pattern)
        return process

    def _arm(self, pattern: str) -> None:
        self._write(os.path.join(self.state, "barrier"), pattern + "\n")

    def _wait_reached(self, process: subprocess.Popen[str], pattern: str) -> None:
        if not select.select([self.reached], [], [], TIMEOUT)[0]:
            os.killpg(process.pid, signal.SIGKILL)
            self.fail(f"boxa did not reach {pattern}:\n{process.communicate()[0]}")
        os.read(self.reached, 4096)

    def _go_on(self, process: subprocess.Popen[str], code: int | None = 0) -> str:
        os.write(self.go, b"\n")
        output = process.communicate(timeout=TIMEOUT)[0]
        if code is not None:
            self.assertEqual(process.returncode, code, output)
        return output

    def _changes(self, since: int) -> list[str]:
        return [call for call in self._calls()[since:] if CHANGES.match(call)]

    def _tree(self) -> dict[str, tuple[int, str]]:
        """All files that a command could change, without the locks."""
        tree = {}
        for directory, _, names in os.walk(self.home):
            if directory.startswith(self._lock_root()):
                continue
            for name in names:
                path = os.path.join(directory, name)
                if path == self.docker_log or not os.path.isfile(path):
                    continue
                with open(path, "rb") as fh:
                    tree[path] = (os.stat(path).st_mtime_ns, hashlib.sha256(fh.read()).hexdigest())
        return tree

    def _refused(self, args: list[str]) -> tuple[int, str]:
        """Run boxa next to a holder of the lock: it must change nothing."""
        # Every invocation prepares the shared configuration first.
        self._run(["ports"])
        calls, tree = len(self._calls()), self._tree()
        code, output = self._run(args)
        self.assertIn("ERROR: ", output)
        self.assertEqual(self._changes(calls), [], output)
        self.assertEqual(self._tree(), tree, output)
        return code, output

    def _kill_with_children(self, process: subprocess.Popen[str]) -> None:
        """SIGKILL for boxa and all it started, as at a lost WSL."""
        children: dict[int, list[int]] = {}
        for entry in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):
                with open(f"/proc/{entry}/stat", encoding="utf-8", errors="replace") as fh:
                    parent = int(fh.read().rpartition(")")[2].split()[1])
                children.setdefault(parent, []).append(int(entry))
        todo = [process.pid]
        for pid in todo:
            todo.extend(children.get(pid, []))
        for pid in todo:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        process.communicate(timeout=TIMEOUT)

    def _end_all(self) -> None:
        for process in self.running:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.stdout.close()
            process.wait(TIMEOUT)

    @contextlib.contextmanager
    def _terminal(self, args: list[str]):
        """Run boxa on a terminal of its own. Yields two functions: one types, the
        other reads up to a text, or with None to the end and returns the exit code."""
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.execvpe("bash", ["bash", CLI, *args], self.env)
        output = b""

        def wait_for(text: str | None) -> tuple[str, int | None]:
            nonlocal output, pid
            while text is None or text.encode() not in output:
                if not select.select([fd], [], [], TIMEOUT)[0]:
                    self.fail(f"boxa {args} is silent:\n{output.decode(errors='replace')}")
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    chunk = b""
                output += chunk
                if not chunk:
                    if text is not None:
                        self.fail(f"boxa {args} ended before {text!r}:\n{output.decode(errors='replace')}")
                    break
            shown = output.decode(errors="replace").replace("\r\n", "\n")
            if text is not None:
                # The next text has to be a new one.
                output = b""
                return shown, None
            _, status = os.waitpid(pid, 0)
            pid = 0
            return shown, os.waitstatus_to_exitcode(status)

        try:
            yield lambda data: os.write(fd, data), wait_for
        finally:
            os.close(fd)
            if pid:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)


if __name__ == "__main__":
    unittest.main()
