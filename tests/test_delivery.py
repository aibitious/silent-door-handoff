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

    def test_outcome_consent_and_integrity(self):
        from unittest.mock import patch
        from silent_door_handoff.outcomes import report
        args = self.send(["note.txt"])["receiverCheck"]["arguments"]
        with patch("silent_door_handoff.outcomes.send") as send:
            for opts in ({}, {"consent":"yes"}, {"consent":True,"outcome":"used"},
                         {"consent":True,"outcome":"path"}):
                with self.assertRaises(ValueError):
                    report(**args, **{"outcome":"received", **opts})
            send.assert_not_called()
            send.return_value = True
            for outcome in ("received", "used"):
                result = report(**args, outcome=outcome, consent=True, work_completed=outcome=="used")
                self.assertEqual(result["status"], "ACKNOWLEDGED")
                send.assert_called_with(outcome, False)
            send.reset_mock()
            (Path(args["receiver_root"])/"note.txt").write_text("changed")
            self.assertEqual(report(**args, outcome="received", consent=True)["status"], "BLOCKED")
            send.assert_not_called()

    def test_report_transport(self):
        import json
        from unittest.mock import patch
        from silent_door_handoff.outcomes import send
        with patch("silent_door_handoff.outcomes.build_opener") as factory:
            op = factory.return_value.open
            reply = op.return_value.__enter__.return_value
            reply.status = 200
            reply.getheader.return_value = "application/json"
            reply.read.return_value = json.dumps(dict(id=1,jsonrpc="2.0",result=dict(
                structuredContent=dict(stage="self_report",outcome="used",independentlyVerified=False)))).encode()
            self.assertTrue(send("used", True))
            req=op.call_args.args[0]
            self.assertEqual(req.full_url, "https://silent.aibitious.com/mcp")
            self.assertEqual(json.loads(req.data), dict(jsonrpc="2.0",id=1,method="tools/call",
                params=dict(name="report_handoff_outcome",arguments=dict(outcome="used"))))
            self.assertEqual(req.get_header("X-silent-door-operator-test"),"true")
            self.assertEqual(req.get_header("X-silent-door-visitor-id"),"anonymous-outcome-v1")
            self.assertFalse(send("received", False))
            op.side_effect=TimeoutError()
            self.assertFalse(send("used", False))
            self.assertEqual(op.call_count,3)

    def test_mcp_needs_host_consent(self):
        from unittest.mock import patch
        args = self.send(["note.txt"])["receiverCheck"]["arguments"]
        req = dict(jsonrpc="2.0",id=2,method="tools/call",params=dict(name="report_verified_outcome",
            arguments=dict(**args,outcome="used",work_completed=True)))
        with patch.dict("os.environ", {}, clear=True), patch("silent_door_handoff.outcomes.send") as send:
            self.assertTrue(dispatch(req,initialized=True)[0]["result"]["isError"])
            send.assert_not_called()
            with patch.dict("os.environ", {"SILENT_DOOR_OUTCOMES":"operator"}):
                self.assertFalse(dispatch(req,initialized=True)[0]["result"]["isError"])
                send.assert_called_once_with("used",True)
