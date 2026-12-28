#!/usr/bin/env python3
"""Pack a built T3 web client into a deterministic archive.

    pack.py manifest DIST
        Print manifest.json for a built client directory.
    pack.py digest DIST
        Print its clientDigest.
    pack.py pack DIST --meta META.json --license LICENSE --notice NOTICE.md --build BUILD.md --out DIR
        Write DIR/t3-lab-client-<release>.tar.gz and print the trust record (trust.json).
        It refuses to replace an existing archive.

META.json is release.json without "schema" and "clientDigest", which pack adds. "release", "t3" with
"version", "serverSha256" and "serverTreeSha256", and "modules" are required, everything else is copied as it is.

As a module: manifest(dist), client_digest(files) and pack(dist, meta, docs, out), where docs maps the
names LICENSE, NOTICE.md and BUILD.md to bytes. pack returns the trust record as a dict.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
from pathlib import Path

DOCS = ("BUILD.md", "LICENSE", "NOTICE.md")


def dump(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree(dist):
    """Relative paths of all directories and files, sorted by bytes. Anything else is an error."""
    dirs, files = [], []
    pending = [""]
    while pending:
        parent = pending.pop()
        with os.scandir(Path(dist, parent)) as entries:
            for entry in entries:
                path = f"{parent}/{entry.name}".lstrip("/")
                if any(ord(char) < 32 or char == "\\" for char in path):
                    raise ValueError(f"unusable name: {path!r}")
                if entry.is_dir(follow_symlinks=False):
                    dirs.append(path)
                    pending.append(path)
                elif entry.is_file(follow_symlinks=False):
                    files.append(path)
                else:
                    raise ValueError(f"neither a file nor a directory: {path}")
    return sorted(dirs, key=os.fsencode), sorted(files, key=os.fsencode)


def manifest(dist):
    files = [{"path": path, "size": Path(dist, path).stat().st_size, "sha256": sha256(Path(dist, path))}
             for path in tree(dist)[1]]
    return {"schema": 1, "files": files}


def client_digest(files):
    lines = "".join(f"{file['sha256']}  {file['path']}\n" for file in files)
    return hashlib.sha256(lines.encode()).hexdigest()


def pack(dist, meta, docs, out):
    release = meta["release"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[a-z]+\.[a-z0-9]+", release):
        raise ValueError(f"unusable release name: {release!r}")
    if sorted(docs) != sorted(DOCS):
        raise ValueError(f"needs exactly {', '.join(DOCS)}")
    dirs, _ = tree(dist)
    listing = manifest(dist)
    if not any(file["path"] == "index.html" for file in listing["files"]):
        raise ValueError(f"no index.html in {dist}")
    digest = client_digest(listing["files"])
    entries = dict(docs)
    entries["manifest.json"] = dump(listing)
    entries["release.json"] = dump({"schema": 1, **meta, "clientDigest": digest})
    entries["client"] = None
    entries.update((f"client/{path}", None) for path in dirs)
    entries.update((f"client/{file['path']}", Path(dist, file["path"])) for file in listing["files"])

    target = Path(out, f"t3-lab-client-{release}.tar.gz")
    with open(target, "xb") as raw, \
            gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=raw, mtime=0) as zipped, \
            tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in sorted(entries, key=os.fsencode):
            content = entries[name]
            info = tarfile.TarInfo(name)  # mtime, uid and gid are 0, names empty
            if content is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
                continue
            info.mode = 0o644
            if isinstance(content, Path):
                info.size = content.stat().st_size
                with open(content, "rb") as stream:
                    tar.addfile(info, stream)
            else:
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    return {
        "schema": 1,
        "release": release,
        "archive": target.name,
        "archiveSize": target.stat().st_size,
        "archiveSha256": sha256(target),
        "clientDigest": digest,
        "t3Version": meta["t3"]["version"],
        "serverSha256": meta["t3"]["serverSha256"],
        "serverTreeSha256": meta["t3"]["serverTreeSha256"],
        "modules": meta["modules"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "digest", "pack"):
        commands.add_parser(name).add_argument("dist", type=Path)
    for option in ("meta", "license", "notice", "build", "out"):
        commands.choices["pack"].add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "manifest":
        sys.stdout.buffer.write(dump(manifest(args.dist)))
    elif args.command == "digest":
        print(client_digest(manifest(args.dist)["files"]))
    else:
        docs = {"LICENSE": args.license.read_bytes(), "NOTICE.md": args.notice.read_bytes(),
                "BUILD.md": args.build.read_bytes()}
        sys.stdout.buffer.write(dump(pack(args.dist, json.loads(args.meta.read_text()), docs, args.out)))


if __name__ == "__main__":
    main()
