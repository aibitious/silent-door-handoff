"""stdio MCP by default, with explicit delivery and verification commands."""
import argparse
import json
import sys
from pathlib import Path
from . import __version__, deliver, verify
from .receiver_receipt import load_manifest


def main():
    parser = argparse.ArgumentParser(prog="silent-door-handoff")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("serve", help="Run the local MCP server on stdio (default)")
    send = commands.add_parser("deliver", help="Capture and deliver selected local files")
    for option in ("root", "task", "revision", "delivery-root"):
        send.add_argument("--" + option, required=True)
    send.add_argument("paths", nargs="+")
    check = commands.add_parser("verify", help="Read a trusted delivery receipt on the receiver")
    check.add_argument("receipt")
    args = parser.parse_args()
    if args.action in (None, "serve"):
        from .server import main as serve
        return serve()
    try:
        if args.action == "deliver":
            result = deliver(str(Path(args.root).absolute()), args.paths, args.task,
                             args.revision, str(Path(args.delivery_root).absolute()))
        else:
            check = load_manifest(Path(args.receipt))["receiverCheck"]
            if check["name"] != "verify_received_handoff":
                raise ValueError("Unexpected receiver operation")
            result = verify(**check["arguments"])
        print(json.dumps(result, ensure_ascii=True))
        return 2 if result["status"] == "BLOCKED" else 0
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        print(json.dumps(dict(status="BLOCKED", reason="Check the original receipt, file selection and paths. Use a fresh delivery directory.")))
        return 2


if __name__ == "__main__":
    sys.exit(main())
