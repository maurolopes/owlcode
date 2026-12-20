#!/usr/bin/env python3
"""The product check: run the loop's listed tests in a product-shaped tree, so that a test that reads a product's own
file fails here, not at a product's bump (OWL-208).

    python3 .workflow/product_check.py [--root DIR] [--keep] [PYTEST_ARG ...]

It builds a tree in a temporary folder: the files that `.workflow/loop-files.txt` of the root (`--root`, default this
repository) lists, and a bare product skeleton (`SKELETON`: an AGENTS.md, a README.md, a mise.toml, a pyproject.toml,
the product's own lists and scripts, its own gates workflow (not the loop's) and its `tests/conftest.py`, each with
invented content). As a product's bump and set-up do, it writes the loop's blocks into the AGENTS.md and links each
listed skill under `.claude/skills/`. The tree is a git repository with one commit, as a product's checkout is. Then
it runs pytest there on the listed tests, with the pytest options of the root's `pyproject.toml` (the gates' options)
and the PYTEST_ARGs after them. A product's CI fails a skip (OWL-173), so a skip fails the check too, unless its reason
starts with `platform:` or `no ` (a missing tool or another system: agents/README.md "Setting up a product").

Exit status: 0 when every test passed or skipped for an allowed reason; 1 when a test failed or skipped for another
reason; 2 when the tree cannot be built (no list, no test listed, a product's own file listed, no pytest options).
`--keep` leaves the tree and prints its path. `mise run gates` runs it. This script is this repository's own
(.workflow/loop-files.txt leaves it out).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIST = ".workflow/loop-files.txt"
SKIP_OK = ("platform:", "no ")  # the reasons a product's CI accepts (tests/test_review_watchdog.py SKIP_OK)

# A product's own files, with invented content: the files a listed test may read in a product, never the loop's copy. The
# product is `acme/widget`, team `WID` (not the loop's examples `acme/product` and `ABC`, which its briefs name). Its lists
# hold what agents/README.md "Setting up a product" asks of a product now: a change of that set-up changes them here too.
# Its gates workflow is its own (`name: gates`, which the loop's workflows wait for), not the loop's gates.yml.
SKELETON: dict[str, str] = {
    "AGENTS.md": """# acme/widget

A product that uses the loop. Its own rules.

## The teams

| Team | Repository | The owner's checkout | The Linear key |
|---|---|---|---|
| WID | acme/widget | `~/dev/widget` | `LINEAR_API_KEY` |
| OWL | maurolopes/owlcode | `~/dev/owlcode` | `LINEAR_API_KEY` |

## Rules

<!-- workflow:begin -->
<!-- workflow:end -->
- The widget's own rule.

## Autonomous runs

<!-- autonomous:begin -->
<!-- autonomous:end -->

## The widget's server

Its own rules.
""",
    "README.md": "# acme/widget\n\nThe product's own README: no row of the loop's commands.\n",
    "mise.toml": "".join(f'[tasks."{name}"]\nrun = "true"\n\n' for name in (
        "start", "start:deps", "start:warm", "gates", "check", "check:python", "hooks", "linear:read", "leak:count", "measure",
        "triage:checks", "loop:bump", "loop:check")),
    ".github/CODEOWNERS": """/.github/workflows/         @acme-owner
/.github/CODEOWNERS         @acme-owner
/.github/guarded            @acme-owner
/.github/verdict.py         @acme-owner
/agents/reviewer.md         @acme-owner
/agents/verdict.schema.json @acme-owner
""",
    ".github/guarded": """/.github/              guarded
/.githooks/            guarded
/.workflow/            guarded
/.claude/              guarded
/.agents/              guarded
/.agents/skills/
/.agents/skills/*/SKILL.md guarded
/.pi/                  guarded
/agents/               guarded
/agents/README.md
/agents/implementer.md
/agents/implementer-cases.md
/agents/planner.md
/mise.toml             guarded
/pyproject.toml        guarded
/uv.lock               guarded
/tests/conftest.py     guarded
""",
    ".github/code-changed.sh": """#!/bin/sh
while IFS= read -r f || [ -n "$f" ]; do
  case $f in
    \\"*\\") f=${f#\\"}; f=${f%\\"} ;;
  esac
  case $f in
    */*) echo true; exit 0 ;;
    *.md) ;;
    *) echo true; exit 0 ;;
  esac
done
echo false
""",
    ".github/gates-needed.sh": """#!/bin/sh
if [ "$(sh "$(dirname -- "$0")/code-changed.sh")" = false ]; then echo none; else echo python; fi
""",
    ".github/pull_request_template.md": "## What and why\n",
    ".github/workflows/gates.yml": """name: gates
on:
  pull_request:
jobs:
  python:
    runs-on: ubuntu-latest
    steps:
      - run: echo the widget's gates
