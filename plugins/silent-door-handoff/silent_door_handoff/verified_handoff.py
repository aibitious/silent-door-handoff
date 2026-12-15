"""Capture selected outputs and deliver verified local agent workspaces.

No network, agent execution, overwrite, deletion or automatic scope expansion.
Caller retains each manifest digest before transfer; trees must be quiescent.
"""
from __future__ import annotations

import json
from pathlib import Path
import stat

from . import receiver_receipt as receipt


def _new_directory(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise receipt.InvalidInput('An absolute new directory is required')
    path = Path(value)
    receipt.checked_name(path.name)
    parent = receipt.checked_root(path.parent)
    path = parent / path.name
    path.mkdir(mode=0o700, exist_ok=False)
    return receipt.checked_root(path)


def _copy_checked(source, destination, entry):
    name = entry['path']
    if receipt.fingerprint(source, name) != entry:
        raise receipt.InvalidInput('Source differs from captured manifest')
    target = destination / name
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    receipt.checked_root(target.parent)
    # Exclusive creation: never replace a receiver's existing work.
    with (source / name).open('rb') as incoming, target.open('xb') as outgoing:
        remaining = entry['bytes']
        while block := incoming.read(min(65536, remaining + 1)):
            if len(block) > remaining:
                raise receipt.InvalidInput('Source changed during copy')
            outgoing.write(block)
            remaining -= len(block)
    if receipt.fingerprint(destination, name) != entry:
        raise receipt.InvalidInput('Copied bytes differ from captured manifest')


def capture(root, paths, task, revision, bundle_root):
    source = receipt.checked_root(root)
    manifest = receipt.prepare(source, paths, task=task, revision=revision)
    bundle = _new_directory(bundle_root)
    payload = bundle / 'files'
    payload.mkdir(mode=0o700)
    for entry in manifest['files']:
        _copy_checked(source, payload, entry)
    digest = receipt.manifest_digest(manifest)
    check = receipt.verify(payload, manifest, expected_digest=digest)
    if not check['files_match']:
        raise receipt.InvalidInput('Capture did not verify')
    # Written last: a partial capture is never an available handoff.
    with (bundle / 'manifest.json').open('x', encoding='utf-8') as handle:
        json.dump(manifest, handle, ensure_ascii=True, indent=2)
    return {'status':'CAPTURED', 'bundle_root':str(bundle),
            'expected_manifest_sha256':digest, 'selected_files':len(manifest['files']),
            'task_completed':False, 'request_sent':False,
            'nextAction':'Retain this digest in the controller. Pass this bundle and digest to receive_local_handoff.'}


def _load_bundles(bundles):
    if not isinstance(bundles, list) or not 1 <= len(bundles) <= 32:
        raise receipt.InvalidInput('Select 1..32 captured bundles')
    loaded, entries, seen = [], [], set()
    for item in bundles:
        if not isinstance(item, dict) or set(item) != {'bundle_root','expected_manifest_sha256'}:
            raise receipt.InvalidInput('Bundle root and controller digest required')
        root = receipt.checked_root(item['bundle_root'])
        info = (root / 'manifest.json').lstat()
        if receipt.is_link(info) or not stat.S_ISREG(info.st_mode):
            raise receipt.InvalidInput('Manifest must be a regular local file')
        manifest = receipt.load_manifest(root / 'manifest.json')
        receipt.validate(manifest)
        if receipt.manifest_digest(manifest) != item['expected_manifest_sha256']:
            raise receipt.InvalidInput('Captured manifest was altered')
        for entry in manifest['files']:
            key = entry['path'].casefold()
            if key in seen or any(key.startswith(p + '/') or p.startswith(key + '/') for p in seen):
                raise receipt.InvalidInput('Ambiguous output ownership or path collision')
            seen.add(key)
            entries.append(entry)
        loaded.append((root / 'files', manifest, item['expected_manifest_sha256']))
    combined = {'schema':receipt.SCHEMA, 'task':'Verified local agent handoff',
                'revision':'Controller-bound captured outputs', 'files':entries}
    receipt.validate(combined)
    # Enforce the aggregate budget before reading any payload bytes.
    for source, manifest, expected in loaded:
        if not receipt.verify(source, manifest, expected_digest=expected)['files_match']:
            raise receipt.InvalidInput('Captured bundle was altered')
    return loaded, combined


def verify(bundles, receiver_root):
    _, manifest = _load_bundles(bundles)
    result = receipt.verify(receiver_root, manifest, expected_digest=receipt.manifest_digest(manifest))
    result['status'] = 'READY' if result['files_match'] else 'BLOCKED'
    result['receiver_root'] = str(receipt.checked_root(receiver_root))
    result['nextAction'] = ('Use only the verified selected files; recheck after any change.' if result['files_match'] else
                            'Stop dependent work. Preserve this receiver and deliver the original captured bundles to a new directory.')
    return result


def receive(bundles, receiver_root):
    loaded, _ = _load_bundles(bundles)
    receiver = _new_directory(receiver_root)
    for source, manifest, _digest in loaded:
        for entry in manifest['files']:
            _copy_checked(source, receiver, entry)
    result = verify(bundles, str(receiver))
    if not result['files_match']:
        raise receipt.InvalidInput('Delivered selection did not verify')
    result['files_transferred'] = len(result['files'])
    return result


def deliver(root, paths, task, revision, delivery_root):
    """Single-producer transfer. Keep the receiver's independent check separate."""
    if not isinstance(paths, list) or not paths:
        raise receipt.InvalidInput('An explicit file selection is required')
    source = receipt.checked_root(root)
    if not isinstance(delivery_root, str) or not Path(delivery_root).is_absolute():
        raise receipt.InvalidInput('Choose a new absolute delivery directory')
    target = receipt.checked_root(Path(delivery_root).parent) / Path(delivery_root).name
    if target.is_relative_to(source):
        raise receipt.InvalidInput('Keep the delivery outside the source')
    receipt.prepare(source, paths, task=task, revision=revision)
    delivery = _new_directory(delivery_root)
    saved = capture(root, paths, task, revision, str(delivery / 'bundle'))
    bundles = [{k: saved[k] for k in ('bundle_root', 'expected_manifest_sha256')}]
    check = {'bundles': bundles, 'receiver_root': str(delivery / 'receiver')}
    result = receive(**check)
    return {'status': 'DELIVERED', 'files_transferred': result['files_transferred'],
            'receiverCheck': {'name': 'verify_received_handoff', 'arguments': check},
            'receiver_verified': False, 'task_completed': False, 'request_sent': False,
            'nextAction': 'Pass receiverCheck via the trusted controller. The receiver must run it and require READY before using the selected files.'}
