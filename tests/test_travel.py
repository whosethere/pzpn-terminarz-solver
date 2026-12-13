"""Rozszerzenie X1 (spoza katalogu jury): wyjazdy w kolejkach w środku tygodnia.

    uv run pytest tests/test_travel.py -q
"""
from __future__ import annotations

import json
from pathlib import Path

from terminarz import travel
from terminarz.check import check_schedule
from terminarz.instance import parse_instance
from terminarz.solver import solve

ROOT = Path(__file__).resolve().parent.parent

# Osiem drużyn na linii wschód-zachód co ok. 70 km: daleki wyjazd to mecz drużyn z przeciwnych końców.
TEAMS = [f"T{k}" for k in range(8)]
LINE = {t: [52.0, 14.0 + k] for k, t in enumerate(TEAMS)}


def league(**extra) -> dict:
    return {"teams": TEAMS, "travel": {"locations": LINE, "midweek_rounds": [2, 5], **extra}}


def run(data: dict, *rules: str) -> tuple[dict, list[tuple[int, str, str]]]:
    result = solve(data, lambda r: None, time_limit=10, workers=2, rules=rules)
    return result, [(m["round"], m["home"], m["away"]) for m in result.get("matches", [])]


def test_distances_are_symmetric_and_realistic():
    warsaw, poznan = (52.23, 21.01), (52.41, 16.93)
    assert 270 <= travel.haversine_km(warsaw, poznan) <= 290  # w linii prostej ok. 279 km
    info = travel.parse(parse_instance(league()))
    assert info.km["T0", "T7"] == info.km["T7", "T0"] > info.km["T0", "T1"] > 0
    assert info.midweek == (2, 5) and info.max_km is None


def test_rule_is_off_unless_requested():
    result, _ = run(league())
    assert "midweek_km" not in result["penalties"]


def test_midweek_kilometres_are_minimised():
    data = league()
    info = travel.parse(parse_instance(data))
    plain, m_plain = run(data, "K5")
    tuned, m_tuned = run(data, "K5", "X1")
    assert not check_schedule(parse_instance(data), m_tuned)
    assert tuned["penalties"]["breaks"] == plain["penalties"]["breaks"]  # przerwy mają pierwszeństwo
    assert tuned["penalties"]["midweek_km"] == travel.midweek_km(info, m_tuned)
    assert tuned["penalties"]["midweek_km"] <= travel.midweek_km(info, m_plain)
    # dwie kolejki po cztery mecze; najkrótsze możliwe to mecze sąsiadów (ok. 68 km każdy)
    neighbour = info.km["T0", "T1"]
    assert tuned["penalties"]["midweek_km"] <= 2 * 4 * 3 * neighbour


def test_hard_limit_keeps_long_trips_out_of_midweek_rounds():
    data = league(max_midweek_km=150)
    info = travel.parse(parse_instance(data))
    result, matches = run(data, "X1")
    assert result["status"] == "FEASIBLE"
    assert travel.midweek_trips(info, matches)[0][3] <= 150


def test_impossible_limit_is_reported_with_the_rule_code():
    result, _ = run(league(max_midweek_km=10), "X1")  # najbliższy rywal jest o ok. 68 km
    assert result["status"] == "INFEASIBLE_PROVEN" and "X1" in result["conflict"]


def test_incomplete_data_switch_the_rule_off_with_a_note():
    data = league()
    del data["travel"]["locations"]["T3"]
    inst = parse_instance(data, ("X1",))
    assert travel.parse(inst) is None and "T3" in inst.notes[0]
    result, _ = run(data, "X1")
    assert result["status"] == "FEASIBLE" and "midweek_km" not in result["penalties"]


def test_explicit_distance_table_is_accepted():
    table = {a: {b: 100 + 10 * abs(i - j) for j, b in enumerate(TEAMS) if j > i} for i, a in enumerate(TEAMS)}
    data = {"teams": TEAMS, "travel": {"distances": table, "midweek_rounds": [1]}}
    info = travel.parse(parse_instance(data))
    assert info.km["T7", "T0"] == info.km["T0", "T7"] == 170


def test_example_league_is_valid_input():
    data = json.loads((ROOT / "examples" / "liga18_podroze.json").read_text(encoding="utf-8"))
    inst = parse_instance(data, ("X1",))
    info = travel.parse(inst)
    assert inst.n == 18 and inst.num_rounds == 34 and info is not None and not inst.notes
