"""The build sets the mode of every file the Dockerfile copies, and leaves out
what Python compiled on the host.

``COPY`` keeps the modes of the build context, so a checkout made under
``umask 077`` gave an image whose commands ``node`` could not run. The rules
are in the Dockerfile above its first ``COPY``. No ``docker build`` here: the
modes of a real image are compared on the host.
"""

import os
import posixpath
import re
import shlex
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TREE_MODE = "u=rwX,go=rX"
BIN = "/usr/local/bin"
# In BIN, but always started through an interpreter.
NOT_COMMANDS = {"/usr/local/bin/boxa-codex-awake.py"}


def instructions(text: str) -> list:
    """``(name, arguments)`` with continuation lines joined, comments dropped."""
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    joined = re.sub(r"\\\n", " ", "\n".join(lines))
    out = []
    for line in joined.splitlines():
        if line.strip():
            name, _, args = line.strip().partition(" ")
            out.append((name.upper(), args.strip()))
    return out


def inside(path: str, parent: str) -> bool:
    return path == parent or path.startswith(parent + "/")


def run_targets(args: str, *command: str) -> list:
    """Absolute paths that ``command`` gets in a RUN joined by ``&&``."""
    out = []
    for part in args.split("&&"):
        words = part.split()
        if words[:len(command)] == list(command):
            out += [w.rstrip("/") for w in words[len(command):] if w.startswith("/")]
    return out


def problems(text: str, repo: str = REPO) -> list:
    """What is wrong with the modes of the copied files, one line for each."""
    found = []
    steps = instructions(text)
    made = {BIN}  # in the base image
    for i, (name, args) in enumerate(steps):
        if name == "RUN":
            for path in run_targets(args, "mkdir", "-p"):
                while path != "/":
                    made.add(path)
                    path = posixpath.dirname(path)
        if name not in ("COPY", "ADD"):
            continue
        words = shlex.split(args)
        flags = dict(w[2:].partition("=")[::2] for w in words if w.startswith("--"))
        if "from" in flags:
            continue  # not from the checkout
        *sources, dest = [w for w in words if not w.startswith("--")]
        what = f"{name} {' '.join(sources)}"
        trees = [s for s in sources if os.path.isdir(os.path.join(repo, s))]
        mode = flags.get("chmod")
        if mode is None:
            fixed = [p for later, a in steps[i + 1:] if later == "RUN"
                     for p in run_targets(a, "chmod", "-R", TREE_MODE)]
            if not any(inside(dest.rstrip("/"), p) for p in fixed):
                found.append(f"{what}: the mode comes from the checkout")
            continue
        if not re.fullmatch(r"0?[0-7]{3}", mode):
            found.append(f"{what}: --chmod={mode} is not octal, it needs Dockerfile frontend 1.14")
            continue
        if trees:
            found.append(f"{what}: --chmod={mode} gives directories and files the same mode")
            continue
        folder = dest.rstrip("/") if dest.endswith("/") else posixpath.dirname(dest)
        if folder not in made:
            found.append(f"{what}: {folder} is not made before, it can get the mode {mode}")
        for source in sources:
            path = posixpath.join(folder, posixpath.basename(source)) if dest.endswith("/") else dest
            command = posixpath.dirname(path) == BIN and path not in NOT_COMMANDS
            wanted = "755" if command else "644"
            if mode.lstrip("0") != wanted:
                found.append(f"{what}: {path} has the mode {mode}, not {wanted}")
    return found


