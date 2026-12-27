#!/usr/bin/env python3
"""Install a prebuilt T3 Lab web client, select it and go back. PROTOTYPE of issue 12.

It runs only in a disposable container (see guard) and never on the real Lab. It needs Python 3.11
and nothing else. FORMAT.md describes the archive, the trust record and the layout.

    install.py --root LAB install --archive A --trust TRUST --server S --settings SETTINGS
        Builds a pair beside the selected one, checks it whole and selects it. S is the official
        release archive, or its unpacked directory if TRUST has "serverTreeSha256". Repeating the
        same install changes nothing.
    install.py --root LAB check      Reads every byte of both retained pairs. Exit 1 if one is damaged.
    install.py --root LAB rollback   Checks the previous pair and selects it. Twice returns to the first.
    install.py --root LAB status     Prints the selection, versions, Lab processes and leftovers as JSON.
                                     It does not read the files of the pairs, check does.
    install.py --root LAB binary     Checks the current pair and prints its server. Never another one.
    install.py server-digest S --sha256 SHA
        Verifies an official release archive and prints the value for "serverTreeSha256".

SETTINGS is a JSON file with exactly these keys, none of them has a default:
    picker                     origin of the picker, "http://127.0.0.1:<port>"
    boxaRuntimeMode            "full-access" or "approval-required"
    hostComposerMode           "auto" or "approval-required"
    claudeContextDisplayLimit  0 to 10000000, 0 keeps the model's own window

install and rollback refuse while the Lab of LAB runs. LAB/data is only read, for its T3 version.
"""
import argparse
import contextlib
import fcntl
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import sys
import tarfile
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DISPOSABLE = Path("/etc/t3-client-delivery-disposable")
SHA = "[0-9a-f]{64}"
PAIR = re.compile(r"[0-9A-Za-z.-]+-([0-9a-f]{16})")
STAGING = re.compile(r"\.staging-[0-9a-f]{16}")
DOCS = {"LICENSE", "NOTICE.md", "BUILD.md", "manifest.json", "release.json"}

# Text a minifier keeps, all absent from the official 0.1.18 client. "text" is the module's own copy
# and protocol, "wired" the calls the source patch adds to T3. A module nobody calls has no effect.
MODULES = {
    "threadContext": {"text": [rb"Boxa scale, model window", rb"Cache \(est\.\)", rb"claudeContextDisplayLimit"],
                      "wired": [rb"\bliveTokenUsage:", rb"\.liveTokenUsage\b"]},
    "send": {"text": [rb"boxa\.mode:", rb"boxa\.bridge\.ready", rb"Boxa is asleep", rb"while Boxa was being checked"],
             "wired": [rb"\.beforeSend\(", rb"\.modeChanged\(\)"]},
}
# What web_hooks.py puts in front of T3's first module, and its global, which all its scripts use.
COMPILED_TAGS = re.compile(
    rb'<script type="importmap">([^<]*)</script><script src="/(assets/boxa-wake-[0-9a-f]{16}\.js)"></script>'
    rb'<script defer src="/(assets/boxa-lab-[0-9a-f]{16}\.js)"></script>')
COMPILED_ASSET = re.compile(r"assets/boxa-(?:chat|wake|lab)-([0-9a-f]{16})\.js")
COMPILED_MARKS = (b"boxaLab", b'type="importmap"')
# T3's server lets a browser keep these for a year without asking again (apps/server/src/http.ts).
IMMUTABLE = re.compile(r"assets/.+-[\w-]{8}\.[^/]+")


class Refused(Exception):
    pass


def need(condition, message):
    if not condition:
        raise Refused(message)


# --- Environment -----------------------------------------------------------------------------------

