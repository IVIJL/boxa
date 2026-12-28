"""Tests of the choice of the web client, with a small synthetic release. Run them with test-install.sh.

They use temporary directories only and start no T3."""
import hashlib
import html
import io
import json
import os
import re
import shutil
import signal
import subprocess as sp
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "t3-host-lab"), str(HERE.parent)]
import lab_client
import launch
import pack
import preferences
import t3

VERSION = "0.1.18"
PICKER = "http://127.0.0.1:39831"
OPTIONS = {**preferences.DEFAULTS, **preferences.DESKTOP_DEFAULTS}
SERVER = {"t3": "#!/bin/sh\n", "node_modules/a/index.js": "module.exports = 1\n", "lib/readme": "x\n"}
OFFICIAL = {"index.html": "<head></head>official", "assets/index-OFFICIAL.js": "plain()", "assets/worker-SAMESAME.js": "w()"}
CLIENT = {"index.html": "<head><title>T3</title></head>new", "assets/index-AAAAAAAA.js": "boxa()", "assets/worker-SAMESAME.js": "w()"}
# Kills the process for real just before change number N below the Lab.
KILLER = """
import json, os, signal, sys
from pathlib import Path
stop, here, lab, archive, trust, server, release = int(sys.argv[1]), *sys.argv[2:7], tuple(json.loads(sys.argv[7]))
sys.path.insert(0, here)
import lab_client
lab_client.TRUST = Path(trust)
count = 0
def hook(event, args):
    global count
    writes = event == "open" and str(args[0]).startswith(lab) and (args[1] is None or args[2] & (os.O_WRONLY | os.O_RDWR))
    if writes or event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.chmod"):
        count += 1
        if count == stop:
            os.kill(os.getpid(), signal.SIGKILL)
sys.addaudithook(hook)
lab_client.install(Path(lab), Path(archive), Path(server), release)
"""


def write(folder, files):
    for path, content in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(content)


def snapshot(folder):
    """Times and inodes show even a rewrite of equal bytes."""
    return {str(path.relative_to(folder)): (path.lstat().st_ino, path.lstat().st_mtime_ns,
                                            path.read_bytes() if path.is_file() else None)
            for path in sorted(folder.rglob("*"))}


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.lab = self.home / "lab"
        write(self.lab, {f"runtime-{VERSION}/t3": "compiled", "data/userdata/statev2.sqlite": "threads"})
        self.official = self.home / "official"
        write(self.official, SERVER)
        write(self.official / "client", OFFICIAL)
        (self.official / "t3").chmod(0o755)
        self.release = (VERSION, "5" * 64)
        self.trust_file = self.home / "trust.json"
        self.enterContext(patch.object(lab_client, "TRUST", self.trust_file))

    def package(self, client=None, name="boxa.rc1", **trust):
        dist, out = self.home / f"dist-{name}", self.home / f"out-{name}"
        for folder in (dist, out):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
        write(dist, client or CLIENT)
        server = {"version": VERSION, "serverSha256": self.release[1], "serverTreeSha256": pack.client_digest(
            sorted(pack.manifest(self.official)["files"], key=lambda file: os.fsencode(file["path"])))}
        meta = {"release": f"{VERSION}-{name}", "modules": lab_client.MODULES, "t3": server}
        self.record = {**pack.pack(dist, meta, dict.fromkeys(pack.DOCS, b"text\n"), out), **trust}
        self.trust_file.write_text(json.dumps(self.record))
        return out / self.record["archive"]

    def install(self, archive):
        lab_client.install(self.lab, archive, self.official, self.release)

    def start(self, running=False, **options):
        return lab_client.runtime(self.lab, self.release, PICKER, {**OPTIONS, **options}, running)

    def tag(self):
        page = (self.folder() / "client/index.html").read_text()
        return json.loads(html.unescape(re.search(r'<meta name="boxa-lab" content="([^"]*)">', page)[1]))

    def folder(self):
        return self.lab / "web-client" / lab_client.read_state(self.lab)["installed"]

    def refused(self, message, call, *args):
        """The call fails with this message and changes nothing."""
        before = snapshot(self.lab)
        with self.assertRaisesRegex(RuntimeError, message):
            call(*args)
        after = snapshot(self.lab)
        for state in (before, after):  # its time changes when staging comes and goes
            state.pop("web-client", None)
        self.assertEqual(before, after)


