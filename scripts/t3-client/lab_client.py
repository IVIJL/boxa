"""The choice between the compiled Lab client and the one built from source (ADR 0043).

Only launch.py calls this. It holds host.lock and has refused root, a Project Container and a redirected
Lab. Below the Lab directory:

    web-client/selected.json   {"schema": 1, "installed": NAME, "selected": true or false}
    web-client/NAME/           the official server with the client of the package
        client.json            versions, size and SHA-256 of every file. NAME ends with its own digest
        index.html             the client's page as built. client/index.html is this one with the preferences

Without selected.json the Lab runs the compiled client in runtime-<version>, which nothing here changes.
"""
import contextlib
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import tarfile
import tempfile
import zlib
from pathlib import Path

TRUST = Path(__file__).resolve().with_name("trust.json")
SHA = "[0-9a-f]{64}"
NAME = re.compile(r"[0-9A-Za-z.-]+-([0-9a-f]{16})")
STAGING = re.compile(r"\.staging-[0-9a-f]{16}")
DOCS = {"LICENSE", "NOTICE.md", "BUILD.md", "manifest.json", "release.json"}
MODULES = ["look", "projects", "send", "terminal", "threadContext"]
LOOK = ("showBranch", "showUsageLimits", "showContextWindow", "showRemaining", "keepComposerContext")
# T3's server lets a browser keep these for a year without asking again (apps/server/src/http.ts).
IMMUTABLE = re.compile(r"assets/.+-[\w-]{8}\.[^/]+")
RETURN = "Return to the compiled client with 'boxa t3 --lab-client compiled'."


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


# --- Files ---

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


def tree_digest(files):
    lines = "".join(f"{files[path]['sha256']}  {path}\n" for path in sorted(files, key=os.fsencode))
    return hashlib.sha256(lines.encode()).hexdigest()


def store(source, dest=None, executable=False):
    """Hashes source, and writes it to dest if given."""
    digest, size = hashlib.sha256(), 0
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") if dest else contextlib.nullcontext() as out:
        while block := source.read(1 << 20):
            digest.update(block)
            size += len(block)
            if out:
                out.write(block)
    if executable and dest:
        dest.chmod(0o700)
    return {"size": size, "sha256": digest.hexdigest(), **({"exec": True} if executable else {})}


def fsync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, content, scratch):
    """Replaces path in one step. scratch is a directory on the same disk."""
    with tempfile.NamedTemporaryFile(dir=scratch, prefix=".new-", delete=False) as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())
    Path(out.name).replace(path)
    fsync(path.parent)


# --- Package ---

def read_trust():
    trust = json.loads(TRUST.read_text())
    fields = {"release": r"[0-9A-Za-z.-]{1,60}", "archiveSha256": SHA, "clientDigest": SHA, "serverSha256": SHA,
              "serverTreeSha256": SHA, "t3Version": r"[0-9]+\.[0-9]+\.[0-9]+"}
    for name, pattern in fields.items():
        need(re.fullmatch(pattern, str(trust.get(name))), f"{TRUST} has no valid {name}.")
    need(type(trust.get("archiveSize")) is int, f"{TRUST} has no valid archiveSize.")
    need(sorted(trust.get("modules") or []) == MODULES, f"{TRUST} does not name exactly the modules of the Lab.")
    return trust


def members(stream):
    """(path, reader) for every regular file. Anything a plain tree does not need is an error."""
    seen = set()
    with tarfile.open(fileobj=stream, mode="r:gz") as tar:
        for member in tar:
            path = member.name
            need(not any(part in ("", ".", "..") for part in path.split("/"))
                 and not re.search(r"[\x00-\x1f\x7f\\]", path), f"The package has an unsafe path: {path!r}")
            need(path not in seen, f"The package has {path} twice.")
            seen.add(path)
            need(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) and not member.sparse,
                 f"The package has a link or a special file: {path}")
            if not member.isdir():
                yield path, tar.extractfile(member)


def need_trusted(package, archive, trust):
    """Fails unless package, the open archive, is the one of the trust record."""
    wrong = f"{archive} is not the package {trust['release']} that this Boxa trusts. Its"
    size = os.fstat(package.fileno()).st_size
    need(size == trust["archiveSize"], f"{wrong} size is {size} instead of {trust['archiveSize']} bytes.")
    found = hashlib.file_digest(package, "sha256").hexdigest()
    need(found == trust["archiveSha256"], f"{wrong} SHA-256 is {found} instead of {trust['archiveSha256']}.")