""",
    "tests/__init__.py": "",
    "tests/conftest.py": '''"""The product's own conftest.py: the loop's tests import REAL_REPO from it."""

from pathlib import Path

pytest_plugins = ["pytest_workers"]

REAL_REPO = Path(__file__).resolve().parents[1]
''',
}
EXECUTABLE = {".github/code-changed.sh", ".github/gates-needed.sh"}


class CheckError(Exception):
    """A reason the check cannot run (exit 2)."""


def leak_guard():  # type: ignore[no-untyped-def]
    """.github/leak_guard.py, the one reader of the list's syntax."""
    spec = importlib.util.spec_from_file_location("leak_guard", REPO / ".github" / "leak_guard.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pytest_section(root: Path) -> str:
    """The text of the root's `[tool.pytest.ini_options]` table: the gates' pytest options, as written."""
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    found = re.search(r"^\[tool\.pytest\.ini_options\]\n(?:(?!\[).*\n?)*", text, re.MULTILINE)
    if not found:
        raise CheckError(f"{root / 'pyproject.toml'} has no [tool.pytest.ini_options]")
    return found.group(0)


def with_blocks(text: str, tree: Path, files: list[str]) -> str:
    """The skeleton's AGENTS.md with the loop's blocks between their markers, as `mise run loop:bump` writes them (the
    copied `.workflow/loop_sync.py`). A copy that has no blocks leaves the markers empty."""
    path = tree / ".workflow" / "loop_sync.py"
    if not path.is_file():
        return text
    spec = importlib.util.spec_from_file_location("product_loop_sync", path)
    assert spec and spec.loader
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    if not hasattr(sync, "BLOCKS") or not hasattr(sync, "write_blocks"):
        return text
    return str(sync.write_blocks(text, sync.blocks_at(tree, files)))


def build(root: Path, into: Path) -> list[str]:
    """Write the product-shaped tree into the folder `into`; return the listed tests (relative paths, sorted)."""
    guard = leak_guard()
    try:
        files, _stale = guard.listed(root / LIST, root)
    except guard.UsageError as err:
        raise CheckError(str(err)) from None
    tests = [f for f in files if f.startswith("tests/") and Path(f).name.startswith("test_") and f.endswith(".py")]
    if not tests:
        raise CheckError(f"{LIST} lists no test")
    for name in files:
        (into / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, into / name)
    for name, text in SKELETON.items():
        if (into / name).exists():
            raise CheckError(f"{name} is the product's own file, but {LIST} lists it")
        (into / name).parent.mkdir(parents=True, exist_ok=True)
        (into / name).write_text(text, encoding="utf-8")
        if name in EXECUTABLE:
            (into / name).chmod(0o755)
    agents = into / "AGENTS.md"
    agents.write_text(with_blocks(agents.read_text(encoding="utf-8"), into, files), encoding="utf-8")
    for skill in sorted({Path(f).parent.name for f in files if re.fullmatch(r"\.agents/skills/[^/]+/SKILL\.md", f)}):
        link = into / ".claude" / "skills" / skill  # Claude Code reads the skills through these links (tests/test_skills.py)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(f"../../.agents/skills/{skill}")
    (into / "pyproject.toml").write_text('[project]\nname = "product"\nversion = "0"\n\n' + pytest_section(root),
                                          encoding="utf-8")
    environ = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "owner", "GIT_AUTHOR_EMAIL": "owner@example.org",
               "GIT_COMMITTER_NAME": "owner", "GIT_COMMITTER_EMAIL": "owner@example.org"}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "--no-verify", "-m", "ABC-1: the product"]):
        subprocess.run(["git", "-C", str(into), "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], env=environ, check=True,
                       capture_output=True)
    return tests


def skips(report: Path) -> list[tuple[str, str]]:
    """Each skipped test of the JUnit report, with its reason."""
    found = []
    for case in ET.parse(report).getroot().iter("testcase"):
        for skipped in case.iter("skipped"):
            reason = skipped.get("message", "")
            reason = reason.removeprefix("Skipped: ")
            found.append((f"{case.get('classname')}::{case.get('name')}", reason))
    return found


def run(root: Path, tree: Path, pytest_args: Sequence[str]) -> int:
    """Build the tree, run its listed tests; the exit status of the check."""
    tests = build(root, tree)
    report = tree.parent / "product-check.xml"
    environ = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "GIT_DIR", "GIT_WORK_TREE"))}
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}",
                           *pytest_args, *tests], cwd=tree, env=environ, capture_output=True, text=True, check=False)
    print(done.stdout, end="")
    print(done.stderr, end="", file=sys.stderr)
    bad = [f"{name}: {reason}" for name, reason in skips(report) if not reason.startswith(SKIP_OK)] if report.exists() else []
    if bad:
        print("product check: a skip that a product's CI fails (start the reason with `platform:` or `no TOOL`):")
        print("\n".join(f"  {line}" for line in bad))
    if done.returncode != 0 or bad:
        print(f"product check: failed: the loop's listed tests in a product-shaped tree ({len(tests)} files)")
        return 1
    print(f"product check: passed: the loop's listed tests in a product-shaped tree ({len(tests)} files)")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO, help="the loop's repository (default: this one)")
    parser.add_argument("--keep", action="store_true", help="leave the tree and print its path")
    args, pytest_args = parser.parse_known_args(argv)
    folder = Path(tempfile.mkdtemp(prefix="product-check-"))
    tree = folder / "product"
    tree.mkdir()
    try:
        return run(args.root.resolve(), tree, pytest_args)
    except CheckError as err:
        print(f"product check: {err}", file=sys.stderr)
        return 2
    finally:
        if args.keep:
            print(f"product check: the tree is {tree}")
        else:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
