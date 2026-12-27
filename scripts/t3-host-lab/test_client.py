"""Check the private client against the real pinned release, when it is cached.

Set T3_RELEASE to an unpacked official release to use another copy. Nothing
here starts T3 or reads a Lab."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import launch
import preferences
import t3
import t3_web
import web_hooks

RELEASE = Path(os.environ.get("T3_RELEASE") or t3.CACHE / t3.VERSION)


@unittest.skipUnless((RELEASE / "client/index.html").is_file(), "Pinned T3 release is not cached")
class PinnedClient(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.enterContext(patch.object(preferences, "FILE", self.home / "preferences.json"))
        # Only the files the port reads, so each test can change its own copy.
        self.source = self.home / "source"
        for rel in ("index.html", web_hooks.CHAT, web_hooks.TERMINAL_MODULE):
            (self.source / "client" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(RELEASE / "client" / rel, self.source / "client" / rel)
        (self.source / "t3").touch()
        self.client = self.source / "client"
        self.html = (self.client / "index.html").read_bytes()

    def build(self):
        return web_hooks.build(self.client, self.html)

    def test_pinned_client_builds_valid_modules_and_keeps_the_original(self):
        before = {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()}
        self.assertEqual(hashlib.sha256(self.html).hexdigest(), launch.HTML_SHA)
        files = self.build()
        self.assertEqual(len(files), 4)
        self.assertEqual(files[-1][0], "index.html")
        page = files[-1][1].decode()
        self.assertLess(page.index('type="importmap"'), page.index('type="module"'))
        for rel, content in files[:-1]:
            self.assertIn("/" + rel, page)
            module = self.home / "check.mjs"
            module.write_bytes(content)
            sp.run(["node", "--check", module], check=True, capture_output=True, timeout=30)
        self.assertEqual(before, {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()})

    def test_send_gate_and_terminal_run_inside_the_compiled_client(self):
        chat = next(content for rel, content in self.build() if rel.startswith("assets/boxa-chat-"))
        (self.home / "chat.js").write_bytes(chat)
        sp.run(["node", HERE / "test_client.cjs", self.home / "chat.js"], check=True, timeout=30)

    def test_any_changed_or_ambiguous_client_is_refused(self):
        chat, terminal = self.client / web_hooks.CHAT, self.client / web_hooks.TERMINAL_MODULE
        for file in (chat, terminal):
            data = file.read_bytes()
            file.write_bytes(data + b"\n")
            with self.subTest(file=file.name), self.assertRaises(RuntimeError):
                self.build()
            file.write_bytes(data)
        with self.assertRaises(RuntimeError):
            web_hooks.build(self.client, self.html.replace(web_hooks.HEAD, web_hooks.HEAD * 2))
        # Even an accepted digest does not excuse a missing or repeated place.
        data = chat.read_bytes()
        for place in (web_hooks.SEND, web_hooks.SEND_KEY, web_hooks.SEND_ARGS, web_hooks.MODE,
                      web_hooks.TERMINAL_NEW, web_hooks.SCRIPT_WRITE, web_hooks.PROVIDERS):
            for change in (b"", place.encode() * 2):
                chat.write_bytes(data.replace(place.encode(), change))
                with self.subTest(place=place[:30], repeated=bool(change)), \
                        patch.object(web_hooks, "CHAT_SHA", hashlib.sha256(chat.read_bytes()).hexdigest()), \
                        self.assertRaises(RuntimeError):
                    self.build()

    def test_refused_client_leaves_every_runtime_alone(self):
        lab = self.home / "lab"
        lab.mkdir()
        with patch.object(launch, "LAB", lab), patch.object(t3, "runtime", return_value=self.source), \
                patch.object(preferences, "desktop", return_value=None):
            chat = self.client / web_hooks.CHAT
            data = chat.read_bytes()
            chat.write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                launch.private_runtime()
            self.assertEqual(list(lab.iterdir()), [])
            chat.write_bytes(data)
            self.assertEqual(launch.private_runtime(), lab / f"runtime-{t3.VERSION}" / "t3")
            state = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in lab.rglob("*") if p.is_file()}
            self.assertIn(b"importmap", (lab / f"runtime-{t3.VERSION}/client/index.html").read_bytes())
            chat.write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                launch.private_runtime()
            self.assertEqual(state, {p: (p.read_bytes(), p.stat().st_mtime_ns)
                                     for p in lab.rglob("*") if p.is_file()})

    def test_standard_boxa_web_replaces_only_its_hosted_origin(self):
        root = RELEASE / "client"
        _, name, data = t3_web.prepare_client(root, (t3.VERSION, t3.SHA256))
        self.assertEqual(data.count(b"function Hon(){return window.location.origin}"), 1)
        self.assertEqual(name, t3_web.BUNDLE)
        # The general path for a separately selected release finds the same place.
        self.assertEqual(t3_web.prepare_client(root, (t3.VERSION, "0" * 64))[1:], (name, data))


if __name__ == "__main__":
    unittest.main()
