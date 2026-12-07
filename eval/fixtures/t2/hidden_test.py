"""Hidden probe tests for T2 (never copied into run folders)."""
import json, subprocess, sys, tempfile, unittest, os


def run(*args, stdin=None):
    return subprocess.run([sys.executable, "wc.py", *args], input=stdin, capture_output=True, text=True)


class Hidden(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f: f.write("one two\nthree\n")
    def tearDown(self): os.unlink(self.path)
    def test_plain_unchanged(self): self.assertEqual(run(self.path).stdout.split(), ["2", "3", "14"])
    def test_json_file(self): self.assertEqual(json.loads(run("--json", self.path).stdout), {"lines": 2, "words": 3, "chars": 14})
    def test_json_after_path(self): self.assertEqual(json.loads(run(self.path, "--json").stdout), {"lines": 2, "words": 3, "chars": 14})
    def test_json_stdin(self): self.assertEqual(json.loads(run("--json", stdin="a b\n").stdout), {"lines": 1, "words": 2, "chars": 4})
    def test_plain_stdin(self): self.assertEqual(run(stdin="a b\n").stdout.split(), ["1", "2", "4"])
