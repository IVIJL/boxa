"""Exercise the host and guest halves with an offline CLI fixture."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import codex_text


class CodexText(unittest.TestCase):
    def setUp(self):
        self.pid = str(os.getpid())
        self.schema = self.create("schema")
        self.output = self.create("output")
        self.schema.write_text('{"type":"object"}')
        self.args = ["exec","--model","example","--output-schema",str(self.schema),
                     "--output-last-message",str(self.output),"-"]

    def create(self, purpose):
        folder = Path("/tmp") / f"t3code-codex-{purpose}-{self.pid}-{secrets.token_hex(3)}"
        folder.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree,folder)
        path = folder / "0123456789ab"
        path.touch()
        return path

    def test_roundtrip(self):
        # Substitute just the Docker transport and Codex executable.
        cli = self.schema.parent / "stub"
        cli.write_text("""#!/usr/bin/python3 -I
import json, os, sys
from pathlib import Path
args=sys.argv[1:]
assert args[:3]==['exec','--model','example'] and args[-1]=='-'
assert 'BOXA_T3_SCHEMA' not in os.environ
spec=Path(args[args.index('--output-schema')+1])
out=Path(args[args.index('--output-last-message')+1])
assert json.loads(spec.read_bytes())=={'type':'object'}
assert sys.stdin.read()=='fixture input'
assert spec.parent==out.parent and spec.parent.name.startswith('boxa-text-')
print("CLI noise must not enter the output")
out.write_text(json.dumps({'title':'Fixture title','temp':str(out.parent)}))
""")
        cli.chmod(0o700)
        popen = sp.Popen
        def fake_docker(cmd, **kwargs):
            self.assertEqual(cmd[:5],["docker","exec","-e","BOXA_T3_SCHEMA","container"])
            self.assertNotIn(str(self.output),cmd)
            self.assertNotIn(str(self.schema),cmd)
            cmd = cmd[5:]
            cmd[3]=cmd[3].replace("/home/node/.local/bin/codex",str(cli))
            return popen(cmd,stdin=prompt,**kwargs)
        with tempfile.TemporaryFile() as prompt, patch.object(sp,"Popen",fake_docker):
            prompt.write(b"fixture input")
            prompt.seek(0)
            self.assertEqual(codex_text.generate(["docker","exec"],"container",self.args,self.pid),0)
        answer=json.loads(self.output.read_text())
        self.assertEqual(answer["title"],"Fixture title")
        self.assertFalse(Path(answer["temp"]).exists())

    def test_invalid_and_redirected_paths(self):
        def rejected():
            with self.assertRaises((ValueError,OSError)), patch.object(sp,"Popen",side_effect=AssertionError):
                codex_text.generate([], "unused", self.args, self.pid)
        for i in [4,6]:
            orig = self.args[i]
            for value in ["/etc/passwd", orig.replace(self.pid+"-","0-"), orig+"/../0123456789ab"]:
                self.args[i] = value
                rejected()
            self.args[i] = orig
        self.schema.parent.chmod(0o755)
        rejected()
        self.schema.parent.chmod(0o700)
        self.output.write_text("preserve")
        rejected()
        self.output.unlink()
        self.output.symlink_to(self.schema)
        rejected()
        self.assertEqual(self.schema.read_text(),'{"type":"object"}')


if __name__=="__main__":
    unittest.main()
