from __future__ import annotations

import csv
import json
import sys
from collections import Counter

import pytest

import cohort


def test_catalogue_constants_are_stable():
    assert cohort.DRUGS == [f"DEMO-{i:04d}" for i in range(40)]
    assert cohort.LOTS_PER_DRUG == 6
    assert cohort.REGIONS == [1, 2, 3]
    assert cohort.PHARMACIES == 60


def test_generate_is_deterministic_and_structurally_valid():
    rows = cohort.generate(400, seed=11, synthea=None)
    assert rows == cohort.generate(400, seed=11, synthea=None)
    assert rows != cohort.generate(400, seed=12, synthea=None)

    assert 400 <= len(rows) <= 400 * 6
    assert {row["patient"] for row in rows} == set(range(400))
    per_patient = Counter(row["patient"] for row in rows)
    assert min(per_patient.values()) >= 1
    assert max(per_patient.values()) <= 6
    assert set(per_patient.values()) == {1, 2, 3, 4, 5, 6}

    for row in rows:
        assert row["ndc"] in cohort.DRUGS
        assert row["lot"].startswith(f"{row['ndc']}-L")
        assert 0 <= int(row["lot"].rsplit("-L", 1)[1]) < cohort.LOTS_PER_DRUG
        assert 0 <= row["pharmacy"] < cohort.PHARMACIES
        assert row["region"] == cohort.REGIONS[row["pharmacy"] % len(cohort.REGIONS)]
        assert isinstance(row["ehr_linked"], bool)

    linked = sum(row["ehr_linked"] for row in rows)
    assert 0.80 < linked / len(rows) < 0.90


def test_generate_reads_synthea_codes_and_caps_them_at_200(tmp_path):
    codes = [f"D{i:04d}" for i in range(250)]
    (tmp_path / "medications.csv").write_text(
        "CODE,DESCRIPTION\n" + "\n".join(f"{code},drug {code}" for code in codes) + "\n"
    )

    rows = cohort.generate(2_000, seed=3, synthea=tmp_path)
    used = {row["ndc"] for row in rows}
    assert used <= set(sorted(codes)[:200])
    assert used

    (tmp_path / "medications.csv").write_text("CODE,DESCRIPTION\n")
    fallback = cohort.generate(50, seed=3, synthea=tmp_path)
    assert {row["ndc"] for row in fallback} <= set(cohort.DRUGS)


def test_generate_reads_synthea_with_dict_rows(tmp_path):
    path = tmp_path / "medications.csv"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["CODE", "DESCRIPTION"])
        writer.writeheader()
        writer.writerow({"CODE": "SYN-1", "DESCRIPTION": "one"})
        writer.writerow({"CODE": "SYN-2", "DESCRIPTION": "two"})

    rows = cohort.generate(100, seed=5, synthea=tmp_path)
    assert {row["ndc"] for row in rows} <= {"SYN-1", "SYN-2"}


def test_main_writes_the_named_cohort_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cohort, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["cohort.py", "--patients", "25", "--seed", "4"])

    cohort.main()

    path = tmp_path / "data" / "out" / "cohort_25_s4.json"
    rows = json.loads(path.read_text())
    assert len(rows) == len(cohort.generate(25, 4, None))
    assert {row["patient"] for row in rows} == set(range(25))
    assert rows[0] == cohort.generate(25, 4, None)[0]
    assert capsys.readouterr().out == f"{len(rows)} dispenses for 25 patients -> {path}\n"


def test_main_forwards_the_synthea_directory(tmp_path, monkeypatch):
    synthea = tmp_path / "synthea"
    synthea.mkdir()
    (synthea / "medications.csv").write_text("CODE,DESCRIPTION\nSYN-1,one\n")
    monkeypatch.setattr(cohort, "ROOT", tmp_path / "out")
    monkeypatch.setattr(
        sys,
        "argv",
        ["cohort.py", "--patients", "10", "--seed", "9", "--synthea", str(synthea)],
    )

    cohort.main()

    rows = json.loads((tmp_path / "out" / "data" / "out" / "cohort_10_s9.json").read_text())
    assert {row["ndc"] for row in rows} == {"SYN-1"}


def test_main_uses_documented_defaults_and_can_run_twice(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        cohort,
        "generate",
        lambda patients, seed, synthea: calls.append((patients, seed, synthea)) or [],
    )
    monkeypatch.setattr(cohort, "ROOT", tmp_path / "deep" / "root")
    monkeypatch.setattr(sys, "argv", ["cohort.py"])

    cohort.main()
    cohort.main()

    assert calls == [(10_000, 7, None), (10_000, 7, None)]
    path = tmp_path / "deep" / "root" / "data" / "out" / "cohort_10000_s7.json"
    assert path.read_text() == "[]"
    assert capsys.readouterr().out == (
        f"0 dispenses for 10000 patients -> {path}\n"
        f"0 dispenses for 10000 patients -> {path}\n"
    )


class BoundaryRandom:
    def __init__(self, seed):
        self.value = 0.15

    def paretovariate(self, alpha):
        return 1.0

    def randrange(self, stop):
        return 0

    def randint(self, start, stop):
        return 1

    def choices(self, population, weights):
        return [population[0]]

    def random(self):
        return self.value


def test_generate_treats_exactly_fifteen_percent_as_linked(monkeypatch):
    monkeypatch.setattr(cohort.random, "Random", BoundaryRandom)
    rows = cohort.generate(1, seed=1, synthea=None)
    assert rows[0]["ehr_linked"] is False


def test_generate_rejects_nothing_for_zero_patients():
    assert cohort.generate(0, seed=1, synthea=None) == []