def unpack(archive, trust, stage):
    """Extracts the package into stage. Returns its client files, checked against manifest and trust record."""
    files = {}
    with tempfile.TemporaryFile(dir=stage) as copy:  # nobody can exchange it after the check
        with open(archive, "rb") as source:
            shutil.copyfileobj(source, copy, 1 << 20)
        copy.seek(0)
        need_trusted(copy, archive, trust)
        copy.seek(0)
        try:
            for path, reader in members(copy):
                need(path in DOCS or path.startswith("client/"), f"The package has an unexpected file: {path}")
                files[path] = store(reader, stage / path)
        except (tarfile.TarError, zlib.error, EOFError) as error:
            raise RuntimeError(f"{archive} cannot be unpacked: {error}") from None
    need(DOCS <= files.keys(), "The package misses " + ", ".join(sorted(DOCS - files.keys())) + ".")
    client = {path.removeprefix("client/"): file for path, file in files.items() if path not in DOCS}
    listed = json.loads((stage / "manifest.json").read_text())["files"]
    need({file.pop("path"): file for file in listed} == client, "The package does not match its own manifest.")
    need(tree_digest(client) == trust["clientDigest"], "The package has another client than the trust record.")
    release = json.loads((stage / "release.json").read_text())
    need((release["release"], release["t3"]["version"], release["t3"]["serverSha256"], sorted(release["modules"]))
         == (trust["release"], trust["t3Version"], trust["serverSha256"], MODULES),
         "The package describes another release than the trust record.")
    need("index.html" in client, "The package has no page.")
    return client


def copy_server(source, trust, stage):
    """Copies the unpacked official release without its client. Returns the digests of both parts."""
    server, client = {}, {}
    for path, info in tree(source).items():
        with (source / path).open("rb") as reader:
            if path.startswith("client/"):
                client[path.removeprefix("client/")] = store(reader)
            else:
                server[path] = store(reader, stage / path, bool(info.st_mode & 0o100))
    whole = tree_digest({**server, **{f"client/{path}": file for path, file in client.items()}})
    need(whole == trust["serverTreeSha256"], f"{source} is not the unchanged T3 {trust['t3Version']}. Move it away, "
         "then try again. Boxa downloads it anew.")
    return server, client


# --- Installed client ---

def read_state(lab):
    """The content of selected.json. A damaged one is an error, never a silent change of the client."""
    file = lab / "web-client/selected.json"
    if not file.exists():
        return {"installed": None, "selected": False}
    try:
        state = json.loads(file.read_text())
        name, selected = state["installed"], state["selected"]
        valid = state["schema"] == 1 and NAME.fullmatch(name) and type(selected) is bool
    except (ValueError, KeyError, TypeError):
        valid = False
    need(valid, f"{file} is damaged, so the choice of the web client is unknown. {RETURN}")
    return {"installed": name, "selected": selected}


def write_state(lab, name, selected):
    need_stopped(lab)
    content = json.dumps({"schema": 1, "installed": name, "selected": selected}, indent=2) + "\n"
    write(lab / "web-client/selected.json", content.encode(), lab / "web-client")


def read_record(folder):
    content = (folder / "client.json").read_bytes()
    # The name in selected.json pins client.json, which pins every other file.
    need(hashlib.sha256(content).hexdigest()[:16] == NAME.fullmatch(folder.name)[1], f"{folder}/client.json has changed.")
    return json.loads(content)


def compare(folder, record, quick):
    """Fails unless folder has exactly the recorded files. quick trusts the content of a file with the right size."""
    need(folder.resolve() == folder, f"{folder} is redirected.")
    # launch writes the page at every start, and page() checks what it is made from.
    found = {path: info for path, info in tree(folder).items() if path not in ("client.json", "client/index.html")}
    expected = record["files"]
    for word, paths in (("misses", expected.keys() - found.keys()), ("has unexpected", found.keys() - expected.keys())):
        need(not paths, f"{folder} {word} {len(paths)} file(s), first {min(paths, default='')}.")
    for path, file in expected.items():
        need(found[path].st_size == file["size"], f"{folder / path} has a wrong size.")
        need(not file.get("exec") or found[path].st_mode & 0o100, f"{folder / path} is not executable.")
        if not quick:
            with (folder / path).open("rb") as reader:
                need(store(reader)["sha256"] == file["sha256"], f"{folder / path} has changed.")


def verified(lab, name, release, quick=False):
    """The folder of an installed client that is complete and fits the server release of this Boxa."""
    folder = lab / "web-client" / name
    try:
        record = read_record(folder)
        compare(folder, record, quick)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        raise RuntimeError(f"The new web client is damaged. {error}\nInstall its package again with "
                           f"'boxa t3 --lab-client PACKAGE'. {RETURN}") from None
    need((record["t3Version"], record["serverSha256"]) == release,
         f"The new web client {record['release']} belongs to T3 {record['t3Version']} and this Boxa uses T3 {release[0]}. "
         f"Install the package for it. {RETURN}")
    return folder


def page(plain, picker, options):
    """T3's page with the Lab preferences, which the modules of the client read from this tag."""
    # As in web_hooks.py, Auto counts only together with HOST agents.
    host = options["hostComposerMode"] if options["offerHost"] else "approval-required"
    settings = {"claudeContextDisplayLimit": options["claudeContextDisplayLimit"],
                "look": {name: options[name] for name in LOOK},
                "send": {"picker": picker, "boxaRuntimeMode": options["boxaRuntimeMode"], "hostComposerMode": host}}
    need(plain.count(b"</head>") == 1 and b'name="boxa-lab"' not in plain, "The new web client has no usable page.")
    tag = f'<meta name="boxa-lab" content="{html.escape(json.dumps(settings))}">\n'
    return plain.replace(b"</head>", tag.encode() + b"</head>")


