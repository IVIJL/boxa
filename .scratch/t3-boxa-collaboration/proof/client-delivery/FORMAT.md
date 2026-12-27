# Package format

One release is one archive plus one trust record that travels separately.

## Archive

`t3-lab-client-<release>.tar.gz`, for example release `0.1.18-boxa.1`. It has
no top directory and only regular files and directories. `pack.py` writes it
deterministically: paths sorted by bytes, mtime 0, uid and gid 0, no names,
modes 0644 and 0755, gzip without a name or time.

| Path | Content |
| --- | --- |
| `client/` | The built static client: `vp build`, then what T3's release does with it (production icons, no source maps, no `.well-known`). `.vite/manifest.json` belongs to it, the server reads it. Its keys are sorted, because Vite writes them in another order every time |
| `manifest.json` | `{"schema": 1, "files": [{"path", "size", "sha256"}]}` for every file below `client/`, paths relative to `client/`, sorted by bytes |
| `release.json` | See below |
| `LICENSE`, `NOTICE.md` | Upstream license and attribution, what Boxa changed |
| `BUILD.md` | How to build the same archive again |

`release.json` describes the release. The installer never uses it to decide
whether to trust the archive:

```json
{
  "schema": 1,
  "release": "0.1.18-boxa.1",
  "t3": {"version": "0.1.18", "commit": "...", "serverSha256": "..."},
  "clientDigest": "...",
  "modules": ["threadContext", "send"],
  "inputs": {"lockfile": "sha256", "node": "...", "pnpm": "...", "patches": [{"path", "sha256"}], "settings": {}}
}
```

`clientDigest` is the SHA-256 of the lines `<sha256>  <path>\n` for every
file in the manifest, in manifest order.

## Trust record

`trust.json`, kept with Boxa and never read from the archive:

```json
{
  "schema": 1,
  "release": "0.1.18-boxa.1",
  "archive": "t3-lab-client-0.1.18-boxa.1.tar.gz",
  "archiveSize": 0,
  "archiveSha256": "...",
  "clientDigest": "...",
  "t3Version": "0.1.18",
  "serverSha256": "...",
  "modules": ["threadContext", "send"],
  "serverTreeSha256": "..."
}
```

`serverTreeSha256` is optional. It is computed like `clientDigest`, over all
files of the unpacked official release, and allows an install from the
directory that `scripts/t3.py` keeps instead of the release archive.
`install.py server-digest` prints it.

`serverSha256` is the digest of the official release archive, the same value
as `t3.SHA256` in `scripts/t3.py`.

## Installation

A *pair* is a directory with the official server tree and one client. The
installer builds a pair beside the running one from the verified official
runtime and the verified archive, checks it whole, and only then selects it.

- `pairs/<name>/` holds the server tree without its own client, the client in
  `client/`, the package's documents in `client-release/` and `pair.json`
  (origin, server digest, client digest, per-install settings, the digest of
  the rendered `index.html` and size and digest of every file). A pair never
  changes after it is selected.
- `<name>` is `<release>-<first 16 digits of the SHA-256 of pair.json>`. Every
  pair has a random id in `pair.json`, so names do not repeat.
- `selection.json` is `{"schema": 1, "current": name, "previous": name}`.
  The installer replaces it by an atomic rename while the Lab is stopped.
  `previous` is null after an install into a Lab that never had a runtime.
- Whatever else is in `pairs/` under such a name or as `.staging-<id>` is a
  leftover. The next install removes it.
- Per-install settings such as the picker address go into the rendered
  `index.html` of the pair. The archive has none.
- The first `previous` is the existing Lab runtime as `launch.py` made it.
  It is adopted by reference and not modified. Its pair is only a
  `pair.json` with the origin `compiled-lab` and the runtime's directory name.
- File times matter. T3's server builds the validator of a file that is not HTML
  from its size and time only. The archive has time 0 everywhere, so the installer
  must give the files of a new pair the current time. Otherwise a browser can keep
  an old icon, `manifest.webmanifest` or `third-party-licenses.json` of the same
  size after a switch. T3's own archive does the same for these files. Files listed
  in `.vite/manifest.json` with a hash in the name are cached for a year by name,
  so a changed copy of such a file needs a new name.
