"""Run the offline development checks from the repository root."""

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import unittest
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

LOCKS = {"tools/quality/package-lock.json", "uv.lock"}
BINARY_SUFFIXES = {".gif", ".png", ".jpg", ".webp", ".woff2"}
MARKDOWN = "tools/quality/node_modules/markdownlint-cli2/markdownlint-cli2-bin.mjs"
LINK = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
FORBIDDEN = {"state.json", "BOARD.md", "HALL_OF_FAME.md", "assets/scene.svg", "result.json"}
REQUIRED_GAME_MODULES = (
    "tests.test_combat_slice",
    "tests.test_phase1_engine",
    "tests.test_persistence",
    "tests.test_save_integrity",
    "tests.test_contract",
    "tests.test_snapshot_contract",
    "tests.test_board_integration",
    "tests.test_renderers",
    "tests.test_cli",
    "tests.test_cli_contract",
    "tests.test_discord",
    "tests.test_delivery_contract",
    "tests.test_host",
    "tests.test_publication",
    "tests.test_publication_contract",
    "tests.test_balance",
)
REQUIRED_GAME_TESTS = (
    "tests.test_balance.FullBalanceProtocolTests.test_1500_distinct_runs_and_real_outcomes",
)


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
        if path.suffix.lower() in BINARY_SUFFIXES:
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


if TYPE_CHECKING:
    _ResultBase = unittest.TextTestResult[Any]
else:
    _ResultBase = unittest.TextTestResult


class _ModuleTrackingResult(_ResultBase):
    """Record modules and test IDs with fully passing test cases."""

    passed_modules: set[str]
    passed_tests: set[str]

    def startTestRun(self) -> None:
        super().startTestRun()
        self.passed_modules = set()
        self.passed_tests = set()

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.passed_modules.add(test.__class__.__module__)
        self.passed_tests.add(test.id())


def run_tests(
    directory: str,
    required_modules: Sequence[str] = (),
    required_tests: Sequence[str] = (),
) -> None:
    suite = unittest.TestLoader().discover(directory, top_level_dir="." if directory == "tests" else None)
    runner = unittest.TextTestRunner(verbosity=2, resultclass=_ModuleTrackingResult)
    result = runner.run(suite)
    if not isinstance(result, _ModuleTrackingResult):
        raise ValueError(f"{directory}: unexpected test result type.")
    errors: list[str] = []
    if not result.wasSuccessful():
        errors.append(f"test failures or errors (ran {result.testsRun}, skipped {len(result.skipped)})")
    if not result.passed_modules:
        errors.append(f"no executed passing tests (ran {result.testsRun}, skipped {len(result.skipped)})")
    missing = [module for module in required_modules if module not in result.passed_modules]
    if missing:
        errors.append("missing passing test in required module(s): " + ", ".join(missing))
    missing_tests = [test_id for test_id in required_tests if test_id not in result.passed_tests]
    if missing_tests:
        errors.append("missing passing required test(s): " + ", ".join(missing_tests))
    if errors:
        raise ValueError(f"{directory}: " + "; ".join(errors) + ".")


def command(*args: str) -> None:
    subprocess.run(args, check=True)


def check_play_workflow(text: str) -> None:
    """Validate the one concurrency key that actionlint 1.7.12 does not recognize."""
    stanza = "\n    concurrency:\n      group: edgerunners-state\n      queue: max\n"
    if (
        stanza not in text
        or text.count("concurrency:") != 1
        or text.count("queue:") != 1
        or "cancel-in-progress" in text
    ):
        raise ValueError("play.yml must queue writers in edgerunners-state with queue: max.")


def feedback_checks() -> None:
    result = subprocess.run(
        ["node", "--test", "--test-reporter=tap", "tests/feedback.test.cjs"],
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    print(result.stdout, flush=True)
    result.check_returncode()
    passed = re.search(r"^# pass ([0-9]+)$", result.stdout, flags=re.MULTILINE)
    if not passed or int(passed[1]) < 8:
        raise ValueError("Missing passing Issue feedback tests.")


def main() -> int:
    names = files()
    docs = [f":{name}" for name in names if name.lower().endswith((".md", ".markdown"))]
    python = [name for name in names if name.endswith(".py")]
    spelling = [
        name for name in names if name not in LOCKS and Path(name).suffix.lower() not in BINARY_SUFFIXES
    ]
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
        play = ".github/workflows/play.yml"
        if set(workflows) != {".github/workflows/ci.yml", play} or not actionlint:
            raise ValueError("Expected ci.yml, play.yml and actionlint. See docs/testing.md.")
        command(actionlint, "./.github/workflows/ci.yml")
        check_play_workflow(Path(play).read_text(encoding="utf-8"))
        diagnostic = (
            r'^unexpected key "queue" for "concurrency" section\. '
            r'expected one of "cancel-in-progress", "group"$'
        )
        command(actionlint, "-ignore", diagnostic, "./" + play)

    check("Source files and links", lambda: source_checks(names))
    check("Git whitespace", lambda: command("git", "diff", "--check", "HEAD"))
    check("Changelog format", lambda: command(sys.executable, "-B", "tools/changelog.py", "--file"))
    check("Markdown", lambda: command("node", MARKDOWN, "--no-modules", *docs))
    check("Spelling", lambda: command("typos", "--config", "_typos.toml", "--", *spelling))
    check("Workflows", workflow_checks)
    if "tests/feedback.test.cjs" in names:
        check("Issue feedback", feedback_checks)
    else:
        failed.append("Missing tests/feedback.test.cjs")
    check("Ruff", lambda: command("ruff", "check", "--", *python))
    check("Formatting", lambda: command("ruff", "format", "--check", "--", *python))
    check("Types", lambda: command("mypy", "--", *python))
    check("Tool tests", lambda: run_tests("tools"))
    check("Game tests", lambda: run_tests("tests", REQUIRED_GAME_MODULES, REQUIRED_GAME_TESTS))
    if failed:
        print("Failed: " + ", ".join(failed), file=sys.stderr)
        return 1
    print("All source checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
