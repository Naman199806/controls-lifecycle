"""Outside build steps must be pinned to a commit (scripts/ci/check_pinned_actions.py)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_pinned_actions", Path(__file__).resolve().parents[2] / "scripts" / "ci" / "check_pinned_actions.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_a_tag_or_branch_is_named_and_a_commit_is_not():
    text = "\n".join(["      - uses: someone/tool@master", "        uses: someone/tool/setup@v3  # v3",
                      f"      - uses: someone/tool@{'a' * 40}  # v3", "      - uses: actions/checkout@v4",
                      "      - uses: ./.github/actions/ours", "      # uses: someone/old@v1"])
    assert check.unpinned(text) == [(1, "someone/tool@master"), (2, "someone/tool/setup@v3")]


def test_the_repository_is_clean():
    assert check.main() == 0
