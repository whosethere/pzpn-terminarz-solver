"""Reguły katalogu, które nie mają testów jury: K9-K12, L6, K21, K22, K24-K30.

Dane budujemy z jawnych testów jury (małe ligi), dopisując pola opisane w karcie.
Każdy wynik sprawdza niezależny sprawdzacz z modułu `terminarz.check` (nie solver).

    uv run pytest tests/test_catalogue.py -q
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from terminarz import officials
from terminarz.check import check_schedule, soft_report
from terminarz.instance import parse_instance
from terminarz.solver import solve

TESTS = Path(__file__).resolve().parent.parent / "pakiet" / "tests"


def load(test: str) -> tuple[dict, list[dict]]:
    """Dane jawnego testu i terminarz wzorcowy jury (lista meczów w formacie wyniku)."""
    kind = test.rsplit("_", 1)[0]
    data = json.loads((TESTS / kind / f"{test}.input.json").read_text(encoding="utf-8"))
    expected = json.loads((TESTS / kind / f"{test}.expected.json").read_text(encoding="utf-8"))
    return data, expected.get("reference_solution") or []


def run(data: dict, *rules: str, seconds: float = 8.0) -> tuple[dict, list[tuple[int, str, str]]]:
    result = solve(data, lambda r: None, time_limit=seconds, workers=2, rules=rules)
    matches = [(m["round"], m["home"], m["away"]) for m in result.get("matches", [])]
    return result, matches


def assert_valid(data: dict, matches, *rules: str) -> None:
    inst = parse_instance(data, rules)
    violations = check_schedule(inst, matches, mirror=not inst.in_season)
    assert not violations, [str(v) for v in violations[:5]]


def soft(data: dict, matches, *rules: str) -> dict[str, list[str]]:
    return soft_report(parse_instance(data, rules), matches)


# ---------------------------------------------------------------- jakość: K9-K12, L6
def test_k9_no_breaks_between_legs_costs_breaks():
    data, _ = load("K1_01")  # 8 drużyn, 2 rundy
    plain, m_plain = run(data, "K5")
    strict, m_strict = run(data, "K9")
    assert_valid(data, m_strict)
    assert soft(data, m_strict, "K9")["K9"] == []
    assert soft(data, m_plain, "K9")["K9"], "bez K9 minimum przerw wymaga przerw na styku rund"
    assert strict["penalties"]["breaks"] > plain["penalties"]["breaks"]


def test_k9_gives_way_to_fewest_breaks_when_both_are_scored():
    data, _ = load("K1_01")
    both, _ = run(data, "K5", "K9")
    plain, _ = run(data, "K5")
    assert both["penalties"]["breaks"] == plain["penalties"]["breaks"]


def test_k10_at_most_one_top_match_per_round():
    data, _ = load("base_01")
    t = data["teams"]
    data["top_matches"] = [[t[0], t[1]], [t[2], t[3]], [t[0], t[2]], [t[1], t[3]], [t[4], t[5]]]
    result, matches = run(data, "K10", "K5")
    assert_valid(data, matches)
    assert soft(data, matches, "K10")["K10"] == []


def wishes(teams: list[str], rounds: int, count: int) -> list[dict]:
    return [{"id": f"W{k}", "team": teams[k % len(teams)], "round": 1 + (k * 3) % rounds, "at_home": k % 3 != 0}
            for k in range(count)]


def test_k11_wishes_are_maximised_and_reported():
    data, _ = load("base_01")
    data["home_wishes"] = wishes(data["teams"], 7, 16)
    result, matches = run(data, "K11")
    assert_valid(data, matches)
    unmet = soft(data, matches, "K11")["K11"]
    assert len(result["penalties"]["unmet_wishes"]) == len(unmet)
    without, m0 = run(data)  # bez K11 solver życzeń nie widzi
    assert len(unmet) <= len(soft(data, m0, "K11")["K11"])


def test_l6_breaks_first_then_wishes():
    data, _ = load("base_01")
    data["home_wishes"] = wishes(data["teams"], 7, 16)
    league, m_league = run(data, "L6")
    only_breaks, _ = run(data, "K5")
    only_wishes, m_wishes = run(data, "K11")
    assert league["penalties"]["breaks"] == only_breaks["penalties"]["breaks"]
    assert len(league["penalties"]["unmet_wishes"]) >= len(only_wishes["penalties"]["unmet_wishes"])


def test_k12_promoted_team_starts_at_home_against_bottom_half():
    data, _ = load("base_01")
    t = data["teams"]
    data["promoted"] = [t[7]]
    data["previous_standings"] = {name: place for place, name in enumerate(t[:7], start=1)}
    result, matches = run(data, "K12")
    assert_valid(data, matches)
    assert soft(data, matches, "K12")["K12"] == []
    first = next(m for m in matches if m[0] == 1 and t[7] in m[1:])
    assert first[1] == t[7] and first[2] in t[4:7]  # miejsca 5-7 z 7 to dolna połowa


def test_malformed_optional_fields_only_switch_their_rule_off():
    data, _ = load("base_01")
    data.update(home_wishes="soon", promoted=["Nobody FC"], previous_standings=[1, 2, 3])
    inst = parse_instance(data, ("K11", "K12"))
    assert len(inst.notes) == 2 and not inst.wishes and not inst.promoted
    result, matches = run(data, "K11", "K12")
    assert result["status"] == "FEASIBLE"


# ---------------------------------------------------------------- sprzeczność: K21
def test_k21_repair_removes_fewest_conditions():
    data, _ = load("base_05")  # test bez rozwiązania
    result, _ = run(data, "K21")
    assert result["status"] == "INFEASIBLE_PROVEN"
    repair = result["repair"]
    assert repair["minimal"] and len(repair["remove"]) == 1
    assert set(repair["remove"]) <= set(result["conflict"]), "usunięty warunek musi rozbijać konflikt"
    kept = {k: [c for c in v if c["id"] not in repair["remove"]] if k in ("tv_picks", "security_pairs") else v
            for k, v in data.items()}
    assert_valid(kept, [(m["round"], m["home"], m["away"]) for m in repair["matches"]])


# ---------------------------------------------------------------- warianty: K30
@pytest.mark.parametrize("test", ["base_01", "K1_01"])
def test_k30_three_variants_differ_in_ten_percent(test):
    data, _ = load(test)
    result, matches = run(data, "K30")
    variants = [{(m["round"], m["home"], m["away"]) for m in v} for v in result["variants"]]
    assert len(variants) == 3 and variants[0] == set(matches)
    need = math.ceil(0.1 * len(matches))
    for i in range(3):
        assert_valid(data, sorted(variants[i]))
        for j in range(i + 1, 3):
            assert len(variants[i] - variants[j]) >= need


# ---------------------------------------------------------------- dodatki: K27-K29
def test_k29_kickoffs_and_k27_k28_referees():
    data, _ = load("base_01")
    t = data["teams"]
    data.update(
        allowed_times=["12:30", "15:00", "17:30", "20:00"],
        latest_kickoff={name: {"1": "13:00", "2": "13:00", "3": "16:00"} for name in t[:5]},
        referees=[{"id": f"S{k}", "city": f"Miasto{k % 3}", "unavailable_rounds": [k % 7 + 1]} for k in range(6)],
        team_cities={name: f"Miasto{k % 4}" for k, name in enumerate(t)},
    )
    result, matches = run(data, "K27", "K28", "K29")
    assert_valid(data, matches)
    inst = parse_instance(data, ("K27", "K28", "K29"))
    kickoffs = {(m["round"], m["home"], m["away"]): m["kickoff"] for m in result["matches"]}
    referees = {(m["round"], m["home"], m["away"]): m["referee"] for m in result["matches"]}
    assert officials.check_kickoffs(inst, matches, kickoffs) == []
    assert officials.check_referees(inst, matches, referees)["K27"] == []
    # pięć drużyn z limitem 13:00 w 1. kolejce: tylko dwie mogą wtedy grać u siebie (2 mecze o 12:30)
    assert sum(1 for r, h, _ in matches if r == 1 and h in t[:5]) <= 2


# ---------------------------------------------------------------- zmiany w sezonie: K22, K24-K26
def season(test: str, played: int, **extra) -> tuple[dict, list[dict]]:
    data, reference = load(test)
    return dict(data, mode="in_season", previous_schedule=reference, played_rounds=played, **extra), reference


def assert_played_kept(reference: list[dict], matches, played: int) -> None:
    before = {(m["round"], m["home"], m["away"]) for m in reference if m["round"] <= played}
    assert before <= set(matches)


def test_k22_new_tv_pick_in_two_leg_season_may_leave_the_mirror():
    data, reference = season("K1_01", 4)
    moved = next(m for m in reference if m["round"] == 12)
    data["new_tv_picks"] = [{"id": "NTV", "round": 10, "teams": [moved["home"], moved["away"]]}]
    result, matches = run(data, "K22")
    assert result["status"] == "FEASIBLE"
    assert_valid(data, matches, "K22")
    assert_played_kept(reference, matches, 4)
    assert any(r == 10 and {h, a} == {moved["home"], moved["away"]} for r, h, a in matches)
    assert 0 < result["penalties"]["changes"] <= 12


def test_k24_withdrawal_keeps_everything_else():
    data, reference = season("K1_01", 4, allow_byes=True)
    gone = data["teams"][0]
    data["withdrawn"] = gone
    result, matches = run(data, "K24")
    assert result["status"] == "FEASIBLE"
    assert_valid(data, matches, "K24")
    assert_played_kept(reference, matches, 4)
    assert result["penalties"]["changes"] == 0
    assert not any(r > 4 and gone in (h, a) for r, h, a in matches)


def test_k25_withdrawal_in_odd_league_shortens_the_season():
    data, reference = season("K4_01", 3)  # 9 drużyn, 9 kolejek; po wycofaniu zostaje 8 drużyn
    gone = data["teams"][6]
    data["withdrawn"] = [gone]
    kept, m_kept = run(data, "K24")
    short, m_short = run(data, "K25")
    for matches, rule in ((m_kept, "K24"), (m_short, "K25")):
        assert_valid(data, matches, rule)
        assert_played_kept(reference, matches, 3)
    # Ile meczów z pozostałymi drużynami ma jeszcze przed sobą najbardziej zaległa drużyna?
    played = {t: sum(1 for m in reference if m["round"] <= 3 and t in (m["home"], m["away"])
                     and gone not in (m["home"], m["away"])) for t in data["teams"] if t != gone}
    earliest_end = 3 + max(7 - done for done in played.values())
    assert earliest_end == 8
    assert max(r for r, _, _ in m_kept) == 9 and kept["penalties"]["changes"] == 0
    assert max(r for r, _, _ in m_short) == earliest_end  # krócej się nie da, więc to minimum
    assert short["penalties"]["changes"] > 0  # skrócenie sezonu kosztuje zmiany


def test_k26_swap_rounds_reports_conflicts_or_returns_schedule():
    data, reference = season("base_01", 2)
    broken, _ = run(dict(data, change={"type": "swap_rounds", "rounds": [5, 6]}), "K26")
    assert broken["status"] == "INFEASIBLE_PROVEN" and broken["conflict"] and "round" in broken["reason"]
    played, _ = run(dict(data, change={"type": "swap_rounds", "rounds": [1, 6]}), "K26")
    assert played["status"] == "INFEASIBLE_PROVEN" and "K23" in played["conflict"]
    # zamiana, która nie rusza wyborów telewizji: bez warunków i z długą dozwoloną serią
    free = {k: v for k, v in data.items() if k not in ("tv_picks", "security_pairs")}
    free["max_streak"] = 7
    ok, matches = run(dict(free, change={"type": "swap_rounds", "rounds": [5, 6]}), "K26")
    assert ok["status"] == "FEASIBLE" and ok["penalties"]["changes"] == 8
    assert_valid(free, matches, "K26")


def test_k26_move_match_changes_as_little_as_possible():
    data, reference = season("base_01", 2)
    moved = next(m for m in reference if m["round"] == 6)
    data["change"] = {"type": "move_match", "teams": [moved["home"], moved["away"]], "round": 4}
    result, matches = run(data, "K26")
    assert result["status"] == "FEASIBLE"
    assert_valid({k: v for k, v in data.items() if k != "change"}, matches)
    assert any(r == 4 and {h, a} == {moved["home"], moved["away"]} for r, h, a in matches)
    assert_played_kept(reference, matches, 2)
    assert 2 <= result["penalties"]["changes"] <= 10


def test_bonus_challenge_lech_withdraws_with_eight_changes():
    """Dobrowolne wyzwanie organizatorów z 12 grudnia: Lech wycofuje się po 10. kolejce, do tego
    zamknięty stadion i nowy wybór telewizji. Organizatorzy podali, że wystarczy 11 zmian;
    minimum to 8 (potwierdzone osobnym modelem zapisanym z reguł ich sprawdzarki).

    Błąd, który ten test wykryłby: naprawa po wycofaniu drużyny, która liczy odwołane mecze jako
    zmiany albo rusza rozegrane kolejki.
    """
    path = Path(__file__).resolve().parent.parent / "examples" / "wyzwanie_lech" / "bonus.input.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    result = solve(data, lambda r: None, time_limit=12, workers=2)
    assert result["status"] == "FEASIBLE" and len(result["matches"]) == 285
    got = {(m["round"], m["home"], m["away"]) for m in result["matches"]}
    old = {(m["round"], m["home"], m["away"]) for m in data["previous_schedule"]}
    assert {m for m in old if m[0] <= 10} <= got, "rozegrane kolejki bez zmian"
    assert not any("Lech" in m[1:] for m in got if m[0] > 10), "przyszłe mecze Lecha odwołane"
    kept = {m for m in old if m[0] <= 10 or "Lech" not in m[1:]}
    assert len(kept - got) == 8 == result["penalties"]["changes"]
