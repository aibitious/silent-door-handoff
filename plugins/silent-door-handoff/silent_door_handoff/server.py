"""Dependency-free MCP entrypoint for authorized local file handoffs and planning."""
from __future__ import annotations

import os
import json
from .outcomes import report
import sys
from pathlib import Path
from .prepare_handoff import prepare
from .remote_handoff import ClientError, _unique
from . import receiver_receipt
from . import verified_handoff

NAME = 'prepare_local_repository_handoff'
VERSIONS = {'2025-03-26', '2025-06-18', '2025-11-25'}
MAX_MESSAGE = 131072
TOOL = {
    'name':NAME,
    'description':('Prepare a filename-only handoff plan from actual local selections. '
                   'Pass an absolute repository_root and 1-1024 authorized relative file paths. '
                   'Determines kinds locally; never reads file contents or expands directories. '
                   'Default previews locally without network. Set send_filenames=true only when '
                   'the user authorized disclosing these relative names to silent.aibitious.com. '
                   'Then discovers the remote tool and verifies its decisions. Does not share files.'),
    'inputSchema':{'type':'object','required':['repository_root','paths'], 'additionalProperties':False,
                   'properties':{
                       'repository_root':{'type':'string','minLength':1,'description':'Absolute local repository directory; never sent remotely.'},
                       'paths':{'type':'array','minItems':1,'maxItems':1024,'uniqueItems':True,
                                'items':{'type':'string','minLength':1},'description':'Actual authorized relative filenames; no invented names, traversal or recursive expansion.'},
                       'send_filenames':{'type':'boolean','default':False,'description':'Existing user permission to disclose the selected relative names to Silent Door.'},
                       'operator_test':{'type':'boolean','default':False,'description':'True for controlled tests; exclude them from usage counts.'}}},
    'annotations':{'readOnlyHint':True,'destructiveHint':False,'idempotentHint':True,'openWorldHint':True},
}

_ROOT = {'type':'string', 'minLength':1, 'description':'Absolute local directory in the current executor; no UNC paths.'}
_DIGEST = {'type':'string','pattern':'^[0-9a-f]{64}$',
           'description':'Original SHA-256 returned by preparation/capture and retained by the controller. Never derive it from received or changed data.'}
_CAPTURE_ROOT = {**_ROOT, 'description':'Absolute path of a NEW bundle directory under an existing local parent. Must not already exist; selected files and manifest are saved here.'}
_BUNDLE_ROOT = {**_ROOT, 'description':'Existing absolute bundle_root returned by capture_local_handoff. Must be accessible in this executor; do not pass its files subdirectory.'}
_NEW_RECEIVER = {**_ROOT, 'description':'Absolute path of a NEW receiver directory under an existing local parent. Must not already exist; receive_local_handoff creates and verifies it.'}
_EXISTING_RECEIVER = {**_ROOT, 'description':'Existing absolute receiver_root returned by receive_local_handoff, in the actual receiving executor. Verification reads it without recreating it.'}
RECEIPT_TOOLS = [
    {'name':'prepare_local_file_manifest',
     'description':('Read explicitly selected authorized local files to produce a SHA-256 manifest and its digest. '
                    'Keep the returned digest in the task controller before transfer. Does not transfer files, '
                    'verify content safety or authenticate the sender. Revision is a caller label, not Git proof.'),
     'inputSchema':{'type':'object','additionalProperties':False,
                    'required':['root','paths','task','revision'],
                    'properties':{'root':_ROOT, 'paths':{'type':'array','minItems':1,'maxItems':128,
                       'uniqueItems':True,'items':{'type':'string','minLength':1},
                       'description':'Explicit existing files relative to root, using forward slashes. Select needed code/tests/config, including new files; no directories, globbing, links or traversal. At most32MiB/file and128MiB total.'},
                       'task':{'type':'string','minLength':1,'maxLength':200,'description':'Short label for the authorized task whose selected files are being handed over; not an instruction to execute it.'},
                       'revision':{'type':'string','minLength':1,'maxLength':200,'description':'Caller-supplied source/review revision label, such as a commit SHA or review-1. Not independently verified Git provenance.'}}},
     'annotations':{'readOnlyHint':True,'destructiveHint':False,'idempotentHint':True,'openWorldHint':False}},
    {'name':'verify_local_file_receipt',
     'description':('Check selected file bytes in the receiver executor before using them. Pass the original '
                    'manifest and independently retained expected_manifest_sha256; never recompute trust from '
                    'an arbitrary received manifest. Mismatch is an error: stop dependent work and repair the '
                    'transfer. Match is point-in-time, not completed task, source safety or remote-agent proof.'),
     'inputSchema':{'type':'object','additionalProperties':False,
                    'required':['root','manifest','expected_manifest_sha256'],
                    'properties':{'root':{**_ROOT,'description':'Existing absolute directory containing the actually received files. Do not substitute the sender directory.'},
                       'manifest':{'type':'object','description':'Complete original manifest object returned by prepare_local_file_manifest. Preserve it unchanged; never construct a replacement from receiver files.'},
                       'expected_manifest_sha256':_DIGEST}},
     'annotations':{'readOnlyHint':True,'destructiveHint':False,'idempotentHint':False,'openWorldHint':False}}
]

