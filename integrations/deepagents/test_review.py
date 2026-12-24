"""Offline framework regression. A scripted model cannot establish independent adoption."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from silent_door_review import run_review, review_received


class Writer(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class ReviewTests(unittest.TestCase):
    def test_uses_selected_output_only_and_stops_before_model_on_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            writer = Writer(responses=[
                AIMessage(content="", tool_calls=[dict(name="write_file",
                          args=dict(file_path="/change.txt", content="changed API"), id="w1")]),
                AIMessage(content="saved")])
            reviewer = Writer(responses=[AIMessage(content="reviewed")])
            result = run_review(producer_model=writer, reviewer_model=reviewer, workspace=root,
                                paths=["change.txt"], revision="r1", produce="write", review="read")
            self.assertEqual(result["review"], "reviewed")
            check = result["receiverCheck"]
            file = Path(check["arguments"]["receiver_root"]) / "change.txt"
            self.assertEqual(file.read_text(), "changed API")
            with patch("silent_door_review.create_deep_agent", side_effect=AssertionError("must not run")):
                with self.assertRaisesRegex(ValueError, "producer output"):
                    review_received(reviewer, check, ["change.txt"], "read", required_values=["missing"])
            with self.assertRaisesRegex(ValueError, "required evidence"):
                review_received(reviewer, check, ["change.txt"], "read", required_values=["changed API"])
            file.write_text("new bytes")
            with patch("silent_door_review.create_deep_agent", side_effect=AssertionError("must not run")):
                with self.assertRaises(ValueError):
                    review_received(reviewer, check, ["change.txt"], "read")


if __name__ == "__main__":
    unittest.main()
