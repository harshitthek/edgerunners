"""Install a reviewed copy of the commit check. Never replace unrelated hooks."""

import subprocess
from pathlib import Path

NAMES = ("pre-commit", "pre-merge-commit", "pre-applypatch")
HOOK = """#!/bin/sh
# edgerunners changelog hook
set -eu
if command -v python3 >/dev/null 2>&1 && python3 -V >/dev/null 2>&1; then
    exec python3 -IB "$(dirname "$0")/edgerunners-changelog.py" --staged
fi
exec python -IB "$(dirname "$0")/edgerunners-changelog.py" --staged
"""
MARKER = b"# edgerunners changelog snapshot\n"


def install(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    checker = folder / "edgerunners-changelog.py"
    hooks = [folder / name for name in NAMES]
    for path in [checker, *hooks]:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SystemExit(f"Refusing to replace {path}.")
        if path.exists():
            old = path.read_bytes()
            ours = old.startswith(MARKER) if path == checker else old == HOOK.encode()
            if not ours:
                raise SystemExit(f"Existing hook at {path}. See CONTRIBUTING.md for manual setup.")
    checker.write_bytes(MARKER + Path(__file__).with_name("changelog.py").read_bytes())
    for path in hooks:
        path.write_bytes(HOOK.encode())
        path.chmod(0o755)


if __name__ == "__main__":
    configured = subprocess.run(["git", "config", "--get", "core.hooksPath"], capture_output=True)
    if configured.returncode != 1:
        raise SystemExit("Custom hooks path or Git config error. See CONTRIBUTING.md for manual setup.")
    path = subprocess.check_output(["git", "rev-parse", "--git-path", "hooks"], text=True).strip()
    install(Path(path))
    print("Installed changelog checks in the local Git hooks directory.")
