#!/usr/bin/env python3
"""Boxa's own Python never imports from the current directory.

Run with:

    PYTHONPATH=scripts python3 -m unittest tests.test_python_path   # repo root

The scripts run in a Project with a harmless file for each module they could
take from there: each one only notes that it was loaded. ``Children`` holds the
other side: what Boxa starts still imports from its own directory. ``Source``
finds a new call without the protection.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLANTED = ("json", "re", "socket", "argparse", "tomllib", "os", "mcp", "jobs", "review")


def read(name):
    with open(os.path.join(REPO, name), encoding="utf-8") as fh:
        return fh.read()


def between(text, start, end):
    """From the line that starts with START to the one that starts with END."""
    lines = text.split("\n")
    first = next(i for i, line in enumerate(lines) if line.startswith(start))
    last = next(i for i in range(first + 1, len(lines)) if lines[i].startswith(end))
    return lines[first:last + 1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="boxa-python-path-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo, self.project = self.tmp + "/boxa", self.tmp + "/project"
        self.home, self.hit = self.tmp + "/home", self.tmp + "/hit"
        for folder in (self.repo, self.project, self.home):
            os.makedirs(folder)
        for folder in ("lib", "scripts"):
            shutil.copytree(f"{REPO}/{folder}", f"{self.repo}/{folder}",
                            ignore=shutil.ignore_patterns("__pycache__"))
        # In a Container the scripts would take the package of the image.
        for name in os.listdir(self.repo + "/scripts"):
            if name.endswith(".sh"):
                path = f"{self.repo}/scripts/{name}"
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text.replace('SHARE_DIR="/usr/local/share/boxa"',
                                          'SHARE_DIR="/nonexistent"'))

    def plant(self):
        note = f"open({self.hit!r}, 'a').write(__name__ + ' ')\n"
        for name in PLANTED:
            self.write(f"{self.project}/{name}.py", note)
        for name in ("mcp", "jobs", "review"):
            os.makedirs(f"{self.project}/{name}")
            self.write(f"{self.project}/{name}/__init__.py", note)

    def write(self, path, text, mode=0o644):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, mode)
        return path

    def env(self, **extra):
        env = {"HOME": self.home, "XDG_CONFIG_HOME": self.home + "/.config", "LANG": "C.UTF-8",
               "PATH": os.environ["PATH"], "BOXA_DIR": self.repo}
        return dict(env, **extra)

    def run_in_project(self, argv, **extra):
        return subprocess.run(argv, cwd=self.project, env=self.env(**extra), text=True,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)

    def bash(self, code, **extra):
        return self.run_in_project(["bash", "-uc", code], **extra)


class Planted(Base):
    # Empty entries mean the current directory, too.
    PATHS = ({}, {"PYTHONPATH": ""}, {"PYTHONPATH": ":/nonexistent"},
             {"PYTHONPATH": "/nonexistent:"}, {"PYTHONPATH": "."})

    def check(self, code, said, **extra):
        """CODE says SAID, so it really ran, and loads nothing of the Project."""
        if not os.path.exists(self.project + "/json.py"):
            self.plant()
        for path in self.PATHS:
            with self.subTest(code=code[:60], **path):
                proc = self.bash(code, **extra, **path)
                loaded = ""
                if os.path.exists(self.hit):
                    with open(self.hit) as fh:
                        loaded = fh.read()
                    os.unlink(self.hit)
                self.assertEqual(loaded, "")
                self.assertRegex(proc.stdout + proc.stderr, said)

    def script(self, name, args, said, **extra):
        self.check(f'bash "$BOXA_DIR/scripts/{name}" {args}', said, **extra)

    def test_the_planted_files_are_loaded_without_the_protection(self):
        self.plant()
        for argv in (["-c", "import json"], ["-m", "json.tool", "--help"], ["-m", "mcp.cli"]):
            self.run_in_project(["/usr/bin/python3", *argv])
            self.assertTrue(os.path.exists(self.hit), argv)
            os.unlink(self.hit)

    def test_the_host_commands(self):
        self.script("mcp-cli.sh", "list --json", r"\{|\[")
        self.script("ensure-mcp-onboarding.sh", "--non-interactive", "boxa mcp import")
        self.check('. "$BOXA_DIR/lib/provisioning.sh"; boxa::provisioning_probe mcp-onboarding',
                   "^missing$")
        lib = '. "$BOXA_DIR/lib/host-python.sh"; '
        self.check(lib + "echo 'import json, socket; print(json.dumps(1))' | host_python -", "^1$")
        self.check(lib + "host_python -c 'import json; print(json.dumps(1))'", "^1$")
        self.check(lib + "(host_python::require x; host_python::exec -c 'import re; print(1)')", "^1$")

    def test_the_calls_in_docker_run(self):
        text = read("docker-run.sh")
        code = '. "$BOXA_DIR/lib/host-python.sh"\n'
        for name in ("host_connection_ip_is_host_owned", "reevaluate_pending_mcp",
                     "report_retired_codex_delegate_entries"):
            code += "\n".join(between(text, name + "() {", "}")) + "\n"
        self.check(code + "host_connection_ip_is_host_owned 127.0.0.1 && echo owned", "^owned$")
        self.check(code + 'reevaluate_pending_mcp "$PWD"; echo "code $?"', r"\Acode 0\n\Z")
        self.check(code + 'report_retired_codex_delegate_entries; echo "code $?"', r"\Acode 0\n\Z")

    def test_the_container_commands(self):
        source, dest = self.tmp + "/source", self.tmp + "/dest"
        os.makedirs(source)
        user = subprocess.check_output(["id", "-un"], text=True).strip()
        self.script("stage-mcp-secrets.sh", f"--source {source} --dest {dest} --owner {user}", "(?i)stag")
        gone = {"BOXA_MCP_IDENTITY_PATH": self.tmp + "/none"}
        self.script("mcp-run.sh", "x", "must run inside a boxa Container", **gone)
        self.script("mcp-broker.sh", "", "refusing to run outside", **gone)
        self.script("job.sh", "list --json", r"\{|\[", BOXA_JOB_PROJECT_KEY=self.project,
                    XDG_STATE_HOME=self.home + "/state")
        glab = self.write(self.tmp + "/config.yml", "host: a\n")
        self.script("ensure-glab-config.sh", f"&& cat {glab}", "host: gitlab.test",
                    GLAB_CONFIG_DIR=self.tmp, GITLAB_HOST="gitlab.test")
        self.script("review-submit.sh", "status x", "boxa-review|outbox|request")

    def test_the_launch_wrappers_of_claude_and_codex(self):
        text = read("scripts/setup-claude.sh")
        self.write(self.tmp + "/agent", '#!/bin/sh\nprintf "%s " started "$@"\n', 0o755)
        os.makedirs(self.tmp + "/versions")
        shutil.copy(self.tmp + "/agent", self.tmp + "/versions/1.0.0")
        for mark, known in (("CLAUDE_WRAPPER", "--strict-mcp-config"), ("CODEX_WRAPPER", "entry")):
            body = "\n".join(between(text, f"    cat >> \"$wrapper_tmp\" <<'{mark}'", mark)[1:-1])
            for name, value in (("_CLAUDE_VERSIONS_DIR", self.tmp + "/versions"),
                                ("_CODEX_NODE", self.tmp + "/agent"), ("_CODEX_ENTRY_POINT", "entry"),
                                ("_MCP_SHARE_DIR", "/nonexistent")):
                body = re.sub(rf"(?m)^readonly {name}=.*", f"readonly {name}={value}", body)
            path = self.write(f"{self.tmp}/{mark}", f"_MCP_DEV_DIR={self.repo}/scripts\n{body}\n")
            self.check(f"bash {path}", f"started .*{known}")

    def test_the_helpers_of_agent_browser(self):
        """Their lines are cut out of the broker: the proxy and the end of a window."""
        text = read("scripts/agent-browser-broker.sh")
        names = ("AGENT_PROXY_BIN proxy_port staged_allowlist staged_mode proxy_log_live profile_dir "
                 "mode_default_json proxy_pid proxy_marker AGENT_PROXY_MODE_FILE state_file container "
                 "AGENT_PENDING_DIR AGENT_DELIVER_BIN launch_log").split()
        setup = "".join(f"{n}={self.tmp}/none; " for n in names) + (
            f"_AGENT_RUN=(env); _DETACH_CMD=(env); AGENT_PYTHON=/usr/bin/python3; "
            f"HOST_PYTHON=/usr/bin/python3; profile_dir={self.tmp}; seconds=0; container=; "
            f"launch_log={self.tmp}/log; ")
        proxy = self.write(self.tmp + "/proxy.py", "import json, re\nprint(json.dumps('proxy'))\n")
        code = "\n".join(between(text, '    "${_AGENT_RUN[@]}" "${_DETACH_CMD[@]}" sh -c \'',
                                 "    ' agent-browser-proxy "))
        self.check(f"{setup} AGENT_PROXY_BIN={proxy}\n{code}\nwait; "
                   f"cat {self.tmp}/proxy.std*.log", '^"proxy"$')
        state = self.tmp + "/state.json"
        lines = between(text, '    "${_DETACH_CMD[@]}" sh -c \'', "    local timer_pid=")[:-1]
        self.check(f"{setup} state_file={state}; echo '{{\"active_network_window\": 1}}' > {state}\n"
                   + "\n".join(lines) + f"\nwait; cat {state}", '"active_network_window": null')


class Children(Base):
    """An own ``json.py`` is as good as any module: it is their directory."""

    SERVER = "import json, helper, os\nprint(json.OWN, helper.OWN, os.environ.get('PYTHONPATH'))\n"

    def setUp(self):
        super().setUp()
        self.write(self.project + "/json.py", "OWN = 'own-json'\n")
        self.write(self.project + "/helper.py", "OWN = 'own-helper'\n")
        self.write(self.project + "/server.py", self.SERVER)

    def test_a_program_of_a_host_command(self):
        code = ('. "$BOXA_DIR/lib/host-python.sh"; host_python -c "import subprocess; '
                "subprocess.run(['/usr/bin/python3', '-m', 'server'])\"")
        proc = self.bash(code, PYTHONPATH="/of/the/user:")
        self.assertEqual(proc.stdout, "own-json own-helper /of/the/user:\n", proc.stderr)

    def test_an_mcp_server(self):
        store = self.home + "/.config/boxa/mcp"
        os.makedirs(store)
        argv = ["sh", "-c", f"cd {self.project} && exec /usr/bin/python3 -m server"]
        self.write(store + "/profile.json", json.dumps(
            {"version": 1, "servers": {"own": {"command": {"argv": argv}}}}))
        sock = self.tmp + "/broker.sock"
        env = self.env(BOXA_MCP_BROKER_SOCKET=sock, PYTHONPATH="/of/the/user",
                       BOXA_MCP_IDENTITY_PATH=self.write(self.tmp + "/identity", '{"project":"p"}'),
                       BOXA_MCP_HTTP_PROXY_PORT_FILE=self.tmp + "/port")
        with open(self.tmp + "/broker.log", "w") as log:
            broker = subprocess.Popen(["bash", self.repo + "/scripts/mcp-broker.sh"], env=env,
                                      cwd=self.project, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        self.addCleanup(broker.wait, 10)
        self.addCleanup(broker.terminate)
        end = time.monotonic() + 30
        while not os.path.exists(sock) and time.monotonic() < end:
            time.sleep(0.02)
        proc = subprocess.run(["bash", self.repo + "/scripts/mcp-run.sh", "own"], env=env, text=True,
                              cwd=self.project, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual(proc.stdout, "own-json own-helper None\n", proc.stderr)

    def job(self, *args):
        env = dict(BOXA_JOB_PROJECT_KEY=self.project, XDG_STATE_HOME=self.home + "/state",
                   BOXA_JOB_RUN_ID_PATH=self.tmp + "/run-id", PYTHONPATH="/of/the/user")
        job = ["bash", self.repo + "/scripts/job.sh"]
        proc = self.run_in_project([*job, "start", "--json", "--key", f"k{len(args)}", *args, "--",
                                    "/usr/bin/python3", "-m", "server"], **env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        number = json.loads(proc.stdout)["jobId"]
        self.run_in_project([*job, "wait", number, "--timeout", "30"], **env)
        proc = self.run_in_project([*job, "result", number, "--json"], **env)
        with open(json.loads(proc.stdout)["paths"]["stdout"]) as fh:
            return fh.read()

    def test_a_job(self):
        self.assertEqual(self.job(), "own-json own-helper None\n")

    def test_a_job_that_asks_for_pythonpath(self):
        """The worker needs Boxa's directory in the same variable."""
        self.assertEqual(self.job("--env", "PYTHONPATH"),
                         f"own-json own-helper {self.repo}/scripts:/of/the/user\n")


