from __future__ import annotations

import csv
import json
import math
import statistics
import zipfile

import pytest

import real_world


def write_fda_zip(root, records):
    path = root / "fda-drug-recall-reports" / "reports.zip"
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("data.json", json.dumps({"results": records}))


def write_mhra(root, notices):
    path = root / "mhra-uk-medicine-recalls" / "recalls.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(json.dumps(notice) for notice in notices) + "\n")


def write_nhs(root, rows):
    path = root / "nhs-england-pharmacy-dispensing" / "2024-01.csv"
    path.parent.mkdir(parents=True)
    fields = [
        "CONTENT_GROUP",
        "CONTENT",
        "PHARMACY_ACCOUNT_TYPE",
        "CONTRACTOR_CODE",
        "VALUE",
    ]
    with path.open("w", newline="", encoding="latin-1") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def structure_records():
    return [
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "All lots",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "classification": "Class II",
            "product_quantity": "10 bottles",
        },
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "Lot 12345, NDC 1234-5678, expiry 2025-01-01",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "classification": "Class II",
            "product_quantity": "10 bottles",
        },
        {
            "event_id": "E2",
            "recall_number": "R2",
            "code_info": "Lot 999",
            "openfda": {"product_type": ["HUMAN OTC DRUG"]},
            "classification": "Class II",
            "product_quantity": "1 bottle",
        },
        {
            "event_id": "E3",
            "recall_number": "R3",
            "code_info": "Lot #: 2024/10/11",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "classification": "Class II",
            "product_quantity": "5 boxes",
        },
        {
            "event_id": "E4",
            "recall_number": "R4",
            "code_info": "Lot ABC123 and DEF456",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "classification": "Class II",
            "product_quantity": "2 cartons",
        },
    ]


def findings_fixture():
    return {
        "recall_depth": {
            "notices": 10,
            "notices_stating_depth": 4,
            "patient_level": 2,
            "share_patient_level": 0.5,
        },
        "recall_structure": {
            "records": 1000,
            "events": 100,
            "events_all_lots": 20,
            "share_events_all_lots": 0.2,
            "events_naming_lots": 80,
            "lots_per_event_median": 2,
            "lots_per_event_p90": 7,
            "share_events_one_lot": 0.75,
            "product_code_precision_by_assumed_lots": {
                "6_lots": 0.7,
                "12_lots": 0.65,
                "24_lots": 0.625,
            },
        },
        "anonymity": {
            "lots": 1000,
            "packs_p10": 100,
            "packs_median": 1000,
            "packs_p90": 10000,
            "share_below_floor": {
                str(enrolled): {str(floor): 0.25 for floor in real_world.ANONYMITY_FLOORS}
                for enrolled in real_world.ENROLLED_SHARES
            },
        },
        "timing": {
            "pharmacies": 10000,
            "months": 12,
            "forms_per_hour": {"quiet_p10": 5.0, "median": 10.0, "busy_p90": 20.0},
            "share_unique_all_dispenses": {"0": 0.5, "15": 0.25, "60": 0.1},
            "share_unique_by_pharmacy": {
                "quiet_p10": {"0": 0.9, "15": 0.5, "60": 0.1},
                "median": {"0": 0.8, "15": 0.4, "60": 0.05},
                "busy_p90": {"0": 0.7, "15": 0.3, "60": 0.01},
            },
            "batch_minutes_for_1pct_median": 30.0,
            "batch_minutes_for_1pct_quiet_p10": 100.0,
            "opening_hours_sensitivity": {
                "22x8": {"0": 0.45, "15": 0.2, "60": 0.08},
                "30x14": {"0": 0.55, "15": 0.3, "60": 0.12},
            },
        },
    }


def test_is_all_lots_recognises_all_and_missing_lots():
    assert real_world.is_all_lots("All lots")
    assert real_world.is_all_lots("all batches and products")
    assert real_world.is_all_lots("the entire product line")
    assert real_world.is_all_lots("no lot numbers")
    assert real_world.is_all_lots("N/A")
    assert real_world.is_all_lots("")
    assert not real_world.is_all_lots("Lot 12345")
    assert not real_world.is_all_lots("all patients in the trial")


