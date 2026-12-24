from pathlib import Path
import tempfile
import unittest

from tools.job_handoff import pack, unpack


class JobHandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        source = self.temp / "src"
        source.mkdir()
        (source / "v.txt").write_bytes(b"v2")
        (source / "public.txt").write_bytes(b"v1")
        (source / "excluded").write_bytes(b"private")
        self.paths = ["v.txt", "public.txt"]
        self.revision = "project@v2/5"
        self.result = pack(source, self.temp, self.paths, self.revision)

    def test_selected(self):
        directory = Path(unpack(**self.result, temp=self.temp, paths=self.paths,
                                revision=self.revision)["directory"])
        self.assertEqual((directory / "public.txt").read_bytes(), b"v1")
        self.assertEqual((directory / "v.txt").read_bytes(), b"v2")
        self.assertFalse((directory / "excluded").exists())

    def test_blocks(self):
        for i, overrides in enumerate([
            {"paths": ["../v.txt", "public.txt"]}, {"revision": "new-run"},
            {"paths": ["v.txt", "other"]}, {"digest": "0"*64},
            {"packet": self.result["packet"].rsplit(".", 1)[0] + ".eHg="},
            {"packet": "x"*64001}, {"paths": [".git/config"]},
        ]):
            dest = self.temp / str(i)
            dest.mkdir()
            args = dict(self.result, temp=dest, paths=self.paths, revision=self.revision)
            with self.subTest(i=i), self.assertRaises(ValueError):
                unpack(**{**args, **overrides})
            self.assertFalse((dest / "receiver").exists())
