"""The product check (.workflow/product_check.py): the loop's listed tests run in a product-shaped tree (OWL-208). Each case
builds a fake loop repository in tmp_path, with its own list and tests; the check runs them with `-n 0` (one process).
This test is this repository's own (.workflow/loop-files.txt does not list it)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import product_check

REPO = Path(__file__).resolve().parents[1]
LISTED = [".workflow/pytest_workers.py"]  # the plugin that the skeleton's conftest.py loads
README = "# the loop\n\n| `mise run loop:bump` | bump the loop's files |\n"
READS_README = '''from tests.conftest import REAL_REPO


def test_the_readme_has_the_loop_rows():
    assert "mise run loop:bump" in (REAL_REPO / "README.md").read_text()
'''
PASSES = "def test_passes():\n    assert True\n"


def loop(root: Path, tests: dict[str, str], listed: list[str] | None = None, readme: str = README) -> Path:
    """A fake loop repository: its pytest options are this repository's, its list names `listed` and the tests."""
    for name in LISTED:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, root / name)
    shutil.copy(REPO / "pyproject.toml", root / "pyproject.toml")
    (root / "README.md").write_text(readme)
    for name, text in tests.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    lines = [*LISTED, *(listed if listed is not None else tests)]
    (root / product_check.LIST).write_text("# the loop's files\n" + "\n".join(lines) + "\n")
    return root


def check(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = product_check.main(["--root", str(root), "-n", "0"])
    return code, capsys.readouterr().out


def test_a_listed_test_that_reads_the_readmes_loop_rows_fails_in_the_tree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """OWL-24: in a product, README.md is the product's own, so a test that reads the loop's rows there fails."""
    code, out = check(loop(tmp_path, {"tests/test_reads.py": READS_README}), capsys)
    assert code == 1, out
    assert "test_the_readme_has_the_loop_rows" in out and "product check: failed" in out


def test_listed_tests_that_read_only_the_loops_files_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = check(loop(tmp_path, {"tests/test_ok.py": PASSES}), capsys)
    assert code == 0, out
    assert "product check: passed: the loop's listed tests in a product-shaped tree (1 files)" in out


def test_a_test_that_the_list_leaves_out_does_not_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A repository's own test reads its own README.md: the tree has no copy of it."""
    root = loop(tmp_path, {"tests/test_ok.py": PASSES, "tests/test_this_repository.py": READS_README}, listed=["tests/test_ok.py"])
    code, out = check(root, capsys)
    assert code == 0, out


@pytest.mark.parametrize(("reason", "code"), [("no jq", 0), ("platform: no /usr/bin/python3 here", 0),
                                              ("the history is not in this clone", 1)])
def test_a_skip_fails_unless_a_tool_is_missing_or_the_system_differs(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                     reason: str, code: int) -> None:
    """OWL-173: a product's CI fails a skip."""
    skips = f"import pytest\n\n\ndef test_skips():\n    pytest.skip({reason!r})\n"
    marked = f"import pytest\n\n\n@pytest.mark.skipif(True, reason={reason!r})\ndef test_marked():\n    pass\n"
    got, out = check(loop(tmp_path, {"tests/test_skips.py": skips, "tests/test_marked.py": marked}), capsys)
    assert got == code, out
    if code:
        assert f"tests.test_skips::test_skips: {reason}" in out and f"tests.test_marked::test_marked: {reason}" in out


def test_the_tree_is_a_product_with_its_own_files_the_loops_blocks_and_the_skill_links(tmp_path: Path) -> None:
    root = loop(tmp_path / "loop", {"tests/test_ok.py": PASSES}, listed=["tests/test_ok.py", ".workflow/loop_sync.py", "agents/",
                                                                         ".agents/skills/implement/"])
    for name in (".workflow/loop_sync.py", "agents/AGENTS-block.md", "agents/AUTONOMOUS-block.md"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, root / name)
    (root / ".agents/skills/implement").mkdir(parents=True)
    (root / ".agents/skills/implement/SKILL.md").write_text("---\nname: implement\n---\n")
    tree = tmp_path / "tree"
    tree.mkdir()
    assert product_check.build(root, tree) == ["tests/test_ok.py"]
    agents = (tree / "AGENTS.md").read_text()
    assert "| WID | acme/widget |" in agents
    assert (REPO / "agents/AUTONOMOUS-block.md").read_text() in agents and (REPO / "agents/AGENTS-block.md").read_text() in agents
    assert (tree / ".claude/skills/implement").readlink().as_posix() == "../../.agents/skills/implement"
    assert (tree / "README.md").read_text() != README, "the product's own README"
    assert (tree / ".github/workflows/gates.yml").read_text().startswith("name: gates\n"), "the product's own gates workflow"
    assert "[tool.pytest.ini_options]" in (tree / "pyproject.toml").read_text()
    assert (tree / ".github/code-changed.sh").stat().st_mode & 0o111
    assert (tree / ".git").is_dir()


def test_a_copy_with_no_blocks_leaves_agents_md_as_written(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    (tree / ".workflow").mkdir(parents=True)
    assert product_check.with_blocks("text\n", tree, []) == "text\n", "no loop_sync.py"
    (tree / ".workflow/loop_sync.py").write_text("# an older copy, with no blocks\n")
    assert product_check.with_blocks("text\n", tree, []) == "text\n"


def test_a_tree_that_cannot_be_built_is_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert product_check.main(["--root", str(tmp_path / "none")]) == 2
    assert "the list file cannot be read" in capsys.readouterr().err
    assert product_check.main(["--root", str(loop(tmp_path / "no-test", {}))]) == 2
    assert "lists no test" in capsys.readouterr().err
    listed_readme = loop(tmp_path / "readme", {"tests/test_ok.py": PASSES}, listed=["tests/test_ok.py", "README.md"])
    assert product_check.main(["--root", str(listed_readme)]) == 2
    assert "README.md is the product's own file" in capsys.readouterr().err
    no_options = loop(tmp_path / "options", {"tests/test_ok.py": PASSES})
    (no_options / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    assert product_check.main(["--root", str(no_options)]) == 2
    assert "has no [tool.pytest.ini_options]" in capsys.readouterr().err


def test_keep_leaves_the_tree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = product_check.main(["--root", str(loop(tmp_path, {"tests/test_ok.py": PASSES})), "--keep", "-n", "0"])
    out = capsys.readouterr().out
    assert code == 0, out
    tree = Path(out.strip().splitlines()[-1].removeprefix("product check: the tree is "))
    assert (tree / "tests/test_ok.py").is_file()
    shutil.rmtree(tree.parent)


def test_the_tree_commits_on_a_machine_whose_git_config_signs_commits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "gitconfig"
    config.write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    root = loop(tmp_path / "loop", {"tests/test_ok.py": PASSES})
    tree = tmp_path / "tree"
    tree.mkdir()
    assert product_check.build(root, tree) == ["tests/test_ok.py"]
    assert (tree / ".git").is_dir()