def test_lot_tokens_strips_ndc_expiry_and_date_noise():
    assert real_world.lot_tokens(
        "Lot 12345, NDC 1234-5678, expiry 2025-01-01, use by 2026/02/03"
    ) == {"12345"}
    assert real_world.lot_tokens("ABC123 and 500mg and 12") == {"ABC123"}
    assert real_world.lot_tokens("Lot #: 2024/10/11") == {"LABELLED"}
    assert real_world.lot_tokens("nothing identifiable") == set()


def test_pack_quantity_accepts_one_patient_sized_pack_count():
    assert real_world.pack_quantity("10 bottles") == 10
    assert real_world.pack_quantity("1,000 bottles") == 1000
    assert real_world.pack_quantity("12-bottle carton") == 12
    assert real_world.pack_quantity("2 bottles and 3 cartons") is None
    assert real_world.pack_quantity("30 tablets") is None
    assert real_world.pack_quantity("0 bottles") is None


def test_quantile_uses_the_sorted_floor_index():
    values = [4.0, 1.0, 3.0, 2.0]
    assert real_world.quantile(values, 0.0) == 1.0
    assert real_world.quantile(values, 0.5) == 3.0
    assert real_world.quantile(values, 0.9) == 4.0
    assert real_world.quantile(values, 1.0) == 4.0


def test_share_rounds_to_four_places():
    assert real_world.share([True, False, True]) == 0.6667
    assert real_world.share([True, True]) == 1.0


def test_recall_depth_counts_only_patient_level_statements(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    write_mhra(
        reports,
        [
            {"title": "Recall", "body": "This recall is at patient level."},
            {"title": "Recall", "body": "This is not a patient level recall."},
            {"title": "Recall", "body": "This recall is to pharmacy level."},
            {"title": "Recall", "body": "No distribution details are stated."},
        ],
    )

    assert real_world.recall_depth() == {
        "notices": 4,
        "notices_stating_depth": 3,
        "patient_level": 1,
        "share_patient_level": 0.3333,
    }


def test_recall_depth_counts_a_patient_level_claim_on_its_own(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    write_mhra(
        reports,
        [
            {"title": "Recall", "body": "This recall is at patient level."},
            {"title": "Recall", "body": "No distribution details are stated."},
        ],
    )

    assert real_world.recall_depth()["patient_level"] == 1


def test_recall_structure_combines_events_and_lot_sizes():
    result = real_world.recall_structure(structure_records())

    assert result == {
        "records": 5,
        "events": 4,
        "events_all_lots": 1,
        "share_events_all_lots": 0.25,
        "events_naming_lots": 3,
        "lots_per_event_median": 1,
        "lots_per_event_p90": 2,
        "share_events_one_lot": 0.6667,
        "product_code_precision_by_assumed_lots": {
            "6_lots": 0.367,
            "12_lots": 0.283,
            "24_lots": 0.242,
        },
        "single_lot_sizes": [10, 5],
    }


def test_replay_sample_is_seeded_and_limited(tmp_path, monkeypatch):
    monkeypatch.setattr(real_world, "REPLAY_RECALLS", 2)
    records = [
        {
            "recall_number": f"R{i}",
            "classification": "Class II",
            "code_info": "Lot 12345",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
        }
        for i in range(4)
    ] + [
        {
            "recall_number": "SKIP",
            "classification": "Class II",
            "code_info": "nothing",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
        }
    ]

    first = real_world.replay_sample(records)
    assert first == real_world.replay_sample(records)
    assert first == [
        {"recall": "R2", "classification": "Class II", "everyLot": False, "lots": 1},
        {"recall": "R0", "classification": "Class II", "everyLot": False, "lots": 1},
    ]


def test_anonymity_table_uses_enrolment_and_floors():
    result = real_world.anonymity([1, 10, 1000])

    assert result["lots"] == 3
    assert result["packs_p10"] == 1
    assert result["packs_median"] == 10
    assert result["packs_p90"] == 1000
    assert result["share_below_floor"]["0.01"]["5"] == 0.6667
    assert result["share_below_floor"]["0.01"]["20"] == 1.0
    assert result["share_below_floor"]["0.01"]["100"] == 1.0
    assert result["share_below_floor"]["1.0"]["100"] == 0.6667


def test_pharmacy_rates_averages_matching_forms_and_skips_zero(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    write_nhs(
        reports,
        [
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P1",
                "VALUE": "100",
            },
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P2",
                "VALUE": "0",
            },
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Items",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P1",
                "VALUE": "999",
            },
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P3",
                "VALUE": "234",
            },
        ],
    )
    months = 1
    second = reports / "nhs-england-pharmacy-dispensing" / "2024-02.csv"
    with second.open("w", newline="", encoding="latin-1") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "CONTENT_GROUP",
                "CONTENT",
                "PHARMACY_ACCOUNT_TYPE",
                "CONTRACTOR_CODE",
                "VALUE",
            ],
        )
        writer.writeheader()
        for code, value in (("P1", "134"), ("P2", "0"), ("P3", "0")):
            writer.writerow(
                {
                    "CONTENT_GROUP": "Prescription Count",
                    "CONTENT": "Forms",
                    "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                    "CONTRACTOR_CODE": code,
                    "VALUE": value,
                }
            )

    rates, count = real_world.pharmacy_rates()

    assert count == 2
    assert sorted(rates) == [0.5, 0.5]