class Choice(Case):
    def test_without_a_choice_the_compiled_client_starts_as_before(self):
        before = snapshot(self.lab)
        with patch.object(launch, "LAB", self.lab), patch.object(launch, "private_runtime", return_value="compiled"):
            self.assertEqual(launch.web_runtime(), "compiled")
            self.assertIn("No new client is installed", launch.check_client())
        self.assertEqual(snapshot(self.lab), before)
        self.refused("Give the path of its package", lab_client.select, self.lab, self.release)

    def test_install_repeat_return_and_select_again(self):
        runtime, data = snapshot(self.lab / f"runtime-{VERSION}"), snapshot(self.lab / "data")
        archive = self.package()
        self.install(archive)
        name = lab_client.chosen(self.lab)
        self.assertTrue(name.startswith(f"{VERSION}-boxa.rc1-"))
        self.assertEqual(self.start(), self.lab / "web-client" / name / "t3")
        self.assertTrue(os.access(self.start(), os.X_OK))
        self.assertEqual(sorted(path.name for path in (self.lab / "web-client").iterdir()), [name, "selected.json"])
        before = snapshot(self.lab)
        self.install(archive)
        self.assertEqual(snapshot(self.lab), before)
        lab_client.compiled(self.lab)
        self.assertIsNone(lab_client.chosen(self.lab))
        self.assertIn("--lab-client new", lab_client.describe(self.lab))
        lab_client.compiled(self.lab)
        archive.unlink()  # not needed any more
        lab_client.select(self.lab, self.release)
        self.assertEqual(lab_client.chosen(self.lab), name)
        self.assertEqual(snapshot(self.lab / f"runtime-{VERSION}"), runtime)
        self.assertEqual(snapshot(self.lab / "data"), data)

    def test_a_wrong_package_does_not_select_the_installed_client(self):
        archive = self.package()
        self.install(archive)
        lab_client.compiled(self.lab)
        whole = archive.read_bytes()
        for content in (b"unrelated", whole[:-50], whole[:200] + bytes([whole[200] ^ 1]) + whole[201:], b""):
            with self.subTest(size=len(content)):
                archive.write_bytes(content)
                self.refused("is not the package", self.install, archive)
                self.assertIsNone(lab_client.chosen(self.lab))
        archive.write_bytes(whole)
        self.trust_file.write_text(json.dumps({**self.record, "archiveSize": len(whole) + 1}))
        self.refused("is not the package", self.install, archive)
        self.trust_file.write_text(json.dumps(self.record))
        self.install(archive)
        self.assertIsNotNone(lab_client.chosen(self.lab))

    def test_preferences_reach_the_next_start_without_an_install(self):
        self.install(self.package())
        served = self.folder() / "client/index.html"
        self.start()
        self.assertEqual(self.tag(), {
            "claudeContextDisplayLimit": 400000,
            "look": dict.fromkeys(lab_client.LOOK, True),
            "send": {"picker": PICKER, "boxaRuntimeMode": "full-access", "hostComposerMode": "approval-required"}})
        self.assertEqual(re.sub("<meta.*>\n", "", served.read_text()), CLIENT["index.html"])
        before = snapshot(self.lab)
        self.start()
        self.assertEqual(snapshot(self.lab), before)
        for running in (False, True):
            self.start(running, showBranch=running, boxaRuntimeMode="approval-required")
            self.assertEqual(self.tag()["look"]["showBranch"], running)
            self.assertEqual(self.tag()["send"]["boxaRuntimeMode"], "approval-required")
        # Auto counts only with HOST agents, as in the compiled client.
        self.start(hostComposerMode="auto")
        self.assertEqual(self.tag()["send"]["hostComposerMode"], "approval-required")
        self.start(hostComposerMode="auto", offerHost=True)
        self.assertEqual(self.tag()["send"]["hostComposerMode"], "auto")
        after = snapshot(self.lab)
        own = f"web-client/{self.folder().name}/client"
        changed = {path for path in before if before[path] != after[path]} - {"web-client"}
        self.assertEqual(changed, {own, own + "/index.html"})

    def test_a_newer_package_replaces_the_installed_one(self):
        self.install(self.package())
        old = self.folder()
        newer = self.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()"}, "boxa.rc2")
        self.refused("not the package", self.install, self.home / f"out-boxa.rc1/t3-lab-client-{VERSION}-boxa.rc1.tar.gz")
        self.start()  # what is installed does not depend on the present trust record
        self.install(newer)
        self.assertFalse(old.exists())
        self.assertIn("rc2", lab_client.describe(self.lab))

    def test_the_command_reaches_the_launcher(self):
        with patch.object(t3.os, "execv") as run, patch.object(sys, "argv", ["t3.py", "--lab-client", "x y.tar.gz"]):
            run.side_effect = SystemExit
            with self.assertRaises(SystemExit):
                t3.main()
            self.assertEqual(run.call_args.args[1][-1], "--client=x y.tar.gz")
        calls = []
        with patch.object(launch, "LAB", self.lab), patch.object(launch, "private_runtime", lambda: calls.append("ready")), \
                patch.object(t3, "runtime", return_value=self.official), patch.object(t3, "SHA256", self.release[1]), \
                patch("sys.stdout", io.StringIO()):
            for choice in (str(self.package()), "compiled", "new"):
                launch.switch_client(choice)
                self.assertEqual(lab_client.chosen(self.lab) is None, choice == "compiled")
        self.assertEqual(calls, ["ready"] * 3)


