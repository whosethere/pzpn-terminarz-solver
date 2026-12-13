"""Wycinek generatora własnych testów (`tools/fuzz.py`) uruchamiany przy każdym `pytest`.

Każdy przypadek to losowa mała liga w kształcie testów jury. Odpowiedź programu oceniają sędziowie
niezależni od solvera: walidator jury i osobny, prosty model kontrolny (`tools/oracle.py`).
Pełne przebiegi (tysiące przypadków, duże ligi, kontener z limitami jury):

    python tools/fuzz.py --family small --count 3000 --jobs 13
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import fuzz  # noqa: E402

SEED = 20261212
OPTS = SimpleNamespace(docker=False, workers=2, twins=1.0, oracle_seconds=20.0, oracle_workers=2,
                       plant_workers=1, changes_seconds=0.0, cpus="2", keep=None)


@pytest.mark.parametrize("index", range(12))
def test_generated_small_league(index, tmp_path, monkeypatch):
    """Oczekiwany wynik: zero zastrzeżeń, czyli poprawny terminarz albo prawdziwy, nieskracalny konflikt;
    przy ocenianych przerwach liczba przerw równa udowodnionemu minimum; bliźniak (te same dane po
    przemianowaniu drużyn) z tą samą odpowiedzią."""
    monkeypatch.setattr(fuzz, "FAILURES", tmp_path)
    row = fuzz.process("small", SEED, index, OPTS)
    assert not row.get("skipped"), "generator nie zbudował przypadku"
    assert row["problems"] == [], row


def test_generator_is_repeatable():
    first, second = fuzz.make_case("small", SEED, 3), fuzz.make_case("small", SEED, 3)
    assert first["input"] == second["input"]


def test_planted_case_really_has_the_planted_schedule():
    """Sędzia też podlega kontroli: test „podłożony” musi przejść przez walidator jury z terminarzem,
    z którego powstał (tu: odtworzonym przez model kontrolny)."""
    for index in range(40):
        case = fuzz.make_case("small", SEED, index)
        if case["planted"]:
            answer = fuzz.oracle.solve(case["input"], time_limit=10, workers=2)
            assert answer.status == "FEASIBLE", case["name"]
            report = fuzz.validate(case["input"], {"status": "FEASIBLE", "matches": [
                {"round": r, "home": h, "away": a} for r, h, a in answer.matches]})
            assert report["verdict"] == "PASS"