def guard(root, create):
    need(DISPOSABLE.is_file() and Path("/.dockerenv").exists() and not Path("/etc/boxa/identity.json").exists(),
         f"This prototype runs only in a disposable Inner container that has {DISPOSABLE}. Do not create "
         "that file on a host or in a Project Container.")
    need(os.geteuid() != 0, "Run this as the user who owns the Lab, not as root.")
    need(root.is_absolute() and root.resolve() == root, f"{root} must be absolute and not redirected.")
    if create and not root.exists():
        root.mkdir(mode=0o700)
    info = root.stat()
    # A real Lab could get here only as a mount.
    need(info.st_dev == os.stat("/").st_dev, f"{root} is mounted from outside this container.")
    need(root.is_dir() and info.st_uid == os.geteuid() and not info.st_mode & 0o022,
         f"{root} must be a directory only you can write.")
    pairs = root / "pairs"
    need(not pairs.is_symlink(), f"{pairs} is redirected.")
    if create:
        pairs.mkdir(mode=0o700, exist_ok=True)


def lab_processes(root):
    """Processes on this Lab's data or started from its files, whatever they are called."""
    data = os.fsencode(root / "data")
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        try:
            program = os.readlink(entry / "exe")
        except OSError:
            program = ""
        if (b"--base-dir=" + data in args or (b"--base-dir", data) in zip(args, args[1:])
                or program.startswith(f"{root}/")):
            yield int(entry.name)


def need_stopped(root):
    found = list(lab_processes(root))
    need(not found, f"The Lab is running (process {', '.join(map(str, found))}). Stop it and try again.")


@contextlib.contextmanager
def stopped_lab(root):
    """launch.py holds the same lock while it starts or stops the Lab."""
    with (root / "host.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("The Lab is being started, stopped or installed right now. Try again later.") from None
        need_stopped(root)
        yield


# --- Files -----------------------------------------------------------------------------------------

def read_json(path, what):
    try:
        value = json.loads(Path(path).read_bytes())
    except FileNotFoundError:
        raise Refused(f"{what} is missing: {path}") from None
    except ValueError as error:
        raise Refused(f"{what} is not valid JSON: {path} ({error})") from None
    need(isinstance(value, dict) and value.get("schema", 1) == 1, f"{what} has an unknown format: {path}")
    return value


def tree(folder):
    """Every file below folder as {relative path: stat}. A link or special file is an error."""
    files, pending = {}, [""]
    while pending:
        parent = pending.pop()
        with os.scandir(folder / parent) as entries:
            for entry in entries:
                path = f"{parent}/{entry.name}".lstrip("/")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                else:
                    need(entry.is_file(follow_symlinks=False), f"{folder / path} is a link or a special file.")
                    files[path] = entry.stat(follow_symlinks=False)
    return files


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare(folder, expected):
    """Fails unless folder has exactly the files in {path: {"size", "sha256", "exec"}}."""
    found = tree(folder)
    for word, paths in (("misses", expected.keys() - found.keys()), ("has unexpected", found.keys() - expected.keys())):
        need(not paths, f"{folder} {word} {len(paths)} file(s), first {min(paths, default='')}.")
    for path, file in expected.items():
        need(found[path].st_size == file["size"], f"{folder / path} has a wrong size.")
        need(not file.get("exec") or found[path].st_mode & 0o100, f"{folder / path} is not executable.")
    with ThreadPoolExecutor(2) as pool:
        for (path, file), digest in zip(expected.items(), pool.map(lambda path: sha256(folder / path), expected)):
            need(digest == file["sha256"], f"{folder / path} has changed bytes.")


def tree_digest(files):
    lines = "".join(f"{files[path]['sha256']}  {path}\n" for path in sorted(files, key=os.fsencode))
    return hashlib.sha256(lines.encode()).hexdigest()


def store(source, dest, executable):
    """Hashes source, and writes it to dest if given."""
    digest, size = hashlib.sha256(), 0
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "xb", opener=lambda path, flags: os.open(path, flags, 0o700 if executable else 0o600)) \
            if dest else contextlib.nullcontext() as out:
        while block := source.read(1 << 20):
            digest.update(block)
            size += len(block)
            if out:
                out.write(block)
    return {"size": size, "sha256": digest.hexdigest(), **({"exec": True} if executable else {})}


def fsync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_tree(folder):
    for path, _, names in os.walk(folder):
        for name in names:
            fsync(os.path.join(path, name))
        fsync(path)


