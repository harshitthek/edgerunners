"""Check source changelog entries in the index or across a Git revision range."""

import argparse
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

FILE = "CHANGELOG.md"
ENTRY = re.compile(r"- \*\*(Added|Changed|Fixed|Removed|Security|Deprecated)\*\* (.+)")
RELEASE = re.compile(r"## \d+\.\d+\.\d+ \(\d{4}-\d{2}-\d{2}\)")
HELP = "Add a new bullet under ## Unreleased in CHANGELOG.md, e.g. '- **Fixed** Explained stale moves.'"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args]).decode("utf-8").rstrip("\n")


def entries(text: str) -> tuple[set[str], set[str]]:
    """Return normalized descriptions for unreleased entries and for the whole file."""
    lines = [line for line in text.splitlines() if line.strip()]
    if lines[:2] != ["# Changelog", "## Unreleased"]:
        raise ValueError(HELP)
    unreleased, all_notes = set[str](), set[str]()
    current = True
    for line in lines[2:]:
        if RELEASE.fullmatch(line):
            current = False
            continue
        match = ENTRY.fullmatch(line)
        if not match:
            raise ValueError(HELP)
        note = " ".join(match[2].casefold().split())
        if not any(char.isalnum() for char in note) or note in all_notes:
            raise ValueError("Empty or repeated changelog description.")
        all_notes.add(note)
        if current:
            unreleased.add(note)
    return unreleased, all_notes


def check_change(before: str, after: str) -> None:
    previous = entries(before)[1] if before else set()
    current, total = entries(after)
    if not current - previous:
        raise ValueError(HELP)
    if previous - total:
        raise ValueError("Keep earlier notes. Move them to a dated release when shipping.")


@lru_cache(maxsize=4)
def read_log(ref: str) -> str:
    record = git("ls-tree", ref, "--", FILE) if ref else git("ls-files", "--stage", "--", FILE)
    if not record:
        return ""
    if not record.startswith("100644 ") or "\n" in record:
        raise ValueError(f"{FILE} must be a regular, non-executable file without conflicts.")
    return git("cat-file", "blob", f"{ref}:{FILE}")


def check_staged() -> None:
    if git("branch", "--show-current") == "state":
        return
    check_change(read_log("HEAD"), read_log(""))


def check_range(base: str, head: str, *, push: bool = False) -> int:
    # Resolve names before combining them into ranges or revision:path expressions.
    base, head = (git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}") for ref in (base, head))
    if git("rev-parse", "--is-shallow-repository") != "false":
        raise ValueError("Fetch complete source history before checking commits.")
    common = git("merge-base", base, head)
    if push and common != base:
        raise ValueError("Source pushes must be fast-forward.")
    revisions = git("rev-list", "--reverse", "--parents", f"{base}..{head}").splitlines()
    if not revisions:
        raise ValueError("Empty changelog comparison.")
    for line in revisions:
        commit, *parents = line.split()
        if not parents:
            raise ValueError("Unexpected independent history in source changes.")
        try:
            check_change(read_log(parents[0]), read_log(commit))
            if len(parents) > 1:
                merged = entries(read_log(commit))[1]
                for parent in parents[1:]:
                    inherited = read_log(parent)
                    if inherited and entries(inherited)[1] - merged:
                        raise ValueError("Merge dropped changelog entries from a side branch.")
        except ValueError as error:
            raise ValueError(f"{commit[:12]}: {error}") from error
    check_change(read_log(common), read_log(head))
    return len(revisions)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--range", nargs=2, metavar=("BASE", "HEAD"))
    mode.add_argument("--push", nargs=2, metavar=("BEFORE", "AFTER"))
    mode.add_argument("--file", action="store_true")
    args = parser.parse_args()
    try:
        if args.staged:
            check_staged()
        elif args.file:
            check_change("", Path(FILE).read_text(encoding="utf-8"))
        else:
            count = check_range(*(args.push or args.range), push=bool(args.push))
            print(f"Checked {count} source commit(s) and the combined change.")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Changelog check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
