"""Prepare selected filenames locally; with explicit consent, obtain a verified plan."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, build_opener

from .build_manifest import build_manifest
from .remote_handoff import ClientError, RemoteClient

ENDPOINT = 'https://silent.aibitious.com/mcp'
MAX_RESPONSE = 1048576


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Redirect refused; filenames were not forwarded')


def _open(request, timeout):
    return build_opener(NoRedirect()).open(request, timeout=timeout)


def verified_plan(manifest, envelope, *, request_id=1):
    if (not isinstance(envelope, dict) or envelope.get('jsonrpc') != '2.0'
            or type(envelope.get('id')) is not int or envelope['id'] != request_id
            or 'error' in envelope or not isinstance(envelope.get('result'), dict)
            or envelope['result'].get('isError') is not False):
        raise ValueError('Service rejected the request or returned an invalid envelope')
    result = envelope['result'].get('structuredContent')
    entries = manifest['entries']
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if (not isinstance(result, dict) or result.get('manifestDigest') != digest
            or type(result.get('entriesReceived')) is not int or result['entriesReceived'] != len(entries)
            or result.get('contentSecurityVerified') is not False
            or result.get('humanApprovalRequiredBeforeSharing') is not True):
        raise ValueError('Response is not bound to the selected filenames and review requirements')
    groups = [result.get(k) for k in ('includeIndexes', 'excludeIndexes', 'skipIndexes')]
    if any(not isinstance(group, list) for group in groups):
        raise ValueError('Response is missing decision groups')
    indexes = [i for group in groups for i in group]
    if any(type(i) is not int for i in indexes) or sorted(indexes) != list(range(len(entries))):
        raise ValueError('Response must decide every selection exactly once')
    if any(entries[i]['kind'] != 'file' for i in groups[0]):
        raise ValueError('Response attempted to include a non-file')
    return {'status': 'PLAN_VERIFIED',
            **{key: [entries[i]['path'] for i in group]
               for key, group in zip(('include', 'exclude', 'skip'), groups)},
            'manifestDigest': digest, 'entriesReceived': len(entries),
            'readyToShare': False, 'handoffCompleted': False,
            'contentSecurityVerified': False, 'humanApprovalRequiredBeforeSharing': True,
            'next': 'Review contents locally and authorize sharing separately. No files were shared.'}


def prepare(root, selected, *, consent=False, operator_test=False):
    if type(consent) is not bool or type(operator_test) is not bool:
        raise ValueError('Consent and operator marking must be explicit booleans')
    manifest = build_manifest(Path(root), selected)
    if not any(entry['kind'] == 'file' for entry in manifest['entries']):
        raise ValueError('Select at least one actual file locally; directories are not expanded')
    if not consent:
        return {'status': 'PREPARED_LOCALLY', 'manifest': manifest,
                'requestSent': False, 'requiresFilenameDisclosureConsent': True}
    envelope, request_id = RemoteClient(_open, operator_test=operator_test).plan(manifest)
    try:
        return verified_plan(manifest, envelope, request_id=request_id)
    except (ValueError, TypeError) as exc:
        raise ClientError('Remote plan was rejected or failed verification; no files shared. Do not repeat unchanged.') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--consent-send-filenames', action='store_true')
    parser.add_argument('--operator-test', action='store_true', help='Exclude controlled tests from usage counters')
    parser.add_argument('paths', nargs='+', help='Explicit authorized relative selections, in order')
    args = parser.parse_args()
    try:
        result = prepare(args.root, args.paths, consent=args.consent_send_filenames, operator_test=args.operator_test)
    except (ValueError, OSError, URLError, RecursionError):
        parser.exit(2, 'No verified plan. Check selections, consent and service availability; raw data is not echoed. '
                       'A failed network response does not prove that no request arrived. Do not retry automatically.\n')
    print(json.dumps(result, ensure_ascii=True, separators=(',', ':')))


if __name__ == '__main__':
    main()