# --- Archives --------------------------------------------------------------------------------------

@contextlib.contextmanager
def verified(path, digest, size, folder):
    """A private copy of the archive with the expected digest. It has no name anybody else could open."""
    with tempfile.TemporaryFile(dir=folder) as copy:
        hashed, total = hashlib.sha256(), 0
        with open(path, "rb") as source:
            while block := source.read(1 << 20):
                hashed.update(block)
                total += len(block)
                copy.write(block)
        need(size in (None, total), f"{path} has {total} bytes instead of {size}. Get it again.")
        need(hashed.hexdigest() == digest, f"{path} has SHA-256 {hashed.hexdigest()} instead of {digest}.")
        copy.seek(0)
        yield copy


def members(stream):
    """(path, member, reader) for every regular file. Anything a plain tree does not need is an error."""
    seen = set()
    with tarfile.open(fileobj=stream, mode="r:gz") as tar:
        for member in tar:
            path = member.name
            need(not any(part in ("", ".", "..") for part in path.split("/"))
                 and not re.search(r"[\x00-\x1f\x7f\\]", path), f"The archive has an unsafe path: {path!r}")
            need(path not in seen, f"The archive has {path} twice.")
            seen.add(path)
            need(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) and not member.sparse,
                 f"The archive has a link or a special file: {path}")
            if not member.isdir():
                yield path, member, tar.extractfile(member)


def unpack_client(archive, trust, stage):
    """Extracts the package. Returns its client files after checking them against manifest and trust."""
    files = {}
    with verified(archive, trust["archiveSha256"], trust["archiveSize"], stage) as copy:
        for path, _, reader in members(copy):
            top, _, rest = path.partition("/")
            need(path in DOCS or (top == "client" and rest), f"The archive has an unexpected file: {path}")
            dest = stage / path if rest else stage / "client-release" / path
            files[path] = store(reader, dest, False)
    docs = {path: files.pop(path, None) for path in sorted(DOCS)}
    need(all(docs.values()), "The archive misses " + ", ".join(path for path in docs if not docs[path]) + ".")
    client = {path.removeprefix("client/"): file for path, file in files.items()}
    listed = read_json(stage / "client-release/manifest.json", "The package manifest")["files"]
    manifest = {file["path"]: {"size": file["size"], "sha256": file["sha256"]} for file in listed}
    need(len(manifest) == len(listed), "The package manifest lists a file twice.")
    for path in sorted(manifest.keys() | client.keys()):
        need(manifest.get(path) == client.get(path), f"client/{path} does not match the package manifest.")
    need(tree_digest(client) == trust["clientDigest"], "The client does not have the digest in the trust record.")
    release = read_json(stage / "client-release/release.json", "The package description")
    for name, value in (("release", release["release"]), ("t3Version", release["t3"]["version"]),
                        ("serverSha256", release["t3"]["serverSha256"]), ("clientDigest", release["clientDigest"]),
                        ("modules", release["modules"])):
        need(value == trust[name], f"The package is for another {name} ({value}) than the trust record ({trust[name]}).")
    return client, docs


def read_server(source, digest, tree_sha, dest, scratch):
    """The official release as (server files, client files). Server files are written to dest."""
    server, client = {}, {}

    def take(path, reader, executable):
        rest = path.removeprefix("client/")
        if rest != path:
            client[rest] = store(reader, None, False)
        else:
            server[path] = store(reader, dest and dest / path, executable)

    if source.is_dir():
        need(tree_sha, "The trust record has no serverTreeSha256, so a directory cannot be verified. "
             "Give the official release archive.")
        for path, info in tree(source).items():
            with open(source / path, "rb") as reader:
                take(path, reader, bool(info.st_mode & 0o100))
    else:
        with verified(source, digest, None, scratch) as copy:
            tops = set()
            for path, member, reader in members(copy):
                top, _, rest = path.partition("/")
                tops.add(top)
                need(rest and len(tops) == 1, "The official release must have one top directory.")
                take(rest, reader, bool(member.mode & 0o100))
    whole = tree_digest({**server, **{f"client/{path}": file for path, file in client.items()}})
    need(not source.is_dir() or whole == tree_sha,
         f"{source} is not the official server in the trust record ({whole}).")
    need(server.get("t3", {}).get("exec") and "index.html" in client, f"{source} is not a T3 release.")
    return server, client, whole


