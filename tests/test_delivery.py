import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from silent_door_handoff import deliver, verify
from silent_door_handoff.server import dispatch


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "source"
        self.src.mkdir()
        (self.src / "note.txt").write_bytes(b"selected")
        (self.src / "extra").write_bytes(b"private")

    def send(self, names):
        return deliver(str(self.src), names, "review", "one", str(self.root / "job"))

    def test_delivery(self):
        args = self.send(["note.txt"])["receiverCheck"]["arguments"]
        target = Path(args["receiver_root"])
        self.assertEqual(verify(**args)["status"], "READY")
        self.assertFalse((target / "extra").exists())
        with self.assertRaises(FileExistsError):
            self.send(["note.txt"])
        (target / "note.txt").write_bytes(b"stale")
        self.assertEqual(verify(**args)["status"], "BLOCKED")

    def test_invalid(self):
        for names in [[], ["../note.txt"], ["note.txt", "note.txt"]]:
            with self.assertRaises(ValueError):
                self.send(names)

    def test_local_preview(self):
        req = {"id": 2, "jsonrpc": "2.0", "method": "tools/call",
               "params": {"name": "prepare_local_repository_handoff",
                          "arguments": {"repository_root": str(self.src), "paths": ["note.txt"]}}}
        res, _ = dispatch(req, initialized=True)
        self.assertFalse(res["result"]["isError"])
        self.assertFalse(res["result"]["structuredContent"]["requestSent"])