class DockerfileModes(unittest.TestCase):
    def test_the_build_sets_the_mode_of_everything_it_copies(self):
        with open(os.path.join(REPO, "Dockerfile")) as fh:
            text = fh.read()
        self.assertGreater(sum(n == "COPY" for n, _ in instructions(text)), 40)
        self.assertEqual(problems(text), [])

    def test_the_context_has_no_compiled_python_and_everything_else(self):
        with open(os.path.join(REPO, ".dockerignore")) as fh:
            rules = [l.strip() for l in fh if l.strip() and not l.startswith("#")]
        self.assertEqual(rules, ["**/__pycache__", "**/*.pyc"])

    def test_what_is_narrow_on_purpose_stays_narrow(self):
        """No recursive chmod reaches it, and nothing gives it another mode later."""
        narrow = {"/home/boxa-mcp": "700", "/home/node/.ssh": "700",
                  "/home/node/.ssh/known_hosts": "600", "/home/node/.Xauthority": "600",
                  "/etc/sudoers.d/x11-forward": "440"}
        with open(os.path.join(REPO, "Dockerfile")) as fh:
            runs = [a for n, a in instructions(fh.read()) if n == "RUN"]
        modes, trees = {}, []
        for args in runs:
            for part in args.split("&&"):
                words = part.split()
                if words[:2] == ["chmod", "-R"]:
                    trees += [w.rstrip("/") for w in words[3:]]
                elif words[:1] == ["chmod"]:
                    for path in words[2:]:
                        modes.setdefault(path.rstrip("/"), []).append(words[1].lstrip("0"))
        self.assertEqual({p: modes.get(p) for p in narrow}, {p: [m] for p, m in narrow.items()})
        self.assertEqual(sorted(trees), ["/etc/claude-defaults", "/usr/local/share/boxa"])

    def test_the_bundled_dotfiles_that_are_private_say_so_in_their_name(self):
        """chezmoi takes the mode from the name, so chmod -R on the source changes nothing."""
        for path in ("private_dot_config", "private_dot_config/atuin/private_config.toml"):
            self.assertTrue(os.path.exists(os.path.join(REPO, "dotfiles", path)), path)

    def one(self, text: str, expected: str):
        found = problems(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn(expected, found[0])

    def test_a_file_without_a_mode_is_found(self):
        for name in ("COPY", "copy", "ADD", "COPY --chown=node:node"):
            with self.subTest(name):
                self.one(f"{name} scripts/job.sh /usr/local/bin/boxa-job\n",
                         "comes from the checkout")
        self.one("COPY scripts/job.sh \\\n  /usr/local/bin/boxa-job\n", "comes from the checkout")

    def test_plus_x_is_not_enough(self):
        self.one("COPY scripts/job.sh /usr/local/bin/boxa-job\n"
                 "RUN chmod +x /usr/local/bin/boxa-job\n", "comes from the checkout")

    def test_a_tree_needs_a_later_chmod_of_its_path(self):
        copy = "COPY scripts/jobs/ /usr/local/share/boxa/jobs/\n"
        chmod = "RUN chmod -R u=rwX,go=rX "
        self.assertEqual(problems(copy + chmod + "/usr/local/share/boxa\n"), [])
        self.assertEqual(problems(copy + "RUN true && \\\n chmod -R u=rwX,go=rX "
                                  "/usr/local/share/boxa/jobs/ && true\n"), [])
        for text in (copy, chmod + "/usr/local/share/boxa\n" + copy,
                     copy + chmod + "/usr/local/share/boxa/job\n",
                     copy + "# " + chmod + "/usr/local/share/boxa\n"):
            with self.subTest(text):
                self.one(text, "comes from the checkout")

    def test_an_octal_mode_on_a_tree_is_found(self):
        self.one("COPY --chmod=755 scripts/jobs/ /usr/local/share/boxa/jobs/\n", "the same mode")

    def test_a_symbolic_mode_is_found(self):
        self.one("COPY --chmod=u=rwX,go=rX scripts/jobs/ /usr/local/share/boxa/jobs/\n",
                 "frontend 1.14")

    def test_a_missing_target_directory_is_found(self):
        copy = "COPY --chmod=644 lib/subid.sh /usr/local/lib/boxa/subid.sh\n"
        self.one(copy, "/usr/local/lib/boxa is not made before")
        self.one(copy + "RUN mkdir -p /usr/local/lib/boxa\n", "is not made before")
        self.assertEqual(problems("RUN mkdir -p /usr/local/lib/boxa\n" + copy), [])

    def test_a_command_must_be_executable_and_readable(self):
        for mode in ("644", "711", "700"):
            with self.subTest(mode):
                self.one(f"COPY --chmod={mode} scripts/n /usr/local/bin/\n", "not 755")
        self.one("RUN mkdir -p /etc/codex\nCOPY --chmod=600 "
                 "managed-settings/codex/managed_config.toml /etc/codex/managed_config.toml\n",
                 "not 644")


if __name__ == "__main__":
    unittest.main()
