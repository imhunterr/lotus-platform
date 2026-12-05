from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

import fetch_reports


class FakeResponse:
    def __init__(self, payload=None, chunks=None, status_code=200, error=None):
        self.payload = payload
        self.chunks = chunks or []
        self.status_code = status_code
        self.error = error

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.error:
            raise self.error

    def iter_content(self, size):
        for chunk in self.chunks:
            yield chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_text_of_strips_tags_unescapes_and_collapses_space():
    assert fetch_reports.text_of("<p>Hello &amp; <b>world</b>  today</p>") == "Hello & world today"
    assert fetch_reports.text_of(" a\n\t b ") == "a b"


def test_record_writes_url_date_and_digest(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    path = tmp_path / "nested" / "file.csv"
    path.parent.mkdir()
    path.write_bytes(b"content")

    fetch_reports.record(path, "https://example.test/file.csv")

    key = path.relative_to(tmp_path).as_posix()
    assert key == "nested/file.csv"
    expected = {
        key: {
            "url": "https://example.test/file.csv",
            "retrieved": "2026-12-05",
            "sha256": hashlib.sha256(b"content").hexdigest(),
        }
    }
    assert json.loads((tmp_path / "SOURCES.json").read_text()) == expected
    assert (tmp_path / "SOURCES.json").read_text() == json.dumps(expected, indent=2) + "\n"


def test_record_keeps_existing_entries_sorted(tmp_path, monkeypatch):
    sources = tmp_path / "SOURCES.json"
    sources.write_text(json.dumps({"z": {"url": "old"}}))
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", sources)
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    (tmp_path / "a.txt").write_bytes(b"a")

    fetch_reports.record(tmp_path / "a.txt", "https://example.test/a")

    assert list(json.loads(sources.read_text())) == ["a.txt", "z"]


def test_download_skips_existing_and_records_untracked_file(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    path = tmp_path / "existing.bin"
    path.write_bytes(b"old")
    calls = []
    monkeypatch.setattr(
        fetch_reports.requests,
        "get",
        lambda *a, **k: calls.append((a, k)) or pytest.fail("network should not run"),
    )

    fetch_reports.download("https://example.test/a", path)
    assert calls == []
    entry = json.loads((tmp_path / "SOURCES.json").read_text())[
        path.relative_to(tmp_path).as_posix()
    ]
    assert entry["url"] == "https://example.test/a"

    fetch_reports.download("https://example.test/a", path)
    assert calls == []
    assert len(json.loads((tmp_path / "SOURCES.json").read_text())) == 1


def test_download_does_not_rerecord_an_already_tracked_file(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    sources = tmp_path / "SOURCES.json"
    monkeypatch.setattr(fetch_reports, "SOURCES", sources)
    path = tmp_path / "tracked.bin"
    path.write_bytes(b"old")
    sources.write_text(json.dumps({path.relative_to(tmp_path).as_posix(): {"url": "old"}}))
    monkeypatch.setattr(
        fetch_reports, "record", lambda *a, **k: pytest.fail("must not re-record")
    )

    fetch_reports.download("https://example.test/a", path)

    assert json.loads(sources.read_text()) == {path.relative_to(tmp_path).as_posix(): {"url": "old"}}


def test_download_streams_to_a_part_file_then_records(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    path = tmp_path / "reports" / "nested" / "new.bin"
    seen = {}

    def get(url, stream, timeout):
        seen.update(url=url, stream=stream, timeout=timeout)
        return FakeResponse(chunks=[b"hello", b" ", b"world"])

    monkeypatch.setattr(fetch_reports.requests, "get", get)

    fetch_reports.download("https://example.test/new", path)

    assert seen == {"url": "https://example.test/new", "stream": True, "timeout": 120}
    assert path.read_bytes() == b"hello world"
    assert not path.with_suffix(".part").exists()
    key = path.relative_to(tmp_path).as_posix()
    entry = json.loads((tmp_path / "SOURCES.json").read_text())[key]
    assert entry["url"] == "https://example.test/new"
    assert entry["sha256"] == hashlib.sha256(b"hello world").hexdigest()
    assert capsys.readouterr().out == f"{key}: 0.0 MB\n"


def test_download_propagates_http_errors_without_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(
        fetch_reports.requests,
        "get",
        lambda *a, **k: FakeResponse(error=RuntimeError("404")),
    )
    with pytest.raises(RuntimeError, match="404"):
        fetch_reports.download("https://example.test/x", tmp_path / "x.bin")
    assert not (tmp_path / "SOURCES.json").exists()


def test_fetch_fda_uses_the_first_partition(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    index = {
        "results": {
            "drug": {
                "enforcement": {
                    "export_date": "2025-01-02",
                    "partitions": [
                        {"file": "https://example.test/part1.zip"},
                        {"file": "https://example.test/part2.zip"},
                    ],
                }
            }
        }
    }
    calls = []

    def get(url, timeout):
        calls.append((url, timeout))
        return FakeResponse(index)

    monkeypatch.setattr(fetch_reports.requests, "get", get)
    seen = []
    monkeypatch.setattr(
        fetch_reports,
        "download",
        lambda url, path: seen.append((url, path)),
    )

    fetch_reports.fetch_fda()

    assert calls == [("https://api.fda.gov/download.json", 60)]
    assert seen == [
        (
            "https://example.test/part1.zip",
            tmp_path
            / "fda-drug-recall-reports"
            / "fda-drug-recall-reports-export-2025-01-02.json.zip",
        )
    ]


def test_fetch_nhs_takes_the_latest_months(tmp_path, monkeypatch):
    resources = [
        {
            "name": "DISPENSING_DATA_202401",
            "url": "https://example.test/202401",
        },
        {
            "name": "DISPENSING_DATA_202403",
            "url": "https://example.test/202403",
        },
        {
            "name": "DISPENSING_DATA_202402",
            "url": "https://example.test/202402",
        },
        {"name": "SOMETHING_ELSE", "url": "https://example.test/other"},
    ]
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    calls = []

    def get(url, timeout):
        calls.append((url, timeout))
        return FakeResponse({"result": {"resources": resources}})

    monkeypatch.setattr(fetch_reports.requests, "get", get)
    seen = []
    monkeypatch.setattr(
        fetch_reports,
        "download",
        lambda url, path: seen.append((url, path)),
    )

    fetch_reports.fetch_nhs(2)

    assert calls == [
        (
            "https://opendata.nhsbsa.net/api/3/action/package_show?id=pharmacy-and-appliance-contractor-dispensing-data",
            60,
        )
    ]
    assert seen == [
        (
            "https://example.test/202402",
            tmp_path
            / "nhs-england-pharmacy-dispensing"
            / "nhs-pharmacy-dispensing-2024-02.csv",
        ),
        (
            "https://example.test/202403",
            tmp_path
            / "nhs-england-pharmacy-dispensing"
            / "nhs-pharmacy-dispensing-2024-03.csv",
        ),
    ]


def test_fetch_mhra_scrapes_medicine_recalls_and_skips_other_alerts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    sleeps = []
    monkeypatch.setattr(fetch_reports.time, "sleep", sleeps.append)
    page = {
        "results": [
            {"link": "/med", "title": "Class 2 medicines recall: Acme"},
            {"link": "/device", "title": "Medical device safety notice"},
        ],
        "total": 2,
    }
    content = {
        "title": "Class 2 medicines recall: Acme",
        "details": {
            "body": "<p>Stop &amp; return the batch.</p>",
            "metadata": {"alert_type": "Medicines", "issued_date": "2026-12-01"},
        },
    }
    requested = []

    def get(url, timeout, params=None):
        requested.append((url, timeout, params))
        if url == fetch_reports.GOVUK + "/search.json":
            return FakeResponse(page)
        assert url == fetch_reports.GOVUK + "/content/med"
        return FakeResponse(content)

    monkeypatch.setattr(fetch_reports.requests, "get", get)

    fetch_reports.fetch_mhra()

    path = tmp_path / "mhra-uk-medicine-recalls" / "mhra-medicine-recalls-2026-12-05.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows == [
        {
            "title": "Class 2 medicines recall: Acme",
            "url": "https://www.gov.uk/med",
            "alert_type": "Medicines",
            "issued": "2026-12-01",
            "body": "Stop & return the batch.",
        }
    ]
    assert requested[0] == (
        fetch_reports.GOVUK + "/search.json",
        60,
        {
            "filter_format": "medical_safety_alert",
            "fields": "link,title",
            "count": 1000,
            "start": 0,
        },
    )
    assert requested[1] == (fetch_reports.GOVUK + "/content/med", 60, None)
    sources = json.loads((tmp_path / "SOURCES.json").read_text())
    entry = sources[path.relative_to(tmp_path).as_posix()]
    assert entry["url"] == fetch_reports.GOVUK + "/search.json?filter_format=medical_safety_alert"
    assert sleeps == [fetch_reports.POLITE_DELAY]
    assert capsys.readouterr().out == "MHRA: 1 medicine recall and defect notices\n"


def test_fetch_mhra_returns_early_when_today_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    path = tmp_path / "mhra-uk-medicine-recalls" / "mhra-medicine-recalls-2026-12-05.jsonl"
    path.parent.mkdir()
    path.write_text("already here\n")
    monkeypatch.setattr(
        fetch_reports.requests,
        "get",
        lambda *a, **k: pytest.fail("network should not run"),
    )

    fetch_reports.fetch_mhra()

    assert path.read_text() == "already here\n"


def test_fetch_mhra_uses_empty_defaults_and_serialises_non_string_bodies(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    sleeps = []
    monkeypatch.setattr(fetch_reports.time, "sleep", sleeps.append)
    page = {
        "results": [
            {"link": "/missing", "title": "Class 2 medicines recall: Missing"},
            {"link": "/object", "title": "Class 2 medicines recall: Object"},
        ],
        "total": 2,
    }
    bodies = {
        "/missing": {"title": "Missing"},
        "/object": {"title": "Object", "details": {"body": {"x": 1}, "metadata": {}}},
    }

    def get(url, timeout, params=None):
        if url == fetch_reports.GOVUK + "/search.json":
            return FakeResponse(page)
        return FakeResponse(bodies[url.removeprefix(fetch_reports.GOVUK + "/content")])

    monkeypatch.setattr(fetch_reports.requests, "get", get)

    fetch_reports.fetch_mhra()

    path = tmp_path / "mhra-uk-medicine-recalls" / "mhra-medicine-recalls-2026-12-05.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows == [
        {
            "title": "Missing",
            "url": "https://www.gov.uk/missing",
            "alert_type": None,
            "issued": None,
            "body": "",
        },
        {
            "title": "Object",
            "url": "https://www.gov.uk/object",
            "alert_type": None,
            "issued": None,
            "body": '{"x": 1}',
        },
    ]
    assert sleeps == [fetch_reports.POLITE_DELAY, fetch_reports.POLITE_DELAY]


def test_fetch_mhra_stops_when_the_page_total_is_reached(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    monkeypatch.setattr(fetch_reports.time, "sleep", lambda seconds: None)
    starts = []

    def get(url, timeout, params=None):
        if url == fetch_reports.GOVUK + "/search.json":
            starts.append(params["start"])
            return FakeResponse(
                {
                    "results": [{"link": "/one", "title": "Class 1 drug recall"}],
                    "total": 1000,
                }
            )
        return FakeResponse({"title": "One", "details": {"body": "b", "metadata": {}}})

    monkeypatch.setattr(fetch_reports.requests, "get", get)

    fetch_reports.fetch_mhra()

    assert starts == [0]


def test_fetch_mhra_handles_pagination_and_non_200_detail(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    sleeps = []
    monkeypatch.setattr(fetch_reports.time, "sleep", sleeps.append)
    starts = []
    page_1 = {
        "results": [{"link": "/one", "title": "Class 1 drug recall"}],
        "total": 1001,
    }
    page_2 = {
        "results": [{"link": "/two", "title": "Company-led drug recall"}],
        "total": 1001,
    }

    def get(url, timeout, params=None):
        if url == fetch_reports.GOVUK + "/search.json":
            starts.append(params["start"])
            return FakeResponse(page_1 if params["start"] == 0 else page_2)
        if url.endswith("/one"):
            return FakeResponse(
                {"title": "One", "details": {"body": "b", "metadata": {}}}
            )
        return FakeResponse({}, status_code=500)

    monkeypatch.setattr(fetch_reports.requests, "get", get)

    fetch_reports.fetch_mhra()

    assert starts == [0, 1000]
    path = tmp_path / "mhra-uk-medicine-recalls" / "mhra-medicine-recalls-2026-12-05.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [row["title"] for row in rows] == ["One"]


def test_fetch_mhra_creates_nested_directories_and_tolerates_an_existing_one(
    tmp_path, monkeypatch
):
    reports = tmp_path / "not" / "yet" / "there"
    monkeypatch.setattr(fetch_reports, "REPORTS", reports)
    monkeypatch.setattr(fetch_reports, "SOURCES", reports / "SOURCES.json")
    monkeypatch.setattr(fetch_reports, "TODAY", "2026-12-05")
    monkeypatch.setattr(fetch_reports.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        fetch_reports.requests,
        "get",
        lambda *a, **k: FakeResponse(
            {"results": [], "total": 0}
        ),
    )

    fetch_reports.fetch_mhra()
    path = reports / "mhra-uk-medicine-recalls" / "mhra-medicine-recalls-2026-12-05.jsonl"
    assert path.exists()

    path.unlink()
    fetch_reports.fetch_mhra()
    assert path.exists()


def test_main_runs_fetchers_in_order(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch_reports, "REPORTS", tmp_path)
    monkeypatch.setattr(fetch_reports, "SOURCES", tmp_path / "SOURCES.json")
    events = []
    monkeypatch.setattr(fetch_reports, "fetch_fda", lambda: events.append("fda"))
    monkeypatch.setattr(fetch_reports, "fetch_mhra", lambda: events.append("mhra"))
    monkeypatch.setattr(
        fetch_reports, "fetch_nhs", lambda months: events.append(("nhs", months))
    )
    monkeypatch.setattr(sys, "argv", ["fetch_reports.py"])

    fetch_reports.main()

    assert events == ["fda", "mhra", ("nhs", 12)]
    assert capsys.readouterr().out == "Done\n"
