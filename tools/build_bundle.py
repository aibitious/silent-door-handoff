"""Make a reproducible MCP bundle from explicitly included public files."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
src = root / 'plugins/silent-door-handoff'
dest = root / 'dist/silent-door-handoff.mcpb'
dest.parent.mkdir(exist_ok=True)
manifest = {
    "manifest_version": "0.3", "name": "silent-door-handoff", "version": "0.8.0",
    "description": "Verify local files before a receiving agent starts work",
    "author": {"name": "AIBITIOUS"}, "license": "MIT",
    "server": {"type": "python", "entry_point": "server/run.py",
               "mcp_config": {"command": "python", "args": ["-I", "-B", "${__dirname}/server/run.py"]}},
    "compatibility": {"runtimes": {"python": ">=3.12"}}
}
with ZipFile(dest, 'w') as archive:
    def add(name, data):
        info = ZipInfo(name)
        info.external_attr = 0o100644 << 16
        archive.writestr(info, data, compress_type=ZIP_DEFLATED)
    add('manifest.json', json.dumps(manifest, indent=2).encode())
    add('LICENSE', (root/'LICENSE').read_bytes())
    for path in [src/'run.py', *sorted((src/'silent_door_handoff').glob('*.py'))]:
        add('server/' + path.relative_to(src).as_posix(), path.read_bytes())
print(hashlib.sha256(dest.read_bytes()).hexdigest())
