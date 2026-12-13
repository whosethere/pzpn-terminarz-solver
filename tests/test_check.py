"""Testy modułu `terminarz.check`.

1. Każda reguła osobno: mały terminarz, który narusza dokładnie ją.
2. Zgodność z walidatorem jury na testach jawnych: rozwiązania wzorcowe są czyste, a po
   losowym zepsuciu oba programy zgłaszają te same warunki.
3. Reguły miękkie K6-K10: te same komunikaty co walidator jury.
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pakiet"
sys.path.insert(0, str(PACKAGE))

from validator.catalog import RULE_CODES as JURY_RULE_CODES  # noqa: E402
from validator.checks import SOFT_CHECKS, Schedule, hard_violations  # noqa: E402
from validator.instance import parse_instance as jury_parse  # noqa: E402

from terminarz.check import (HARD_RULES, SOFT_RULES, Violation, check_schedule,  # noqa: E402
                             conflict_ids, soft_report)
from terminarz.instance import parse_instance  # noqa: E402

SEED = 20261212
TEAMS = ["A", "B", "C", "D", "E", "F", "G", "H"]


# ================================================================ pomocnicze
def round_robin(teams, legs=1):
    """Terminarz metodą kołową; bez żadnych dodatkowych warunków jest poprawny (serie najwyżej 2)."""
    ring = list(teams) + ([None] if len(teams) % 2 else [])
    n = len(ring)
    out = []
    for r in range(1, n):
        for i in range(n // 2):
            a, b = ring[i], ring[n - 1 - i]
            if a is None or b is None:
                continue  # pauza
            if (r % 2) if i == 0 else (i % 2):
                a, b = b, a
            out.append((r, a, b))
        ring = [ring[0], ring[-1]] + ring[1:-1]
    if legs == 2:
        out += [(r + n - 1, a, h) for r, h, a in out]
    return out


def league(n=6, legs=1, **extra):
    """(dane, terminarz) małej ligi; `extra` to dodatkowe pola pliku wejściowego."""
    teams = TEAMS[:n]
    inst = parse_instance({"teams": teams, "legs": legs, "allow_byes": n % 2 == 1, **extra})
    return inst, round_robin(teams, legs)


def found(violations):
    """Zgłoszone pary (kod, id) bez powtórzeń, w kolejności raportu."""
    return list(dict.fromkeys((v.code, v.id) for v in violations))


def side(sched, team, r):
    """'H', 'A' albo None (pauza) policzone wprost z listy meczów."""
    for rr, h, a in sched:
        if rr == r and team in (h, a):
            return "H" if team == h else "A"
    return None


def swap_rounds(sched, r1, r2):
    """Zamienia miejscami dwie całe kolejki."""
    to = {r1: r2, r2: r1}
    return [(to.get(r, r), h, a) for r, h, a in sched]


# ================================================================ 1. reguły po kolei
@pytest.mark.parametrize("n", [4, 5, 6, 7, 8])
@pytest.mark.parametrize("legs", [1, 2])
def test_clean_schedule_reports_nothing(n, legs):
    inst, sched = league(n, legs)
    assert check_schedule(inst, sched) == []
    assert check_schedule(inst, iter(sched), mirror=False, active_ids=[]) == []


def test_h2_team_plays_twice_and_is_missing():
    inst, sched = league(6, max_streak=99)
    r, h, a = sched[0]
    sched[0] = (r + 1, h, a)  # mecz 1. kolejki przeniesiony do 2.: para gra tam dwa razy, a w 1. wcale
    out = check_schedule(inst, sched)
    assert found(out) == [("H2", None)]
    assert Counter(v.round for v in out) == {1: 2, 2: 2}
    assert {v.teams for v in out} == {(h,), (a,)}
    assert str(out[0]).startswith("H2: ")


def test_h2_with_byes_one_idle_team_per_round():
    inst, sched = league(5, max_streak=99)
    r, h, a = next(m for m in sched if m[0] == 1)
    moved = [(2, h, a) if m == (r, h, a) else m for m in sched]
    out = check_schedule(inst, moved)
    assert found(out) == [("H2", None)]
    assert any("3 teams pause in round 1" in v.message for v in out)
    assert any(f"{h} has 2 byes in leg 1" in v.message for v in out)


def test_h2_one_bye_per_leg():
    inst, sched = league(5, 2, max_streak=99)
    first, second = (next(t for t in TEAMS[:5] if side(sched, t, r) is None) for r in (1, 2))
    # 1. kolejka zamieniona z 7. (rewanżem 2. kolejki): pauzujący z 2. kolejki pauzuje jesienią dwa razy
    moved = swap_rounds(sched, 1, 7)
    out = check_schedule(inst, moved)
    assert found(out) == [("H2", None), ("MIRROR", None)]
    assert sorted(v.message.split(";")[0] for v in out if v.code == "H2") == sorted([
        f"{second} has 2 byes in leg 1 (rounds 1, 2)", f"{first} has 0 byes in leg 1",
        f"{second} has 0 byes in leg 2", f"{first} has 2 byes in leg 2 (rounds 6, 7)"])
    # bez lustra walidator jury liczy mecze i pauzy w całym sezonie, więc taki terminarz jest poprawny
    assert check_schedule(inst, moved, mirror=False) == []
    r, h, a = moved[0]
    out = check_schedule(inst, moved[1:], mirror=False)
    assert found(out) == [("H2", None), ("H3", None)]
    assert {v.teams for v in out if "has 3 byes in the season" in v.message} == {(h,), (a,)}


def test_h2_malformed_matches_are_reported_not_raised():
    inst, sched = league(4)
    bad = sched + [(1, "A", "Nobody"), (0, "A", "B"), (99, "A", "B"), (2, "C", "C"), ("x", "A", "B")]
    out = check_schedule(inst, bad)
    assert found(out) == [("H2", None)]
    assert len(out) == 5
    assert out[0].teams == ("A",) and "unknown team 'Nobody'" in out[0].message
    assert "plays itself" in out[3].message and out[3].round == 2
    assert soft_report(inst, bad) == soft_report(inst, sched)


def test_h3_one_leg_pair_repeated_and_missing():
    inst, sched = league(6, max_streak=99)
    first = [(h, a) for r, h, a in sched if r == 1]
    last = [(h, a) for r, h, a in sched if r == 5]
    repeated = [m for m in sched if m[0] != 5] + [(5, h, a) for h, a in first]
    out = check_schedule(inst, repeated)
    assert found(out) == [("H3", None)]
    assert len(out) == 6
    assert {frozenset(v.teams) for v in out if "never played" in v.message} == {frozenset(p) for p in last}
    assert {v.round for v in out if "played 2 times" in v.message} == {1}


def test_h3_two_legs_same_host_twice():
    inst, sched = league(6, 2, max_streak=99)
    r, h, a = next(m for m in sched if m[0] == 6)
    flipped = [(r, a, h) if m == (r, h, a) else m for m in sched]  # rewanż u tego samego gospodarza
    out = check_schedule(inst, flipped, mirror=False)
    assert [(v.code, v.teams, v.round) for v in out] == sorted(
        [("H3", (a, h), 1), ("H3", (h, a), None)], key=lambda x: x[1])  # jeden mecz dwa razy, drugiego brak
    assert f"{a}-{h} ({a} at home) is played 2 times (rounds 1, 6)" in [v.message for v in out]
    assert found(check_schedule(inst, flipped)) == [("H3", None), ("MIRROR", None)]


def test_mirror_spring_in_other_order():
    inst, sched = league(6, 2, max_streak=99)
    swapped = swap_rounds(sched, 7, 9)
    out = check_schedule(inst, swapped)
    assert found(out) == [("MIRROR", None)]
    assert {v.round for v in out} == {7, 9}
    assert check_schedule(inst, swapped, mirror=False) == []


def test_h4_tv_pick_round_and_host():
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, tv_picks=[
        {"id": "TV1", "round": 2, "teams": [h, a]},              # ta para gra w 1. kolejce
        {"id": "TV2", "round": 1, "teams": [h, a], "home": a},   # dobra kolejka, zły gospodarz
        {"id": "TV3", "round": 1, "teams": [a, h], "home": h},   # spełniony
        {"id": "TV4", "round": 1, "teams": [a, h]},              # spełniony, gospodarz dowolny
    ])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round) for v in out] == [("H4", "TV1", 2), ("H4", "TV2", 1)]
    assert out[0].teams == (h, a)
    assert str(out[1]) == f"H4 [TV2]: {h}-{a} in round 1 is hosted by {h}, required host {a}"


def test_h5_security_pair_both_at_home():
    _, sched = league(6)
    hosts = [h for r, h, a in sched if r == 1]
    inst, _ = league(6, security_pairs=[{"id": "B1", "teams": hosts[:2]}])
    out = check_schedule(inst, sched)
    assert found(out) == [("H5", "B1")]
    both = [r for r in range(1, 6) if side(sched, hosts[0], r) == side(sched, hosts[1], r) == "H"]
    assert [v.round for v in out] == both and both[0] == 1


def test_h6_streak_limit():
    inst, sched = league(6, max_streak=1)
    out = check_schedule(inst, sched)
    assert found(out) == [("H6", None)]
    v = out[0]
    assert side(sched, v.teams[0], v.round) == side(sched, v.teams[0], v.round + 1)
    assert "2 " in v.message and "in a row" in v.message and "limit 1" in v.message
    assert check_schedule(league(6, max_streak=2)[0], sched) == []


def test_h6_bye_breaks_the_streak_and_both_venues_count():
    inst, _ = league(5, max_streak=2)

    def h6(matches):
        return [(v.teams, v.round) for v in check_schedule(inst, matches) if v.code == "H6"]

    assert h6([(1, "A", "B"), (2, "A", "C"), (3, "A", "D")]) == [(("A",), 1)]
    assert h6([(1, "A", "B"), (2, "A", "C"), (4, "A", "D"), (5, "A", "E")]) == []  # pauza w 3. kolejce
    assert h6([(2, "B", "A"), (3, "C", "A"), (4, "D", "A")]) == [(("A",), 2)]      # seria wyjazdowa


def test_k13_home_forbidden():
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, home_forbidden=[{"id": "Z1", "team": h, "rounds": [1]},
                                        {"id": "Z2", "team": a, "rounds": [1]}])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round, v.teams) for v in out] == [("K13", "Z1", 1, (h,))]


def test_k14_home_required():
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, home_required=[{"id": "D1", "team": a, "rounds": [1]},
                                       {"id": "D2", "team": h, "rounds": [1]}])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round, v.teams) for v in out] == [("K14", "D1", 1, (a,))]


def test_k14_bye_is_not_a_home_match():
    _, sched = league(5)
    idle = next(t for t in TEAMS[:5] if side(sched, t, 1) is None)
    inst, _ = league(5, home_required=[{"id": "D1", "team": idle, "rounds": [1]}],
                     home_forbidden=[{"id": "Z1", "team": idle, "rounds": [1]}])
    assert found(check_schedule(inst, sched)) == [("K14", "D1")]


def test_k15_forbidden_match():
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, forbidden_match=[{"id": "F1", "teams": [a, h], "rounds": [1, 2]}])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round) for v in out] == [("K15", "F1", 1)]


def test_k16_separated_matches():
    _, sched = league(6)
    (_, h1, a1), (_, h2, a2) = sched[0], next(m for m in sched if m[0] == 2)
    pairs = [[a1, h1], [h2, a2]]
    inst, _ = league(6, separated_matches=[{"id": "R1", "matches": pairs, "min_gap": 2},
                                           {"id": "R2", "matches": pairs, "min_gap": 1}])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round) for v in out] == [("K16", "R1", 1)]
    assert "1 rounds apart; min_gap 2" in out[0].message


def test_k16_counts_both_legs():
    _, sched = league(6, 2)
    (_, h1, a1), (_, h2, a2) = sched[0], next(m for m in sched if m[0] == 5)
    # mecze w kolejkach 1 i 6 oraz 5 i 10: odstęp 1 jest między wiosennym meczem pierwszej pary (6) a jesiennym drugiej (5)
    inst, _ = league(6, 2, separated_matches=[{"id": "R1", "matches": [[h1, a1], [h2, a2]], "min_gap": 2}])
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round) for v in out] == [("K16", "R1", 5)]


def test_k17_security_group():
    _, sched = league(6)
    hosts = [h for r, h, a in sched if r == 1]
    inst, _ = league(6, security_groups=[{"id": "G1", "teams": hosts, "max_home": 2},
                                         {"id": "G2", "teams": hosts, "max_home": 3}])
    out = check_schedule(inst, sched)
    assert found(out) == [("K17", "G1")]
    assert out[0].round == 1 and out[0].teams == tuple(hosts)


def _in_season(sched, previous, played):
    prev = [{"round": r, "home": h, "away": a} for r, h, a in previous]
    return league(6, mode="in_season", played_rounds=played, previous_schedule=prev)[0]


def test_played_rounds_must_stay():
    _, sched = league(6)
    r, h, a = sched[0]
    inst = _in_season(sched, [(r, a, h)] + sched[1:], played=2)  # w rozegranej kolejce był inny gospodarz
    out = check_schedule(inst, sched)
    assert [(v.code, v.id, v.round, v.teams) for v in out] == [("PLAYED", None, 1, (a, h))]
    assert check_schedule(_in_season(sched, [(r, a, h)] + sched[1:], played=0), sched) == []
    assert check_schedule(_in_season(sched, swap_rounds(sched, 4, 5), played=3), sched) == []
    assert found(check_schedule(_in_season(sched, swap_rounds(sched, 3, 5), played=3), sched)) == [("PLAYED", None)]


def test_active_ids_limit_data_conditions_only():
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, max_streak=1,
                     tv_picks=[{"id": "TV1", "round": 2, "teams": [h, a]}],
                     home_forbidden=[{"id": "Z1", "team": h, "rounds": [1]}])
    assert found(check_schedule(inst, sched)) == [("H4", "TV1"), ("H6", None), ("K13", "Z1")]
    assert found(check_schedule(inst, sched, active_ids=["Z1"])) == [("H6", None), ("K13", "Z1")]
    assert found(check_schedule(inst, sched, active_ids=[])) == [("H6", None)]


def test_conflict_ids_order_and_duplicates():
    def v(code, ident=None):
        return Violation(code, ident, None, (), "x")

    assert conflict_ids([v("H2"), v("H5", "B1"), v("H6"), v("H4", "TV1"), v("H5", "B1"), v("H2")]) == \
        ["B1", "TV1", "H2", "H6"]
    assert conflict_ids(iter([])) == []
    _, sched = league(6)
    r, h, a = sched[0]
    inst, _ = league(6, max_streak=1, home_forbidden=[{"id": "Z1", "team": h, "rounds": [1]}])
    assert conflict_ids(check_schedule(inst, sched)) == ["Z1", "H6"]
    # w polu `conflict` wolno podać tylko identyfikatory testu i kody z karty (inaczej walidator daje 0)
    assert conflict_ids([v("PLAYED"), v("MIRROR")]) == ["K23", "MIRROR"]
    assert set(conflict_ids(v(code) for code in HARD_RULES)) <= JURY_RULE_CODES


def test_rule_tables_are_complete():
    assert list(HARD_RULES) == ["H2", "H3", "MIRROR", "H4", "H5", "H6", "K13", "K14", "K15", "K16", "K17", "PLAYED"]
    assert list(SOFT_RULES) == ["K6", "K7", "K8", "K9", "K10", "K11", "K12"]


# ---------------------------------------------------------------- reguły miękkie na ręcznym terminarzu
# Miejsca gry:  A: H H A   B: A A H   C: H A A   D: A H H
SMALL = [(1, "A", "B"), (1, "C", "D"), (2, "A", "C"), (2, "D", "B"), (3, "D", "A"), (3, "B", "C")]


def small(legs=1, **extra):
    inst = parse_instance({"teams": ["A", "B", "C", "D"], "legs": legs, **extra})
    return inst, SMALL + ([(r + 3, a, h) for r, h, a in SMALL] if legs == 2 else [])


def test_soft_keys_follow_the_data():
    inst, sched = small()
    assert check_schedule(inst, sched) == []
    assert list(soft_report(inst, sched)) == ["K6", "K8"]
    inst, sched = small(2, max_breaks_per_team=9, top_matches=[["A", "B"]],
                        home_wishes=[{"id": "W1", "team": "A", "round": 1}],
                        promoted=["A"], previous_standings={"B": 1, "C": 2, "D": 3})
    assert list(soft_report(inst, sched)) == ["K6", "K7", "K8", "K9", "K10", "K11", "K12"]


def test_soft_k6_first_and_last_break():
    report = soft_report(*small())
    assert report["K6"] == ["A has a break between rounds 1 and 2", "B has a break between rounds 1 and 2",
                            "C has a break between rounds 2 and 3", "D has a break between rounds 2 and 3"]
    inst, sched = small()
    assert soft_report(inst, [m for m in sched if m[0] == 3])["K6"] == []  # dwie kolejki bez meczu to nie przerwa
    inst, sched = league(4, 2)
    assert all("rounds 1 and 2" in m or "rounds 5 and 6" in m for m in soft_report(inst, sched)["K6"])


def test_soft_k7_breaks_per_team():
    assert soft_report(*small(max_breaks_per_team=1))["K7"] == []
    assert soft_report(*small(max_breaks_per_team=0))["K7"] == [f"{t} has 1 breaks; limit 0" for t in "ABCD"]


def test_soft_k8_balance_in_halves():
    # L = 3: pierwsza połowa to kolejka 1, druga to kolejki 2-3
    assert soft_report(*small())["K8"] == [
        "C has 0 home and 2 away matches in the second half of leg 1 (rounds 2-3)",
        "D has 2 home and 0 away matches in the second half of leg 1 (rounds 2-3)"]
    assert len(soft_report(*small(2))["K8"]) == 4


def test_soft_k9_break_between_legs():
    # A kończy jesień na wyjeździe i zaczyna wiosnę na wyjeździe (rewanż meczu 1. kolejki)
    report = soft_report(*small(2))
    assert report["K9"] == [f"{t} has a break between rounds 3 and 4" for t in "ABCD"]
    inst, sched = small(2)
    kept = [m for m in sched if not (m[0] == 4 and "A" in m[1:])]  # bez meczu A w 4. kolejce nie ma przerwy A ani B
    assert soft_report(inst, kept)["K9"] == [f"{t} has a break between rounds 3 and 4" for t in "CD"]


def test_soft_k10_top_matches_in_one_round():
    assert soft_report(*small(top_matches=[["B", "A"], ["C", "D"], ["A", "C"]]))["K10"] == \
        ["2 top matches in round 1: B-A, C-D"]
    assert soft_report(*small(top_matches=[["B", "A"], ["A", "C"]]))["K10"] == []


def test_soft_k11_wishes():
    wishes = [{"id": "W1", "team": "A", "round": 1, "at_home": True},    # spełnione
              {"id": "W2", "team": "A", "round": 2, "at_home": False},   # A gra u siebie
              {"id": "W3", "team": "B", "round": 3, "at_home": False},   # B gra u siebie
              {"id": "W4", "team": "B", "round": 1, "at_home": False}]   # spełnione
    report = soft_report(*small(home_wishes=wishes))
    assert [m.split(":")[0] for m in report["K11"]] == ["wish W2", "wish W3"]
    # pauza nie spełnia ani życzenia "u siebie", ani "na wyjeździe"
    _, sched = league(5)
    idle = next(t for t in TEAMS[:5] if side(sched, t, 1) is None)
    inst, _ = league(5, home_wishes=[{"id": "W1", "team": idle, "round": 1, "at_home": True},
                                     {"id": "W2", "team": idle, "round": 1, "at_home": False}])
    assert len(soft_report(inst, sched)["K11"]) == 2


def test_soft_k12_promoted_team_start():
    # dolna połowa tabeli B, C, D (bez beniaminka A) to samo D
    standings = {"B": 1, "C": 2, "D": 3}
    assert soft_report(*small(promoted=["A"], previous_standings=standings))["K12"] == \
        ["promoted A does not host a bottom-half team in round 1 (hosts B)"]
    assert soft_report(*small(promoted=["C"], previous_standings={"A": 1, "B": 2, "D": 3}))["K12"] == []
    assert soft_report(*small(promoted=["D"], previous_standings={"A": 1, "B": 2, "C": 3}))["K12"] == \
        ["promoted D does not host a bottom-half team in round 1 (plays away)"]


# ================================================================ 2. zgodność z walidatorem jury
INDEX = json.loads((PACKAGE / "tests" / "index.json").read_text(encoding="utf-8"))
FEASIBLE = [t for t in INDEX if t["status"] == "FEASIBLE"]
MUTANTS_PER_TEST = 120
MESSAGE = re.compile(r"^(\w+)(?: \[(.+?)\])?: (.*)$", re.S)


def _load(rel: str):
    return json.loads((PACKAGE / "tests" / rel).read_text(encoding="utf-8"))


def _reference(test) -> list[tuple[int, str, str]]:
    return [(m["round"], m["home"], m["away"]) for m in _load(test["expected"])["reference_solution"]]


def _cases():
    """(nazwa, dane, poprawny terminarz): testy jawne z rozwiązaniem i kilka małych lig bez warunków.

    Małe ligi są po to, żeby po losowych zmianach zostawało dużo poprawnych terminarzy
    (w testach jawnych większość zmian łamie wybory telewizji albo serie).
    """
    for test in FEASIBLE:
        yield test["test"], _load(test["input"]), _reference(test)
    for n in (4, 5, 6, 7):
        for legs in (1, 2):
            raw = {"teams": TEAMS[:n], "legs": legs, "allow_byes": True, "max_streak": 4}
            yield f"small_{n}x{legs}", raw, round_robin(TEAMS[:n], legs)


def _both(raw):
    """Te same dane wczytane naszym parserem i parserem jury."""
    jury = jury_parse(raw)
    assert jury.valid, jury.problems
    return parse_instance(raw), jury


def _ours(inst, matches) -> list[Violation]:
    # walidator jury pomija lustro w trybie zmiany w sezonie
    return check_schedule(inst, matches, mirror=not inst.in_season)


def _jury(jury, matches) -> Counter:
    """Naruszenia według walidatora jury jako licznik par (kod, id); K23 to u nas PLAYED."""
    out = Counter()
    for text in hard_violations(Schedule(jury, list(matches))):
        code, ident, _ = MESSAGE.match(text).groups()
        out["PLAYED" if code == "K23" else code, ident] += 1
    return out


def _counted(violations) -> Counter:
    """Nasze naruszenia w tej samej postaci; bez komunikatów o liczbie pauz, których walidator nie ma."""
    return Counter((v.code, v.id) for v in violations if " byes in " not in v.message)


def _mutate(rng: random.Random, matches, inst, kinds):
    """Psuje terminarz jedną losową zmianą; zwraca (nowa lista, opis zmiany)."""
    ms = list(matches)
    L, R = inst.rounds_per_leg, inst.num_rounds
    kind = rng.choice(kinds)
    if kind == "flip":  # zamiana gospodarza w jednym meczu
        i = rng.randrange(len(ms))
        r, h, a = ms[i]
        ms[i] = (r, a, h)
        return ms, f"flip {h}-{a} in round {r}"
    if kind == "flip_pair":  # zamiana gospodarza we wszystkich meczach pary (lustro zostaje)
        _, h, a = rng.choice(ms)
        return [(r, y, x) if {x, y} == {h, a} else (r, x, y) for r, x, y in ms], f"flip pair {h}-{a}"
    if kind == "move":  # dwa mecze zamieniają się kolejkami
        i, j = rng.sample(range(len(ms)), 2)
        (r1, h1, a1), (r2, h2, a2) = ms[i], ms[j]
        ms[i], ms[j] = (r2, h1, a1), (r1, h2, a2)
        return ms, f"move {h1}-{a1} to round {r2} and {h2}-{a2} to round {r1}"
    if kind == "swap_rounds":  # dwie całe kolejki zamieniają się miejscami
        r1, r2 = rng.sample(range(1, R + 1), 2)
        return swap_rounds(ms, r1, r2), f"swap rounds {r1} and {r2}"
    if kind == "swap_rounds_legs":  # to samo w każdej rundzie (lustro zostaje)
        r1, r2 = rng.sample(range(1, L + 1), 2)
        for leg in range(inst.legs):
            ms = swap_rounds(ms, r1 + leg * L, r2 + leg * L)
        return ms, f"swap rounds {r1} and {r2} in every leg"
    assert kind == "delete"
    r, h, a = ms.pop(rng.randrange(len(ms)))
    return ms, f"delete {h}-{a} in round {r}"


ALL_KINDS = ("flip", "flip_pair", "move", "swap_rounds", "swap_rounds_legs", "delete")
GENTLE_KINDS = ("flip_pair", "swap_rounds_legs")  # nie psują H2, H3 ani lustra


def _mutants(rng, matches, inst, kinds, count):
    for _ in range(count):
        ms, steps = matches, []
        for _ in range(rng.choice((1, 1, 2, 3))):
            ms, step = _mutate(rng, ms, inst, kinds)
            steps.append(step)
        yield ms, "; ".join(steps)


@pytest.mark.parametrize("test", FEASIBLE, ids=[t["test"] for t in FEASIBLE])
def test_reference_solution_is_clean(test):
    inst, jury = _both(_load(test["input"]))
    ref = _reference(test)
    assert _ours(inst, ref) == []
    assert not _jury(jury, ref)
    # rozwiązanie wzorcowe spełnia reguły miękkie, które jury uznało za osiągalne
    achievable = _load(test["expected"]).get("soft_achievable", {})
    report = soft_report(inst, ref)
    assert [code for code, yes in achievable.items() if yes and report[code]] == []


def test_hard_violations_agree_with_jury_validator_on_mutants():
    rng = random.Random(SEED)
    verdicts = Counter()
    seen_codes = set()
    for name, raw, ref in _cases():
        inst, jury = _both(raw)
        # Dwie rundy sprawdzamy też bez lustra. Walidator jury wyłącza lustro tylko w trybie zmiany
        # w sezonie, a nasz parser takich danych z dwiema rundami nie przyjmuje, więc tryb dostaje
        # tylko walidator (bez K23 w `scored` nie wymaga poprzedniego terminarza).
        loose = jury_parse({**raw, "mode": "in_season"}) if inst.legs == 2 else None
        assert loose is None or (loose.valid and not loose.previous)
        for kinds in (ALL_KINDS, GENTLE_KINDS):
            for ms, what in _mutants(rng, ref, inst, kinds, MUTANTS_PER_TEST // 2):
                where = f"{name}: {what}"
                ours, theirs = _ours(inst, ms), _jury(jury, ms)
                assert bool(ours) == bool(theirs), (where, [str(v) for v in ours][:5], dict(theirs))
                # oba programy zgłaszają te same warunki tyle samo razy
                assert _counted(ours) == theirs, where
                verdicts[bool(ours)] += 1
                seen_codes.update(v.code for v in ours)
                if loose:
                    ours, theirs = check_schedule(inst, ms, mirror=False), _jury(loose, ms)
                    assert bool(ours) == bool(theirs), (where, "no mirror", [str(v) for v in ours][:5], dict(theirs))
                    assert _counted(ours) == theirs, (where, "no mirror")
                    verdicts["no mirror", bool(ours)] += 1
    for key in (True, False, ("no mirror", True), ("no mirror", False)):  # każdy werdykt naprawdę wystąpił
        assert verdicts[key] > 100, verdicts
    assert seen_codes == set(HARD_RULES), sorted(set(HARD_RULES) - seen_codes)


# ================================================================ 3. reguły miękkie jak w walidatorze
def test_soft_report_agrees_with_jury_validator():
    rng = random.Random(SEED)
    compared = Counter()  # (kod, spełniony?) -> ile porównań
    for name, raw, ref in _cases():
        teams = raw["teams"]
        if rng.random() < 0.7:  # w testach jawnych nikt nie ma `top_matches`
            raw["top_matches"] = [rng.sample(teams, 2) for _ in range(rng.randint(2, len(teams)))]
        if rng.random() < 0.7:
            raw.setdefault("max_breaks_per_team", rng.randint(0, 4))
        inst, jury = _both(raw)
        schedules = [(ref, "reference")] + list(_mutants(rng, ref, inst, GENTLE_KINDS, MUTANTS_PER_TEST))
        for ms, what in schedules:
            if _ours(inst, ms):
                continue
            assert not _jury(jury, ms)
            report = soft_report(inst, ms)
            sched = Schedule(jury, ms)
            for code, check in SOFT_CHECKS.items():
                ok, msgs = check(sched)
                if code not in report:  # brak danych do reguły: walidator uznaje ją wtedy za niespełnioną albo pustą
                    assert {"K7": inst.max_breaks_per_team is None, "K9": inst.legs == 1,
                            "K10": not inst.top_matches}[code], (name, code)
                    continue
                assert ok == (report[code] == []), (name, what, code)
                assert sorted(msgs) == sorted(f"{code}: {m}" for m in report[code]), (name, what, code)
                compared[code, ok] += 1
    for code in SOFT_CHECKS:  # każda reguła była porównana i jako spełniona, i jako naruszona
        assert compared[code, True] and compared[code, False], (code, compared)
