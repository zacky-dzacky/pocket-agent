"""Offline tests for notes.py. Run: python3 -m unittest discover tests"""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import notes  # noqa: E402


class MtimePreservingSync(unittest.TestCase):
    """A sync client replaces a note but keeps its mtime and size (review on PR #4)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = os.path.join(self.tmp.name, "vault")
        os.makedirs(self.vault)
        self._db, self._dir = notes.DB, notes.notes_dir
        notes.DB = os.path.join(self.tmp.name, "notes.db")
        notes.notes_dir = lambda: self.vault
        for n in ("Alpha", "Bravo"):
            self.write(n + ".md", f"# {n}\n")
        self.src = self.write("Src.md", "See [[Alpha]].\n")

    def tearDown(self):
        notes.DB, notes.notes_dir = self._db, self._dir
        self.tmp.cleanup()

    def write(self, name, text):
        p = os.path.join(self.vault, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def backlinks(self, note):
        return notes.related(note).split("Linked from:\n")[1].split("\nTags:")[0]

    def swap_keep_mtime(self):
        st = os.stat(self.src)
        self.write("Src.md", "See [[Bravo]].\n")          # same byte count
        os.utime(self.src, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(os.stat(self.src).st_size, st.st_size)

    def test_fast_path_misses_it(self):
        notes.reindex(force=True)
        self.swap_keep_mtime()
        notes.reindex(force=True)
        self.assertIn("Src.md", self.backlinks("Alpha"))   # documents the limitation

    def test_rebuild_drops_old_backlink(self):
        notes.reindex(force=True)
        self.swap_keep_mtime()
        self.assertIn("Rebuilt the index: 3 notes", notes.rebuild())
        self.assertNotIn("Src.md", self.backlinks("Alpha"))
        self.assertIn("Src.md", self.backlinks("Bravo"))
        self.assertIn("Src.md", notes.search("Bravo"))


if __name__ == "__main__":
    unittest.main()
