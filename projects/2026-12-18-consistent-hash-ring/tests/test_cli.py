import json

import pytest

from hashring.cli import load_cluster, load_keys, main


def test_load_sample_data(data_dir):
    nodes, vnodes = load_cluster(data_dir / "cluster.json")
    assert nodes["cache-d"] == 2.0 and vnodes == 160
    keys = load_keys(data_dir / "keys.txt")
    assert len(keys) == 2000 and len(set(keys)) == 2000


def test_load_cluster_rejects_missing_nodes(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"nodes": {}}')
    with pytest.raises(ValueError):
        load_cluster(path)


def test_place_prints_replicas(data_dir, capsys):
    assert main(["place", str(data_dir / "cluster.json"), "user:00001:profile",
                 "--replicas", "2"]) == 0
    key, owners = capsys.readouterr().out.strip().split("\t")
    assert key == "user:00001:profile" and len(owners.split(",")) == 2


def test_balance_json(data_dir, capsys):
    assert main(["balance", str(data_dir / "cluster.json"), str(data_dir / "keys.txt"),
                 "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert set(rows) == {"modulo", "ring", "rendezvous", "jump"}
    assert rows["rendezvous"]["weights_used"] and not rows["jump"]["weights_used"]
    assert sum(rows["ring"]["counts"].values()) == 2000


def test_compare_remove_json(data_dir, capsys):
    assert main(["compare", str(data_dir / "cluster.json"), str(data_dir / "keys.txt"),
                 "--remove", "cache-b", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["change"] == "remove cache-b"
    assert out["strategies"]["ring"]["excess"] == 0
    assert out["strategies"]["modulo"]["excess"] > 500


def test_compare_max_excess_gate(data_dir, capsys):
    args = ["compare", str(data_dir / "cluster.json"), str(data_dir / "keys.txt"),
            "--add", "cache-e:1", "--max-excess", "0.05"]
    assert main(args + ["--strategy", "rendezvous"]) == 0
    assert main(args + ["--strategy", "modulo"]) == 1
    assert "FAIL" in capsys.readouterr().err


def test_compare_unknown_node_exits_2(data_dir, capsys):
    assert main(["compare", str(data_dir / "cluster.json"), str(data_dir / "keys.txt"),
                 "--remove", "nope"]) == 2
    assert "unknown node" in capsys.readouterr().err
