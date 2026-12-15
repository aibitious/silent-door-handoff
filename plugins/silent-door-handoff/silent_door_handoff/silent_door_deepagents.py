"""Use inside the receiving executor. No model calls or network access."""
from .verified_handoff import verify
from pathlib import Path
from .receiver_receipt import InvalidInput, is_link


def verified_backend(receiver_check):
    """Controller-supplied check only. Verify immediately before constructing the backend."""
    from deepagents.backends.filesystem import FilesystemBackend

    if (not isinstance(receiver_check, dict) or set(receiver_check) != {'name', 'arguments'}
            or receiver_check['name'] != 'verify_received_handoff'):
        raise InvalidInput('Use the original receiverCheck')
    args = receiver_check['arguments']
    if not isinstance(args, dict) or set(args) != {'bundles', 'receiver_root'}:
        raise InvalidInput('Expected bundles and receiver_root')
    checked = verify(**args)
    if checked['status'] != 'READY':
        raise InvalidInput('Receiver selection changed. Stop dependent work.')
    root = Path(checked['receiver_root'])
    files = {root / row['path'] for row in checked['files']}
    parents = {directory for path in files for directory in path.parents if directory.is_relative_to(root)}
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            if is_link(path.lstat()):
                raise InvalidInput('Unexpected link in receiver')
            if path in parents and path.is_dir():
                pending.append(path)
            elif path not in files or not path.is_file():
                raise InvalidInput('Unexpected receiver entry')
    return FilesystemBackend(root_dir=checked['receiver_root'], virtual_mode=True)
