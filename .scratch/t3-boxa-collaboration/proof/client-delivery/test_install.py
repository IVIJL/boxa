#!/usr/bin/env python3
"""Tests of install.py with a small synthetic release. Run them through test-install.sh.

    test_install.py [unittest arguments]
    test_install.py --mutations   Breaks install.py on purpose, one check at a time. Tests must fail.
"""
import hashlib
import html
import io
import json
import os
import random
import re
import shutil
import signal
import subprocess as sp
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pack

INSTALLER = Path(os.environ.get("INSTALLER") or HERE / "install.py")
VERSION = "0.1.18"
SETTINGS = {"picker": "http://127.0.0.1:45831", "boxaRuntimeMode": "full-access", "hostComposerMode": "auto",
            "claudeContextDisplayLimit": 400000}
PAGE = ('<!doctype html><html><head><meta charset="UTF-8" />\n'
        '<script type="module" crossorigin src="/assets/{entry}"></script></head><body></body></html>\n')
SERVER = {"t3": '#!/bin/sh\n[ $# -eq 0 ] && echo "synthetic T3" && exit\nexec 3<&0\nread -r _ <&3\n',
          "node_modules/a/index.js": "module.exports = 1\n", "lib/readme": "x\n"}
OFFICIAL = {"index.html": PAGE.format(entry="index-OFFICIAL.js"), "favicon.ico": "icon",
            "assets/index-OFFICIAL.js": 'import("./ChatView-OFFICIAL.js")', "assets/ChatView-OFFICIAL.js": "plain()",
            "assets/worker-SAMESAME.js": "worker()", ".vite/manifest.json": "{}"}
CONTEXT = "row(`Boxa scale, model window ${w}`,`Cache (est.)`);let {claudeContextDisplayLimit:l}=p;"
SEND = ("k=`boxa.mode:${a}`;e.data!==`boxa.bridge.ready`;m=`This Project's Boxa is asleep.`;"
        "c=`The message changed while Boxa was being checked.`;")
CLIENT = {"index.html": PAGE.format(entry="index-AAAAAAAA.js"), "favicon.ico": "icon",
          "assets/index-AAAAAAAA.js": 'const d=["assets/ChatView-BBBBBBBB.js"];import("./ChatView-BBBBBBBB.js")',
          "assets/ChatView-BBBBBBBB.js": 'import{b}from"./boxa-CCCCCCCC.js";d({usage:{liveTokenUsage:a}});'
                                         "if(!await e.boxa.beforeSend({selection:s}))return;if(e.boxa.modeChanged())f()",
          "assets/boxa-CCCCCCCC.js": f"{CONTEXT}{SEND}r(e.liveTokenUsage)",
          "assets/worker-SAMESAME.js": "worker()", ".vite/manifest.json": "{}"}
for build in (OFFICIAL, CLIENT):
    build[".vite/manifest.json"] = json.dumps({path: {"file": path} for path in build if path.startswith("assets/")})
# Counts the writes and flushes below the Lab, and the lines that publish and select a pair.
# Really kills the process just before number N.
KILLER = r"""
import os, runpy, signal, sys
stop, root, sys.argv = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
count = 0
def point():
    global count
    count += 1
    if count == stop:
        os.kill(os.getpid(), signal.SIGKILL)
def hook(event, args):
    if event == "open":
        # os.open has no mode. The installer uses it to write a file and to flush one.
        ours = str(args[0]).startswith(root) and (args[1] is None or args[2] & (os.O_WRONLY | os.O_RDWR))
    else:
        ours = event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir")
    if ours:
        point()
def lines(frame, event, arg):
    if event == "line":
        point()
    return lines
sys.addaudithook(hook)
sys.settrace(lambda frame, event, arg: lines if frame.f_code.co_name in ("publish", "write_selection", "clean")
             and frame.f_code.co_filename == sys.argv[0] else None)
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    print("changes", count, file=sys.stderr)
"""


def write(folder, files):
    for path, content in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(content)


def snapshot(folder):
    """Everything except the lock file. Times and inodes show even a rewrite of equal bytes."""
    result = {}
    for path in sorted(folder.rglob("*")):
        info = path.lstat()
        if path.name != "host.lock":
            result[str(path.relative_to(folder))] = (info.st_mode, info.st_ino, info.st_mtime_ns) + (
                (path.read_bytes(),) if path.is_file() else ())
    result.pop("pairs", None)  # its own time changes when staging comes and goes
    return result