def test_unique_probability_uses_minutes_or_the_match_window():
    assert real_world.unique_probability(1, 0) == pytest.approx(math.exp(-1 / 60))
    assert real_world.unique_probability(1, 15) == pytest.approx(math.exp(-0.25))
    assert real_world.unique_probability(1, 60) == pytest.approx(math.exp(-1))


def test_timing_summarises_rates_and_sensitivity():
    result = real_world.timing([1.0, 2.0], months=3)

    assert result["pharmacies"] == 2
    assert result["months"] == 3
    assert result["forms_per_hour"] == {"quiet_p10": 1.0, "median": 2.0, "busy_p90": 2.0}
    expected = {
        "0": round((math.exp(-1 / 60) + 2 * math.exp(-2 / 60)) / 3, 4),
        "15": round((math.exp(-0.25) + 2 * math.exp(-0.5)) / 3, 4),
        "60": round((math.exp(-1) + 2 * math.exp(-2)) / 3, 4),
    }
    assert result["share_unique_all_dispenses"] == expected
    assert result["share_unique_by_pharmacy"]["median"] == {
        "0": 0.9672,
        "15": 0.6065,
        "60": 0.1353,
    }
    targets = [60 * math.log(100) / rate for rate in (1.0, 2.0)]
    assert result["batch_minutes_for_1pct_median"] == round(statistics.median(targets), 1)
    assert result["batch_minutes_for_1pct_quiet_p10"] == round(real_world.quantile(targets, 0.9), 1)
    assert set(result["opening_hours_sensitivity"]) == {"22x8", "30x14"}


