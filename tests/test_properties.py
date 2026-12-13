"""Testy własności z ziarnem: solver kontra pełne przeszukanie małej ligi.

Liga 4 drużyn ma tylko 384 terminarze jednej rundy (3 podziały na pary x 6 kolejności x 64
układy gospodarzy), więc dla losowych warunków umiemy sprawdzić odpowiedź solvera wprost:
niezależny sprawdzacz (moduł check, bez OR-Tools) ocenia każdy terminarz po kolei.

Sprawdzane własności:
* solver odpowiada FEASIBLE dokładnie wtedy, gdy jakiś terminarz spełnia wszystkie warunki,
* zwrócony terminarz spełnia wszystkie warunki,
* przy INFEASIBLE_PROVEN pole `conflict` jest naprawdę sprzeczne i nieredukowalne:
  bez dowolnego z jego warunków terminarz istnieje.

Ziarno jest stałe (SEED), więc każdy przebieg sprawdza te same przypadki; numer przypadku
jest w nazwie testu, np. `uv run pytest "tests/test_properties.py::test_solver_agrees_with_brute_force[17]"`.
"""
from __future__ import annotations

import random
from itertools import permutations

import pytest

from terminarz import slots, v5
from terminarz.check import check_schedule
from terminarz.inseason import change_minima
from terminarz.instance import parse_instance
from terminarz.model import count_breaks
from terminarz.solver import solve
from terminarz.venues import analyse, propagate

SEED = 20261212
CASES = 80
TEAMS = ["A", "B", "C", "D"]


def all_schedules(legs: int):
    a, b, c, d = TEAMS
    pairings = [[(a, b), (c, d)], [(a, c), (b, d)], [(a, d), (b, c)]]
    for order in permutations(pairings):
        for bits in range(64):
            matches, k = [], 0
            for r, games in enumerate(order, start=1):
                for x, y in games:
                    home, away = (x, y) if bits >> k & 1 else (y, x)
                    k += 1
                    matches.append((r, home, away))
                    if legs == 2:
                        matches.append((r + 3, away, home))
            yield matches


def exists(data: dict, active=None) -> bool:
    """Wyrocznia: czy jakikolwiek terminarz spełnia warunki twarde (tylko `active`, jeśli podano)."""
    inst = parse_instance(data)
    return any(not check_schedule(inst, ms, active_ids=active) for ms in all_schedules(inst.legs))


def random_case(rng: random.Random) -> dict:
    legs = rng.choice([1, 2])
    rounds = 3 * legs
    pair = lambda: rng.sample(TEAMS, 2)  # noqa: E731
    some_rounds = lambda: sorted(rng.sample(range(1, rounds + 1), rng.randint(1, 2)))  # noqa: E731
    data: dict = {"teams": TEAMS, "legs": legs, "max_streak": rng.choice([1, 2, 2, 3])}
    data["tv_picks"] = []
    for k in range(rng.randint(0, 4)):
        teams = pair()
        pick = {"id": f"TV{k}", "round": rng.randint(1, rounds), "teams": teams}
        if rng.random() < 0.5:
            pick["home"] = rng.choice(teams)
        data["tv_picks"].append(pick)
    if rng.random() < 0.5:
        data["security_pairs"] = [{"id": "B1", "teams": pair()}]
    data["home_forbidden"] = [{"id": f"Z{k}", "team": rng.choice(TEAMS), "rounds": some_rounds()}
                              for k in range(rng.randint(0, 2))]
    if rng.random() < 0.4:
        data["home_required"] = [{"id": "N1", "team": rng.choice(TEAMS), "rounds": some_rounds()}]
    if rng.random() < 0.4:
        data["forbidden_match"] = [{"id": "M1", "teams": pair(), "rounds": some_rounds()}]
    if rng.random() < 0.4:
        first = pair()
        second = [t for t in TEAMS if t not in first] if rng.random() < 0.5 else [first[0], rng.choice(
            [t for t in TEAMS if t not in first])]
        data["separated_matches"] = [{"id": "R1", "matches": [first, second], "min_gap": rng.randint(1, 2)}]
    if rng.random() < 0.3:
        data["security_groups"] = [{"id": "G1", "teams": rng.sample(TEAMS, 3), "max_home": rng.randint(1, 2)}]
    return data


