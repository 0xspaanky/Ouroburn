#!/usr/bin/env node
// Launcher for `npx ouroburn ...` / `npm i -g ouroburn`.
// Ouroburn itself is one Python file. This finds a Python 3.8+ and hands over.
// After `ouroburn install` the status line runs Python directly, without Node.
"use strict";

const { spawnSync } = require("child_process");
const path = require("path");

const script = path.join(__dirname, "..", "ouroburn.py");
const isWin = process.platform === "win32";

const candidates = isWin
  ? [["py", ["-3"]], ["python", []], ["python3", []]]
  : [["python3", []], ["python", []]];

function works([cmd, pre]) {
  const r = spawnSync(cmd, [...pre, "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)"], {
    stdio: "ignore",
    windowsHide: true,
  });
  return r.status === 0;
}

const python = candidates.find(works);
if (!python) {
  console.error(
    "ouroburn needs Python 3.8 or newer, and none was found on your PATH.\n" +
      (isWin
        ? "Install it from https://www.python.org/downloads/ (tick \"Add python.exe to PATH\"), then run this again."
        : "Install python3 with your package manager (e.g. `brew install python`, `sudo apt install python3`), then run this again.")
  );
  process.exit(1);
}

const [cmd, pre] = python;
const r = spawnSync(cmd, [...pre, script, ...process.argv.slice(2)], { stdio: "inherit", windowsHide: true });
if (r.error) {
  console.error(r.error.message);
  process.exit(1);
}
process.exit(r.status === null ? 1 : r.status);
