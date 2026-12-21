"""Run as node inside an already started Boxa. Mirror only committed, owned files."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile


def deliver(target, project):
    os.umask(0o077)
    identity = json.loads(Path("/etc/boxa/identity.json").read_text())
    if identity.get("projectKey") != project:
        raise ValueError("Wrong Boxa")
    suffix = ".local/state/boxa/t3-host-lab/data/userdata/attachments"
    directory = Path.home() / suffix
    if Path(target).resolve() != directory or directory.resolve() != directory:
        raise ValueError("Unexpected attachment path")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = directory / ".boxa-attachment-owner"
    if marker.is_symlink() or (marker.exists() and marker.read_text() != project):
        raise ValueError("Unexpected owner")
    if not marker.exists():
        if any(directory.iterdir()):
            raise ValueError("Nonempty attachment path")
        marker.write_text(project)
    stream = sys.stdin.buffer
    manifest = json.loads(stream.readline())
    if manifest is None:
        return
    if not isinstance(manifest, dict):
        raise ValueError("Invalid manifest")
    index = directory / ".boxa-attachment-index"
    if index.is_symlink():
        raise ValueError("Invalid index")
    prior = json.loads(index.read_text()) if index.exists() else []
    pattern = r"[a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+"
    if not isinstance(prior, list) or not all(re.fullmatch(pattern, n) for n in prior):
        raise ValueError("Invalid index")
    for name, size in manifest.items():
        if not re.fullmatch(pattern, name):
            raise ValueError("Invalid name")
        if name not in prior and (directory / name).exists():
            raise ValueError("Unmanaged attachment")
        if size is None:
            continue
        if not isinstance(size,int) or size<0:
            raise ValueError("Invalid size")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
            tmp=Path(out.name)
            try:
                while size:
                    chunk=stream.read(min(size,1024*1024))
                    if not chunk:
                        raise ValueError("Truncated input")
                    out.write(chunk)
                    size-=len(chunk)
                out.flush()
                tmp.replace(directory / name)
            finally:
                tmp.unlink(missing_ok=True)
    for old in set(prior) - manifest.keys():
        (directory / old).unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as out:
        json.dump(sorted(manifest), out)
    Path(out.name).replace(index)


if __name__ == "__main__":
    deliver(sys.argv[1], sys.argv[2])
