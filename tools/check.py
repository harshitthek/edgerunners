"""Run the offline development checks from the repository root."""

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlsplit

LOCKS = {"tools/quality/package-lock.json", "uv.lock"}
MARKDOWN = "tools/quality/node_modules/markdownlint-cli2/markdownlint-cli2-bin.mjs"
LINK = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
FORBIDDEN = {"state.json", "BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg", "result.json"}


def files() -> list[str]:
    """Use Git's inventory, including new files and hidden community documents."""
    output = subprocess.check_output(["git", "ls-files", "-coz", "--exclude-standard", "--deduplicate"])
    names = sorted(set(output.decode().split("\0")) - {""})
    return [name for name in names if Path(name).exists() or Path(name).is_symlink()]


def headings(text: str) -> set[str]:
    return {
        re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        for title in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE)
    }


def link_errors(docs: dict[str, str], names: set[str]) -> list[str]:
    """Check repository-relative inline links and simple, unique ATX headings."""
    errors = []
    anchors = {name: headings(text) for name, text in docs.items()}
    for name, text in docs.items():
        for target in LINK.findall(text):
            url = urlsplit(target)
            if url.scheme in {"https", "mailto"}:
                continue
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
            path = path if url.path else name
            fragment = unquote(url.fragment)
            if url.netloc or path not in names or (fragment and fragment not in anchors.get(path, set())):
                errors.append(f"{name}: unresolved link {target}")
    return errors


def source_checks(names: list[str]) -> None:
    errors = [f"Runtime file in source: {name}" for name in FORBIDDEN.intersection(names)]
    docs: dict[str, str] = {}
    for name in names:
        path = Path(name)
        if path.is_symlink() or not path.is_file():
            errors.append(f"{name}: expected a regular file")
            continue
        if path.suffix.lower() in {".gif", ".png", ".jpg", ".webp", ".woff2"}:
            continue
        data = path.read_bytes()
        if b"\r" in data or not data.endswith(b"\n"):
            errors.append(f"{name}: use LF and a final newline")
        text = data.decode("utf-8")
        if path.suffix.lower() == ".json":
            json.loads(text)
        if any(line.endswith((" ", "\t")) for line in text.splitlines()):
            errors.append(f"{name}: trailing whitespace")
        if path.suffix.lower() in {".md", ".markdown"}:
            docs[name] = text
    if not docs:
        errors.append("No Markdown documents found.")
    errors.extend(link_errors(docs, set(names)))
    if errors:
        raise ValueError("\n".join(errors))
    print(f"Checked {len(names)} source files and local links in {len(docs)} Markdown files.", flush=True)


def run_tests(directory: str) -> None:
    suite = unittest.TestLoader().discover(directory, top_level_dir="." if directory == "tests" else None)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.testsRun <= len(result.skipped):
        raise ValueError(f"{directory}: require passing tests and at least one executed test.")


def command(*args: str) -> None:
    subprocess.run(args, check=True)


def main() -> int:
    names = files()
    docs = [f":{name}" for name in names if name.lower().endswith((".md", ".markdown"))]
    python = [name for name in names if name.endswith(".py")]
    workflows = [
        name for name in names if name.startswith(".github/workflows/") and name.endswith((".yml", ".yaml"))
    ]
    binary = "actionlint.exe" if os.name == "nt" else "actionlint"
    local = Path(".edgerunners/bin") / binary
    actionlint = str(local) if local.is_file() else shutil.which(binary)
    failed = []

    def check(label: str, task: Callable[[], None]) -> None:
        print(f"\n== {label} ==", flush=True)
        try:
            task()
        except (ImportError, OSError, ValueError, subprocess.CalledProcessError) as error:
            print(error, file=sys.stderr)
            failed.append(label)

    def workflow_checks() -> None:
        if ".github/workflows/ci.yml" not in workflows or not actionlint:
            raise ValueError("Missing ci.yml or actionlint. See docs/testing.md.")
        command(actionlint, *[f"./{name}" for name in workflows])

    check("Source files and links", lambda: source_checks(names))
    check("Git whitespace", lambda: command("git", "diff", "--check", "HEAD"))
    check("Changelog format", lambda: command(sys.executable, "-B", "tools/changelog.py", "--file"))
    check("Markdown", lambda: command("node", MARKDOWN, "--no-modules", *docs))
    check("Spelling", lambda: command("typos", "--config", "_typos.toml", "--", *sorted(set(names) - LOCKS)))
    check("Workflows", workflow_checks)
    check("Ruff", lambda: command("ruff", "check", "--", *python))
    check("Formatting", lambda: command("ruff", "format", "--check", "--", *python))
    check("Types", lambda: command("mypy", "--", *python))
    check("Tool tests", lambda: run_tests("tools"))
    if any(name.startswith(("engine/", "tests/")) for name in python):
        check("Game tests", lambda: run_tests("tests"))
    if failed:
        print("Failed: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("All source checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
