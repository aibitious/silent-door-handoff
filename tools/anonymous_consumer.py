"""Anonymous controlled consumer. No GitHub login, repository checkout or model key."""
from pathlib import Path
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import urllib.request
import zipfile


def fetch(url):
    with urllib.request.urlopen(url, timeout=40) as response:
        return response.read()


def invoke(command, method, params):
    requests = [{"jsonrpc":"2.0", "id":1, "method":"initialize", "params":{
        "protocolVersion":"2025-11-25","capabilities":{}, "clientInfo":{"name":"release-consumer","version":"1"}}},
        {"jsonrpc":"2.0","method":"notifications/initialized"},
        {"jsonrpc":"2.0","id":2,"method":method,"params":params}]
    output = subprocess.run(command, input="".join(json.dumps(r)+"\n" for r in requests),
                            text=True, capture_output=True, timeout=90, check=True)
    parsed = [json.loads(line) for line in output.stdout.splitlines()]
    assert parsed[0]["result"]["serverInfo"]["version"] == "0.7.0"
    return parsed[-1]["result"]


def run(root):
    listing = json.loads(fetch("https://registry.modelcontextprotocol.io/v0.1/servers?search=silent-door"))
    entry = next(item["server"] for item in listing["servers"]
                 if item["server"]["name"] == "io.github.aibitious/silent-door-handoff"
                 and item["server"]["version"] == "0.7.0")
    package = entry["packages"][0]
    base = "https://github.com/aibitious/silent-door-handoff/releases/download/v0.7.0/"
    assert package["identifier"] == base+"silent-door-handoff.mcpb"
    raw = fetch(package["identifier"])
    assert hashlib.sha256(raw).hexdigest() == package["fileSha256"] == "b644bdf01f824f4ad1692691dcd1a76b6fe5197ef4cca3f678457e5908963c86"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        archive.extractall(root / "bundle")
    manifest = json.loads((root / "bundle/manifest.json").read_text())
    config = manifest["server"]["mcp_config"]
    mcp = [config["command"], *(a.replace("${__dirname}", str(root/"bundle")) for a in config["args"])]
    tools = invoke(mcp, "tools/list", {})["tools"]
    assert {"deliver_local_handoff", "verify_received_handoff"} <= {t["name"] for t in tools}
    print("Registry bundle verified. Tool count",len(tools))
    source = root/"producer"
    source.mkdir()
    (source/"review.txt").write_bytes(b"selected release notes")
    (source/"unselected").write_bytes(b"other")
    delivery = invoke(mcp, "tools/call", {"name":"deliver_local_handoff","arguments":{
        "root":str(source),"paths":["review.txt"],"delivery_root":str(root/"job"),
        "task":"release review","revision":"r1"}})["structuredContent"]
    assert delivery["status"] == "DELIVERED"
    check = delivery["receiverCheck"]
    dest = Path(check["arguments"]["receiver_root"])
    assert not (dest/"unselected").exists()
    assert (dest/"review.txt").read_bytes() == b"selected release notes"
    for filename, digest in [
        ("silent_door_handoff-0.7.0-py3-none-any.whl","2c431698eed781f7b0d916c9b6d8c42ace4151d0f587f2e89646877f2acbbd96"),
        ("silent-door-handoff-0.7.0.tgz","7c88a520634468ab0e066f2c61b00ff34cd2c486693033669db224de29eb1d9a")]:
        data = fetch(base + filename)
        assert hashlib.sha256(data).hexdigest() == digest
        (root/filename).write_bytes(data)
    local = root / "pip-installed"
    subprocess.run([sys.executable,"-Im","pip","--isolated","install","--no-index","--no-deps",
                    "--target",str(local),str(next(root.glob("*.whl")))],check=True)
    pip = [sys.executable,"-I","-c","import sys; sys.path.insert(0,sys.argv[1]); from silent_door_handoff.server import main; main()",str(local)]
    npx = ["npx","--yes","--offline","--package="+str(next(root.glob("*.tgz"))),"silent-door-handoff"]
    for cmd in (pip, npx):
        assert invoke(cmd, "tools/call", check)["structuredContent"]["status"] == "READY"
    (dest/"review.txt").write_bytes(b"stale")
    assert invoke(mcp,"tools/call", check)["structuredContent"]["status"] == "BLOCKED"
    print("pip and npx verified delivery. Unselected file absent. Stale copy blocked.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as parent:
        run(Path(parent).resolve())