@pytest.mark.parametrize("case", range(CASES))
def test_solver_agrees_with_brute_force(case):
    data = random_case(random.Random(SEED * 1000 + case))
    result = solve(data, lambda r: None, time_limit=10, workers=1)
    feasible = exists(data)
    assert result["status"] == ("FEASIBLE" if feasible else "INFEASIBLE_PROVEN"), data
    if feasible:
        matches = [(m["round"], m["home"], m["away"]) for m in result["matches"]]
        assert not check_schedule(parse_instance(data), matches), data
        return
    conflict = result["conflict"]
    assert not exists(data, active=conflict), f"conflict {conflict} is satisfiable: {data}"
    for cid in conflict:
        rest = [c for c in conflict if c != cid]
        assert exists(data, active=rest), f"conflict {conflict} is reducible (drop {cid}): {data}"


def test_generator_produces_both_outcomes():
    outcomes = {exists(random_case(random.Random(SEED * 1000 + case))) for case in range(CASES)}
    assert outcomes == {True, False}, "losowe przypadki muszą obejmować ligi z terminarzem i bez"


def test_v5_does_not_remove_any_feasible_schedule(monkeypatch):
    """Każdy z 384 układów oceniamy przed użyciem filtrów. Także dla nieoptymalnego kosztu."""
    for flag in ("VENUE_PROPAGATION", "BREAK_FLOOR", "K3_ENDPOINTS", "K3_SLOTS", "K3_CAPACITY"):
        monkeypatch.setattr(v5, flag, True)
    checked = set()
    cases = [{"teams": TEAMS, "legs": legs} for legs in (1, 2)]
    cases.extend(random_case(random.Random(SEED * 1000 + k)) for k in range(CASES))
    for case, data in enumerate(cases):
        inst = parse_instance(dict(data, scored=["K3"]))
        witnesses = [ms for ms in all_schedules(inst.legs) if not check_schedule(inst, ms)]
        if not witnesses:
            continue
        checked.add(inst.legs)
        plan = analyse(inst)
        for ms in witnesses:
            target = count_breaks(inst, ms)
            assert plan.floor <= target, (case, ms)
            limits = plan.limits(inst, target)
            fixed = {t: dict(row) for t, row in plan.fixed.items()}
            propagate(inst, fixed, limits)
            domains = []
            for t in inst.teams:
                row = [int(h == t) for r, h, a in ms if r <= 3 and t in (h, a)]
                assert all(row[r - 1] == bit for r, bit in fixed[t].items()), (case, t, ms)
                b = sum(x == y for x, y in zip(row, row[1:]))
                assert plan.minimum[t] <= b <= limits[t], (case, t, ms)
                domains.append({sum(x << i for i, x in enumerate(row))})
            forced = slots.narrow(inst, domains)
            assert all(domains), (case, ms)
            for (i, j), r in forced.items():
                assert any(k == r and {h, a} == {TEAMS[i], TEAMS[j]} for k, h, a in ms)
    assert checked == {1, 2}


def test_k23_bounds_never_exclude_a_valid_repair():
    """Sprawdź każdą naprawę 4 drużyn przy nakładających się przyczynach zmiany."""
    data = {
        "teams": TEAMS, "mode": "in_season", "played_rounds": 0, "scored": ["K23"],
        "previous_schedule": [{"round": r, "home": h, "away": a} for r, h, a in next(all_schedules(1))],
        "new_tv_picks": [{"id": "T", "round": 1, "teams": ["A", "C"], "home": "A"}],
        "forbidden_match": [{"id": "M", "teams": ["A", "C"], "rounds": [2]}],
        "home_forbidden": [{"id": "F", "team": "B", "rounds": [1]},
                           {"id": "G", "team": "D", "rounds": [3]}],
        "home_required": [{"id": "H", "team": "A", "rounds": [3]}],
        "security_pairs": [{"id": "S", "teams": ["C", "D"]}],
        "security_groups": [{"id": "SG", "teams": ["B", "C", "D"], "max_home": 1}],
    }
    inst = parse_instance(data)
    bounds = change_minima(inst)
    assert bounds == {1: 2, 2: 2, 3: 1}
    inferred = change_minima(inst, infer_venues=True)
    assert all(inferred.get(r, 0) >= n for r, n in bounds.items())
    feasible = [ms for ms in all_schedules(1) if not check_schedule(inst, ms)]
    assert feasible
    for matches in feasible:
        lost = set(inst.previous) - set(matches)
        assert all(sum(r == k for r, _, _ in lost) >= n for k, n in inferred.items())