# --- Client ----------------------------------------------------------------------------------------

def read_trust(path):
    trust = read_json(path, "The trust record")
    fields = {"release": r"[0-9A-Za-z.-]{1,60}", "archiveSha256": SHA, "clientDigest": SHA, "serverSha256": SHA,
              "t3Version": r"[0-9]+\.[0-9]+\.[0-9]+"}
    for name, pattern in fields.items():
        need(isinstance(trust.get(name), str) and re.fullmatch(pattern, trust[name]),
             f"The trust record has no valid {name}: {path}")
    need(type(trust.get("archiveSize")) is int, f"The trust record has no valid archiveSize: {path}")
    need(sorted(trust.get("modules") or []) == sorted(MODULES),
         f"The trust record must list exactly the modules the Lab needs: {', '.join(MODULES)}.")
    return trust


def read_settings(path):
    settings = read_json(path, "The Lab settings file")
    limit = settings.get("claudeContextDisplayLimit")
    port = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{1,4})", str(settings.get("picker")))
    # The client turns a module off, or keeps a send waiting, when it cannot read one of these.
    for name, valid in (("picker", port and int(port[1]) < 65536),
                        ("boxaRuntimeMode", settings.get("boxaRuntimeMode") in ("full-access", "approval-required")),
                        ("hostComposerMode", settings.get("hostComposerMode") in ("auto", "approval-required")),
                        ("claudeContextDisplayLimit", type(limit) is int and 0 <= limit <= 10_000_000)):
        need(valid, f"The Lab settings have no valid {name}: {path}")
    need(len(settings) == 4, f"The Lab settings have an unknown key: {path}")
    return settings


def settings_tag(settings):
    send = {name: settings[name] for name in ("picker", "boxaRuntimeMode", "hostComposerMode")}
    content = json.dumps({"claudeContextDisplayLimit": settings["claudeContextDisplayLimit"], "send": send})
    return b'<meta name="boxa-lab" content="' + html.escape(content).encode() + b'">\n'


def check_source_client(folder, files, page, modules):
    """The built files themselves must have every module, called by T3, and nothing of web_hooks.py."""
    listing = read_json(folder / ".vite/manifest.json", "The build's file list")
    built = {path for entry in listing.values()
             for path in (entry["file"], *entry.get("css", ()), *entry.get("assets", ()))}
    # A file lost before packing is in no digest. T3 answers it with the page, so only its feature breaks.
    need(built and built <= files.keys(),
         f"The client was packed without a file of its build: {', '.join(sorted(built - files.keys())[:3])}")
    scripts = {}
    for path in files:
        content = page if path == "index.html" else None
        if content is None and path.endswith((".js", ".mjs", ".html")):
            content = (folder / path).read_bytes()
        need(not COMPILED_ASSET.fullmatch(path) and not any(mark in (content or b"") for mark in COMPILED_MARKS),
             f"{path} already has the Lab's compiled hooks. Together they would send and wake twice.")
        if content is not None:
            scripts[path] = content
    # Only code the page can load counts. File names are unique across the folders of a build.
    names = {path.rpartition("/")[2]: path for path in scripts}
    loaded, pending = {}, ["index.html"]
    while pending:
        path = pending.pop()
        if path not in loaded:
            loaded[path] = scripts[path]
            pending += {names[name] for name in map(bytes.decode, re.findall(rb"[/\"'`]([\w.-]+\.m?js)[\"'`]", scripts[path]))
                        if name in names}
    for module in modules:
        for kind, patterns in MODULES[module].items():
            for pattern in patterns:
                need(any(re.search(pattern, content) for content in loaded.values()),
                     f"The client does not have the {module} module ({kind}: {pattern.decode()}). "
                     "A Lab must not run on plain T3.")