# An interpreter where a program stands, up to its first argument: in a shell
# script, in one of the variables that hold it there, and in a list of Python or
# JSON. A name in a list of names ("python3", "pipx") starts nothing.
PYTHON = r"""(?:[\w./-]*/)?python(?:3(?:\.\d+)?)?"""
INTERPRETER = re.compile(
    rf"""(?:(?:^|[\s"'(`|;&=]){PYTHON}["']?\s+(?=["'][^\s"']|[$<-])"""
    r"""|"\$\{?(?:HOST_PYTHON|AGENT_PYTHON)\}?"\s+(?=["'$-])"""
    r"""|"\$\{?\d+\}?"\s+(?=-[mc]?\s)"""
    rf"""|(?:["']{PYTHON}["']|\bsys\.executable),\s*(?=["']-|["'][^"']*\.py\b|[\w.*]+[,\]]))(?P<rest>.*)""")
SAFE = re.compile(r"""["']?-I[A-Za-z]*\b""")
# Each with the reason, by how its arguments begin.
ALLOWED = {
    # The Job worker: its current directory is `/`, where only root can write,
    # and its PYTHONPATH is built (`_spawn_worker`). The other two describe it.
    "scripts/jobs/cli.py": ['"-m", "jobs.worker"'],
    "scripts/jobs/__init__.py": ["-m jobs.worker"],
    "scripts/jobs/worker.py": ["-m jobs.worker"],
    # Only the first part of a command; its one call goes on with -I.
    "scripts/ensure-git-guard.sh": ["-B)"],
}