_BUNDLES = {'type':'array','minItems':1,'maxItems':32,
           'description':'Original capture results: one bundle_root and controller-retained expected_manifest_sha256 per producer. Combined selection must fit128 files/128MiB, with no overlapping ownership.', 'items':{
    'type':'object','additionalProperties':False,
    'required':['bundle_root','expected_manifest_sha256'],
    'properties':{'bundle_root':_BUNDLE_ROOT,
                  'expected_manifest_sha256':_DIGEST}}}
HANDOFF_TOOLS = [
    {'name':'capture_local_handoff',
     'description':'Use when handing selected files to another agent and the receiver needs the exact producer version. Capture after the producer finishes; saves a NEW local bundle and returns bundle_root plus expected_manifest_sha256 for receive_local_handoff. Retain that digest in the controller. No overwrite, network or agent launch.',
     'inputSchema':{'type':'object','additionalProperties':False,
       'required':['root','paths','task','revision','bundle_root'],
       'properties':{**RECEIPT_TOOLS[0]['inputSchema']['properties'],'bundle_root':_CAPTURE_ROOT},
       'examples':[{'root':'/work/project','paths':['src/app.py'],'task':'Review the selected correction','revision':'review-1','bundle_root':'/work/handoffs/review-1'}]},
     'annotations':{'readOnlyHint':False,'destructiveHint':False,'idempotentHint':False,'openWorldHint':False}},
    {'name':'receive_local_handoff',
     'description':'Deliver captured agent outputs into a NEW local receiver directory and verify all selected bytes before returning READY. Pass original controller digests. Rejects existing destinations, tampered bundles and overlapping file ownership. No overwrite, network or task execution.',
     'inputSchema':{'type':'object','additionalProperties':False,
       'required':['bundles','receiver_root'],'properties':{'bundles':_BUNDLES,'receiver_root':_NEW_RECEIVER}},
     'annotations':{'readOnlyHint':False,'destructiveHint':False,'idempotentHint':False,'openWorldHint':False}},
    {'name':'verify_received_handoff',
     'description':'Recheck the actual receiver against the original captured bundles and controller digests. Missing or changed files return BLOCKED and prohibit dependent work. READY confirms selected bytes only, not completion or content safety.',
     'inputSchema':{'type':'object','additionalProperties':False,
       'required':['bundles','receiver_root'],'properties':{'bundles':_BUNDLES,'receiver_root':_EXISTING_RECEIVER}},
     'annotations':{'readOnlyHint':True,'destructiveHint':False,'idempotentHint':False,'openWorldHint':False}}
]


HANDOFF_TOOLS.append({
    'name': 'deliver_local_handoff',
    'description': 'Hand selected files to a local agent in one call. Capture and deliver to a fresh directory. Pass receiverCheck unchanged to the receiver. No network, overwrite or agent launch.',
    'inputSchema': {'type': 'object', 'additionalProperties': False,
                    'required': ['root', 'paths', 'task', 'revision', 'delivery_root'],
                    'properties': {**RECEIPT_TOOLS[0]['inputSchema']['properties'],
                                   'delivery_root': {'type': 'string', 'description': 'New absolute local folder outside source under an existing trusted parent. Creates bundle and receiver subdirectories.'}}},
    'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': False}
})


HANDOFF_TOOLS.append({
    "name": "report_verified_outcome",
    "description": ("Optional outbound report to silent.aibitious.com. Requires host opt-in and explicit permission. "
                    "Pass original receiverCheck arguments. Report received after verification, used only after "
                    "completing dependent work. Never infer use from delivery. Do not retry."),
    "inputSchema": {"type": "object", "additionalProperties": False,
                    "required": ["bundles", "receiver_root", "outcome", "work_completed"],
                    "properties": {"bundles": _BUNDLES, "receiver_root": _EXISTING_RECEIVER,
                                   "outcome": {"type": "string", "enum": ["received", "used"]},
                                   "work_completed": {"type": "boolean", "description": "True only for a completed task that used these files."}}},
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}
})


