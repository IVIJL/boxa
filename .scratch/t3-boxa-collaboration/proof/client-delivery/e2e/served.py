"""Compares what the running server sends with the package's own manifest and the selected pair.

    served.py LAB SETTINGS

T3 answers an unknown path with index.html and status 200, so only bytes and content types count."""
import collections
import hashlib
import html
import http.client
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

lab, settings = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
pair = lab / "pairs" / json.loads((lab / "selection.json").read_text())["current"]
listed = json.loads((pair / "client-release/manifest.json").read_text())["files"]
record = json.loads((pair / "pair.json").read_text())
connection = http.client.HTTPConnection("127.0.0.1", 39830, timeout=20)


def get(path):
    connection.request("GET", "/" + quote(path))
    response = connection.getresponse()
    return response, response.read()


response, root = get("")
types, wrong, routes, page = collections.Counter(), [], [], None
for file in listed:
    response, body = get(file["path"])
    kind = response.headers.get("Content-Type", "").partition(";")[0]
    types[f"{Path(file['path']).suffix or 'none'} {kind}"] += 1
    if file["path"] == "index.html":
        page = body
    elif not Path(file["path"]).suffix and body == root:
        routes.append(file["path"])  # T3's server takes a path without a suffix for a route of the page
    elif response.status != 200 or hashlib.sha256(body).hexdigest() != file["sha256"]:
        wrong.append((file["path"], response.status, kind, len(body), file["size"]))
print(f"{len(listed)} files of the manifest requested, {len(listed) - len(wrong) - len(routes) - 1} identical, {len(wrong)} differ")
print("answered with the page, because they have no suffix:", *routes)
for item in wrong[:20]:
    print("DIFFERS", *item)
print("content types", dict(sorted(types.items())))

tag = re.search(rb'<meta name="boxa-lab" content="([^"]*)">', root)
lab_tag = json.loads(html.unescape(tag[1].decode()))
stock = next(file for file in listed if file["path"] == "index.html")
plain = root.replace(tag[0] + b"\n", b"")
hooks = re.findall(rb"importmap|boxaLab|boxa-(?:chat|wake|lab)-[0-9a-f]+", root)
print("page:", response.headers.get("Cache-Control"), "| / is /index.html:", root == page,
      "| digest in pair.json:", hashlib.sha256(root).hexdigest() == record["indexSha256"],
      "| without the tag it is the packaged page:", hashlib.sha256(plain).hexdigest() == stock["sha256"])
print("settings in the page:", json.dumps(lab_tag))
expected = {"claudeContextDisplayLimit": settings["claudeContextDisplayLimit"],
            "send": {key: settings[key] for key in ("picker", "boxaRuntimeMode", "hostComposerMode")}}
print("compiled Lab hooks in the page:", len(hooks))
response, missing = get("assets/boxa-wake-0123456789abcdef.js")
print("unknown asset:", response.status, response.headers.get("Content-Type"), "is the page:", missing == root)
sys.exit(bool(wrong or hooks or lab_tag != expected or root != page
              or hashlib.sha256(root).hexdigest() != record["indexSha256"]
              or hashlib.sha256(plain).hexdigest() != stock["sha256"]))