def tag_of(page):
    return json.loads(html.unescape(re.search(r'<meta name="boxa-lab" content="([^"]*)">', page)[1]))


class Release:
    """The directory a user would download into, with the trust record outside it."""

    def __init__(self, base):
        self.base = base
        shutil.rmtree(base, ignore_errors=True)
        (base / "download").mkdir(parents=True)
        self.server = base / "download/t3.tar.gz"
        source = base / "official/t3-linux-x64"
        write(source, SERVER)
        write(source / "client", OFFICIAL)
        (source / "t3").chmod(0o755)
        shutil.copy("/bin/sleep", source / "lib/helper")
        with tarfile.open(self.server, "w:gz") as tar:
            tar.add(source, "t3-linux-x64")
        self.source = source
        self.settings = base / "settings.json"
        self.settings.write_text(json.dumps(SETTINGS))

    def package(self, client, number=1, **changes):
        dist = self.base / "dist"
        shutil.rmtree(dist, ignore_errors=True)
        write(dist, client)
        out = self.base / f"download/{number}"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        meta = {"release": f"{VERSION}-boxa.{number}", "modules": ["threadContext", "send"],
                "t3": {"version": VERSION, "commit": "0" * 40, "serverSha256": pack.sha256(self.server)}, **changes}
        trust = pack.pack(dist, meta, dict.fromkeys(pack.DOCS, b"text\n"), out)
        return self.trusted(out / trust["archive"], trust)

    def trusted(self, archive, trust):
        self.trust = {**trust, "archiveSize": archive.stat().st_size, "archiveSha256": pack.sha256(archive)}
        file = self.base / "trust.json"
        file.write_text(json.dumps(self.trust))
        return ["--archive", archive, "--trust", file, "--server", self.server, "--settings", self.settings]


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.lab = self.home / "lab"
        self.release = Release(self.home / "release")

    def run_installer(self, *args, code=0):
        result = sp.run([sys.executable, "-I", INSTALLER, "--root", self.lab, *map(str, args)],
                        capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def compiled_lab(self):
        """A Lab as launch.py and web_hooks.py leave it, with data."""
        runtime = self.lab / f"runtime-{VERSION}"
        self.lab.mkdir(mode=0o700, exist_ok=True)
        shutil.copytree(self.release.source, runtime)
        names = {}
        for kind in ("chat", "wake", "lab"):
            content = f"globalThis.boxaLab.{kind}()"
            names[kind] = f"assets/boxa-{kind}-{hashlib.sha256(content.encode()).hexdigest()[:16]}.js"
            write(runtime / "client", {names[kind]: content})
        imports = json.dumps({"imports": {"/assets/ChatView-OFFICIAL.js": f"/{names['chat']}"}})
        entry = '<script type="module"'
        (runtime / "client/index.html").write_text(OFFICIAL["index.html"].replace(
            entry, f'<script type="importmap">{imports}</script><script src="/{names["wake"]}"></script>'
                   f'<script defer src="/{names["lab"]}"></script>{entry}'))
        write(self.lab / "data", {"userdata/statev2.sqlite": "threads", "boxa-t3-version": VERSION + "\n"})
        return runtime

    def installed(self):
        """Compiled Lab as the previous pair, package 1 as the current one."""
        self.runtime = self.compiled_lab()
        self.first = self.release.package(CLIENT)
        self.run_installer("install", *self.first)
        return self.selection()

    def second(self, **files):
        return self.release.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()", **files}, 2)

    def renamed(self, files):
        """A build with these changes gets other file names, as from a real bundler."""
        text = json.dumps({**CLIENT, **files})
        for old, new in (("A" * 8, "E" * 8), ("B" * 8, "F" * 8), ("C" * 8, "G" * 8)):
            text = text.replace(old, new)
        return self.release.package(json.loads(text), 2)

    def selection(self):
        file = self.lab / "selection.json"
        return json.loads(file.read_text()) if file.exists() else None

    def server(self):
        """The selected server really starts."""
        path = self.run_installer("binary").strip()
        self.assertEqual(sp.check_output([path], text=True), "synthetic T3\n")
        return path

    def refused(self, message, *args):
        """The command fails with this message, nothing changed and the old selection still works."""
        before = snapshot(self.lab)
        output = self.run_installer(*args, code=1)
        self.assertRegex(output, message)
        self.assertNotIn("Traceback", output)
        self.assertEqual(snapshot(self.lab), before)
        self.assertEqual(json.loads(self.run_installer("status"))["leftovers"], [])
        return output


class Install(Case):
    def test_clean_lab(self):
        self.run_installer("install", *self.release.package(CLIENT))
        selection = self.selection()
        self.assertIsNone(selection["previous"])
        folder = Path(self.server()).parent
        self.assertEqual(folder, self.lab / "pairs" / selection["current"])
        page = (folder / "client/index.html").read_text()
        self.assertEqual(tag_of(page), {"claudeContextDisplayLimit": 400000, "send": {
            key: SETTINGS[key] for key in ("picker", "boxaRuntimeMode", "hostComposerMode")}})
        for path, content in CLIENT.items():
            if path != "index.html":
                self.assertEqual((folder / "client" / path).read_text(), content)
        # The server's ETag is size and time, so the archive's time 0 must not survive.
        self.assertGreater((folder / "client/favicon.ico").stat().st_mtime, time.time() - 600)
        self.assertTrue((folder / "client-release/NOTICE.md").is_file())
        self.refused("no previous pair", "rollback")

    def test_existing_lab_stays_as_it_is_and_becomes_previous(self):
        runtime = self.compiled_lab()
        before = snapshot(self.lab)
        self.run_installer("install", *self.release.package(CLIENT))
        after = snapshot(self.lab)
        self.assertEqual(before, {path: after[path] for path in before})
        selection = self.selection()
        self.assertTrue(selection["previous"].startswith("compiled-"))
        self.run_installer("rollback")
        self.assertEqual(self.server(), f"{runtime}/t3")
        self.run_installer("rollback")
        self.assertEqual(self.selection(), selection)
        self.assertEqual(self.server(), f"{self.lab}/pairs/{selection['current']}/t3")
        self.assertEqual(snapshot(self.lab).keys(), after.keys())

    def test_repeat_changes_nothing(self):
        self.installed()
        before = snapshot(self.lab)
        self.assertIn("Already installed", self.run_installer("install", *self.first))
        self.assertEqual(snapshot(self.lab), before)

    def test_install_after_rollback_selects_the_candidate_again(self):
        selection = self.installed()
        self.run_installer("rollback")
        self.assertIn("Selected again", self.run_installer("install", *self.first))
        self.assertEqual(self.selection(), selection)

    def test_next_release_keeps_one_previous(self):
        first = self.installed()
        before = snapshot(self.runtime)
        self.run_installer("install", *self.second())
        second = self.selection()
        self.assertEqual(second["previous"], first["current"])
        self.assertEqual(sorted(os.listdir(self.lab / "pairs")), sorted(second[k] for k in ("current", "previous")))
        self.assertEqual(snapshot(self.runtime), before)

    def test_next_build_with_other_file_names(self):
        self.installed()
        self.run_installer("install", *self.renamed({}))
        self.server()

    def test_changed_settings_make_a_new_pair(self):
        first = self.installed()
        self.release.settings.write_text(json.dumps({**SETTINGS, "hostComposerMode": "approval-required"}))
        self.run_installer("install", *self.first)
        self.assertEqual(self.selection()["previous"], first["current"])
        page = Path(self.server()).with_name("client") / "index.html"
        self.assertEqual(tag_of(page.read_text())["send"]["hostComposerMode"], "approval-required")

    def test_server_directory_needs_its_own_digest(self):
        args = self.release.package(CLIENT)
        args[args.index("--server") + 1] = self.release.source
        (self.lab / "pairs").mkdir(parents=True)
        self.lab.chmod(0o700)
        self.refused("no serverTreeSha256", "install", *args)
        digest = self.run_installer("server-digest", self.release.server, "--sha256", pack.sha256(self.release.server))
        trust = args[args.index("--trust") + 1]
        trust.write_text(json.dumps({**self.release.trust, "serverTreeSha256": digest.strip()}))
        helper = self.release.source / "node_modules/a/index.js"
        original = helper.read_text()
        helper.write_text(original.replace("1", "2"))
        self.refused("not the official server", "install", *args)
        helper.write_text(original)
        self.run_installer("install", *args)
        self.server()


class Refusals(Case):
    """Each starts from a working Lab with two pairs and must leave it exactly so."""

    def setUp(self):
        super().setUp()
        self.names = self.installed()
        self.old = self.server()

    def tearDown(self):
        self.assertEqual(self.selection(), self.names)
        self.assertEqual(self.server(), self.old)
        self.run_installer("rollback")
        self.assertEqual(self.server(), f"{self.runtime}/t3")

    def test_truncated_archive(self):
        args = self.second()
        args[1].write_bytes(args[1].read_bytes()[:-50])
        self.refused("bytes instead of", "install", *args)
        # Even a record made from the truncated file does not help.
        self.refused("Error|misses", "install", *self.release.trusted(args[1], self.release.trust))

    def test_one_changed_byte(self):
        args = self.second()
        data = bytearray(args[1].read_bytes())
        data[len(data) // 2] ^= 1
        args[1].write_bytes(data)
        self.refused("SHA-256", "install", *args)

    def test_wrong_server_version(self):
        args = self.second()
        args[3].write_text(json.dumps({**self.release.trust, "t3Version": "0.1.17"}))
        self.refused("runs another server", "install", *args)
        self.lab.joinpath("data/boxa-t3-version").write_text("0.1.16\n")
        for command in (["install", *self.second()], ["rollback"], ["binary"], ["check"]):
            self.refused("belongs to T3 0.1.16", *command)
        self.lab.joinpath("data/boxa-t3-version").unlink()
        self.refused("unknown version", "rollback")
        self.lab.joinpath("data/boxa-t3-version").write_text(VERSION)

    def test_package_for_another_server(self):
        meta = {"version": "0.1.17", "serverSha256": pack.sha256(self.release.server)}
        args = self.release.package(CLIENT, 2, t3=meta)
        args[3].write_text(json.dumps({**self.release.trust, "t3Version": VERSION}))
        self.refused("another t3Version", "install", *args)

    def test_wrong_server_digest(self):
        args = self.second()
        other = self.home / "other.tar.gz"
        other.write_bytes(self.release.server.read_bytes() + b"\0")
        args[5] = other
        self.refused("SHA-256", "install", *args)

    def edited(self, edit):
        """The package with changed tar members and a trust record that accepts the new archive."""
        args = self.second()
        with tarfile.open(args[1]) as tar:
            entries = [(member, tar.extractfile(member).read() if member.isfile() else None) for member in tar]
        with tarfile.open(args[1], "w:gz") as tar:
            for member, content in edit(entries):
                tar.addfile(member, None if content is None else io.BytesIO(content))
        return self.release.trusted(args[1], self.release.trust)

    def test_missing_asset(self):
        args = self.edited(lambda entries: [e for e in entries if e[0].name != "client/assets/new-DDDDDDDD.js"])
        self.refused("new-DDDDDDDD.js does not match the package manifest", "install", *args)

    def test_asset_lost_before_packing(self):
        for lost in ({"file": "assets/lazy-LOSTLOST.js"}, {"file": "favicon.ico", "css": ["assets/lazy-LOSTLOST.css"]}):
            with self.subTest(lost=lost):
                self.refused("without a file of its build: assets/lazy-LOSTLOST", "install",
                             *self.second(**{".vite/manifest.json": json.dumps({"lazy": lost})}))

    def test_changed_asset_behind_a_trusted_archive(self):
        def edit(entries):
            return [(m, c.replace(b"new", b"NEW") if m.name.endswith("DDDDDDDD.js") else c) for m, c in entries]
        self.refused("new-DDDDDDDD.js does not match", "install", *self.edited(edit))

    def test_changed_asset_with_a_matching_manifest(self):
        def edit(entries):
            old, new = (hashlib.sha256(content).hexdigest().encode() for content in (b"new()", b"NEW()"))
            return [(m, c and c.replace(b"new()", b"NEW()").replace(old, new)) for m, c in entries]
        self.refused("does not have the digest in the trust record", "install", *self.edited(edit))

    def test_unexpected_members(self):
        def member(name, kind=tarfile.REGTYPE, link=""):
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.size = kind, link, 1 if kind == tarfile.REGTYPE else 0
            return info, b"x" if kind == tarfile.REGTYPE else None
        for message, extra in (
                ("does not match the package manifest", member("client/assets/extra.js")),
                ("unexpected file: trust.json", member("trust.json")), ("unexpected file: t3", member("t3")),
                ("unsafe path", member("client/../../../outside")), ("unsafe path", member("/tmp/outside")),
                ("unsafe path", member("client/./a.js")), ("unsafe path", member("client\\a.js")),
                ("twice", member("client/favicon.ico")),
                ("link or a special file", member("client/a", tarfile.SYMTYPE, "/etc/passwd")),
                ("link or a special file", member("client/a", tarfile.LNKTYPE, "client/favicon.ico")),
                ("link or a special file", member("client/a", tarfile.FIFOTYPE)),
                ("link or a special file", member("client/a", tarfile.CHRTYPE))):
            with self.subTest(name=extra[0].name, kind=extra[0].type):
                self.refused(message, "install", *self.edited(lambda entries: [*entries, extra]))
        self.assertFalse(Path("/tmp/outside").exists())

    def test_package_cannot_vouch_for_itself(self):
        boxa = self.second()
        boxa_trust = boxa[3].read_text()
        # An attacker's package: consistent inside, with its own trust record beside it and in its description.
        evil = self.release.package({**CLIENT, "assets/new-DDDDDDDD.js": "steal()"}, 2,
                                    trusted=True, archiveSha256="0" * 64)
        shutil.copy(evil[3], evil[1].with_name("trust.json"))
        evil[3].write_text(boxa_trust)
        self.refused("instead of", "install", *evil)

    def test_missing_or_invalid_settings(self):
        args = self.second()
        self.release.settings.unlink()
        self.refused("Lab settings file is missing", "install", *args)
        for key, value in [(key, None) for key in SETTINGS] + [
                ("picker", "http://localhost:45831"), ("picker", "http://127.0.0.1:99999"),
                ("hostComposerMode", "full-access"), ("claudeContextDisplayLimit", True), ("extra", 1)]:
            changed = {k: v for k, v in {**SETTINGS, key: value}.items() if v is not None}
            self.release.settings.write_text(json.dumps(changed))
            with self.subTest(key=key, value=value):
                self.refused(key if key != "extra" else "unknown key", "install", *args)
        self.release.settings.write_text(json.dumps(SETTINGS))

    def test_missing_module(self):
        chat, module = "assets/ChatView-BBBBBBBB.js", "assets/boxa-CCCCCCCC.js"
        for message, files in (
                ("send module .text", {module: CONTEXT + "r(e.liveTokenUsage)"}),
                ("threadContext module .text", {module: SEND + "r(e.liveTokenUsage)"}),
                ("send module .wired", {chat: CLIENT[chat].replace("beforeSend", "other")}),
                ("send module .wired", {chat: CLIENT[chat].replace("modeChanged", "other")}),
                ("threadContext module .wired", {chat: CLIENT[chat].replace("liveTokenUsage:", "other:")}),
                # Built, but no page loads it.
                ("module .text", {chat: CLIENT[chat].replace("./boxa-CCCCCCCC.js", "./none.js")})):
            with self.subTest(message=message, files=list(files)):
                self.refused(message, "install", *self.renamed(files))
        args = self.second()
        args[3].write_text(json.dumps({**self.release.trust, "modules": ["send"]}))
        self.refused("exactly the modules", "install", *args)

    def test_plain_t3_client(self):
        self.refused("must not run on plain T3", "install", *self.release.package(OFFICIAL, 2))

    def test_client_with_compiled_hooks(self):
        page = PAGE.format(entry="index-AAAAAAAA.js")
        for files in ({"assets/legacy-EEEEEEEE.js": "globalThis.boxaLab={}"},
                      {"index.html": page.replace("</head>", '<script type="importmap">{}</script></head>')},
                      {"assets/boxa-wake-0123456789abcdef.js": ""}):
            with self.subTest(files=list(files)):
                self.refused("already has the Lab's compiled hooks", "install", *self.second(**files))

    def test_same_immutable_name_with_other_bytes(self):
        self.refused("would mix two clients", "install", *self.second(**{"assets/worker-SAMESAME.js": "other()"}))

    def test_running_lab(self):
        args = self.second()
        processes = ([self.old, "--base-dir", f"{self.lab}/data", "--port", "1"],
                     [f"{Path(self.old).parent}/lib/helper", "60"])
        for command in processes:
            process = sp.Popen(command, stdin=sp.PIPE)
            try:
                time.sleep(.2)
                for attempt in (["install", *args], ["rollback"]):
                    self.refused(f"Lab is running .process {process.pid}", *attempt)
            finally:
                process.kill()
                process.communicate()
        # The same name elsewhere and a stale PID file do not count.
        other = self.home / "t3"
        shutil.copy("/bin/sleep", other)
        process = sp.Popen([other, "60"])
        (self.lab / "host.pid").write_text(str(process.pid))
        try:
            self.run_installer("rollback")
            self.run_installer("rollback")
        finally:
            process.kill()
            process.wait()

    def test_lab_being_started(self):
        holder = sp.Popen(["flock", self.lab / "host.lock", "cat"], stdin=sp.PIPE)
        time.sleep(.2)
        self.refused("started, stopped or installed right now", "rollback")
        holder.communicate()


class Damage(Case):
    def damage(self, folder):
        """One kind of damage at a time, undone after each."""
        changes = {"t3": "changed", "node_modules/a/index.js": "module.exports = 2\n",
                   "client/favicon.ico": "ICON", "client/index.html": None, "extra": "x"}
        for path, content in changes.items():
            file = folder / path
            old = file.read_bytes() if file.exists() else None
            if content is None:
                file.unlink()
            else:
                file.write_text(content)
            yield path
            if old is None:
                file.unlink()
            else:
                file.write_bytes(old)
                file.chmod(0o755 if path == "t3" else 0o600)

    def test_damaged_current(self):
        names = self.installed()
        folder = self.lab / "pairs" / names["current"]
        for path in self.damage(folder):
            with self.subTest(path=path):
                self.assertNotIn(f"{folder}/t3\n", self.refused("client|t3|index.js|extra", "binary"))
                self.refused("Run rollback to use", "check")
                self.refused("Run rollback to use compiled-", "install", *self.second())
        self.server()
        # Settings removed from the page make a plain client, which is damage too.
        page = folder / "client/index.html"
        page.write_text(CLIENT["index.html"])
        self.refused("wrong size|changed bytes", "binary")
        (folder / "pair.json").write_text("{}")
        self.assertIn("pair.json has changed bytes", self.run_installer("status"))
        self.refused("pair.json has changed bytes", "binary")
        self.run_installer("rollback")
        self.assertEqual(self.server(), f"{self.runtime}/t3")
        self.refused("damaged|changed bytes", "rollback")
        self.run_installer("install", *self.release.package(CLIENT))
        self.assertTrue(self.selection()["previous"].startswith("compiled-"))
        self.assertNotEqual(self.selection()["current"], names["current"])
        self.server()

    def test_damaged_previous(self):
        names = self.installed()
        old = self.server()
        hook = next((self.runtime / "client/assets").glob("boxa-wake-*"))
        for path in [*self.damage(self.runtime)]:
            pass
        for path in self.damage(self.runtime):
            with self.subTest(path=path):
                self.refused("client|t3|index.js|extra", "rollback")
                self.refused("no way back", "check")
                self.assertEqual(self.server(), old)
        content = hook.read_text()
        hook.write_text(content + " ")
        self.refused("changed bytes", "rollback")
        hook.write_text(content)
        page = self.runtime / "client/index.html"
        hooked = page.read_text()
        page.write_text(OFFICIAL["index.html"])
        self.refused("must not run on plain T3", "rollback")
        page.write_text(hooked)
        self.run_installer("rollback")
        self.assertEqual(self.selection()["previous"], names["current"])

    def test_no_retained_pair_works(self):
        self.run_installer("install", *self.release.package(CLIENT))
        (self.lab / "pairs" / self.selection()["current"] / "t3").write_text("changed")
        self.refused("Install again", "check")
        self.run_installer("install", *self.release.package(CLIENT))
        self.assertIsNone(self.selection()["previous"])
        self.server()

    def test_plain_or_unknown_runtime_is_not_adopted(self):
        runtime = self.compiled_lab()
        (self.lab / "pairs").mkdir()
        page = runtime / "client/index.html"
        hooked = page.read_text()
        page.write_text(OFFICIAL["index.html"])
        args = self.release.package(CLIENT)
        self.refused("no compiled Lab hooks", "install", *args)
        page.write_text(hooked)
        (runtime / "client/favicon.ico").write_text("ICON")
        self.refused("changed bytes", "install", *args)
        self.assertIsNone(self.selection())

    def test_damaged_selection(self):
        self.installed()
        for content in ("{", '{"schema": 1, "current": "../data"}'):
            (self.lab / "selection.json").write_text(content)
            before = snapshot(self.lab)
            for command in (["install", *self.second()], ["rollback"], ["binary"], ["check"]):
                self.assertRegex(self.run_installer(*command, code=1), "selection")
            self.assertEqual(snapshot(self.lab), before)


class Kill(Case):
    def attempt(self, args, stop):
        lab = self.lab
        return sp.run([sys.executable, "-I", "-c", KILLER, str(stop), str(lab), INSTALLER, "--root", lab,
                       *map(str, args)], capture_output=True, text=True, timeout=120)

    def sweep(self, command, before, after):
        """Kills the command at every counted point. The Lab works at once and finishes later."""
        saved = self.home / "saved"
        sp.run(["cp", "-a", self.lab, saved], check=True)
        old = self.selection()["current"] if self.selection() else None
        counted = self.attempt(command, 0)
        self.assertEqual(counted.returncode, 0, counted.stderr)
        total = int(re.search(r"changes (\d+)", counted.stderr)[1])
        switched, states = 0, []
        for stop in range(1, total + 1):
            shutil.rmtree(self.lab)
            sp.run(["cp", "-a", saved, self.lab], check=True)
            self.assertEqual(self.attempt(command, stop).returncode, -signal.SIGKILL)
            selection = self.selection()
            current = selection["current"] if selection else None
            with self.subTest(stop=stop):
                if current == old:
                    self.assertEqual(switched, 0, "went back after the switch")
                    before()
                else:
                    if not switched:
                        # The kill one change earlier hit the finished pair just before the switch.
                        switched = stop
                        self.assertRegex(states[-1], r"\d complete")
                    after()
                staged = sum(name.startswith(".staging") for name in os.listdir(self.lab / "pairs")) \
                    if (self.lab / "pairs").exists() else 0
                pairs = len(os.listdir(self.lab / "pairs")) - staged if (self.lab / "pairs").exists() else 0
                states.append(f"{pairs} complete, {staged} staged")
                self.run_installer(*command)
                if command[0] == "install":
                    after()
                    self.assertEqual(json.loads(self.run_installer("status"))["leftovers"], [])
                    self.assertFalse((self.lab / "selection.json.new").exists())
        self.assertGreater(switched, 1)
        print(f"\n  {command[0]}: {total} kill points, switched from point {switched}, "
              f"states {sorted(set(states))}", file=sys.stderr)

    def test_every_change_of_an_install_over_the_compiled_lab(self):
        runtime = self.compiled_lab()
        (self.lab / "pairs").mkdir(mode=0o700)
        old = snapshot(runtime), snapshot(self.lab / "data")

        def before():
            self.assertIsNone(self.selection())
            self.assertEqual([files(s) for s in (snapshot(runtime), snapshot(self.lab / "data"))],
                             [files(s) for s in old])

        def after():
            self.assertIn("/pairs/", self.server())
            self.run_installer("check")
        self.sweep(["install", *self.release.package(CLIENT)], before, after)

    def test_every_change_of_an_update(self):
        names = self.installed()

        def before():
            self.assertEqual(self.selection(), names)
            self.run_installer("check")
            self.server()

        def after():
            self.assertEqual(self.selection()["previous"], names["current"])
            self.run_installer("check")
            self.server()
        self.sweep(["install", *self.second()], before, after)

    def test_every_change_of_a_rollback(self):
        names = self.installed()

        def before():
            self.assertEqual(self.selection(), names)
            self.run_installer("check")

        def after():
            self.assertEqual(self.selection()["previous"], names["current"])
            self.run_installer("check")
        self.sweep(["rollback"], before, after)

    def test_random_moments(self):
        """From outside, so it also hits the middle of a write."""
        names = self.installed()
        args = [sys.executable, "-I", INSTALLER, "--root", self.lab, "install", *map(str, self.second())]
        killed = 0
        for _ in range(40):
            process = sp.Popen(args, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
            time.sleep(random.uniform(.03, .2))
            process.kill()
            killed += process.wait() == -signal.SIGKILL
            self.run_installer("check")
            self.server()
            if self.selection() != names:
                shutil.rmtree(self.lab)
                self.installed()
                names = self.selection()
                args[-8:] = map(str, ["--archive", *self.second()[1:]])
        self.assertGreater(killed, 10)
        self.run_installer("install", *self.second())
        self.assertEqual(json.loads(self.run_installer("status"))["leftovers"], [])


def files(state):
    """A snapshot without inodes and times, which a copied Lab does not keep."""
    return {path: (value[0], *value[3:]) for path, value in state.items()}


class Guard(Case):
    def test_mounted_or_redirected_root(self):
        self.lab.mkdir()
        (self.home / "link").symlink_to(self.lab)
        for root, message in ((self.home / "link", "redirected"), (Path("/mounted/lab"), "mounted from outside")):
            if root.parent.exists():
                self.lab = root
                self.assertRegex(self.run_installer("status", code=1), message)


MUTATIONS = [  # (what is broken, code, replacement, tests that must fail)
    ("archive digest", 'need(hashed.hexdigest() == digest,', 'need(True,', "Refusals"),
    ("archive size", "need(size in (None, total),", "need(True,", "Refusals.test_truncated_archive"),
    ("manifest", "need(manifest.get(path) == client.get(path),", "need(True,", "Refusals.test_missing_asset"),
    ("client digest", 'need(tree_digest(client) == trust["clientDigest"],', "need(True,",
     "Refusals.test_changed_asset_with_a_matching_manifest"),
    ("unsafe paths", 'part in ("", ".", "..")', 'part in ()', "Refusals.test_unexpected_members"),
    ("duplicates", "need(path not in seen,", "need(True,", "Refusals.test_unexpected_members"),
    ("links", "tarfile.DIRTYPE) and not", "tarfile.DIRTYPE, tarfile.LNKTYPE) and not", "Refusals.test_unexpected_members"),
    ("package metadata", "need(value == trust[name],", "need(True,", "Refusals.test_package_for_another_server"),
    ("data version", 'need(version == pair["t3Version"],', "need(True,", "Refusals.test_wrong_server_version"),
    ("module wiring", '"wired": [rb"\\.beforeSend\\(", rb"\\.modeChanged\\(\\)"]', '"wired": []',
     "Refusals.test_missing_module"),
    ("build's file list", "need(built and built <= files.keys(),", "need(True,",
     "Refusals.test_asset_lost_before_packing"),
    ("only loaded code", "for content in loaded.values()", "for content in scripts.values()",
     "Refusals.test_missing_module"),
    ("compiled hooks", "any(mark in (content or b\"\") for mark in COMPILED_MARKS)", "False",
     "Refusals.test_client_with_compiled_hooks"),
    ("immutable names", "or not IMMUTABLE.fullmatch(path)", "or True", "Refusals.test_same_immutable_name_with_other_bytes"),
    ("running Lab", "need(not found,", "need(True,", "Refusals.test_running_lab"),
    ("lock", "fcntl.LOCK_EX | fcntl.LOCK_NB", "fcntl.LOCK_SH | fcntl.LOCK_NB if False else fcntl.LOCK_UN",
     "Refusals.test_lab_being_started"),
    ("file digests", 'need(digest == file["sha256"],', "need(True,", "Damage"),
    ("extra files", '("has unexpected", found.keys() - expected.keys())', '("has unexpected", set())', "Damage"),
    ("pair.json digest", "need(hashlib.sha256(content).hexdigest()[:16] == PAIR.fullmatch(name)[1],", "need(True,",
     "Damage.test_damaged_current"),
    ("plain runtime", "need(len(tags) == 1,", "tags = tags or [(b'{\"imports\":{\"/a\":\"/b\"}}', b'a', b'b')]; need(True,",
     "Damage.test_plain_or_unknown_runtime_is_not_adopted"),
    ("atomic switch", 'new = root / "selection.json.new"', 'new = root / "selection.json"', "Kill.test_every_change_of_a_rollback"),
    ("switch before the pair", "    stage.rename(root / \"pairs\" / name)\n",
     "    (root / 'selection.json').write_text(json.dumps({'schema': 1, 'current': name, 'previous': None}))\n"
     "    stage.rename(root / \"pairs\" / name)\n", "Kill.test_every_change_of_an_update"),
    ("cleaning", "        shutil.rmtree(path)\n", "        pass\n", "Kill.test_every_change_of_an_update"),
]


def mutations(part=0, parts=1):
    source = INSTALLER.read_text()
    missed = 0
    for what, old, new, tests in MUTATIONS[part::parts]:
        if source.count(old) != 1:
            sys.exit(f"{what}: the code to break is there {source.count(old)} times")
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder, "install.py")
            broken.write_text(source.replace(old, new))
            result = sp.run([sys.executable, __file__, "-f", tests],
                            env={**os.environ, "INSTALLER": str(broken)}, capture_output=True, text=True)
        failed = re.findall(r"^(?:FAIL|ERROR): (\w+)", result.stderr, re.M)
        why = re.findall(r"^[\w.]*(?:Error|Exception): .*", result.stderr, re.M)
        missed += not failed
        print(f"without {what}: " + (f"{failed[0]} fails: {why[0][:150]}" if failed else "NOT NOTICED"), flush=True)
    sys.exit(bool(missed))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--mutations"]:  # or --mutations 0 4 for the first of four parts
        mutations(*map(int, sys.argv[2:]))
    unittest.main()