def check_compiled_runtime(folder, server, official):
    """The runtime made by launch.py: the official files, T3's page with the hooks and their scripts."""
    page = (folder / "client/index.html").read_bytes()
    tags = COMPILED_TAGS.findall(page)
    need(len(tags) == 1, f"{folder} has no compiled Lab hooks. A Lab must not run on plain T3. Repair it first.")
    need(hashlib.sha256(COMPILED_TAGS.sub(b"", page)).hexdigest() == official["index.html"]["sha256"],
         f"{folder}/client/index.html is not the official page with the Lab's hooks.")
    ((chat, new_chat),) = json.loads(tags[0][0])["imports"].items()
    hooks = {path: info for path, info in tree(folder).items() if COMPILED_ASSET.fullmatch(path.removeprefix("client/"))}
    needed = [new_chat, *(f"/{path.decode()}" for path in tags[0][1:])]
    need(chat.lstrip("/") in official and all(f"client{path}" in hooks for path in needed),
         f"{folder} misses a script of the Lab's compiled hooks.")
    expected = {**server, **{f"client/{path}": file for path, file in official.items()},
                "client/index.html": {"size": len(page), "sha256": hashlib.sha256(page).hexdigest()}}
    for path, info in hooks.items():
        digest = sha256(folder / path)
        # web_hooks.py names a script by its content.
        need(digest.startswith(COMPILED_ASSET.fullmatch(path.removeprefix("client/"))[1]),
             f"{folder / path} has changed bytes.")
        expected[path] = {"size": info.st_size, "sha256": digest}
    compare(folder, expected)


# --- Pairs and selection ---------------------------------------------------------------------------

def read_selection(root):
    if not (root / "selection.json").exists():
        return None
    selection = read_json(root / "selection.json", "The selection")
    need(all(isinstance(name, str) and PAIR.fullmatch(name) for name in
             [selection.get("current"), selection.get("previous") or "x-" + "0" * 16]),
         f"{root}/selection.json is damaged. Nothing was selected instead.")
    return selection


def write_selection(root, current, previous):
    need_stopped(root)
    new = root / "selection.json.new"
    with new.open("w") as file:
        file.write(json.dumps({"schema": 1, "current": current, "previous": previous}, indent=2) + "\n")
        file.flush()
        os.fsync(file.fileno())
    new.replace(root / "selection.json")
    fsync(root)


def read_pair(root, name, folder=None):
    file = (folder or root / "pairs" / name) / "pair.json"
    try:
        content = file.read_bytes()
    except OSError as error:
        raise Refused(f"{file} cannot be read: {error.strerror}.") from None
    # The name in selection.json pins pair.json, which pins every other file.
    need(hashlib.sha256(content).hexdigest()[:16] == PAIR.fullmatch(name)[1], f"{file} has changed bytes.")
    return json.loads(content), len(content), hashlib.sha256(content).hexdigest()


def check_pair(root, name, folder=None):
    """Reads the whole pair and returns its server binary."""
    folder = folder or root / "pairs" / name
    pair, size, digest = read_pair(root, name, folder)
    own = {"pair.json": {"size": size, "sha256": digest}}
    marker = root / "data/boxa-t3-version"
    if (root / "data/userdata/statev2.sqlite").exists():
        version = marker.read_text().strip() if marker.is_file() else "an unknown version"
        need(version == pair["t3Version"], f"The Lab data belongs to T3 {version} and {name} to {pair['t3Version']}. "
             "Changing the server is a separate upgrade with a backup.")
    if pair["origin"] == "compiled-lab":
        compare(folder, own)
        runtime = root / pair["runtime"]
        need(runtime.parent == root and runtime.resolve() == runtime, f"{runtime} is redirected.")
        check_compiled_runtime(runtime, pair["server"], pair["client"])
        return runtime / "t3"
    client = folder / "client"
    need(not client.is_symlink(), f"{client} is a link.")
    page = (client / "index.html").read_bytes() if (client / "index.html").is_file() else b""
    compare(folder, {**own, **pair["server"], **{f"client-release/{path}": file for path, file in pair["docs"].items()},
                     **{f"client/{path}": file for path, file in pair["client"].items()},
                     "client/index.html": {"size": len(page), "sha256": pair["indexSha256"]}})
    need(tree_digest(pair["client"]) == pair["clientDigest"], f"{name} has a wrong client digest.")
    tag = settings_tag(pair["settings"])
    plain = page.replace(tag, b"")
    need(len(page) == len(plain) + len(tag) and hashlib.sha256(plain).hexdigest() == pair["client"]["index.html"]["sha256"],
         f"{folder}/client/index.html does not have the Lab settings.")
    check_source_client(client, pair["client"], plain, pair["modules"])
    return folder / "t3"


