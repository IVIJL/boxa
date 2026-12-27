#!/usr/bin/env python3
"""Compare two built clients: compare.py A B. Exit code 0 only when names and contents are all equal."""
import json
import re
import sys
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location("pack", Path(__file__).with_name("pack.py"))
pack = module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(pack)


def plain(path):
    """The name without Vite's content hash."""
    return re.sub(r"-[\w-]{8}(\.[^/]+)?$", r"\1", path) if path.startswith("assets/") else path


def kind(path):
    return Path(path).suffix or "none"


def same_json(path):
    if kind(path) != ".json":
        return False
    first, second = (json.loads(Path(arg, path).read_bytes()) for arg in sys.argv[1:3])
    return first == second


sides = [pack.manifest(Path(arg))["files"] for arg in sys.argv[1:3]]
for name, files in zip("AB", sides):
    print(f"{name}: {len(files)} files, {sum(file['size'] for file in files)} bytes, "
          f"clientDigest {pack.client_digest(files)}")
a, b = ({file["path"]: file["sha256"] for file in files} for files in sides)
same = [path for path in a if a[path] == b.get(path)]
changed = [path for path in a if path in b and a[path] != b[path]]
only = [sorted(set(a) - set(b)), sorted(set(b) - set(a))]
print(f"same name and content: {len(same)} {dict(Counter(map(kind, same)))}")
print(f"same name, other content: {len(changed)} {dict(Counter(map(kind, changed)))}")
# A browser keeps these for a year under their name, so the name must change with the content.
hashed = [path for path in changed if plain(path) != path]
print(f"  of these with a content hash in the name: {len(hashed)}")
for path in changed[:40]:
    print(f"  {path}{' (the same JSON, keys in another order)' if same_json(path) else ''}")
for name, paths in zip("AB", only):
    print(f"only in {name}: {len(paths)} {dict(Counter(map(kind, paths)))}")
left, right = (Counter(map(plain, paths)) for paths in only)
print(f"  the same name apart from the hash: {(left & right).total()}")
for name, extra in (("A", left - right), ("B", right - left)):
    for path in sorted(extra)[:40]:
        print(f"  no counterpart, only in {name}: {path} x{extra[path]}")
sys.exit(0 if a == b else 1)