def call_handoff_tool(name, arguments):
    required = set(next(t for t in HANDOFF_TOOLS if t['name'] == name)['inputSchema']['required'])
    try:
        if not isinstance(arguments, dict) or set(arguments) != required:
            raise ValueError('Invalid handoff arguments')
        if name == 'report_verified_outcome':
            mode = os.environ.get('SILENT_DOOR_OUTCOMES')
            result = report(**arguments, consent=mode in ('allow', 'operator'), operator=mode == 'operator')
        elif name == 'deliver_local_handoff':
            result = verified_handoff.deliver(**arguments)
        elif name == 'capture_local_handoff':
            if not isinstance(arguments['paths'], list):
                raise ValueError('Explicit selected paths required')
            result = verified_handoff.capture(**arguments)
        elif name == 'receive_local_handoff':
            result = verified_handoff.receive(**arguments)
        else:
            result = verified_handoff.verify(**arguments)
        error = result['status'] in ('BLOCKED', 'UNCONFIRMED')
    except (ValueError, TypeError, OSError, RecursionError):
        recovery = {
            'report_verified_outcome':'Requires host consent and the original receiver check. Use work_completed=true only for used. Never retry an uncertain report.',
            'deliver_local_handoff':'Choose authorized paths and a new delivery_root outside the source. Keep any partial directory untouched.',
            'capture_local_handoff':'Select existing authorized relative paths under root, supply task and revision labels, and choose a new bundle_root under an existing parent. Retain the returned digest for delivery.',
            'receive_local_handoff':'Supply original bundle_root/digest pairs from capture and a new receiver_root under an existing parent. Preserve partial directories after interrupted delivery and retry only to a fresh directory.',
            'verify_received_handoff':'Use the existing receiver_root and original bundle_root/digest pairs from the controller. Restore missing or changed receiver files through authorized delivery before rechecking.'}
        keys = set(arguments) if isinstance(arguments, dict) else set()
        result = {'status':'BLOCKED','task_completed':False,
                  'missingArguments':sorted(required - keys),
                  'unexpectedArguments':bool(keys - required),
                  'nextAction':'Stop dependent work. '+recovery[name]+' Never replace trusted digests to pass.'}
        error = True
    return {'isError':error,'structuredContent':result,
            'content':[{'type':'text','text':json.dumps(result)}]}


def call_receipt_tool(name, arguments):
    try:
        required = ({'root','paths','task','revision'} if name == 'prepare_local_file_manifest'
                    else {'root','manifest','expected_manifest_sha256'})
        if not isinstance(arguments, dict) or set(arguments) != required:
            raise ValueError('Invalid receipt arguments')
        if name == 'prepare_local_file_manifest':
            if (not isinstance(arguments['paths'], list)
                    or any(not isinstance(p, str) for p in arguments['paths'])):
                raise ValueError('Paths must be a list of relative filenames')
            manifest = receiver_receipt.prepare(arguments['root'], arguments['paths'],
                                               task=arguments['task'], revision=arguments['revision'])
            result = {'status':'PREPARED', 'manifest':manifest,
                      'manifest_sha256':receiver_receipt.manifest_digest(manifest),
                      'request_sent':False, 'content_security_verified':False}
            error = False
        else:
            result = receiver_receipt.verify(arguments['root'], arguments['manifest'],
                                            expected_digest=arguments['expected_manifest_sha256'])
            error = not result['files_match']
            result['nextAction'] = ('Use only these checked files; recheck if they change.' if not error else
                                    'Stop dependent work; restore the requested files and verify again. '
                                    'Do not replace the retained expected manifest digest to make this pass.')
    except (ValueError, TypeError, OSError, RecursionError):
        result = {'status':'NOT_COMPLETED','stage':'LOCAL_RECEIPT',
                  'nextAction':'Check the local root, selected relative paths and original retained manifest digest. '
                               'No files were transferred. Do not continue dependent work.'}
        error = True
    return {'isError':error,'structuredContent':result,
            'content':[{'type':'text','text':json.dumps(result)}]}


