from __future__ import annotations

import csv
import json
import random
import re
import sys

import pytest

import evaluate


def make_dispenses():
    rows = []
    # Two lots of one NDC, exactly at / above the five-patient recall threshold.
    for patient in range(6):
        rows.append({"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L0", "ehr_linked": True})
    for patient in range(6, 11):
        rows.append({"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L1", "ehr_linked": True})
    for patient in range(11, 16):
        rows.append({"patient": patient, "ndc": "DRUG-2", "lot": "DRUG-2-L0", "ehr_linked": True})
    # Below the threshold and must never be sampled.
    for patient in range(16, 19):
        rows.append({"patient": patient, "ndc": "DRUG-2", "lot": "DRUG-2-L2", "ehr_linked": True})
    return rows


class FixedRandom:
    """A deterministic stand-in for random.Random with controllable draws."""

    def __init__(self, random_value: float = 0.0):
        self.random_value = random_value

    def random(self) -> float:
        return self.random_value

    def choice(self, values):
        return list(values)[-1]

    def sample(self, population, k):
        return list(population)[:k]


def test_run_scores_three_methods_with_exact_lot_matching():
    result = evaluate.run(
        make_dispenses(),
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=10,
    )

    assert result["lotus"] == {"precision": 1.0, "sensitivity": 1.0}
    # Drug matching flags both lots of each NDC: 16 true positives and 14 false positives
    # (DRUG-1 has two lots, DRUG-2 has a below-threshold lot that linked patients still match).
    expected_precision = 16 / 30
    assert result["ndc_baseline"] == {
        "precision": expected_precision,
        "sensitivity": 1.0,
    }
    assert result["lotus_plus_conventional"] == {"precision": 1.0, "sensitivity": 1.0}


def test_run_missing_keys_leave_lotus_with_no_alert_but_baseline_reaches_patients():
    result = evaluate.run(
        make_dispenses(),
        FixedRandom(0.5),
        lost_key=1.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=10,
    )

    assert result["lotus"] == {"precision": 1.0, "sensitivity": 0.0}
    assert result["ndc_baseline"]["sensitivity"] == 1.0
    assert result["lotus_plus_conventional"] == {"precision": 1.0, "sensitivity": 1.0}


def test_run_misrecorded_lots_collapse_lotus_to_the_other_lot():
    result = evaluate.run(
        make_dispenses(),
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=1.0,
        n_recalls=10,
    )

    # Every dispense is recorded against the last lot of its NDC, so the truly recalled
    # lots L0 and DRUG-2-L0 have no alerts at all. The other DRUG-1 lot is the only one
    # that reaches anyone: 5 true positives, 6 false positives, 11 missed patients.
    assert result["lotus"] == {
        "precision": 5 / 11,
        "sensitivity": 5 / 16,
    }


def test_run_guardian_recovery_restores_subset_of_lost_keys():
    lost = evaluate.run(
        make_dispenses(),
        random.Random(7),
        lost_key=1.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=10,
    )
    recovered = evaluate.run(
        make_dispenses(),
        random.Random(7),
        lost_key=1.0,
        guardian_recovery=1.0,
        misrecord=0.0,
        n_recalls=10,
    )

    assert lost["lotus"]["sensitivity"] == 0.0
    assert recovered["lotus"] == {"precision": 1.0, "sensitivity": 1.0}


def test_run_ignores_lots_smaller_than_five_patients():
    dispenses = make_dispenses() + [
        {"patient": 100 + i, "ndc": "DRUG-3", "lot": "DRUG-3-L0", "ehr_linked": True}
        for i in range(4)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=100,
    )
    assert result["lotus"] == {"precision": 1.0, "sensitivity": 1.0}
    assert result["ndc_baseline"]["sensitivity"] == 1.0


