"""Real Deep Agents execution with scripted model messages. No API calls."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
from deepagents import create_deep_agent
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from silent_door_handoff import receive, verify, verified_backend
from silent_door_handoff.deepagents import HandoffAgent, capture_outputs


class OfflineModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def scripted(tool, **args):
    return OfflineModel(responses=[
        AIMessage(content="", tool_calls=[dict(name=tool, args=args, id="selected")]),
        AIMessage(content="Finished")])

def run(root):
    receipts = []
    middleware = capture_outputs(workspace=root, paths=["release.txt"], task="release",
                                 revision="r1", on_capture=receipts.append)
    producer = create_deep_agent(model=scripted("write_file", file_path="/release.txt",
                                 content="revision-seven"), middleware=[middleware])
    request = {"messages": [("user", "Write release notes")]}
    producer.invoke(request)
    assert len(receipts) == 1
    args = dict(bundles=receipts, receiver_root=str(root / "review"))
    receive(**args)
    assert verify(**args)["status"] == "READY"
    backend = verified_backend(dict(name="verify_received_handoff", arguments=args))
    assert backend.download_files(["/release.txt"])[0].content == b"revision-seven"
    reviewer = HandoffAgent(source=root / "review", paths=["release.txt"], workspace=root,
                            task="review", revision="r1",
                            model=scripted("read_file", file_path="/release.txt"))
    result = reviewer.invoke({"messages": [("user", "Read the release notes")]})
    assert any("revision-seven" in str(m.content) for m in result["result"]["messages"] if m.type == "tool")
    (root / "review/release.txt").write_bytes(b"stale")
    assert verify(**args)["status"] == "BLOCKED"
    print("Producer output captured, reviewer read the original bytes, stale copy blocked.")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder).resolve())