def shipped():
    names = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard",
                            "install.sh", "build.sh", "docker-run.sh", "init-firewall.sh", "Dockerfile",
                            "lib", "scripts", "config", "managed-settings", "dotfiles", "completions",
                            "keep-awake"], cwd=REPO, check=True, capture_output=True, text=True)
    return [n for n in names.stdout.split()
            if "/test_" not in n and not n.endswith((".md", ".go", ".png", ".ico", ".lua"))]


def unprotected(text):
    """The first argument of each interpreter that is not started with -I."""
    # A call may go on in the next line; a comment starts nothing.
    lines = ["" if line.lstrip().startswith("#") else line for line in text.split("\n")]
    text = re.sub(r"\\\n\s*|(?<=,)\n\s*", " ", "\n".join(lines))
    return [m["rest"] for line in text.split("\n") for m in INTERPRETER.finditer(line)
            if not SAFE.match(m["rest"])]


class Source(unittest.TestCase):
    maxDiff = None

    def test_each_python_of_boxa_is_isolated(self):
        files = shipped()
        self.assertGreater(len(files), 130)
        found = {}
        for name in files:
            try:
                text = read(name)
            except UnicodeDecodeError:
                continue
            rest = [r for r in unprotected(text) if not any(r.startswith(a) for a in ALLOWED.get(name, []))]
            if rest:
                found[name] = rest
            # It would reach every program that Boxa starts.
            self.assertNotIn("PYTHONSAFEPATH", text, name)
        self.assertEqual(found, {}, "start it with -I, on the host through host_python")

    def test_host_python_is_isolated_and_starts_no_module(self):
        lib = read("lib/host-python.sh")
        flags = re.findall(r'_HOST_PYTHON_CMD=\("\$HOST_PYTHON"(.*)\)', lib)
        self.assertEqual(flags, [" -I", " -IB", " -I"])
        for name in shipped():
            self.assertNotRegex(read(name) if name.endswith(".sh") else "",
                                r"(?m)^[^#\n]*host_python(?:::exec)? +(?:-\w+ +)*-m\b", name)

    def test_the_pattern_finds_a_new_call(self):
        for text in ('PYTHONPATH="$D" exec python3 -m mcp.cli "$@"', "python3 - <<'PY'", "python -c 1",
                     "x=$(python3 -m a.b)", "PYTHONPATH=x \\\n    python3 -m mcp.cli y",
                     "/usr/bin/python3.12 -m x", '["/usr/bin/python3", "-m", "x"]',
                     '[\n    sys.executable,\n    "-m",\n    "x"]', '"$AGENT_PYTHON" "$BIN"',
                     '"${11}" - "$7"', '["python3", script]', '["python3", "x.py"]',
                     'python3 "$DIR/x.py"', "python3 -B -c 1"):
            self.assertEqual(len(unprotected(text)), 1, text)
        for text in ("python3 -I -c 1", '"$HOST_PYTHON" -IB x', '[sys.executable, "-I", "-c"]',
                     "# python3 -m x", '["/usr/bin/python3",\n  "-IBS", "-c"]', '{"python3", "pipx"}'):
            self.assertEqual(unprotected(text), [], text)


if __name__ == "__main__":
    unittest.main()