def test_run_defaults_precision_to_one_when_nothing_is_flagged():
    dispenses = [
        {"patient": patient, "ndc": "DRUG-9", "lot": "DRUG-9-L0", "ehr_linked": False}
        for patient in range(5)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(0.5),
        lost_key=1.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=1,
    )

    assert result["lotus"] == {"precision": 1.0, "sensitivity": 0.0}
    assert result["ndc_baseline"] == {"precision": 1.0, "sensitivity": 0.0}
    assert result["lotus_plus_conventional"] == {"precision": 1.0, "sensitivity": 0.0}


def test_run_precision_can_fall_below_half_when_false_positives_dominate():
    dispenses = [
        {"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L0", "ehr_linked": True}
        for patient in range(5)
    ] + [
        {"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L1", "ehr_linked": True}
        for patient in range(5, 20)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=1,
    )

    assert result["ndc_baseline"] == {"precision": 0.25, "sensitivity": 1.0}


def test_run_precision_is_half_when_true_and_false_positives_are_equal():
    dispenses = [
        {"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L0", "ehr_linked": True}
        for patient in range(5)
    ] + [
        {"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L1", "ehr_linked": True}
        for patient in range(5, 10)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=1,
    )
    assert result["ndc_baseline"] == {"precision": 0.5, "sensitivity": 1.0}


def test_run_sensitivity_is_half_when_true_positives_equal_false_negatives():
    dispenses = [
        {"patient": patient, "ndc": "DRUG-A", "lot": "DRUG-A-L0", "ehr_linked": True}
        for patient in range(5)
    ] + [
        {"patient": patient, "ndc": "DRUG-B", "lot": "DRUG-B-L0", "ehr_linked": False}
        for patient in range(5, 10)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(),
        lost_key=0.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=2,
    )
    assert result["ndc_baseline"] == {"precision": 1.0, "sensitivity": 0.5}


def test_combined_channel_does_not_reach_unlinked_patients():
    dispenses = [
        {"patient": patient, "ndc": "DRUG-1", "lot": "DRUG-1-L0", "ehr_linked": patient < 3}
        for patient in range(5)
    ]
    result = evaluate.run(
        dispenses,
        FixedRandom(0.5),
        lost_key=1.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=1,
    )

    # Only the three linked patients are reached by the conventional channel.
    assert result["lotus_plus_conventional"] == {"precision": 1.0, "sensitivity": 0.6}


def test_guardian_recovery_boundary_does_not_recover_at_zero():
    result = evaluate.run(
        make_dispenses(),
        FixedRandom(0.0),
        lost_key=1.0,
        guardian_recovery=0.0,
        misrecord=0.0,
        n_recalls=10,
    )
    assert result["lotus"]["sensitivity"] == 0.0