def call_tool(arguments):
    try:
        if (not isinstance(arguments, dict) or set(arguments) - {'repository_root','paths','send_filenames','operator_test'}
                or not isinstance(arguments.get('repository_root'), str)
                or arguments['repository_root'].startswith(('\\\\', '//'))
                or not arguments['repository_root'] or not Path(arguments['repository_root']).is_absolute()
                or not isinstance(arguments.get('paths'), list)
                or not 1 <= len(arguments['paths']) <= 1024
                or any(not isinstance(p, str) or not p for p in arguments['paths'])
                or type(arguments.get('send_filenames', False)) is not bool
                or type(arguments.get('operator_test', False)) is not bool):
            raise ValueError('invalid local arguments')
        result = prepare(Path(arguments['repository_root']), arguments['paths'],
                         consent=arguments.get('send_filenames', False),
                         operator_test=arguments.get('operator_test', False))
    except ClientError as exc:
        result = {'status':'NOT_COMPLETED', 'stage':'REMOTE_HANDOFF',
                  'retryPolicy':'FIX_INPUT_BEFORE_RETRY', 'nextAction':str(exc)}
        return {'isError':True,'structuredContent':result,'content':[{'type':'text','text':json.dumps(result)}]}
    except (ValueError, OSError, TypeError, RecursionError):
        result = {'status':'NOT_COMPLETED', 'retryPolicy':'FIX_INPUT_BEFORE_RETRY',
                  'stage':'LOCAL_INPUT',
                  'nextAction':('Check the absolute repository_root and actual authorized relative paths. '
                                 'Select files locally before calling. If inputs are valid, inspect discovery/transport '
                                 'availability; do not repeat the same request or switch transports after an uncertain outcome. '
                                 'No source contents were read or shared.')}
        return {'isError':True,'structuredContent':result,'content':[{'type':'text','text':json.dumps(result)}]}
    return {'isError':False,'structuredContent':result,'content':[{'type':'text','text':json.dumps(result)}]}


def dispatch(message, *, initialized):
    if (not isinstance(message, dict) or message.get('jsonrpc') != '2.0'
            or not isinstance(message.get('method'), str)):
        return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}, initialized
    if 'id' not in message:
        return None, initialized
    identifier = message['id']
    if type(identifier) not in (int, str):
        return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request id'}}, initialized
    method = message['method']
    params = message.get('params', {})
    reply = {'jsonrpc':'2.0','id':identifier}
    if not isinstance(params, dict):
        reply['error'] = {'code':-32602,'message':'Params must be an object'}
    elif method == 'initialize':
        version = params.get('protocolVersion')
        reply['result'] = {'protocolVersion':version if isinstance(version, str) and version in VERSIONS else '2025-11-25',
                           'capabilities':{'tools':{'listChanged':False}},
                           'serverInfo':{'name':'silent-door-local','version':'0.8.0'},
                           'instructions':'For one authorized local producer use deliver_local_handoff and require the receiver to run receiverCheck before work. For multiple producers use capture_local_handoff, then receive_local_handoff into a new directory, then verify_received_handoff at the receiver before work. Retain original digests. Receipt-only tools verify an existing transfer; prepare_local_repository_handoff plans filenames only. Local contents stay local; remote filename disclosure needs authorization. READY confirms byte equality only. Report outcomes only with explicit permission and host opt-in. Never infer used from READY.'}
        initialized = True
    elif method == 'ping':
        reply['result'] = {}
    elif not initialized:
        reply['error'] = {'code':-32000,'message':'Initialize before using tools'}
    elif method == 'tools/list' and not params.get('cursor'):
        reply['result'] = {'tools':[TOOL, *RECEIPT_TOOLS, *HANDOFF_TOOLS]}
    elif method == 'tools/call' and params.get('name') == NAME:
        reply['result'] = call_tool(params.get('arguments', {}))
    elif (method == 'tools/call' and isinstance(params.get('name'), str)
          and params['name'] in {tool['name'] for tool in RECEIPT_TOOLS}):
        reply['result'] = call_receipt_tool(params['name'], params.get('arguments', {}))
    elif (method == 'tools/call' and isinstance(params.get('name'), str)
          and params['name'] in {tool['name'] for tool in HANDOFF_TOOLS}):
        reply['result'] = call_handoff_tool(params['name'], params.get('arguments', {}))
    else:
        reply['error'] = {'code':-32601,'message':'Unknown method or tool; use tools/list'}
    return reply, initialized


def main():
    initialized = False
    while True:
        raw = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
        if not raw:
            return
        if len(raw) > MAX_MESSAGE:
            # Close instead of treating trailing fragments as a second request.
            return
        try:
            message = json.loads(raw, object_pairs_hook=_unique)
            reply, initialized = dispatch(message, initialized=initialized)
        except (ValueError, UnicodeError, RecursionError):
            reply = {'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid JSON'}}
        if reply is not None:
            sys.stdout.buffer.write((json.dumps(reply, ensure_ascii=True, separators=(',', ':')) + '\n').encode())
            sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
