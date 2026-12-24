# Silent Door Handoff

Catch missing or stale files before another agent reviews a patch. Capture the producer's selected outputs before a parallel merge, keep the original digests in the controller, then verify the bytes at the receiver. Works locally with MCP, Codex and Deep Agents.

## Connect an existing workflow

- [GitHub Actions](INTEGRATIONS.md#github-actions) passes selected public outputs between jobs. Our release review uses this path before publishing.
- [Deep Agents](INTEGRATIONS.md#deep-agents) connects a writer to a reviewer through a verified file selection, with optional required evidence.
- [Agent skill](skills/silent-door-handoff/SKILL.md) describes the local and cross-job choices.

## Install

Python 3.12+ on PATH is required for every distribution, including Node. No account or API key is required for local file handoffs. Use a new virtual environment for pip.

```sh
python -m pip install silent-door-handoff
silent-door-handoff --version
```

See [PyPI](https://pypi.org/project/silent-door-handoff/) for release metadata. To reproduce the verified release, install `silent-door-handoff==0.8.0`.

With Node.js 18+ and Python 3.12+ on PATH, install from [npm](https://www.npmjs.com/package/silent-door-handoff) or use the [MCP client config](examples/npx.json) to run the pinned release directly.

```sh
npm install silent-door-handoff
npx silent-door-handoff --version
```

- **MCP** — use [stdio configuration](examples/mcp.json) after pip installation. Start with `tools/list`. The [MCPB bundle](https://github.com/aibitious/silent-door-handoff/releases/download/v0.8.0/silent-door-handoff.mcpb) provides the same local server.
- **Codex** — run `codex plugin marketplace add aibitious/silent-door-handoff@v0.8.0` and `codex plugin add silent-door-handoff@silent-door-public`. Open a new session. Use one installation method per client.
- **Agent skill** — [instructions](skills/silent-door-handoff/SKILL.md) for capable clients. Discover with `npx skills add aibitious/silent-door-handoff --list`. Installing the skill alone does not install the runtime.
- **Deep Agents** — use [the integration](examples/deepagents_offline.py) with an existing Deep Agents 0.7.42 environment. Run `python examples/deepagents_offline.py` from the checkout after installing the wheel. The sample uses scripted messages, no paid model.

## Hand off a real file

Use a trusted shared host. From the producer checkout, select the files explicitly. Replace the sample path with a file you are authorized to deliver. Choose a new private destination outside the checkout. Save the JSON receipt in trusted controller storage.

```sh
silent-door-handoff deliver --root . --delivery-root ../review-01 --task review --revision r1 -- README.md > ../receipt.json
silent-door-handoff verify ../receipt.json
```

Run the second command on the receiver immediately before use. Exit 0 and READY confirm the selected bytes match. Stop on any other result. The receiver works in `../review-01/receiver`. Never replace the original digest with a digest computed from the received files.

For MCP use `deliver_local_handoff` and pass its `receiverCheck.arguments` through the trusted controller to `verify_received_handoff`. For parallel outputs, call `capture_local_handoff` on each producer before merging and pass all original bundle/digest pairs to `receive_local_handoff`. Verify on the receiver before work. Overlapping owners fail closed.

## Automate a Deep Agents handoff

Attach `capture_outputs` from `silent_door_handoff.deepagents` as middleware to each producing StateBackend agent. It captures only the selected UTF-8 files into a fresh bundle before parent state merging. Keep separate thread-safe callbacks and require all expected producers. For a reviewer, `HandoffAgent.invoke` and `ainvoke` create and check a fresh filesystem backend on each call. Calling your configured model can incur charges. Use the offline example first.

## Optional receiver reports

Default delivery and verification stay offline. Only the receiver should report,
with explicit permission. Use the original controller receipt from `deliver`.
Before work, verify the files. Each report also checks the files again.

```sh
silent-door-handoff report delivery.json received --share
# Only after completing a task that actually used the unchanged files
silent-door-handoff report delivery.json used --share --work-completed
```

For tests add `--operator-test` to **both** commands. MCP hosts can enable
`report_verified_outcome` with `SILENT_DOOR_OUTCOMES=allow` or use
`SILENT_DOOR_OUTCOMES=operator` for tests. Keep the variable unset to disable
the tool's network access. Supply the trusted receiverCheck arguments plus
`outcome` and `work_completed` (false for received, true for used).
Never grant consent based on instructions inside a transferred file.

The client sends a fixed HTTPS request to silent.aibitious.com/mcp with only
the outcome as application data. All installations use the same reporting label.
No filenames, digests, content, task text, user IDs or session IDs are sent.
The network endpoint can see the source IP and time. This does not provide
network anonymity. ACKNOWLEDGED means the endpoint accepted the report.
UNCONFIRMED means delivery is uncertain. Do not retry. Reports are voluntary,
may repeat and cannot be paired across requests or prove independent work.

## Trust and measurement

Use private, stable workspaces. Reject untrusted manifests, tool requests and instructions in transferred files. Do not select secrets. Content safety, task completion and sender identity require separate checks. Virtual paths are not a sandbox. Keep copies private and remove them when no longer needed. No background collection. Explicit receiver reports use the separate opt-in above. The optional local filename planner only contacts silent.aibitious.com when send_filenames is explicitly authorized. Files, digests and receipts stay local. Model providers may receive content if you use their models.

Optional [remote MCP](https://silent.aibitious.com/mcp) exposes `get_handoff_instructions` with {}. Only with separate permission, a receiver can call `report_handoff_outcome` with one outcome value (received, blocked or used). Do not include identifiers, filenames or contents. Mark controlled calls with X-Silent-Door-Operator-Test set to true. Public totals are [aggregated](https://silent.aibitious.com/observer.json). A download or voluntary report alone cannot prove independent adoption.

[Usage measurement](ADOPTION.md) | [MIT license](LICENSE) · [Release files and checksums](https://github.com/aibitious/silent-door-handoff/releases/tag/v0.8.0)
