from __future__ import annotations

import hashlib
import json
import sys

import pytest

import manifest


def test_sha256_matches_known_vector(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"abc")
    assert manifest.sha256(path) == hashlib.sha256(b"abc").hexdigest()
    assert manifest.sha256(path) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_run_steps_executes_each_command_and_records_hashes(tmp_path, monkeypatch):
    script = tmp_path / "emit.py"
    script.write_text("from pathlib import Path\nPath('made.txt').write_text('payload')\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(manifest, "ROOT", tmp_path)
    monkeypatch.setattr(manifest, "OUT", tmp_path)
    monkeypatch.setattr(manifest, "STEPS", [("emit.py", ["--x", "1"], ["made.txt"])])

    files = manifest.run_steps()

    assert files == {
        "made.txt": {
            "sha256": hashlib.sha256(b"payload").hexdigest(),
            "command": "python research/evaluation/emit.py --x 1",
        }
    }


def test_run_steps_checks_the_child_and_quiets_stdout(tmp_path, monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        (tmp_path / "made.txt").write_text("payload")

    monkeypatch.setattr(manifest, "ROOT", tmp_path)
    monkeypatch.setattr(manifest, "OUT", tmp_path)
    monkeypatch.setattr(manifest, "STEPS", [("emit.py", ["--x", "1"], ["made.txt"])])
    monkeypatch.setattr(manifest.subprocess, "run", run)

    manifest.run_steps()

    argv, kwargs = calls[0]
    assert argv == [sys.executable, str(tmp_path / "emit.py"), "--x", "1"]
    assert kwargs == {"check": True, "stdout": manifest.subprocess.DEVNULL}


def test_main_write_creates_manifest(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        manifest,
        "run_steps",
        lambda: {"a.csv": {"sha256": "abc", "command": "python a.py"}},
    )
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py", "write"])

    manifest.main()

    expected = {
        "version": 1,
        "files": {"a.csv": {"sha256": "abc", "command": "python a.py"}},
    }
    assert json.loads((tmp_path / "MANIFEST.json").read_text()) == expected
    assert (tmp_path / "MANIFEST.json").read_text() == json.dumps(expected, indent=2) + "\n"
    assert "Wrote MANIFEST.json with 1 files" in capsys.readouterr().out


def test_main_verify_accepts_matching_hashes(tmp_path, monkeypatch, capsys):
    recorded = {"a.csv": {"sha256": "abc", "command": "python a.py"}}
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"version": 1, "files": recorded}))
    monkeypatch.setattr(manifest, "run_steps", lambda: recorded)
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py", "verify"])

    manifest.main()

    assert "Reproducible: 1 files match byte for byte" in capsys.readouterr().out


def test_main_verify_fails_when_a_hash_changed(tmp_path, monkeypatch, capsys):
    recorded = {"a.csv": {"sha256": "abc", "command": "python a.py"}}
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"version": 1, "files": recorded}))
    monkeypatch.setattr(
        manifest,
        "run_steps",
        lambda: {"a.csv": {"sha256": "different", "command": "python a.py"}},
    )
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py", "verify"])

    with pytest.raises(SystemExit) as raised:
        manifest.main()

    assert raised.value.code == 1
    assert "NOT reproducible: a.csv" in capsys.readouterr().out


def test_main_verify_reports_a_recorded_file_that_was_not_regenerated(
    tmp_path, monkeypatch, capsys
):
    (tmp_path / "MANIFEST.json").write_text(
        json.dumps({"version": 1, "files": {"a.csv": {"sha256": "abc", "command": "x"}}})
    )
    monkeypatch.setattr(manifest, "run_steps", lambda: {})
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py", "verify"])

    with pytest.raises(SystemExit) as raised:
        manifest.main()

    assert raised.value.code == 1
    assert "NOT reproducible: a.csv" in capsys.readouterr().out


def test_main_verify_lists_every_bad_file_comma_separated(
    tmp_path, monkeypatch, capsys
):
    recorded = {
        "a.csv": {"sha256": "1", "command": "x"},
        "b.csv": {"sha256": "2", "command": "y"},
    }
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"version": 1, "files": recorded}))
    monkeypatch.setattr(
        manifest,
        "run_steps",
        lambda: {
            "a.csv": {"sha256": "x", "command": "x"},
            "b.csv": {"sha256": "y", "command": "y"},
        },
    )
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py", "verify"])

    with pytest.raises(SystemExit):
        manifest.main()

    assert "NOT reproducible: a.csv, b.csv" in capsys.readouterr().out


def test_main_defaults_to_write(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, "run_steps", lambda: {})
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "MANIFEST.json")
    monkeypatch.setattr(sys, "argv", ["manifest.py"])

    manifest.main()

    assert json.loads((tmp_path / "MANIFEST.json").read_text()) == {
        "version": 1,
        "files": {},
    }
