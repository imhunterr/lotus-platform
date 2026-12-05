from __future__ import annotations

import csv
import json

import figures


def write_eval(path):
    rows = []
    for method in ("lotus", "ndc_baseline", "lotus_plus_conventional"):
        for lost, sensitivity, precision in (
            ("0.0", "1.0", "0.2"),
            ("0.05", "0.95", "0.3"),
            ("0.1", "0.9", "0.4"),
            ("0.2", "0.8", "0.5"),
        ):
            rows.append(
                {
                    "lost_key": lost,
                    "misrecord": "0.01",
                    "method": method,
                    "precision": precision,
                    "sensitivity": sensitivity,
                }
            )
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_timing(path):
    rows = []
    for batch in (0, 900, 3600):
        for rate in (4, 20, 60):
            rows.append(
                {
                    "batchSeconds": batch,
                    "dispensesPerHour": rate,
                    "shareUniquelyIdentified": 1 / (rate + batch + 1),
                }
            )
    path.write_text(json.dumps([{"id": "A2", "metrics": {"rows": rows}}]))


def test_read_csv_returns_rows(tmp_path, monkeypatch):
    path = tmp_path / "rows.csv"
    path.write_text("a,b\n1,2\n")
    monkeypatch.setattr(figures, "OUT", tmp_path)
    assert figures.read_csv("rows.csv") == [{"a": "1", "b": "2"}]


def test_spread_pushes_overlapping_labels_apart_and_keeps_order():
    assert figures.spread([0.0, 5.0, 5.2], gap=1.0) == [0.0, 5.0, 6.0]
    assert figures.spread([5.2, 0.0, 5.0], gap=1.0) == [6.0, 0.0, 5.0]
    assert figures.spread([1.0, 2.0, 3.0], gap=1.0) == [1.0, 2.0, 3.0]


class FakeAx:
    def __init__(self):
        self.annotations = []

    def annotate(self, text, position, **kwargs):
        self.annotations.append((text, position, kwargs))


def test_end_labels_groups_values_within_half_a_point():
    ax = FakeAx()
    figures.end_labels(
        ax,
        {"high": (10.0, 90.2), "low": (3.0, 80.0), "high2": (8.0, 90.0)},
        gap=1.5,
    )

    assert [annotation[0] for annotation in ax.annotations] == ["80.0%", "90.0–90.2%"]
    assert [annotation[1] for annotation in ax.annotations] == [(3.0, 80.0), (8.0, 90.0)]
    assert all(annotation[2]["fontsize"] == 9 for annotation in ax.annotations)


def test_figure_font_registers_inter_when_present(tmp_path, monkeypatch):
    inter = tmp_path / "Inter-Regular.ttf"
    other = tmp_path / "DejaVuSans.ttf"
    inter.write_text("")
    other.write_text("")
    added = []
    monkeypatch.setattr(
        figures.font_manager, "findSystemFonts", lambda: [str(other), str(inter)]
    )
    monkeypatch.setattr(figures.font_manager.fontManager, "addfont", added.append)

    assert figures.figure_font() == "Inter"
    assert added == [str(inter)]


def test_figure_font_falls_back_to_dejavu(tmp_path, monkeypatch):
    monkeypatch.setattr(
        figures.font_manager, "findSystemFonts", lambda: [str(tmp_path / "Other.ttf")]
    )
    monkeypatch.setattr(
        figures.font_manager.fontManager, "addfont", lambda path: pytest_fail()
    )
    assert figures.figure_font() == "DejaVu Sans"


def pytest_fail():
    raise AssertionError("addfont should not be called without Inter")


def test_main_writes_both_figures(tmp_path, monkeypatch):
    out = tmp_path / "out"
    fig = tmp_path / "docs" / "figures"
    out.mkdir()
    write_eval(out / "eval.csv")
    timing = tmp_path / "results.json"
    write_timing(timing)
    monkeypatch.setattr(figures, "OUT", out)
    monkeypatch.setattr(figures, "FIG", fig)
    monkeypatch.setattr(figures, "REPO", tmp_path)
    monkeypatch.setattr(figures, "REDTEAM", timing)

    figures.main()

    for name in ("accuracy.png", "timing_attack.png"):
        path = fig / name
        assert path.exists()
        assert path.stat().st_size > 1_000