def lab_processes(lab):
    """Processes on this Lab's data or started from its files, whatever they are called."""
    data = os.fsencode(lab / "data")
    for entry in Path("/proc").iterdir():
        if entry.name.isdecimal():
            with contextlib.suppress(OSError):
                args = (entry / "cmdline").read_bytes().split(b"\0")
                if (b"--base-dir", data) in zip(args, args[1:]) or os.readlink(entry / "exe").startswith(f"{lab}/"):
                    yield int(entry.name)


def clean(lab):
    """Removes what an interrupted install left and a client that a newer one replaced."""
    keep = read_state(lab)["installed"]
    for entry in list(os.scandir(lab / "web-client")):
        if entry.name.startswith(".new-"):
            os.unlink(entry)
        elif entry.name != keep and (STAGING.fullmatch(entry.name) or NAME.fullmatch(entry.name)):
            shutil.rmtree(entry)


# --- What launch.py calls ---

def need_stopped(lab):
    found = ", ".join(map(str, lab_processes(lab)))
    need(not found, f"The Lab is running (process {found}). Finish your work, run 'boxa t3 --stop-lab', then try again.")


def chosen(lab):
    """The name of the new client if the owner selected it, else None for the compiled one."""
    state = read_state(lab)
    return state["installed"] if state["selected"] else None


def runtime(lab, release, picker, options, running):
    """The server of the selected client, with the present preferences in its page."""
    folder = verified(lab, chosen(lab), release, quick=running)
    content = page((folder / "index.html").read_bytes(), picker, options)
    served = folder / "client/index.html"
    if not served.is_file() or served.read_bytes() != content:
        write(served, content, lab / "web-client")
    return folder / "t3"


def install(lab, archive, server, release):
    """Builds the client beside the installed one, checks it whole and selects it."""
    trust = read_trust()
    need((trust["t3Version"], trust["serverSha256"]) == release, f"{TRUST} is for another T3 than {release[0]}.")
    need(archive.is_file(), f"There is no package at {archive}.")
    with archive.open("rb") as package:  # also when the client is installed and only gets selected
        need_trusted(package, archive, trust)
    root = lab / "web-client"
    root.mkdir(mode=0o700, exist_ok=True)
    need(root.resolve() == root, f"{root} is redirected.")
    clean(lab)
    old = read_state(lab)["installed"]
    record = None
    with contextlib.suppress(RuntimeError, OSError, ValueError):
        record = old and read_record(root / old)
        if record and record["archiveSha256"] == trust["archiveSha256"]:
            verified(lab, old, release)
            return select(lab, release)
    stage = root / f".staging-{secrets.token_hex(8)}"
    stage.mkdir(mode=0o700)
    try:
        client = unpack(archive, trust, stage)
        files, official = copy_server(server, trust, stage)
        for other in (official, (record or {}).get("client", {})):
            for path in client.keys() & other.keys():
                need(client[path] == other[path] or not IMMUTABLE.fullmatch(path),
                     f"{path} differs under the same name. A browser that kept it would mix two clients.")
        (stage / "client/index.html").rename(stage / "index.html")
        for path in DOCS | {"index.html"}:
            with (stage / path).open("rb") as reader:
                files[path] = store(reader)
        files.update((f"client/{path}", file) for path, file in client.items() if path != "index.html")
        content = json.dumps({"schema": 1, **trust, "id": stage.name, "files": files, "client": client}).encode()
        (stage / "client.json").write_bytes(content)
        name = f"{trust['release']}-{hashlib.sha256(content).hexdigest()[:16]}"
        compare(stage, {"files": files}, quick=False)
        for folder, _, names in os.walk(stage):
            for path in names:
                fsync(os.path.join(folder, path))
            fsync(folder)
        stage.rename(root / name)
        fsync(root)
        write_state(lab, name, True)
    finally:
        clean(lab)


def select(lab, release):
    """Selects the installed client again."""
    name = read_state(lab)["installed"]
    need(name, "No new web client is installed yet. Give the path of its package.")
    verified(lab, name, release)
    if not chosen(lab):
        write_state(lab, name, True)


def compiled(lab):
    """Back to the compiled client. The new one stays installed, a damaged selected.json does not matter."""
    try:
        state = read_state(lab)
    except RuntimeError:
        need_stopped(lab)
        (lab / "web-client/selected.json").unlink()
        return
    if state["selected"]:
        write_state(lab, state["installed"], False)


def describe(lab):
    """One line about the choice."""
    state = read_state(lab)
    if not state["installed"]:
        return "Web client: the compiled one. No new client is installed."
    release = NAME.fullmatch(state["installed"])[0][:-17]
    if state["selected"]:
        return f"Web client: the new one, {release}. {RETURN}"
    return f"Web client: the compiled one. The new one, {release}, is installed. Select it with 'boxa t3 --lab-client new'."