class Refusals(Case):
    def setUp(self):
        super().setUp()
        self.install(self.package())
        self.addCleanup(self.start)  # the old choice still works after every refusal

    def edited(self, edit):
        """A newer package with other tar members, which the trust record accepts."""
        archive = self.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()"}, "boxa.rc2")
        with tarfile.open(archive) as tar:
            entries = [(member, tar.extractfile(member).read() if member.isfile() else None) for member in tar]
        with tarfile.open(archive, "w:gz") as tar:
            for member, content in edit(entries):
                tar.addfile(member, None if content is None else io.BytesIO(content))
        self.trust_file.write_text(json.dumps({**self.record, "archiveSize": archive.stat().st_size,
                                               "archiveSha256": pack.sha256(archive)}))
        return archive

    def test_a_running_lab(self):
        archive = self.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()"}, "boxa.rc2")
        program = self.lab / f"runtime-{VERSION}/helper"
        shutil.copy("/bin/sleep", program)
        for command in ([program, "60"], ["sh", "-c", "read _", "--base-dir", self.lab / "data"]):
            with sp.Popen(command, stdin=sp.PIPE) as running:
                try:
                    for call in ((lab_client.need_stopped, self.lab), (lab_client.compiled, self.lab), (self.install, archive)):
                        self.refused("Lab is running", *call)
                finally:
                    running.kill()

    def test_a_truncated_or_changed_package(self):
        archive = self.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()"}, "boxa.rc2")
        whole = archive.read_bytes()
        for content in (whole[:-50], whole[:200] + bytes([whole[200] ^ 1]) + whole[201:], b""):
            archive.write_bytes(content)
            self.refused("is not the package", self.install, archive)
        archive.write_bytes(whole[:-50])  # even a record made from the truncated file does not help
        self.trust_file.write_text(json.dumps({**self.record, "archiveSize": archive.stat().st_size,
                                               "archiveSha256": pack.sha256(archive)}))
        self.refused("cannot be unpacked|misses", self.install, archive)
        self.refused("no package", self.install, self.home)

    def test_package_members(self):
        def member(name, kind=tarfile.REGTYPE, link=""):
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.size = kind, link, 1 if kind == tarfile.REGTYPE else 0
            return info, b"x" if kind == tarfile.REGTYPE else None
        for message, extra in (
                ("own manifest", member("client/assets/extra.js")), ("unexpected file", member("t3")),
                ("unsafe path", member("client/../../../outside")), ("unsafe path", member("/tmp/outside")),
                ("unsafe path", member("client\\a.js")), ("twice", member("client/index.html")),
                ("link or a special file", member("client/a", tarfile.SYMTYPE, "/etc/passwd")),
                ("link or a special file", member("client/a", tarfile.LNKTYPE, "client/index.html")),
                ("link or a special file", member("client/a", tarfile.FIFOTYPE))):
            with self.subTest(name=extra[0].name, kind=extra[0].type):
                self.refused(message, self.install, self.edited(lambda entries: [*entries, extra]))
        self.refused("own manifest", self.install, self.edited(lambda entries: [e for e in entries if "new-" not in e[0].name]))

        def consistent(entries):
            old, new = (hashlib.sha256(content).hexdigest().encode() for content in (b"new()", b"NEW()"))
            return [(info, data and data.replace(b"new()", b"NEW()").replace(old, new)) for info, data in entries]
        self.refused("another client than the trust record", self.install, self.edited(consistent))

    def test_trust_record_and_server(self):
        client = {**CLIENT, "assets/new-DDDDDDDD.js": "new()"}
        self.refused("modules", self.install, self.package(client, "boxa.rc2", modules=["send"]))
        self.refused("clientDigest", self.install, self.package(client, "boxa.rc2", clientDigest="x"))
        self.refused("another T3", self.install, self.package(client, "boxa.rc2", t3Version="0.1.17"))
        self.refused("another release", self.install, self.package(client, "boxa.rc2", release=f"{VERSION}-boxa.rc3"))
        archive = self.package(client, "boxa.rc2")
        (self.official / "lib/readme").write_text("y\n")
        self.refused("not the unchanged T3", self.install, archive)

    def test_a_kept_name_with_other_bytes(self):
        self.refused("mix two clients", self.install, self.package({**CLIENT, "assets/index-AAAAAAAA.js": "x()"}, "boxa.rc2"))
        self.refused("mix two clients", self.install, self.package({**CLIENT, "assets/index-OFFICIAL.js": "x()"}, "boxa.rc2"))

    def test_another_t3_in_this_boxa(self):
        with self.assertRaisesRegex(RuntimeError, r"belongs to T3 0\.1\.18(.|\n)*--lab-client compiled"):
            lab_client.runtime(self.lab, ("0.1.19", "6" * 64), PICKER, OPTIONS, False)


