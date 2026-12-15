"""Bounded client for the fixed Silent Door JSON endpoint, not arbitrary MCP URLs."""
from __future__ import annotations

import json
import time
from urllib.error import HTTPError
from urllib.request import Request

ENDPOINT = 'https://silent.aibitious.com/mcp'
MAX_RESPONSE = 1048576
VERSION = '2025-11-25'
NAMES = {'prepare_repository_handoff', 'mcp__silent_door_handoff__prepare_repository_handoff'}


class ClientError(ValueError):
    """Contains only fixed authored recovery text, never remote or filesystem data."""


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ClientError('Duplicate response field')
        result[key] = value
    return result


class RemoteClient:
    def __init__(self, opener, *, operator_test=False):
        self.opener = opener
        self.deadline = time.monotonic() + 45
        self.headers = {'Content-Type':'application/json', 'Accept':'application/json, text/event-stream',
                        'User-Agent':'SilentDoor-OwnedClient/0.3.1'}
        if operator_test:
            self.headers['X-Silent-Door-Operator-Test'] = 'true'
        self.identifier = 0

    def request(self, method, params=None, *, notification=False):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ClientError('Remote operation exceeded its time budget; do not replay')
        payload = {'jsonrpc':'2.0', 'method':method}
        if params is not None:
            payload['params'] = params
        if not notification:
            self.identifier += 1
            payload['id'] = self.identifier
        request = Request(ENDPOINT, data=json.dumps(payload, separators=(',', ':')).encode(), headers=self.headers)
        try:
            with self.opener(request, timeout=min(10, remaining)) as response:
                # Fixed public endpoint currently returns JSON, never consume arbitrary SSE.
                # A transport change requires a reviewed client update, not a replay.
                status = response.status
                content_type = response.getheader('Content-Type', '').split(';', 1)[0].strip()
                if not notification and content_type != 'application/json':
                    raise ClientError('Unexpected remote response format; do not replay')
                raw = response.read(MAX_RESPONSE + 1)
                session = response.getheader('MCP-Session-Id') if method == 'initialize' else None
        except (OSError, HTTPError, ValueError) as exc:
            raise ClientError('Remote transport failed; outcome may be unknown, do not replay') from exc
        if len(raw) > MAX_RESPONSE:
            raise ClientError('Response exceeds the byte limit; do not replay')
        if notification:
            if status != 202 or raw:
                raise ClientError('Initialization notification was not acknowledged')
            return None
        if status != 200:
            raise ClientError('Unexpected remote HTTP status; do not replay')
        try:
            value = json.loads(raw, object_pairs_hook=_unique)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ClientError('Invalid remote response; do not replay') from exc
        if (not isinstance(value, dict) or value.get('jsonrpc') != '2.0'
                or type(value.get('id')) is not int or value['id'] != self.identifier
                or ('result' in value) == ('error' in value)):
            raise ClientError('Unbound remote response; do not replay')
        if session is not None:
            if not isinstance(session, str) or not 1 <= len(session) <= 512 or not all(33 <= ord(c) <= 126 for c in session):
                raise ClientError('Invalid remote session identifier')
            self.headers['MCP-Session-Id'] = session
        return value

    @staticmethod
    def result(envelope):
        if not isinstance(envelope.get('result'), dict):
            raise ClientError('Remote request rejected; correct input before another attempt')
        return envelope['result']

    def discover(self):
        result = self.result(self.request('tools/list'))
        tools = result.get('tools')
        if not isinstance(tools, list) or len(tools) > 64 or result.get('nextCursor'):
            raise ClientError('Incomplete or oversized tool discovery; no new call sent')
        matches = [tool for tool in tools if isinstance(tool, dict) and isinstance(tool.get('name'), str) and tool['name'] in NAMES]
        if len(matches) != 1:
            raise ClientError('No unambiguous supported handoff tool; no new call sent')
        tool = matches[0]
        schema = tool.get('inputSchema', {})
        output = tool.get('outputSchema', {})
        annotations = tool.get('annotations', {})
        if (not isinstance(schema, dict) or schema.get('type') != 'object'
                or schema.get('required') != ['entries']
                or not isinstance(schema.get('properties'), dict)
                or not isinstance(schema['properties'].get('entries'), dict)
                or schema['properties']['entries'].get('type') != 'array'
                or not isinstance(output, dict) or not isinstance(output.get('required'), list)
                or not all(isinstance(key, str) for key in output['required'])
                or not {'manifestDigest','entriesReceived','includeIndexes','excludeIndexes','skipIndexes','contentSecurityVerified'} <= set(output['required'])
                or not isinstance(annotations, dict) or annotations.get('readOnlyHint') is not True
                or annotations.get('destructiveHint') is not False):
            raise ClientError('Discovered handoff contract is incompatible; no new call sent')
        return tool['name']

    @staticmethod
    def unknown_name(envelope):
        error = envelope.get('error')
        if isinstance(error, dict) and error.get('code') == -32602:
            data = error.get('data')
            return isinstance(data, dict) and data.get('reason') == 'UNKNOWN_TOOL_NAME'
        result = envelope.get('result')
        if isinstance(result, dict) and result.get('isError') is True:
            meta = result.get('_meta')
            return isinstance(meta, dict) and meta.get('com.aibitious.silent/rejectionReason') == 'UNKNOWN_TOOL_NAME'
        return False

    def plan(self, manifest):
        initialized = self.result(self.request('initialize', {
            'protocolVersion':VERSION, 'capabilities':{},
            'clientInfo':{'name':'silent-door-local-client','version':'0.3.1'}}))
        if initialized.get('protocolVersion') != VERSION:
            raise ClientError('Unsupported negotiated protocol; no filenames sent')
        self.headers['MCP-Protocol-Version'] = VERSION
        self.request('notifications/initialized', notification=True)
        name = self.discover()
        envelope = self.request('tools/call', {'name':name, 'arguments':manifest})
        if self.unknown_name(envelope):
            fresh_name = self.discover()
            if fresh_name == name:
                raise ClientError('Tool name unchanged after discovery; rejected call was not repeated')
            envelope = self.request('tools/call', {'name':fresh_name, 'arguments':manifest})
        return envelope, self.identifier