def test_fda_records_reads_the_latest_zip(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    write_fda_zip(reports, [{"recall_number": "old"}])
    newer = reports / "fda-drug-recall-reports" / "z-newer.zip"
    with zipfile.ZipFile(newer, "w") as archive:
        archive.writestr("inner.json", json.dumps({"results": [{"recall_number": "new"}]}))

    assert real_world.fda_records() == [{"recall_number": "new"}]


def test_recall_structure_accumulates_lots_across_records_of_one_event():
    records = [
        {
            "event_id": "E0",
            "recall_number": "R0",
            "code_info": "All lots",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "Lot 11111",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "Lot 22222",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
    ]

    result = real_world.recall_structure(records)

    assert result["events_naming_lots"] == 1
    assert result["lots_per_event_median"] == 2
    assert result["lots_per_event_p90"] == 2
    assert result["share_events_one_lot"] == 0.0
    assert result["single_lot_sizes"] == [1, 1]


def test_recall_structure_p90_and_rounding_use_the_documented_precision():
    records = [
        {
            "event_id": f"E{i}",
            "recall_number": f"R{i}",
            "code_info": " ".join(f"L{i:02d}{j:03d}" for j in range(i)),
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "2 boxes",
            "classification": "Class II",
        }
        for i in range(1, 12)
    ] + [
        {
            "event_id": "ALL",
            "recall_number": "RALL",
            "code_info": "All lots",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        }
    ]

    result = real_world.recall_structure(records)

    assert result["events"] == 12
    assert result["events_all_lots"] == 1
    assert result["share_events_all_lots"] == 0.0833
    assert result["lots_per_event_median"] == 6
    assert result["lots_per_event_p90"] == 10
    assert result["share_events_one_lot"] == 0.0909
    assert result["product_code_precision_by_assumed_lots"]["6_lots"] == 0.792
    assert result["single_lot_sizes"] == [2]


def test_recall_structure_labelled_lots_stay_distinct_per_recall():
    records = [
        {
            "event_id": "ALL",
            "recall_number": "R0",
            "code_info": "All lots",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "Lot 12345",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E1",
            "recall_number": "R2",
            "code_info": "Lot 12345",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E2",
            "recall_number": "R3",
            "code_info": "Lot #: 2024/10/11",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E2",
            "recall_number": "R4",
            "code_info": "Lot #: 2024/11/12",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
    ]

    result = real_world.recall_structure(records)

    assert result["events_naming_lots"] == 2
    assert result["lots_per_event_median"] == 1.5
    assert result["lots_per_event_p90"] == 2
    assert result["share_events_one_lot"] == 0.5


def test_recall_structure_handles_missing_code_and_product_type():
    records = [
        {
            "event_id": "E1",
            "recall_number": "R1",
            "code_info": "All lots 12345",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
        {
            "event_id": "E2",
            "recall_number": "R2",
            "code_info": "Lot 54321",
            "product_quantity": "1 bottle",
            "classification": "Class II",
        },
    ]

    result = real_world.recall_structure(records)

    assert result["events_all_lots"] == 1
    assert result["events_naming_lots"] == 1
    assert result["product_code_precision_by_assumed_lots"]["6_lots"] == 0.583
    assert result["single_lot_sizes"] == []


def test_replay_sample_ignores_records_without_code_info(tmp_path, monkeypatch):
    monkeypatch.setattr(real_world, "REPLAY_RECALLS", 2)
    records = [
        {
            "recall_number": f"R{i}",
            "classification": "Class II",
            "code_info": "Lot 12345",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
        }
        for i in range(4)
    ] + [
        {
            "recall_number": "NOCODE",
            "classification": "Class II",
            "openfda": {"product_type": ["HUMAN PRESCRIPTION DRUG"]},
        }
    ]

    # Missing code_info is treated like "all lots", so NOCODE joins the sorted sample.
    assert [row["recall"] for row in real_world.replay_sample(records)] == ["R1", "R0"]


def test_anonymity_boundary_and_p90():
    result = real_world.anonymity([100])
    assert result["share_below_floor"]["0.05"]["5"] == 0.0

    sizes = list(range(1, 101))
    result = real_world.anonymity(sizes)
    assert result["packs_p90"] == 91


def test_pharmacy_rates_keeps_small_positive_rates_and_empty_values(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    write_nhs(
        reports,
        [
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P1",
                "VALUE": "",
            },
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P1",
                "VALUE": "100",
            },
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P2",
                "VALUE": "1",
            },
        ],
    )

    rates, months = real_world.pharmacy_rates()

    assert months == 1
    assert sorted(rates) == pytest.approx(sorted([1 / 234, 50 / 234]))


def test_timing_uses_90th_percentile_and_exact_sensitivity():
    rates = [float(value) for value in range(1, 13)]
    result = real_world.timing(rates, months=6)

    assert result["forms_per_hour"] == {"quiet_p10": 2.0, "median": 7.0, "busy_p90": 11.0}
    assert result["share_unique_all_dispenses"] == {
        "0": round(
            sum(r * math.exp(-r / 60) for r in rates) / sum(rates), 4
        ),
        "15": round(
            sum(r * math.exp(-r * 0.25) for r in rates) / sum(rates), 4
        ),
        "60": round(sum(r * math.exp(-r) for r in rates) / sum(rates), 4),
    }
    assert result["batch_minutes_for_1pct_median"] == round(
        statistics.median([60 * math.log(100) / r for r in rates]), 1
    )
    assert result["batch_minutes_for_1pct_quiet_p10"] == round(
        60 * math.log(100) / 2, 1
    )
    for (days, hours), key in zip(real_world.OPENING_SENSITIVITY, ("22x8", "30x14")):
        scaled = [r * real_world.OPEN_DAYS_PER_MONTH * real_world.OPEN_HOURS_PER_DAY / (days * hours) for r in rates]
        expected = {
            str(batch): round(
                sum(
                    r * real_world.unique_probability(r, batch)
                    for r in scaled
                )
                / sum(scaled),
                4,
            )
            for batch in real_world.BATCH_MINUTES
        }
        assert result["opening_hours_sensitivity"][key] == expected


def test_timing_rounds_forms_per_hour_to_one_decimal():
    result = real_world.timing([1.234, 2.345], months=1)
    assert result["forms_per_hour"] == {
        "quiet_p10": 1.2,
        "median": 2.3,
        "busy_p90": 2.3,
    }


def test_write_metrics_renders_every_finding(tmp_path, monkeypatch):
    findings = tmp_path / "findings"
    findings.mkdir()
    monkeypatch.setattr(real_world, "FINDINGS", findings)

    real_world.write_metrics(findings_fixture())

    text = (findings / "METRICS.md").read_text()
    assert text.startswith(
        "# Real-world metrics\n\n"
        "Generated by `research/evaluation/real_world.py`. Sources are listed in `../SOURCES.json`.\n\n"
        "| Metric | Value | Basis |\n"
        "| --- | --- | --- |\n"
    )
    assert "\n\n## Checks\n\n" in text
    assert (
        "The MHRA depth rule was read by hand against every patient-level match. "
        "6 notices state no depth and are left out."
    ) in text
    assert (
        "- The FDA lot parser was hand-checked on 60 random records: 55 correct (92%). "
        "All all-lots calls were right. Errors mostly undercount lots, which makes lots "
        "look larger, so small-lot shares lean low."
    ) in text
    assert "UK recalls that reach patient level | 50.0% (2 of 4)" in text
    assert "Events covering all lots | 20.0%" in text
    assert "Lots named per event | median 2, 90th percentile 7" in text
    assert "Events naming one lot | 75.0%" in text
    assert "Product-code precision, 6 lots per product | 70.0%" in text
    assert "Packs in a recalled lot | median 1,000 (10th 100, 90th 10,000)" in text
    assert "Lots under 5 / 20 / 100 recipients at 1% enrolment | 25.0% / 25.0% / 25.0%" in text
    assert "Dispenses unique by timing, immediate | 50.0% (45.0%–55.0%)" in text
    assert "Batch needed for under 1% unique | 30.0 min median, 100.0 min quiet" in text


def test_anonymity_and_timing_figures_are_written(tmp_path, monkeypatch):
    findings = tmp_path / "findings"
    findings.mkdir()
    monkeypatch.setattr(real_world, "FINDINGS", findings)
    fixture = findings_fixture()

    assert real_world.fig_anonymity(fixture["anonymity"]).exists()
    assert real_world.fig_timing(fixture["timing"]).exists()


def test_main_writes_findings_metrics_replay_and_figures(tmp_path, monkeypatch, capsys):
    reports = tmp_path / "reports"
    findings = reports / "findings"
    monkeypatch.setattr(real_world, "REPORTS", reports)
    monkeypatch.setattr(real_world, "FINDINGS", findings)
    monkeypatch.setattr(real_world, "REPLAY_RECALLS", 2)
    write_fda_zip(reports, structure_records())
    write_mhra(
        reports,
        [
            {"title": "Recall", "body": "This recall is at patient level."},
            {"title": "Recall", "body": "This recall is to pharmacy level."},
        ],
    )
    write_nhs(
        reports,
        [
            {
                "CONTENT_GROUP": "Prescription Count",
                "CONTENT": "Forms",
                "PHARMACY_ACCOUNT_TYPE": "Pharmacy",
                "CONTRACTOR_CODE": "P1",
                "VALUE": "100",
            }
        ],
    )

    real_world.main()
    real_world.main()

    payload = json.loads((findings / "findings.json").read_text())
    assert set(payload) == {"recall_depth", "recall_structure", "anonymity", "timing"}
    assert json.loads((findings / "recall-replay-input.json").read_text())
    assert "Real-world metrics" in (findings / "METRICS.md").read_text()
    assert (findings / "anonymity-by-lot-size.png").exists()
    assert (findings / "timing-at-real-pharmacy-volumes.png").exists()
    assert "# Real-world metrics" in capsys.readouterr().out
