from __future__ import annotations

import json
import sys

import pytest

import openfda


class FakeResponse:
    def __init__(self, payload=None, status_code=200, error: Exception | None = None):
        self.payload = payload
        self.status_code = status_code
        self.error = error

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.error:
            raise self.error


def test_fetch_enforcement_selects_fields_and_flattens_openfda(monkeypatch):
    calls = []

    def get(url, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse(
            {
                "results": [
                    {
                        "recall_number": "R1",
                        "classification": "Class I",
                        "product_description": "Drug",
                        "reason_for_recall": "Wrong lot",
                        "recalling_firm": "Firm",
                        "report_date": "2025-01-01",
                        "code_info": "Lot 1",
                        "status": "Ongoing",
                        "openfda": {"product_ndc": ["1111-2222"]},
                        "ignored": "x",
                    },
                    {"recall_number": "R2", "ignored": "y"},
                ]
            }
        )

    monkeypatch.setattr(openfda.requests, "get", get)

    rows = openfda.fetch_enforcement(2, "Class I")

    url, params, timeout = calls[0]
    assert url == "https://api.fda.gov/drug/enforcement.json"
    assert params == {
        "search": 'status:"Ongoing" AND classification:"Class I"',
        "limit": 2,
        "sort": "report_date:desc",
    }
    assert timeout == 30
    assert rows[0]["recall_number"] == "R1"
    assert rows[0]["product_ndc"] == ["1111-2222"]
    assert "ignored" not in rows[0]
    expected = {key: None for key in openfda.FIELDS}
    expected["recall_number"] = "R2"
    assert rows[1] == expected | {"product_ndc": []}


def test_fetch_enforcement_without_classification(monkeypatch):
    seen = {}

    def get(url, params, timeout):
        seen.update(params)
        return FakeResponse({"results": []})

    monkeypatch.setattr(openfda.requests, "get", get)
    assert openfda.fetch_enforcement(5, None) == []
    assert seen["search"] == 'status:"Ongoing"'
    assert seen["limit"] == 5


def test_fetch_enforcement_propagates_http_errors(monkeypatch):
    error = RuntimeError("boom")
    monkeypatch.setattr(
        openfda.requests,
        "get",
        lambda *a, **k: FakeResponse({"results": []}, error=error),
    )
    with pytest.raises(RuntimeError, match="boom"):
        openfda.fetch_enforcement(1, None)


def test_fetch_ndc_maps_identity_and_returns_none_when_missing(monkeypatch):
    calls = []

    def get(url, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse(
            {
                "results": [
                    {
                        "generic_name": "generic",
                        "brand_name": "brand",
                        "labeler_name": "labeler",
                        "dosage_form": "tablet",
                    }
                ]
            }
        )

    monkeypatch.setattr(openfda.requests, "get", get)
    assert openfda.fetch_ndc("1111-2222") == {
        "product_ndc": "1111-2222",
        "generic_name": "generic",
        "brand_name": "brand",
        "labeler_name": "labeler",
        "dosage_form": "tablet",
    }
    assert calls == [
        (
            "https://api.fda.gov/drug/ndc.json",
            {"search": 'product_ndc:"1111-2222"', "limit": 1},
            30,
        )
    ]

    monkeypatch.setattr(
        openfda.requests, "get", lambda *a, **k: FakeResponse({}, status_code=404)
    )
    assert openfda.fetch_ndc("missing") is None


def test_main_writes_the_research_copy_and_keeps_the_web_sample(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(openfda, "ROOT", tmp_path / "evaluation")
    monkeypatch.setattr(openfda, "REPO", tmp_path)
    events = [
        {"recall_number": "R1", "product_ndc": ["1111-2222", "3333-4444"]},
        {"recall_number": "R2", "product_ndc": ["1111-2222"]},
    ]
    seen = []

    def enforcement(limit, classification):
        seen.append((limit, classification))
        return events

    monkeypatch.setattr(openfda, "fetch_enforcement", enforcement)
    monkeypatch.setattr(
        openfda,
        "fetch_ndc",
        lambda ndc: None if ndc == "3333-4444" else {"product_ndc": ndc, "generic_name": ndc},
    )
    monkeypatch.setattr(
        sys, "argv", ["openfda.py", "--limit", "2", "--classification", "Class I"]
    )

    openfda.main()
    openfda.main()

    assert seen == [(2, "Class I"), (2, "Class I")]
    expected = {
        "source": "openFDA drug enforcement + NDC directory",
        "sample": False,
        "events": events,
        "ndc_directory": [{"product_ndc": "1111-2222", "generic_name": "1111-2222"}],
    }
    research_copy = tmp_path / "evaluation" / "data" / "out" / "fda-replay.json"
    assert json.loads(research_copy.read_text()) == expected
    assert research_copy.read_text() == json.dumps(expected, indent=2)
    # Without --replace-web-sample the web app's sample, which the browser journeys and the
    # demo rely on, is left alone.
    assert not (tmp_path / "apps").exists()
    report = (
        "Wrote 2 recall events and 1 NDC records to:\n"
        f"  {research_copy}\n"
        "The web app still shows its sample; add --replace-web-sample to use these instead.\n"
    )
    assert capsys.readouterr().out == report * 2


def test_main_replaces_the_web_sample_when_asked(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(openfda, "ROOT", tmp_path / "evaluation")
    monkeypatch.setattr(openfda, "REPO", tmp_path)
    events = [{"recall_number": "R1", "product_ndc": ["1111-2222"]}]
    monkeypatch.setattr(openfda, "fetch_enforcement", lambda limit, classification: events)
    monkeypatch.setattr(openfda, "fetch_ndc", lambda ndc: {"product_ndc": ndc})
    monkeypatch.setattr(sys, "argv", ["openfda.py", "--replace-web-sample"])

    openfda.main()

    research_copy = tmp_path / "evaluation" / "data" / "out" / "fda-replay.json"
    web_sample = tmp_path / "apps" / "web" / "src" / "data" / "fda-replay.json"
    assert web_sample.read_text() == research_copy.read_text()
    assert json.loads(web_sample.read_text())["events"] == events
    assert capsys.readouterr().out == (
        "Wrote 1 recall events and 1 NDC records to:\n"
        f"  {research_copy}\n"
        f"  {web_sample}\n"
    )


def test_main_limits_ndc_lookups_to_one_hundred(tmp_path, monkeypatch):
    ndcs = [f"{i:04d}-0001" for i in range(101)]
    monkeypatch.setattr(openfda, "ROOT", tmp_path)
    monkeypatch.setattr(openfda, "REPO", tmp_path)
    monkeypatch.setattr(
        openfda,
        "fetch_enforcement",
        lambda limit, classification: [{"recall_number": "R", "product_ndc": ndcs}],
    )
    looked_up = []
    monkeypatch.setattr(
        openfda,
        "fetch_ndc",
        lambda ndc: looked_up.append(ndc) or {"product_ndc": ndc},
    )
    monkeypatch.setattr(sys, "argv", ["openfda.py"])

    openfda.main()

    assert looked_up == sorted(ndcs)[:100]
    payload = json.loads(
        (tmp_path / "data" / "out" / "fda-replay.json").read_text()
    )
    assert len(payload["ndc_directory"]) == 100


def test_main_forwards_arguments(tmp_path, monkeypatch):
    seen = {}

    def enforcement(limit, classification):
        seen["enforcement"] = (limit, classification)
        return []

    monkeypatch.setattr(openfda, "ROOT", tmp_path)
    monkeypatch.setattr(openfda, "REPO", tmp_path)
    monkeypatch.setattr(openfda, "fetch_enforcement", enforcement)
    monkeypatch.setattr(openfda, "fetch_ndc", lambda ndc: None)
    monkeypatch.setattr(
        sys, "argv", ["openfda.py", "--limit", "7", "--classification", "Class I"]
    )

    openfda.main()

    assert seen["enforcement"] == (7, "Class I")
