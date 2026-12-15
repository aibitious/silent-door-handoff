#!/usr/bin/env node
"use strict";
const {spawnSync} = require("node:child_process");
const path = require("node:path");
const entry = path.resolve(__dirname, "../plugins/silent-door-handoff/run.py");
const options = {windowsHide: true, shell: false};
for (const [exe, ...flags] of [["python3"], ["python"], ["py", "-3"]]) {
  const probe = spawnSync(exe, [...flags, "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 12))"],
                          {...options, stdio: "ignore"});
  if (probe.status !== 0) continue;
  const run = spawnSync(exe, [...flags, "-I", "-B", entry, ...process.argv.slice(2)],
                        {...options, stdio: "inherit"});
  process.exit(run.status ?? 1);
}
console.error("Silent Door needs Python 3.12+ on PATH.");
process.exit(1);