class Damage(Case):
    def damages(self):
        name = self.folder()
        asset = name / "client/assets/index-AAAAAAAA.js"
        yield lambda: asset.write_text("BOXA()"), False
        yield lambda: asset.write_text("x"), True
        yield asset.unlink, True
        yield lambda: (name / "client/assets/extra.js").write_text("x"), True
        yield lambda: (name / "t3").chmod(0o600), True
        yield lambda: (name / "index.html").write_text("<head></head>plain"), True
        yield (name / "client.json").unlink, True
        yield lambda: (name / "client.json").write_text("{}"), True
        yield lambda: shutil.rmtree(name), True

    def test_a_damaged_client_is_an_error_and_the_way_back_works(self):
        archive = self.package()
        self.install(archive)
        for number in range(len(list(self.damages()))):
            with self.subTest(number=number):
                self.start()
                damage, quick = list(self.damages())[number]
                damage()
                with patch.object(launch, "LAB", self.lab), patch.object(launch, "private_runtime") as plain, \
                        patch.object(t3, "SHA256", self.release[1]), patch.object(preferences, "desktop", return_value=OPTIONS):
                    for running in (False, True) if quick else (False,):
                        with patch.object(launch, "ready", return_value=running), \
                                self.assertRaisesRegex(RuntimeError, r"damaged(.|\n)*--lab-client compiled"):
                            launch.web_runtime()
                    with self.assertRaisesRegex(RuntimeError, "damaged"):
                        launch.check_client()
                    plain.assert_not_called()
                lab_client.compiled(self.lab)
                self.assertIsNone(lab_client.chosen(self.lab))
                with self.assertRaisesRegex(RuntimeError, "damaged"):
                    lab_client.select(self.lab, self.release)
                self.install(archive)
                self.start()

    def test_a_damaged_choice(self):
        self.install(self.package())
        file = self.lab / "web-client/selected.json"
        for content in ("", "{}", "[]", '{"schema": 1, "installed": "../data", "selected": true}',
                        '{"schema": 2, "installed": "x-0123456789abcdef", "selected": true}'):
            file.write_text(content)
            with self.subTest(content=content), patch.object(launch, "LAB", self.lab), \
                    patch.object(launch, "private_runtime") as plain:
                with self.assertRaisesRegex(RuntimeError, "damaged(.|\n)*--lab-client compiled"):
                    launch.web_runtime()
                plain.assert_not_called()
        lab_client.compiled(self.lab)
        self.assertIsNone(lab_client.chosen(self.lab))

    def test_a_kill_before_every_change(self):
        self.install(self.package())
        old = lab_client.chosen(self.lab)
        archive = self.package({**CLIENT, "assets/new-DDDDDDDD.js": "new()"}, "boxa.rc2")
        data = snapshot(self.lab / "data")
        for number in range(1, 400):
            done = sp.run([sys.executable, "-IBc", KILLER, str(number), HERE, self.lab, archive, self.trust_file,
                           self.official, json.dumps(self.release)], capture_output=True, text=True, timeout=60)
            self.start()  # the complete old or the complete new client, whatever is left over
            selected = lab_client.chosen(self.lab)
            if done.returncode == 0:
                break
            self.assertEqual(done.returncode, -signal.SIGKILL, done.stderr)
            if selected != old:  # killed while it cleaned up
                self.assertIn("rc2", selected)
                lab_client.clean(self.lab)
        self.assertGreater(number, 40)
        self.assertNotEqual(selected, old)
        self.assertEqual(sorted(path.name for path in (self.lab / "web-client").iterdir()), sorted([selected, "selected.json"]))
        self.assertEqual(snapshot(self.lab / "data"), data)


if __name__ == "__main__":
    unittest.main()