def test_main_writes_eval_and_scaling_csv(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluate, "ROOT", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate.py",
            "--patients",
            "60",
            "--recalls",
            "3",
            "--seed",
            "2",
            "--sizes",
            "15",
            "30",
        ],
    )

    evaluate.main()

    out = tmp_path / "data" / "out"
    with (out / "eval.csv").open(newline="") as f:
        eval_rows = list(csv.DictReader(f))
    with (out / "scaling.csv").open(newline="") as f:
        scaling_rows = list(csv.DictReader(f))

    assert len(eval_rows) == 4 * 4 * 3
    assert list(eval_rows[0]) == ["lost_key", "misrecord", "method", "precision", "sensitivity"]
    assert [(row["lost_key"], row["misrecord"], row["method"]) for row in eval_rows[:3]] == [
        ("0.0", "0.0", "ndc_baseline"),
        ("0.0", "0.0", "lotus"),
        ("0.0", "0.0", "lotus_plus_conventional"),
    ]
    assert eval_rows[0] == {
        "lost_key": "0.0",
        "misrecord": "0.0",
        "method": "ndc_baseline",
        "precision": "0.3475",
        "sensitivity": "0.98",
    }
    assert eval_rows[-1] == {
        "lost_key": "0.2",
        "misrecord": "0.02",
        "method": "lotus_plus_conventional",
        "precision": "0.9706",
        "sensitivity": "1.0",
    }
    for row in eval_rows:
        assert 0.0 <= float(row["precision"]) <= 1.0
        assert 0.0 <= float(row["sensitivity"]) <= 1.0
        assert re.fullmatch(r"\d+(\.\d{1,4})?", row["precision"])
        assert re.fullmatch(r"\d+(\.\d{1,4})?", row["sensitivity"])
    assert {row["method"] for row in eval_rows} == {
        "ndc_baseline",
        "lotus",
        "lotus_plus_conventional",
    }
    assert {row["lost_key"] for row in eval_rows} == {"0.0", "0.05", "0.1", "0.2"}
    assert {row["misrecord"] for row in eval_rows} == {"0.0", "0.005", "0.01", "0.02"}
    assert len(scaling_rows) == 2 * 3
    assert list(scaling_rows[0]) == ["patients", "dispenses", "method", "precision", "sensitivity"]
    assert [(row["patients"], row["method"]) for row in scaling_rows[:3]] == [
        ("15", "ndc_baseline"),
        ("15", "lotus"),
        ("15", "lotus_plus_conventional"),
    ]
    assert scaling_rows[0] == {
        "patients": "15",
        "dispenses": "44",
        "method": "ndc_baseline",
        "precision": "0.4167",
        "sensitivity": "1.0",
    }
    assert {row["patients"] for row in scaling_rows} == {"15", "30"}

    lines = capsys.readouterr().out.splitlines()
    # Header plus the 0% and 1% misrecord rows for every lost-key level and method.
    assert len(lines) == 1 + 4 * 2 * 3 + 2
    assert lines[0].split() == ["lost", "misrec", "method", "precision", "sensitivity"]
    assert any("lotus_plus_conventional" in line and "0.01" in line for line in lines)
    assert all("scaling n=" in line for line in lines[-2:])


def test_main_uses_documented_defaults_and_rounds_to_four_places(
    tmp_path, monkeypatch, capsys
):
    generates = []
    runs = []

    def generate(patients, seed, synthea):
        generates.append((patients, seed, synthea))
        return []

    def run(dispenses, rng, lost_key, guardian_recovery, misrecord, recalls):
        runs.append((rng, lost_key, guardian_recovery, misrecord, recalls))
        return {
            "ndc_baseline": {"precision": 0.123456, "sensitivity": 0.987654},
            "lotus": {"precision": 0.123456, "sensitivity": 0.987654},
            "lotus_plus_conventional": {"precision": 0.123456, "sensitivity": 0.987654},
        }

    times = iter([100.0, 100.5, 200.0, 200.5, 300.0, 300.5])
    monkeypatch.setattr(evaluate, "ROOT", tmp_path)
    monkeypatch.setattr(evaluate, "generate", generate)
    monkeypatch.setattr(evaluate, "run", run)
    monkeypatch.setattr(evaluate.time, "perf_counter", lambda: next(times))
    monkeypatch.setattr(sys, "argv", ["evaluate.py"])

    evaluate.main()

    assert generates == [
        (10_000, 7, None),
        (1_000, 7, None),
        (10_000, 7, None),
        (100_000, 7, None),
    ]
    assert all(
        isinstance(record[0], random.Random)
        and record[0].random() == random.Random(7).random()
        for record in runs
    )
    assert {(record[1], record[3]) for record in runs[:16]} == {
        (lost, mis)
        for lost in (0.0, 0.05, 0.1, 0.2)
        for mis in (0.0, 0.005, 0.01, 0.02)
    }
    assert all(record[2] == 0.8 for record in runs)
    assert (0.1, 0.8, 0.01, 30) in [
        (record[1], record[2], record[3], record[4]) for record in runs[16:]
    ]

    out = tmp_path / "data" / "out"
    with (out / "eval.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["precision"] == "0.1235"
    assert rows[0]["sensitivity"] == "0.9877"
    assert len(rows) == 4 * 4 * 3

    output = capsys.readouterr().out
    assert output.count("evaluated in 0.50s") == 3
