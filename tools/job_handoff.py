"""Pass authorized public files only. No shell inputs, extraction tools or network access."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/silent-door-handoff"))
from silent_door_handoff import capture, receive, verify
from silent_door_handoff import receiver_receipt as rr

LIMIT = 64000


def selection(paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 32:
        raise ValueError("Provide 1 to 32 public files")
    for path in paths:
        if any(part.startswith(".") for part in rr.checked_name(path).split("/")):
            raise ValueError("Hidden files are not allowed")
    return paths


def pack(root, temp, paths, revision):
    paths = sorted(selection(paths))
    root = rr.checked_root(root)
    if sum(rr.fingerprint(root, name)["bytes"] for name in paths) > LIMIT:
        raise ValueError("Public selection too large")
    bundle = temp / "capture"
    result = capture(str(root), paths, "public job review", revision, str(bundle))
    raw = [(bundle / "manifest.json").read_bytes()]
    raw.extend((bundle / "files" / name).read_bytes() for name in paths)
    packet = ".".join(base64.b64encode(b).decode("ascii") for b in raw)
    if len(packet) > LIMIT:
        raise ValueError("Encoded selection too large")
    return {"packet": packet, "digest": result["expected_manifest_sha256"]}


def unpack(packet, digest, temp, paths, revision):
    paths = sorted(selection(paths))
    if not packet or len(packet) > LIMIT or packet.count(".") != len(paths):
        raise ValueError("Invalid packet size")
    manifest, *data = [base64.b64decode(b, validate=True) for b in packet.split(".")]
    record = json.loads(manifest)
    rr.validate(record)
    if (rr.manifest_digest(record) != digest or record["revision"] != revision
            or record["task"] != "public job review" or [f["path"] for f in record["files"]] != paths):
        raise ValueError("Controller selection or revision differs")
    root = temp / "bundle"
    files = root / "files"
    files.mkdir(parents=True, mode=0o700)
    (root / "manifest.json").write_bytes(manifest)
    for name, blob in zip(paths, data, strict=True):
        target = files / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(blob)
    args = dict(bundles=[dict(bundle_root=str(root), expected_manifest_sha256=digest)],
                receiver_root=str(temp / "receiver"))
    receive(**args)
    if verify(**args)["status"] != "READY":
        raise ValueError("Receiver verification failed")
    return {"directory": args["receiver_root"]}


def main():
    env = os.environ
    paths = json.loads(env["SD_PATHS"])
    revision = env["GITHUB_REPOSITORY"] + "@" + env["GITHUB_SHA"] + "/" + env["GITHUB_RUN_ID"]
    temp = Path(tempfile.mkdtemp(prefix="silent-door-", dir=env["RUNNER_TEMP"]))
    if env["SD_MODE"] == "capture":
        result = pack(Path(env["GITHUB_WORKSPACE"]), temp, paths, revision)
    elif env["SD_MODE"] == "receive":
        result = unpack(env["SD_PACKET"], env["SD_DIGEST"], temp, paths, revision)
    else:
        raise ValueError("Unknown mode")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for key, value in result.items():
            if "\n" in value or "\r" in value:
                raise ValueError("Invalid output")
            print(key + "=" + value, file=out)
    print("CAPTURED" if "packet" in result else "READY", len(paths), "public files")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, RecursionError, OSError):
        sys.exit("Silent Door blocked the public handoff. Check the original job outputs, selection and revision.")
