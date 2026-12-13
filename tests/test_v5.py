"""V5. Granice muszą obejmować wszystkie dopuszczalne poprawy, również z pauzami."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from terminarz import model, pairs, search, slots, solver, v5, v6
from terminarz.check import check_schedule
from terminarz.inseason import blocked_bye_swaps, change_minima
from terminarz.instance import parse_instance
from terminarz.model import CHANGES, ScheduleModel, count_breaks, count_changes
from terminarz.pairs import PairScheduleModel
from terminarz.venues import analyse, fixed_venues, propagate

PUBLIC = Path(__file__).resolve().parents[1] / "pakiet" / "tests"


def example(name, suffix="input"):
    path = PUBLIC / name.split("_")[0] / f"{name}.{suffix}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def enable_v5(monkeypatch):
    for name in vars(v5):
        if name.isupper():
            monkeypatch.setattr(v5, name, True)


def test_v5_switch_overrides_individual_settings(monkeypatch):
    monkeypatch.setenv("TERMINARZ_V5", "0")
    for name in vars(v5):
        if name.isupper():
            monkeypatch.setenv("TERMINARZ_" + name, "1")
            assert not v5._enabled(name)


@pytest.mark.parametrize("name,bound", [("K3_01", 18), ("K3_02", 68), ("L5_01", 14), ("L5_02", 16)])
def test_proven_floors_are_independent_of_team_order(name, bound):
    data = example(name)
    for _ in range(2):
        inst = parse_instance(data)
        plan = analyse(inst)
        assert plan.floor == bound
        if name == "L5_02":
            assert plan.fixed["Widzew"][3] == 0 and plan.minimum["Widzew"] >= 2
        data["teams"].reverse()


def test_single_leg_does_not_invert_away_and_propagates_tv_and_group():
    inst = parse_instance({
        "teams": list("ABCDEFGH"), "scored": ["K3"],
        "security_pairs": [{"id": "P", "teams": ["A", "B"]}],
        "home_forbidden": [{"id": "F", "team": "A", "rounds": [1]}],
        "home_required": [{"id": "R", "team": "C", "rounds": [1]}],
        "tv_picks": [{"id": "T", "round": 1, "teams": ["C", "D"]}],
        "security_groups": [{"id": "G", "teams": list("CEF"), "max_home": 1}],
    })
    fixed = analyse(inst).fixed
    assert fixed["D"][1] == fixed["E"][1] == fixed["F"][1] == 0
    # Przy czterech wyjazdach H2 wymusza dom pozostałych.
    assert fixed["B"][1] == 1
    inst.conditions = [c for c in inst.conditions if c.id in ("P", "F")]
    assert analyse(inst).fixed["B"] == {}


def test_mirror_propagates_across_join_and_unoriented_pick():
    inst = parse_instance({
        "teams": list("ABCDEF"), "legs": 2, "scored": ["K3"], "max_streak": 2,
        "home_required": [{"id": "H", "team": "A", "rounds": [4, 5]}],
        "tv_picks": [{"id": "T", "teams": ["A", "C"], "round": 6}],
    })
    fixed = fixed_venues(inst)
    propagate(inst, fixed)
    # D4 D5 wymusza W6, czyli D1. TV bez gospodarza przenosi to na C.
    assert fixed["A"][1] == 1 and fixed["C"][1] == 0


def test_tight_mirror_budget_shrinks_tables_without_mutating_plan(monkeypatch):
    inst = parse_instance(example("K3_02"))
    plan = analyse(inst)
    limits = plan.limits(inst, 68)
    assert {t for t, cap in limits.items() if cap == 2} == {"Pogon", "Zaglebie"}
    assert max(limits.values()) == 2 and list(limits.values()).count(1) == 22
    before = {t: dict(row) for t, row in plan.fixed.items()}
    monkeypatch.setattr(pairs, "K3_TABLES", True)
    monkeypatch.setattr(model, "H5_MIRROR", True)
    sm = PairScheduleModel(inst, cap=2, plan=plan, limits=limits)
    assert not sm.m.validate()
    assert sm.table_sizes and sum(sm.table_sizes) <= 521
    assert before == plan.fixed
    assert max(plan.limits(inst, 72).values()) == 3


@pytest.mark.parametrize("legs", [1, 2])
@pytest.mark.parametrize("tables", [True, False])
def test_exact_budget_keeps_witness_and_same_cost(monkeypatch, legs, tables):
    monkeypatch.setattr(pairs, "K3_TABLES", tables)
    inst = parse_instance({
        "teams": list("ABCD"), "legs": legs, "scored": ["K3"],
        "security_pairs": [{"id": "P", "teams": ["A", "B"]}],
        "security_groups": [{"id": "G", "teams": list("ABC"), "max_home": 2}],
        "tv_picks": [{"id": "T", "round": 1, "teams": ["A", "B"], "home": "A"}],
        "separated_matches": [{"id": "R", "matches": [["A", "B"], ["C", "A"]], "min_gap": 1}],
    })
    games = [(r, h, a) for r, row in enumerate(["AB CD", "CA BD", "AD CB"], 1) for h, a in row.split()]
    if legs == 2:
        games += [(r + 3, a, h) for r, h, a in games]
    assert not check_schedule(inst, games)
    plan = analyse(inst)
    cost = count_breaks(inst, games)
    sm = PairScheduleModel(inst, cap=2, plan=plan, limits=plan.limits(inst, cost))
    sm.pin(games)
    assert not sm.m.validate()
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert s.objective_value == cost


def test_unique_common_date_and_k15():
    data = {"teams": list("ABCD"), "scored": ["K3"]}
    # A gra DWD, C gra DDD. Mogą zagrać ze sobą tylko w drugiej kolejce.
    domains = [{5}, {2}, {7}, {0}]
    assert slots.narrow(parse_instance(data), domains)[0, 2] == 2
    data["forbidden_match"] = [{"id": "M", "teams": ["A", "C"], "rounds": [2]}]
    slots.narrow(parse_instance(data), domains)
    assert not all(domains)


def test_group_capacity_excludes_unavailable_club_booked_by_tv(monkeypatch):
    monkeypatch.setattr(v5, "K3_SLOTS", False)
    inst = parse_instance({
        "teams": list("ABCD"), "scored": ["K3"],
        "tv_picks": [{"id": "T", "round": 1, "teams": ["A", "D"]}],
        "security_groups": [{"id": "G", "teams": list("ABC"), "max_home": 2}],
    })
    domains = [{1}, {3}, {5, 6}, {0}]
    slots.narrow(inst, domains)
    # ABC musi mieć mecz wewnętrzny każdego dnia. W pierwszej kolejce grają B i C.
    assert domains[2] == {6}


@pytest.mark.parametrize("status,proven", [(cp_model.UNKNOWN, False), (cp_model.FEASIBLE, False),
                                            (cp_model.INFEASIBLE, True)])
def test_tight_budget_still_requires_a_proof(monkeypatch, status, proven):
    inst = parse_instance({"teams": list("ABCDEF"), "scored": ["K3"], "legs": 2})
    best = search.Best(inst, lambda r: pytest.fail("unexpected publication"), [], 14)
    attempts = []

    def trial(s, cb, nominal, maximum, floor):
        assert not cb.sm.m.validate()
        attempts.append((cb.sm.cap, max(cb.sm.venue_limits.values())))
        return status

    monkeypatch.setattr(search, "_timed_trial", trial)
    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    plan = analyse(inst)
    assert search.k3_cascade(inst, best, lambda: 10, 1, plan.floor, plan) is proven
    assert attempts == [(2, 1)]
    assert best.value == 14


@pytest.mark.parametrize("legs,split,share", [(1, True, 0.75), (1, False, 0.52), (2, True, 0.52)])
def test_nominal_time_of_first_attempt(monkeypatch, legs, split, share):
    monkeypatch.setattr(v6, "K3_SINGLE_V3", False)
    inst = parse_instance({"teams": list("ABCDEFGHIJKL"), "scored": ["K3"], "legs": legs})
    best = search.Best(inst, lambda r: None, [], 80)
    times = []

    def trial(s, cb, nominal, maximum, floor):
        times.append(nominal)
        return cp_model.UNKNOWN

    monkeypatch.setattr(search, "time", SimpleNamespace(monotonic=lambda: 0.0))
    monkeypatch.setattr(search, "_timed_trial", trial)
    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    monkeypatch.setattr(search, "K3_EXCEPTIONS", True)
    monkeypatch.setattr(v5, "K3_SPLIT_TIME", split)
    plan = analyse(inst)
    search.k3_cascade(inst, best, lambda: 10, 1, plan.floor, plan)
    assert times[0] == pytest.approx(8 * share)


def test_l5_passes_floor_to_profile_before_patterns(monkeypatch):
    inst = parse_instance(example("L5_02"))
    best = search.Best(inst, lambda r: None, [], 52)
    attempts = []

    def profile(*args):
        attempts.append("profile")
        return True

    monkeypatch.setattr(search, "_try_l5_profile", profile)
    monkeypatch.setattr(search, "L5_PROFILE_SECONDS", 4)
    monkeypatch.setattr(search, "LADDER_STEP_SHARE", 0.6)
    monkeypatch.setattr(search, "open_search", lambda *args, **kw: pytest.fail("unexpected burst"))
    monkeypatch.setattr(search, "try_patterns", lambda *args: pytest.fail("patterns before profile"))
    search._improve_quality(inst, best, lambda: 52, 2)
    assert attempts == ["profile"]


@pytest.mark.parametrize("name", ["K23_01", "K23_02"])
def test_new_repair_bounds_keep_the_reference_schedule(name):
    inst = parse_instance(example(name))
    answer = example(name, "expected")
    matches = [(m["round"], m["home"], m["away"]) for m in answer["reference_solution"]]
    minima = search._repair_minima(inst)
    if name == "K23_02":
        assert (17, "Arka") in blocked_bye_swaps(inst)
        assert change_minima(inst)[17] == 1 and minima[17] == 2
    else:
        assert minima[13] >= 5
    lost = set(inst.previous) - set(matches)
    assert all(sum(r == k for r, _, _ in lost) >= n for k, n in minima.items())
    sm = ScheduleModel(inst, objective=CHANGES)
    sm.require_change_minima(minima)
    sm.pin(matches)
    assert not sm.m.validate()
    s = search.new_solver(5, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert s.objective_value == count_changes(inst, matches)


@pytest.mark.parametrize("local", [False, True])
def test_three_round_bye_cycle_can_coexist_with_a_host_flip(local):
    # Zmieniamy cyklicznie pauzę i rywali w trzech kolejkach, a w czwartej
    # tylko gospodarza. W piątej zostawiamy wszystkie mecze bez zmian.
    rows = ["BE CD", "CA DE", "DB EA", "EC AB", "AD BC"]
    before = [(r, h, a) for r, row in enumerate(rows, 1) for h, a in row.split()]
    inst = parse_instance({
        "teams": list("ABCDE"), "allow_byes": True, "mode": "in_season", "played_rounds": 0,
        "scored": ["K23"], "max_streak": 5,
        "previous_schedule": [dict(round=r, home=h, away=a) for r, h, a in before],
    })
    after = [(r % 3 + 1, h, a) if r <= 3 else (r, a, h) if r == 4 and h == "E" else (r, h, a)
             for r, h, a in before]
    assert not check_schedule(inst, after)
    sm = ScheduleModel(inst, objective=CHANGES, free_rounds={1, 2, 3} if local else None,
                       allow_flips=local)
    sm.pin(after)
    assert not sm.m.validate()
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert s.objective_value == count_changes(inst, after) == 7


def test_history_and_byes_guard_the_inferences():
    inst = parse_instance(example("K23_02"))
    inst.previous.pop()
    assert not blocked_bye_swaps(inst)
    with pytest.raises(ValueError):
        analyse(inst)
    odd = parse_instance({"teams": list("ABCDE"), "allow_byes": True, "legs": 2})
    with pytest.raises(ValueError):
        propagate(odd, fixed_venues(odd))


@pytest.mark.parametrize("enabled,workers", [(True, [1, 2]), (False, [2, 2])])
def test_only_the_assumption_solve_uses_one_worker(monkeypatch, enabled, workers):
    inst = parse_instance({"teams": list("ABCD"), "home_required": [
        {"id": "H", "team": "A", "rounds": [1]}], "home_forbidden": [
        {"id": "F", "team": "A", "rounds": [1]}, {"id": "B", "team": "B", "rounds": [2]}]})
    requested = []

    def new_solver(seconds, count):
        requested.append(count)
        assumptions = []

        def solve(m):
            assumptions.extend(m.proto.assumptions)
            return cp_model.INFEASIBLE

        return SimpleNamespace(solve=solve, sufficient_assumptions_for_infeasibility=lambda: assumptions[:2])

    monkeypatch.setattr(solver, "new_solver", new_solver)
    monkeypatch.setattr(v5, "CORE_ONE_WORKER", enabled)
    ids = ["H", "F", "B"]
    assert solver._conflict_core(inst, ids, lambda: 5, 2) == ["H", "F"]
    assert requested == workers
