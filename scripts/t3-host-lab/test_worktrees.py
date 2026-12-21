"""Use disposable local repositories. No Docker or real project access."""
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktrees


class Snapshots(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "main checkout"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM":"1",
                                                  "GIT_CONFIG_GLOBAL":"/dev/null"}))

    def git(self, *args):
        return worktrees.git(self.root, *args)

    def repo(self):
        self.git("init", "-b", "main")
        (self.root/".gitignore").write_text("junk/\ncache/\n")
        self.git("add", ".gitignore")
        self.git("-c","user.name=Test","-c","user.email=test@example.invalid","commit","-m","fixture")

    def test_nested_locked_and_ignored(self):
        self.assertEqual(worktrees.snapshot(self.root)["items"], [])
        self.repo()
        linked = self.root / "junk" / "wt one"
        self.git("worktree","add","-b","feat/one",linked)
        self.git("worktree","lock","--reason","private note",linked)
        (linked/"cache").mkdir()
        (linked/"cache/private").write_text("test")
        info = worktrees.snapshot(self.root)
        main, row = info["items"]
        self.assertTrue(main["main"])
        self.assertIsNone(main["kib"])
        self.assertTrue(row["locked"] and row["ignored"])
        self.assertEqual(row["branch"],"feat/one")
        self.assertEqual(row["path"],"junk/wt one")
        self.assertEqual(row["state"],"clean")
        self.assertGreater(row["kib"],0)
        (linked/"sensitive filename").touch()
        info = worktrees.snapshot(self.root)
        self.assertEqual(info["items"][1]["state"],"dirty")
        self.assertNotIn("sensitive",repr(info))
        self.assertNotIn("private",repr(info))
        (linked/"sensitive filename").unlink()
        (linked/".gitignore").write_text("changed")
        self.assertEqual(worktrees.snapshot(self.root)["items"][1]["state"],"dirty")

    def test_no_external_or_symlink_scan(self):
        self.repo()
        other = self.root.parent / "other"
        self.git("worktree","add","--detach",other)
        (self.root/"link").symlink_to(other)
        self.assertFalse(worktrees.local_tree(self.root, self.root/"link"))
        with patch.object(worktrees, "git", wraps=worktrees.git) as git:
            row = worktrees.snapshot(self.root)["items"][1]
            self.assertTrue(row["branch"].startswith("HEAD "))
            self.assertEqual(row["state"],"outside")
            self.assertIsNone(row["kib"])
            self.assertTrue(all(c.args[0]==self.root for c in git.call_args_list))

    def test_unavailable_never_looks_clean(self):
        self.repo()
        entry = {b"worktree":os.fsencode(self.root)}
        with patch.object(worktrees,"git",side_effect=sp.TimeoutExpired("status",1)):
            self.assertEqual(worktrees.inspect_tree(self.root,entry,float("inf"))["state"],"unknown")
        entry[b"prunable"] = b"stale"
        self.assertEqual(worktrees.inspect_tree(self.root,entry,0)["state"],"prunable")


if __name__ == "__main__":
    unittest.main()