def publish(root, stage, pair):
    """Completes a staged pair, checks it whole and gives it its final name. Nothing uses it yet."""
    content = (json.dumps({"schema": 1, **pair, "id": secrets.token_hex(8)}) + "\n").encode()
    (stage / "pair.json").write_bytes(content)
    name = f"{pair['release']}-{hashlib.sha256(content).hexdigest()[:16]}"
    check_pair(root, name, stage)
    fsync_tree(stage)
    stage.rename(root / "pairs" / name)
    fsync(root / "pairs")
    return name


def new_stage(root):
    stage = root / "pairs" / f".staging-{secrets.token_hex(8)}"
    stage.mkdir(mode=0o700)
    return stage


def leftovers(root, selection):
    """What an interrupted or older install left: staging and pairs nothing selects."""
    if not (root / "pairs").is_dir():
        return
    keep = {selection["current"], selection["previous"]} if selection else set()
    for entry in os.scandir(root / "pairs"):
        if entry.name not in keep and (STAGING.fullmatch(entry.name) or PAIR.fullmatch(entry.name)):
            if entry.is_dir(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_uid == os.geteuid():
                yield Path(entry.path)


def clean(root):
    for path in list(leftovers(root, read_selection(root))):
        shutil.rmtree(path)
    (root / "selection.json.new").unlink(missing_ok=True)


def works(root, name):
    try:
        check_pair(root, name)
        return True
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"{name} is damaged: {error}", file=sys.stderr)
        return False


def same(root, name, wanted):
    try:
        return wanted.items() <= read_pair(root, name)[0].items()
    except (Refused, ValueError):
        return False


# --- Commands --------------------------------------------------------------------------------------

def install(args):
    root = args.root
    trust, settings = read_trust(args.trust), read_settings(args.settings)
    wanted = {"origin": "package", "settings": settings, **{name: trust[name] for name in (
        "release", "archiveSha256", "clientDigest", "t3Version", "serverSha256", "modules")}}
    with stopped_lab(root):
        clean(root)
        selection = read_selection(root) or {"current": None, "previous": None}
        current, previous = selection["current"], selection["previous"]
        if current and works(root, current):
            pair = read_pair(root, current)[0]
            if same(root, current, wanted):
                print(f"Already installed: {current}")
                return
            need((pair["t3Version"], pair["serverSha256"]) == (trust["t3Version"], trust["serverSha256"]),
                 f"{current} runs another server ({pair['t3Version']}). Changing it is a separate upgrade.")
            if previous and same(root, previous, wanted) and works(root, previous):
                write_selection(root, previous, current)
                print(f"Selected again: {previous}")
                return
            previous = current
        elif current:
            need(not (previous and works(root, previous)),
                 f"The current pair is damaged. Run rollback to use {previous}, then install again.")
            previous = None
        try:
            stage = new_stage(root)
            client, docs = unpack_client(args.archive, trust, stage)
            server, official, _ = read_server(args.server, trust["serverSha256"], trust.get("serverTreeSha256"),
                                              stage, stage)
            if not previous and (root / f"runtime-{trust['t3Version']}").exists():
                previous = publish(root, new_stage(root), {
                    "origin": "compiled-lab", "release": f"compiled-{trust['t3Version']}",
                    "t3Version": trust["t3Version"], "serverSha256": trust["serverSha256"],
                    "runtime": f"runtime-{trust['t3Version']}", "server": server, "client": official})
            for other in [official] + ([read_pair(root, previous)[0]["client"]] if previous else []):
                for path in client.keys() & other.keys():
                    need(client[path] == other[path] or not IMMUTABLE.fullmatch(path),
                         f"{path} differs under the same name. Browsers that cached it would mix two clients.")
            page = stage / "client/index.html"
            plain = page.read_bytes() if page.is_file() else b""
            need(plain.count(b"</head>") == 1 and b'name="boxa-lab"' not in plain, "The client has no usable index.html.")
            page.write_bytes(plain.replace(b"</head>", settings_tag(settings) + b"</head>"))
            name = publish(root, stage, {**wanted, "indexSha256": sha256(page), "server": server, "client": client,
                                         "docs": docs})
            write_selection(root, name, previous)
        finally:
            clean(root)
    print(f"Selected {name}\nPrevious: {previous}")


