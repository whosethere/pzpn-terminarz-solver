"""Regresje optymalizacji K23, L5, K3 i zachowania rozwiązania startowego."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from ortools.sat.python import cp_model

from terminarz import search, solver, travel
from terminarz.check import check_schedule
from terminarz.inseason import change_minima, changed_rounds, touched_rounds
from terminarz.instance import parse_instance
from terminarz.model import CHANGES, QUALITY, ScheduleModel, count_breaks, forced_break_windows
from terminarz.pairs import PairScheduleModel

TESTS = Path(__file__).resolve().parents[1] / "pakiet" / "tests"


def example(name):
    base = TESTS / name.split("_")[0] / name
    data = json.loads(base.with_suffix(".input.json").read_text(encoding="utf-8"))
    ref = json.loads(base.with_suffix(".expected.json").read_text(encoding="utf-8"))
    return data, [(m["round"], m["home"], m["away"]) for m in ref["reference_solution"]]


def odd_repair():
    # Przenosimy pary między 2 i 3, w 4 musimy odwrócić gospodarza. Pauzy w 2 i 3
    # też zmieniają kolejność. Pierwszej kolejki nie wolno dotknąć.
    rounds = [("BE", "CD"), ("CA", "DE"), ("DB", "EA"), ("EC", "AB"), ("AD", "BC")]
    previous = [{"round": r, "home": h, "away": a}
                for r, row in enumerate(rounds, 1) for h, a in row]
    return parse_instance({
        "teams": list("ABCDE"), "allow_byes": True, "max_streak": 5, "scored": ["K23"],
        "mode": "in_season", "previous_schedule": previous, "played_rounds": 1,
        "new_tv_picks": [{"id": "TV", "round": 3, "teams": ["C", "A"]}],
        "home_forbidden": [{"id": "Z", "team": "E", "rounds": [4]}],
    })


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("flips", [False, True])
def test_k23_caps_count_pairs_but_charge_for_flips(local, flips):
    inst = odd_repair()
    assert touched_rounds(inst) == {2, 3, 4}
    assert touched_rounds(inst, pairs_only=True) == {2, 3}
    moves = {2: 3, 3: 2}
    wanted = [(r, a, h) if r == 4 and h == "E" else (moves.get(r, r), h, a)
              for r, h, a in inst.previous]
    assert not check_schedule(inst, wanted)
    assert changed_rounds(inst, wanted) == {2, 3, 4}
    assert changed_rounds(inst, wanted, pairs_only=True) == {2, 3}
    if local:
        sm = ScheduleModel(inst, objective=CHANGES, free_rounds={1, 2, 3}, allow_flips=flips)
        assert len(sm.x) == 16 + (8 if flips else 0)
    else:
        sm = ScheduleModel(inst, objective=CHANGES)
        sm.limit_changed_rounds(2, pairs_only=flips)
    sm.pin(wanted)
    s = search.new_solver(3, 1)
    status = s.solve(sm.m)
    if not flips:
        assert status == cp_model.INFEASIBLE
    else:
        assert status == cp_model.OPTIMAL
        assert s.objective_value == 5
        assert set(sm.decode(s.boolean_value)) == set(wanted)


def test_k23_played_match_cannot_be_flipped_even_if_round_is_open():
    inst = odd_repair()
    inst.conditions.clear()
    sm = ScheduleModel(inst, objective=CHANGES, free_rounds={1}, allow_flips=True)
    sm.pin([(r, a, h) if r == 1 else (r, h, a) for r, h, a in inst.previous])
    assert search.new_solver(3, 1).solve(sm.m) == cp_model.INFEASIBLE


def test_k23_flip_without_opening_any_round():
    inst = parse_instance(dict(odd_repair().raw, new_tv_picks=[]))
    sm = ScheduleModel(inst, objective=CHANGES, free_rounds=set(), allow_flips=True)
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    matches = sm.decode(s.boolean_value)
    assert not check_schedule(inst, matches)
    assert changed_rounds(inst, matches) == {4}
    assert not changed_rounds(inst, matches, pairs_only=True)
    assert search.schedule_value(inst, matches) == s.objective_value == 1


def test_forced_breaks_use_parity_and_disjoint_intervals():
    data = {"teams": list("ABCDEFGHIJKLMNOP"), "scored": ["L5"],
            "tv_picks": [{"id": "TV", "round": 3, "teams": ["A", "B"], "home": "A"}],
            "home_required": [{"id": "R", "team": "A", "rounds": [8, 11]}],
            "home_forbidden": [{"id": "F", "team": "B", "rounds": [5]}]}
    assert forced_break_windows(parse_instance(data)) == {"A": [range(4, 9), range(9, 12)]}
    assert not forced_break_windows(parse_instance(dict(data, teams=list("ABCDEFGHIJKLMNOPQ"), allow_byes=True)))


@pytest.mark.parametrize("patterns", [False, True])
def test_profile_failure_cannot_raise_l5_lower_bound(monkeypatch, patterns):
    """14 wykluczone, próby ograniczone wykluczone, zwykłe 16 bez rozstrzygnięcia."""
    data, matches = example("L5_02")
    inst = parse_instance(data)
    expected = ["full"] + (["patterns"] if patterns else []) + ["profile", "full"]
    statuses = iter([cp_model.INFEASIBLE] * (len(expected) - 1) + [cp_model.UNKNOWN])
    visited = []

    class Trial:
        wall_time = 0.0

        def solve(self, model):
            assert not model.validate()
            names = {v.name for v in model.proto.variables}
            visited.append("patterns" if "side_0_1" in names else "profile" if "double_0" in names else "full")
            return next(statuses)

        def status_name(self, status):
            return str(status)

    monkeypatch.setattr(search, "new_solver", lambda *args: Trial())
    monkeypatch.setattr(search, "L5_PATTERNS_SECONDS", 4 if patterns else 0)
    monkeypatch.setattr(search, "L5_PROFILE_SECONDS", 4)
    monkeypatch.setattr(search, "LADDER_STEP_SHARE", 0.6)
    best = search.Best(inst, lambda r: None, matches)
    assert search.break_ladder(inst, best, lambda: 60, 1, False) == (16, False)
    assert visited == expected


def test_k23_bounds_on_odd_leagues_and_public_case():
    inst = odd_repair()
    assert change_minima(inst) == {2: 1, 3: 1, 4: 1}
    idle = parse_instance(dict(inst.raw, new_tv_picks=[], home_forbidden=[],
                               home_required=[{"id": "N", "team": "C", "rounds": [3]}]))
    assert change_minima(idle) == {3: 1}
    data, _ = example("K23_02")
    # Arka–ŁKS opuszcza kolejkę 17, wypiera dwa mecze z 13, a Resovia traci dom.
    assert change_minima(parse_instance(data)) == {13: 3, 17: 1}


def test_k23_stops_at_forced_minimum(monkeypatch):
    inst = parse_instance(dict(odd_repair().raw, new_tv_picks=[]))
    matches = [(r, a, h) if r == 4 and h == "E" else (r, h, a) for r, h, a in inst.previous]
    assert not check_schedule(inst, matches)
    monkeypatch.setattr(search, "K23_BOUNDS", True)
    monkeypatch.setattr(search, "new_solver", lambda *args: pytest.fail("minimum already reached"))
    search.improve(inst, matches, lambda r: pytest.fail("worse schedule"), lambda: 10, 1)


def test_k23_strict_search_keeps_feasible_answer_when_improvement_is_impossible(capsys):
    inst = parse_instance(dict(odd_repair().raw, new_tv_picks=[]))
    matches = [(r, a, h) if r == 4 and h == "E" else (r, h, a) for r, h, a in inst.previous]
    best = search.Best(inst, lambda r: pytest.fail("unexpected publication"), matches)
    search.open_search(inst, CHANGES, best, lambda: 3, 1, minima={})
    assert best.matches == matches and best.value == 1
    assert "minimum 1 proven" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["K3_01", "K3_02"])
@pytest.mark.parametrize("pairs", [True, False])
def test_k3_pinned_round_trip_and_break_count(name, pairs):
    data, matches = example(name)
    inst = parse_instance(data)
    sm = PairScheduleModel(inst) if pairs else ScheduleModel(inst, objective=QUALITY)
    if inst.legs == 2:
        assert sm.breaks[0, sm.L + 2] is sm.breaks[0, 2]
        assert sm.breaks[0, sm.L + 1] is not sm.breaks[0, 2]
    sm.add_hint(matches)
    sm.pin(matches)
    s = search.new_solver(5, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert set(sm.decode(s.boolean_value)) == set(matches)
    assert s.objective_value == count_breaks(inst, matches)


def test_start_is_published_before_optimization_and_never_downgraded(monkeypatch):
    data, matches = example("K1_01")
    inst = parse_instance(data, ("K5",))
    published = []

    def unexpected(*args):
        pytest.fail("valid --start should skip the initial search")

    monkeypatch.setattr(solver, "new_solver", unexpected)
    result = solver.solve(data, published.append, start=matches, rules=("K5",), time_limit=0)
    assert published == [result] and result["status"] == "FEASIBLE"
    assert result["penalties"]["breaks"] == count_breaks(inst, matches)
    best = search.Best(inst, published.append, matches)
    assert not best.offer(matches, count_breaks(inst, matches) + 2, "worse")
    assert published == [result]


def test_start_respects_hard_travel_and_kickoff_limits():
    data, matches = example("base_01")
    r, h, _ = matches[0]
    inst = parse_instance(data)
    inst.host_limits = [(r, [h], 0)]
    assert not solver._valid_start(inst, matches)
    inst.host_limits = []
    inst.travel = travel.Travel({(a, b): 10 for a in inst.teams for b in inst.teams if a != b}, (r,), 5)
    assert not solver._valid_start(inst, matches)


def test_start_and_model_use_the_same_direction_for_asymmetric_travel():
    inst = parse_instance({"teams": ["A", "B"]}, ("X1",))
    inst.travel = travel.Travel({("A", "B"): 3, ("B", "A"): 9}, (1,), 5)
    assert not solver._valid_start(inst, [(1, "B", "A")])
    assert solver._valid_start(inst, [(1, "A", "B")])
    sm = ScheduleModel(inst)
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert sm.decode(s.boolean_value) == [(1, "A", "B")]


def test_start_value_matches_pinned_objective_with_multiple_tiers():
    data, matches = example("K1_01")
    r, h, _ = matches[0]
    data["home_wishes"] = [{"id": "W", "team": h, "round": r, "at_home": False}]
    inst = parse_instance(data, ("K5", "K6", "K9", "K11", "X1"))
    inst.travel = travel.Travel({(a, b): 10 for a in inst.teams for b in inst.teams if a != b}, (r,), None)
    sm = ScheduleModel(inst, objective=QUALITY)
    sm.pin(matches)
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == cp_model.OPTIMAL
    assert search.schedule_value(inst, matches) == s.objective_value


def test_benchmark_permutations_preserve_the_case_and_are_repeatable(monkeypatch):
    monkeypatch.syspath_prepend(str(TESTS.parents[1] / "tools"))
    import bench_docker

    data, matches = example("K3_02")
    case = {"name": "K3_02", "source": "public", "input": data}
    cases = list(bench_docker.shuffled_cases(case, 2, 42))
    assert cases == list(bench_docker.shuffled_cases(case, 2, 42))
    assert [c["name"] for c in cases] == ["K3_02", "K3_02_s1", "K3_02_s2"]
    assert cases[0]["input"] == example("K3_02")[0]
    for shuffled in cases[1:]:
        inp = shuffled["input"]
        assert inp["teams"] != data["teams"]
        assert inp["scored"] == data["scored"]
        assert not check_schedule(parse_instance(inp), matches)
