"""Use two local Deep Agents to draft and check the actual checked-out release."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tomllib

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGCHAIN_TRACING"] = "false"

from langchain_ollama import ChatOllama
from silent_door_review import run_review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--workspace", type=Path, required=True, help="Existing private controller directory")
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=base, text=True).strip()
    server = json.loads((base / "server.json").read_text(encoding="utf-8"))
    npm = json.loads((base / "package.json").read_text(encoding="utf-8"))
    project = tomllib.loads((base / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if not (project["version"] == npm["version"] == server["version"]
            and project["name"] == npm["name"] == "silent-door-handoff"):
        raise ValueError("Check release metadata first")
    checksum = server["packages"][0]["fileSha256"]
    install = "npm install " + npm["name"] + "@" + npm["version"]
    pip = "pip install " + project["name"] + "==" + project["version"]
    model = ChatOllama(model="qwen3.5:4b", temperature=0, reasoning=False, num_ctx=12288,
                       num_predict=1300, base_url=f"http://127.0.0.1:{args.port}",
                       client_kwargs={"trust_env": False, "timeout": 300})
    fields = ["MCP Registry ID: " + server["name"], "SHA256: " + checksum,
              "Python: " + project["requires-python"], install, pip]
    result = run_review(
        producer_model=model, reviewer_model=model, workspace=args.workspace.absolute(),
        paths=["release.md"], revision=revision,
        required_values=[server["name"], checksum, npm["version"], install, pip],
        produce="Use write_file for /release.md. Write an installation checklist with one sentence explaining "
                "what to verify before handing off files. Include all the following fields verbatim, one per line. "
                "Do not abbreviate any field.\n" + "\n".join(fields),
        review="Quote ALL of these literal values from the supplied document: MCP Registry ID including io.github "
               "prefix, full 64-character checksum, release version, and both installation commands. Then give a "
               "short verdict on whether the npm package name differs from the registry ID. No tools.")
    check = result["receiverCheck"]
    run = Path(check["arguments"]["receiver_root"]).parent
    (run / "review.txt").write_text(result["review"], encoding="utf-8")
    (run / "receipt.json").write_text(json.dumps(check), encoding="utf-8")
    print("Verified handoff and review stored in", run)


if __name__ == "__main__":
    main()
