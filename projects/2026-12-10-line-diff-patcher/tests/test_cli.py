import filecmp
import shutil

import pytest

from linepatch.cli import main, strip_path


def _tree_equal(left, right):
    cmp = filecmp.dircmp(left, right)
    if cmp.left_only or cmp.right_only or cmp.diff_files:
        return False
    return all(_tree_equal(left / d, right / d) for d in cmp.common_dirs)


@pytest.fixture
def workdir(tmp_path, data_dir):
    def make(name):
        dest = tmp_path / name
        shutil.copytree(data_dir / name, dest)
        return dest

    return make


def test_diff_exit_codes(data_dir, capsys):
    same = data_dir / "old" / "settings.yaml"
    assert main(["diff", str(same), str(same)]) == 0
    assert main(["diff", str(same), str(data_dir / "new" / "settings.yaml")]) == 1
    assert "+log_level: warning" in capsys.readouterr().out


def test_apply_then_reverse_round_trips(workdir, data_dir):
    tree = workdir("old")
    patch = str(data_dir / "release.patch")
    assert main(["apply", patch, "-d", str(tree)]) == 0
    assert _tree_equal(tree, data_dir / "new")
    assert main(["apply", patch, "-d", str(tree), "-R"]) == 0
    assert _tree_equal(tree, data_dir / "old")


def test_apply_to_drifted_tree_uses_offsets(workdir, data_dir, capsys):
    tree = workdir("drifted")
    assert main(["apply", str(data_dir / "release.patch"), "-d", str(tree)]) == 0
    assert "offset +3" in capsys.readouterr().out
    assert "CENT = Decimal" in (tree / "src" / "billing.py").read_text()


def test_conflict_writes_nothing_by_default(workdir, data_dir):
    tree = workdir("conflict")
    before = (tree / "src" / "billing.py").read_text()
    assert main(["apply", str(data_dir / "release.patch"), "-d", str(tree)]) == 1
    assert (tree / "src" / "billing.py").read_text() == before
    assert not (tree / "NOTES.md").exists()


def test_conflict_partial_writes_rej(workdir, data_dir):
    tree = workdir("conflict")
    assert main(["apply", str(data_dir / "release.patch"), "-d", str(tree), "--partial"]) == 1
    assert "CENT = Decimal" in (tree / "src" / "billing.py").read_text()
    assert "log_level: debug" in (tree / "settings.yaml").read_text()
    assert "+log_level: warning" in (tree / "settings.yaml.rej").read_text()


def test_dry_run_writes_nothing(workdir, data_dir):
    tree = workdir("old")
    assert main(["apply", str(data_dir / "release.patch"), "-d", str(tree), "--dry-run"]) == 0
    assert _tree_equal(tree, data_dir / "old")


def test_stat(data_dir, capsys):
    assert main(["stat", str(data_dir / "release.patch")]) == 0
    assert "3 files changed, 12 insertions(+), 4 deletions(-)" in capsys.readouterr().out


def test_bad_patch_exit_code(tmp_path):
    bad = tmp_path / "bad.patch"
    bad.write_text("--- a\n+++ b\n@@ -1,3 +1 @@\n-x\n")
    assert main(["apply", str(bad), "-d", str(tmp_path)]) == 2


@pytest.mark.parametrize("path", ["/etc/passwd", "a/../../etc/passwd"])
def test_unsafe_paths_rejected(path):
    with pytest.raises(ValueError):
        strip_path(path, 1)


def test_strip_path():
    assert str(strip_path("a/src/x.py", 1)) == "src/x.py"
    assert str(strip_path("src/x.py", 0)) == "src/x.py"
