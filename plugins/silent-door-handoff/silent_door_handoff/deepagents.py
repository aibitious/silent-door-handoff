"""Controller-side integration for authorized Deep Agents jobs on a trusted host."""
from uuid import uuid4

from .receiver_receipt import checked_root
from .verified_handoff import deliver
from .silent_door_deepagents import verified_backend


class HandoffAgent:
    """Capture current output and create a fresh receiver before each invocation."""

    def __init__(self, *, source, paths, workspace, task, revision, model, **options):
        if model is None or 'backend' in options or not isinstance(paths, (tuple, list)) or not paths:
            raise ValueError('Provide a configured model, explicit paths and no backend override')
        self.source = checked_root(source)
        self.workspace = checked_root(workspace)
        if self.workspace.is_relative_to(self.source):
            raise ValueError('Workspace must be outside the producer directory')
        self.paths = tuple(paths)
        self.task, self.revision = task, revision
        self.model, self.options = model, options

    def prepare(self):
        from deepagents import create_deep_agent
        dest = self.workspace / ('handoff-' + uuid4().hex)
        delivery = deliver(str(self.source), list(self.paths), self.task, self.revision, str(dest))
        backend = verified_backend(delivery['receiverCheck'])
        agent = create_deep_agent(model=self.model, backend=backend, **self.options)
        return agent, delivery

    def invoke(self, inputs, **kwargs):
        agent, delivery = self.prepare()
        result = agent.invoke(inputs, **kwargs)
        return {'delivery': delivery, 'result': result}

    async def ainvoke(self, inputs, **kwargs):
        import asyncio
        agent, delivery = await asyncio.to_thread(self.prepare)
        result = await agent.ainvoke(inputs, **kwargs)
        return {'delivery': delivery, 'result': result}


def capture_outputs(*, workspace, paths, task, revision, on_capture):
    """Attach to one Deep Agents StateBackend producer before a parallel merge."""
    from langchain.agents.middleware import AgentMiddleware
    from . import receiver_receipt as receipt
    from .verified_handoff import capture

    parent = checked_root(workspace)
    if not isinstance(paths, (tuple, list)) or not 1 <= len(paths) <= receipt.MAX_FILES:
        raise ValueError('Select explicit output paths')
    selected = tuple(receipt.checked_name(p) for p in paths)
    if len(set(p.casefold() for p in selected)) != len(selected) or not callable(on_capture):
        raise ValueError('Unique paths and controller callback required')

    class CaptureOutputs(AgentMiddleware):
        def after_agent(self, state, runtime):
            # Only controller-selected, relative UTF-8 text files, never all state.
            root = parent / ('producer-' + uuid4().hex)
            root.mkdir(mode=0o700)
            source = root / 'selected'
            source.mkdir(mode=0o700)
            total = 0
            for name in selected:
                value = state.get('files', {}).get('/' + name)
                text = value.get('content') if isinstance(value, dict) else None
                if not isinstance(text, str) or len(text) > receipt.MAX_FILE_BYTES:
                    raise ValueError('Missing or invalid selected text output')
                raw = text.encode('utf-8')
                total += len(raw)
                if len(raw) > receipt.MAX_FILE_BYTES or total > receipt.MAX_TOTAL_BYTES:
                    raise ValueError('Output too large')
                dest = source / name
                dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with dest.open('xb') as handle:
                    handle.write(raw)
            saved = capture(str(source), list(selected), task, revision, str(root / 'bundle'))
            on_capture({k: saved[k] for k in ('bundle_root', 'expected_manifest_sha256')})
            return None

        async def aafter_agent(self, state, runtime):
            import asyncio
            return await asyncio.to_thread(self.after_agent, state, runtime)

    return CaptureOutputs()
