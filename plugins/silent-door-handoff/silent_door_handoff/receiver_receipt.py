"""Local selected-file receipt. No transfer, network or task execution."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'silent-door.local-file-manifest.v1'
MAX_FILES = 128
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
# Leave room for the MCP request envelope inside the 128 KiB input limit.
MAX_MANIFEST_BYTES = 64 * 1024
HEX = re.compile(r'[0-9a-f]{64}\Z')
RESERVED = re.compile(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?\Z', re.I)


class InvalidInput(ValueError):
    pass


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def manifest_digest(manifest):
    return hashlib.sha256(canonical_bytes(manifest)).hexdigest()


def checked_name(value):
    if not isinstance(value, str) or not value or len(value) > 512:
        raise InvalidInput('Invalid relative file name')
    if any(ord(c) < 32 or c in '\\:*?"<>|' for c in value):
        raise InvalidInput('Unsupported relative file name')
    parts = value.split('/')
    if any(p in ('', '.', '..') or p.endswith((' ', '.')) or RESERVED.fullmatch(p) for p in parts):
        raise InvalidInput('Unsafe relative file name')
    return value


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def checked_root(root):
    if (not isinstance(root, (str, Path)) or not Path(root).is_absolute()
            or str(root).startswith(('\\\\', '//'))):
        raise InvalidInput('Root must be an absolute local directory')
    root = Path(os.path.abspath(root))
    # Reject symlinks and Windows junctions, including the selected root's ancestors.
    for item in [*reversed(root.parents), root]:
        info = item.lstat()
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise InvalidInput('Root must be a real directory without linked ancestors')
    return root


def fingerprint(root, relative):
    path = root
    parts = checked_name(relative).split('/')
    for index, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        if is_link(info):
            raise InvalidInput('Linked files/directories are not supported')
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise InvalidInput('A parent component is not a directory')
    if not stat.S_ISREG(info.st_mode):
        raise InvalidInput('Selected path is not a regular file')
    if info.st_size > MAX_FILE_BYTES:
        raise InvalidInput('File exceeds local byte limit')
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        before = os.fstat(stream.fileno())
        if (before.st_dev, before.st_ino) != (info.st_dev, info.st_ino):
            raise InvalidInput('File changed while opening')
        while block := stream.read(64 * 1024):
            size += len(block)
            if size > MAX_FILE_BYTES:
                raise InvalidInput('File exceeds local byte limit')
            digest.update(block)
        after = os.fstat(stream.fileno())
    stamp = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    # Windows fstat and path lstat can expose different ctime semantics.
    # Compare ctime only between observations made through the same open handle.
    if (stamp(before) != stamp(after) or before.st_ctime_ns != after.st_ctime_ns
            or stamp(after) != stamp(path.lstat())):
        raise InvalidInput('File changed during check')
    return {'path': relative, 'bytes': size, 'sha256': digest.hexdigest()}


def validate(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {'schema', 'task', 'revision', 'files'}:
        raise InvalidInput('Invalid manifest fields')
    if manifest['schema'] != SCHEMA:
        raise InvalidInput('Unsupported manifest schema')
    for key in ('task', 'revision'):
        value = manifest[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise InvalidInput('Task and revision must be bounded nonempty labels')
    files = manifest['files']
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise InvalidInput('Select between 1 and 128 files')
    seen = set()
    total = 0
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {'path', 'bytes', 'sha256'}:
            raise InvalidInput('Invalid file entry')
        name = checked_name(entry['path'])
        if name.casefold() in seen:
            raise InvalidInput('Duplicate or case-colliding paths')
        seen.add(name.casefold())
        if type(entry['bytes']) is not int or not 0 <= entry['bytes'] <= MAX_FILE_BYTES:
            raise InvalidInput('Invalid file byte count')
        if not isinstance(entry['sha256'], str) or not HEX.fullmatch(entry['sha256']):
            raise InvalidInput('Invalid SHA-256')
        total += entry['bytes']
    if total > MAX_TOTAL_BYTES:
        raise InvalidInput('Selection exceeds local byte limit')
    if len(canonical_bytes(manifest)) > MAX_MANIFEST_BYTES:
        raise InvalidInput('Manifest exceeds local byte limit')


def prepare(root, names, *, task, revision):
    names = sorted(names)
    # Validate all names before reading any selected file.
    manifest = {'schema': SCHEMA, 'task': task, 'revision': revision,
                'files': [{'path': n, 'bytes': 0, 'sha256': '0' * 64} for n in names]}
    validate(manifest)
    root = checked_root(root)
    files = []
    total = 0
    for name in names:
        entry = fingerprint(root, name)
        total += entry['bytes']
        if total > MAX_TOTAL_BYTES:
            raise InvalidInput('Selection exceeds local byte limit')
        files.append(entry)
    manifest['files'] = files
    validate(manifest)
    return manifest


def verify(root, manifest, *, expected_digest):
    validate(manifest)
    if not isinstance(expected_digest, str) or not HEX.fullmatch(expected_digest):
        raise InvalidInput('Independent expected manifest SHA-256 is required')
    if manifest_digest(manifest) != expected_digest:
        raise InvalidInput('Manifest does not match the expected task snapshot')
    root = checked_root(root)
    results = []
    observed_bytes = 0
    for expected in manifest['files']:
        row = {'path': expected['path'], 'expected_sha256': expected['sha256']}
        try:
            actual = fingerprint(root, expected['path'])
            observed_bytes += actual['bytes']
            if observed_bytes > MAX_TOTAL_BYTES:
                raise InvalidInput('Observed selection exceeds local byte limit')
            row.update(actual_sha256=actual['sha256'], actual_bytes=actual['bytes'])
            row['status'] = 'MATCH' if actual == expected else 'DIFFERENT'
        except FileNotFoundError:
            row['status'] = 'MISSING'
        except PermissionError:
            row['status'] = 'UNREADABLE'
        except (InvalidInput, OSError):
            row['status'] = 'UNVERIFIABLE'
        results.append(row)
        if observed_bytes > MAX_TOTAL_BYTES:
            raise InvalidInput('Observed selection exceeds local byte limit')
    matched = all(row['status'] == 'MATCH' for row in results)
    return {'schema': 'silent-door.local-file-receipt.v1',
            'task': manifest['task'], 'revision_label': manifest['revision'],
            'manifest_sha256': expected_digest,
            'checked_at_utc': datetime.now(timezone.utc).isoformat(),
            'status': 'MATCH' if matched else 'MISMATCH', 'files_match': matched,
            'scope': 'selected_file_bytes_at_check_time', 'task_completed': False,
            'files': results}


def load_manifest(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise InvalidInput('Manifest is too large')
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise InvalidInput('Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique_pairs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    create = sub.add_parser('prepare')
    create.add_argument('--root', required=True)
    create.add_argument('--task', required=True)
    create.add_argument('--revision', required=True)
    create.add_argument('--file', action='append', required=True)
    create.add_argument('--manifest', required=True)
    check = sub.add_parser('verify')
    check.add_argument('--root', required=True)
    check.add_argument('--manifest', required=True)
    check.add_argument('--expected-manifest-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        if args.operation == 'prepare':
            manifest = prepare(args.root, args.file, task=args.task, revision=args.revision)
            # Refuse to overwrite any existing file, including an input file.
            with Path(args.manifest).open('x', encoding='utf-8') as stream:
                json.dump(manifest, stream, indent=2)
                stream.write('\n')
            print(json.dumps({'status': 'PREPARED', 'manifest_sha256': manifest_digest(manifest)}))
            return 0
        receipt = verify(args.root, load_manifest(args.manifest),
                         expected_digest=args.expected_manifest_sha256)
        print(json.dumps(receipt, indent=2))
        return 0 if receipt['files_match'] else 2
    except (InvalidInput, OSError, ValueError, TypeError, RecursionError) as exc:
        # No OS error text or absolute local paths in machine-readable output.
        print(json.dumps({'status': 'ERROR', 'error_type': type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
