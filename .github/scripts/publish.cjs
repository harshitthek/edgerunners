"use strict";

const {spawnSync} = require("node:child_process");

module.exports = function publish(title, environment, spawn = spawnSync) {
  try {
    const env = {...environment, EDGERUNNERS_TITLE: title ?? ""};
    // The Python host writes fixed flags directly to GITHUB_OUTPUT.
    const result = spawn("python3", ["-B", "-m", "engine.host", "publish"], {
      env, stdio: "ignore", shell: false, timeout: 300000,
    });
    return !result.error && result.status === 0;
  } catch {
    // Process creation errors may contain untrusted input.
    return false;
  }
};
