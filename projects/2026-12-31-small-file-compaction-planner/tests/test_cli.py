import json

from compactplan.cli import main

AS_OF = "2026-12-31T00:30:00Z"


def test_plan_text_and_gate(data_dir, capsys):
    m = str(data_dir / "manifest.csv")
    assert main(["plan", m, "--as-of", AS_OF]) == 0
    assert "files 376 -> 61" in capsys.readouterr().out
    assert main(["plan", m, "--as-of", AS_OF, "--max-small-ratio-after", "0.5"]) == 1
    assert main(["plan", m, "--as-of", AS_OF, "--max-small-ratio-after", "0.8"]) == 0


def test_plan_out_then_check(data_dir, tmp_path, capsys):
    out = tmp_path / "plan.json"
    assert main(["plan", str(data_dir / "manifest.csv"), "--as-of", AS_OF,
                 "--max-rewrite-mib", "300", "--out", str(out)]) == 0
    doc = json.loads(out.read_text())
    assert doc["summary"]["bytes_rewritten"] <= 300 * 1024 * 1024
    assert main(["check", str(out), str(data_dir / "manifest.csv")]) == 0
    capsys.readouterr()
    assert main(["check", str(out), str(data_dir / "manifest_later.csv"), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in result if r["stale"]] == ["dt=2026-12-27#0"]


def test_bad_input_exit_2(data_dir, tmp_path, capsys):
    assert main(["plan", str(tmp_path / "nope.csv"), "--as-of", AS_OF]) == 2
    assert main(["plan", str(data_dir / "manifest.csv"), "--as-of", "soon"]) == 2
    assert main(["plan", str(data_dir / "manifest.csv"), "--as-of", AS_OF, "--small-fraction", "2"]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert main(["check", str(bad), str(data_dir / "manifest.csv")]) == 2
    assert "error:" in capsys.readouterr().err
