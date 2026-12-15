"""Build MCP arguments from explicit local selections; no contents or network IO."""
from __future__ import annotations

import argparse
import json
import stat
from pathlib import Path


def _link(path: Path, mode: int) -> bool:
    return stat.S_ISLNK(mode) or path.is_junction()


def build_manifest(root: Path, selected: list[str]) -> dict:
    """Inspect only selected names and ancestor metadata, preserving input order."""
    if not isinstance(selected, list) or not 1 <= len(selected) <= 1024:
        raise ValueError("Select 1 to 1024 authorized relative filenames locally first")
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository root must be a directory")
    entries, seen = [], set()
    for name in selected:
        if (not isinstance(name, str) or not name or len(name.encode()) > 512
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or ":" in name or "\\" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or name in seen):
            raise ValueError("Selection contains an invalid or duplicate relative filename")
        seen.add(name)
        path = root
        parts = name.split("/")
        for index, part in enumerate(parts):
            path = path / part
            mode = path.lstat().st_mode
            linked = _link(path, mode)
            if index < len(parts) - 1 and (linked or not stat.S_ISDIR(mode)):
                raise ValueError("Selection traverses a link or a non-directory")
        if linked:
            kind = "symlink"
        elif stat.S_ISREG(mode):
            kind = "file"
        elif stat.S_ISDIR(mode):
            kind = "directory"
        else:
            raise ValueError("Special files are unsupported")
        entries.append({"path": name, "kind": kind})
    manifest = {"entries": entries}
    # The HTTP limit includes the MCP envelope and client JSON spacing.
    # Match the public workflow kit's conservative argument budget.
    if len(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()) > 60000:
        raise ValueError("Selected manifest exceeds the server byte limit")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("paths", nargs="+", help="Explicit authorized relative paths; no recursion")
    args = parser.parse_args()
    try:
        manifest = build_manifest(args.root, args.paths)
    except (ValueError, OSError):
        parser.exit(2, "Cannot build manifest: check selected relative names, existence, links and limits. No request sent.\n")
    print(json.dumps(manifest, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
