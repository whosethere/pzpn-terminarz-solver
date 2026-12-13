"""Wykrywanie spadków wydajności: znane trudne przypadki muszą zmieścić się w progach.

    uv run pytest -m perf -q          # ok. 1-2 minuty, 2 wątki solvera jak u jury

Progi to wynik i czas, które obecna wersja osiąga z zapasem na zwykłym laptopie (limity
jury: 20 s albo 60 s). Test nie mierzy mikrosekund: ma zapalić się wtedy, gdy zmiana
w modelu albo strategii zepsuje przypadek, który wcześniej wychodził. Na przykład bez
drabiny przerw (search.break_ladder) L5_01 nie dochodzi do 14 przerw w 60 s na 2 wątkach,
a bez naprawy przez wybór kolejek (search.round_repair) K23_02 kończy z ok. 30 zmianami zamiast 13.
Domyślne `uv run pytest` pomija te testy (znacznik `perf`), żeby zwykły przebieg był szybki.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from terminarz.solver import solve

TESTS = Path(__file__).resolve().parent.parent / "pakiet" / "tests"
pytestmark = pytest.mark.perf

# test: (budżet programu [s], próg czasu do końca [s], pole kary, największa dopuszczalna wartość)
QUALITY = {
    "L5_01": (54, 40, "breaks", 14),    # minimum 14 przerw; drabina znajduje je w kilka sekund
    "L5_02": (54, 45, "breaks", 16),    # 14 jest niemożliwe (dowód natychmiast), minimum to 16
    "K23_01": (16.5, 19, "changes", 21),  # minimum 21 zmian, udowodnione
    "K23_02": (16.5, 19, "changes", 13),  # 25 drużyn z pauzami: naprawa daje 10-11, cel jury to 13
    "K3_01": (16.5, 19, "breaks", 26),    # cel jury w limicie 20 s
    "K3_02": (16.5, 19, "breaks", 166),   # 24 drużyny, 2 rundy
}
# test: próg czasu [s] na pełną odpowiedź (terminarz albo dowód sprzeczności z nieredukowalnym konfliktem)
ANSWER = {"base_01": 3, "base_05": 3, "L1_01": 10, "L1_02": 25, "L2_02": 25, "K4_02": 12}


def load(test: str) -> dict:
    kind = test.rsplit("_", 1)[0]
    return json.loads((TESTS / kind / f"{test}.input.json").read_text(encoding="utf-8"))


def timed(test: str, budget: float | None) -> tuple[dict, float]:
    t0 = time.monotonic()
    result = solve(load(test), lambda r: None, time_limit=budget, workers=2)
    return result, time.monotonic() - t0


@pytest.mark.parametrize("test", sorted(QUALITY))
def test_quality_within_budget(test):
    budget, seconds, field, worst = QUALITY[test]
    result, elapsed = timed(test, budget)
    assert result["status"] == "FEASIBLE"
    assert result["penalties"][field] <= worst, f"{test}: {field} = {result['penalties'][field]}, próg {worst}"
    assert elapsed <= seconds, f"{test}: {elapsed:.1f} s, próg {seconds} s"


@pytest.mark.parametrize("test", sorted(ANSWER))
def test_answer_time(test):
    expected = json.loads((TESTS / test.rsplit("_", 1)[0] / f"{test}.expected.json").read_text(encoding="utf-8"))
    result, elapsed = timed(test, None)
    assert result["status"] == expected["status"]
    if result["status"] == "INFEASIBLE_PROVEN":
        assert sorted(result["conflict"]) in [sorted(c) for c in expected["minimal_conflicts"]]
    assert elapsed <= ANSWER[test], f"{test}: {elapsed:.1f} s, próg {ANSWER[test]} s"


def test_big_league_conflict_fits_the_short_limit():
    """Liga 24 drużyn, 2 rundy, 97 warunków, bez rozwiązania: konflikt ma być gotowy w budżecie
    16,5 s (limit jury 20 s). Bez rdzenia sprzeczności (solver._conflict_core) po tym czasie
    zostawało 45 warunków zamiast 12."""
    path = Path(__file__).resolve().parent / "data" / "konflikt_24_druzyny.input.json"
    t0 = time.monotonic()
    result = solve(json.loads(path.read_text(encoding="utf-8")), lambda r: None, time_limit=16.5, workers=2)
    elapsed = time.monotonic() - t0
    assert result["status"] == "INFEASIBLE_PROVEN" and len(result["conflict"]) <= 14
    assert elapsed <= 15, f"{elapsed:.1f} s, próg 15 s"
