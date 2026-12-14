from dagrun.cli import main


def test_check_ok(workspace, capsys):
    assert main(["check", str(workspace / "tasks.json")]) == 0
    assert "4 tasks" in capsys.readouterr().out


def test_check_invalid_exits_2(workspace, capsys):
    assert main(["check", str(workspace / "cyclic.json")]) == 2
    err = capsys.readouterr().err
    assert "dependency cycle" in err and "missing_task" in err


def test_levels_and_critical_path(workspace, capsys):
    main(["levels", str(workspace / "tasks.json")])
    assert capsys.readouterr().out.splitlines()[0] == "1: clean validate_regions"
    main(["critical-path", str(workspace / "tasks.json")])
    assert capsys.readouterr().out.strip() == "clean -> summarize -> report  (6s)"


def test_plan_check_then_run(workspace, capsys):
    tf = str(workspace / "tasks.json")
    assert main(["plan", tf, "--check"]) == 1
    assert main(["run", tf]) == 0
    assert "4 ran" in capsys.readouterr().out
    assert main(["plan", tf, "--check"]) == 0
    assert (workspace / ".dagrun-state.json").is_file()


def test_unknown_target_exits_2(workspace):
    assert main(["order", str(workspace / "tasks.json"), "--target", "nope"]) == 2


def test_failed_run_exits_1(workspace, capsys):
    (workspace / "raw/regions.csv").write_text("region,manager\neast,\n")
    assert main(["run", str(workspace / "tasks.json")]) == 1
    assert "blocked" in capsys.readouterr().out