def rollback(args):
    with stopped_lab(args.root):
        selection = read_selection(args.root)
        need(selection and selection["previous"], "There is no previous pair to go back to.")
        check_pair(args.root, selection["previous"])
        write_selection(args.root, selection["previous"], selection["current"])
    print(f"Selected {selection['previous']}\nPrevious: {selection['current']}")


def need_selection(root):
    selection = read_selection(root)
    need(selection, "Nothing is selected yet. Run install. The Lab's own runtime was not touched.")
    return selection


def check(args):
    selection = need_selection(args.root)
    good = {slot: works(args.root, selection[slot]) for slot in ("current", "previous") if selection[slot]}
    for slot, fine in good.items():
        print(f"{slot}: {'ok' if fine else 'DAMAGED'} {selection[slot]}")
    need(good["current"], "Run rollback to use the previous pair." if good.get("previous")
         else "No retained pair works. Install again.")
    need(all(good.values()), "The current pair works, but there is no way back.")


def status(args):
    selection = read_selection(args.root)
    marker = args.root / "data/boxa-t3-version"
    pairs = {}
    for slot in ("current", "previous"):
        if selection and selection[slot]:
            pairs[slot] = {"name": selection[slot]}
            try:
                pair = read_pair(args.root, selection[slot])[0]
            except Refused as error:
                pairs[slot]["damaged"] = str(error)
                continue
            pairs[slot].update({key: pair[key] for key in ("origin", "t3Version", "serverSha256", "clientDigest",
                                                           "modules", "settings", "runtime") if key in pair})
    print(json.dumps({"pairs": pairs, "processes": list(lab_processes(args.root)),
                      "dataVersion": marker.read_text().strip() if marker.is_file() else None,
                      "leftovers": [path.name for path in leftovers(args.root, selection)]}, indent=2))


def binary(args):
    print(check_pair(args.root, need_selection(args.root)["current"]))


def server_digest(args):
    print(read_server(args.archive, args.sha256, None, None, None)[2])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, help="Lab directory, the parent of data/ and runtime-<version>/")
    commands = parser.add_subparsers(dest="command", required=True)
    options = commands.add_parser("install")
    for name in ("archive", "trust", "server", "settings"):
        options.add_argument(f"--{name}", type=Path, required=True)
    for name in ("check", "rollback", "status", "binary"):
        commands.add_parser(name)
    digest = commands.add_parser("server-digest")
    digest.add_argument("archive", type=Path)
    digest.add_argument("--sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "server-digest":
            return server_digest(args)
        if not args.root:
            parser.error("--root is required")
        guard(args.root, args.command == "install")
        {"install": install, "check": check, "rollback": rollback, "status": status, "binary": binary}[args.command](args)
    except (Refused, OSError, EOFError, ValueError, KeyError, TypeError, zlib.error, tarfile.TarError) as error:
        message = str(error) if isinstance(error, Refused) else f"{type(error).__name__}: {error}"
        if args.command in ("install", "rollback") and args.root and (args.root / "pairs").is_dir():
            with contextlib.suppress(Refused):
                selection = read_selection(args.root)
                message += f"\nStill selected: {selection['current'] if selection else 'nothing, as before'}"
        sys.exit(f"install.py: {message}")


if __name__ == "__main__":
    main()
