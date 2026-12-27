"""Lists every difference between two JSON files.  same.py A B [KNOWN...]  Exit 1 if there is one at a
path that was not named as known."""
import json
import sys

first, second = (json.load(open(path)) for path in sys.argv[1:3])
found, unknown = [], []


def walk(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            walk(a.get(key, "<absent>"), b.get(key, "<absent>"), f"{path}/{key}")
    elif a != b:
        unknown.extend([path] * (path not in sys.argv[3:]))
        found.append(f"  DIFFERS{' (known)' * (path in sys.argv[3:])} {path} {json.dumps(a)[:300]} -> {json.dumps(b)[:300]}")


walk(first, second)
print("\n".join([f"{sys.argv[1].rpartition('/')[2]} against {sys.argv[2].rpartition('/')[2]}: {len(found)} differences", *found]))
sys.exit(bool(unknown))
