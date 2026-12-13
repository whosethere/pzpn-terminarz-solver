"""V6. Strategie K3 i równoważność napraw K23 z pełną historią ligi."""
from __future__ import annotations

import json
from itertools import permutations, product
from pathlib import Path
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from terminarz import pairs, search, v6
from terminarz.check import check_schedule
from terminarz.inseason import changed_rounds
from terminarz.instance import parse_instance
from terminarz.model import CHANGES, ScheduleModel, count_changes
from terminarz.repair_pairs import RepairPairModel, supported

PUBLIC = Path(__file__).resolve().parents[1] / "pakiet" / "tests" / "K23"


def public(name, suffix="input"):
    return json.loads((PUBLIC / f"{name}.{suffix}.json").read_text(encoding="utf-8"))


def games(rows):
    return [(r, h, a) for r, row in enumerate(rows, 1) for h, a in row.split()]


def season(teams, before, played=0, **conditions):
    return parse_instance({
        "teams": list(teams), "allow_byes": True, "mode": "in_season", "played_rounds": played,
        "max_streak": len(teams), "scored": ["K23"],
        "previous_schedule": [dict(round=r, home=h, away=a) for r, h, a in before],
        **conditions,
    })


@pytest.fixture(autouse=True)
def enable_v6(monkeypatch):
    monkeypatch.setattr(v6, "K3_SINGLE_V3", True)
    monkeypatch.setattr(v6, "K23_PAIRS", "auto")
    monkeypatch.setattr(v6, "K23_SLOTS", True)
    monkeypatch.setattr(v6, "K23_TWO_ROUNDS", True)


@pytest.mark.parametrize("legs", [1, 2])
def test_cascade_by_leg_count_including_tv(monkeypatch, legs):
    teams = list("ABCDEFGHIJKL")
    picks = [dict(id=f"T{i}", teams=teams[i:i+2], round=1) for i in range(0, 12, 2)]
    inst = parse_instance(dict(teams=teams, legs=legs, scored=["K3"], tv_picks=picks))
    best = search.Best(inst, lambda r: pytest.fail("unexpected answer"), [], 80)
    trials = []
    opened = []

    def trial(s, cb, nominal, maximum, floor):
        assert not cb.sm.m.validate()
        trials.append((cb.sm.cap, cb.sm.exceptions, bool(cb.sm.table_sizes), nominal, maximum))
        return cp_model.UNKNOWN

    monkeypatch.setattr(search, "time", SimpleNamespace(monotonic=lambda: 0.0))
    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    monkeypatch.setattr(search, "K3_EXCEPTIONS", True)
    monkeypatch.setattr(search, "ADAPTIVE_TIME", True)
    monkeypatch.setattr(pairs, "K3_TABLES", True)
    monkeypatch.setattr(search, "_timed_trial", trial)
    monkeypatch.setattr(search, "open_search", lambda *args: opened.append("full"))
    search._improve_quality(inst, best, lambda: 10, 2)
    if legs == 1:
        assert [x[:3] for x in trials] == [(2, None, False), (3, None, False), (4, None, False)]
        assert trials[0][3:] == (6.0, 6.0)
    else:
        assert [x[:2] for x in trials] == [(2, None), (3, 1), (3, 2), (3, None), (4, None)]
        assert trials[0][2] and trials[0][3] == pytest.approx(8 * 0.58)
        assert trials[0][3] < trials[0][4] <= 8
    assert opened == ["full"]


def test_repair_scope_and_incomplete_history(monkeypatch):
    even, odd = (parse_instance(public(name)) for name in ("K23_01", "K23_02"))
    assert supported(even) and supported(odd)
    assert not v6.use_repair_pairs(even) and v6.use_repair_pairs(odd)
    monkeypatch.setattr(v6, "K23_PAIRS", "1")
    assert v6.use_repair_pairs(even)
    monkeypatch.setattr(v6, "K23_PAIRS", "0")
    assert not v6.use_repair_pairs(odd)
    odd.previous.pop()
    assert not supported(odd)
    with pytest.raises(ValueError):
        RepairPairModel(odd)
    for extra in (dict(legs=2), dict(withdrawn=["A"]), dict(scored=["K22", "K23"])):
        assert not supported(season("ABC", games(["AB", "AC", "BC"]), **extra))


def solve_pinned(sm, matches, feasible=True):
    sm.add_hint(matches)
    sm.pin(matches)
    assert not sm.m.validate()
    s = search.new_solver(5, 1)
    assert s.solve(sm.m) == (cp_model.OPTIMAL if feasible else cp_model.INFEASIBLE)
    if feasible:
        assert set(sm.decode(s.boolean_value)) == set(matches)
        assert not check_schedule(sm.inst, matches)
        assert s.objective_value == count_changes(sm.inst, matches)


@pytest.mark.parametrize("name", ["K23_01", "K23_02"])
@pytest.mark.parametrize("prune", [False, True])
def test_reference_schedule_survives_filters_and_cost_bounds(monkeypatch, name, prune):
    inst = parse_instance(public(name))
    matches = [(m["round"], m["home"], m["away"]) for m in public(name, "expected")["reference_solution"]]
    monkeypatch.setattr(v6, "K23_SLOTS", prune)
    sm = RepairPairModel(inst)
    rounds = inst.num_rounds - inst.played_rounds
    assert len(sm.pairs) + sm.eliminated == rounds * rounds * (inst.n // 2)
    assert bool(sm.eliminated) == prune
    if name == "K23_02":
        assert len(sm.pairs) <= 4332
        assert len(sm.m.proto.variables) < 8664
    sm.limit_changed_rounds(len(changed_rounds(inst, matches, pairs_only=True)), pairs_only=True)
    sm.require_change_minima(search._repair_minima(inst))
    sm.require_fewer_changes(count_changes(inst, matches) + 1)
    solve_pinned(sm, matches)


@pytest.mark.parametrize("compact", [False, True])
def test_disjoint_cycles_and_flip_outside_open_rounds(monkeypatch, compact):
    monkeypatch.setattr(v6, "K23_TWO_ROUNDS", compact)
    names = "ABCDEFGH"
    before = [(r, names[i], names[i ^ r]) for r in range(1, 8) for i in range(8) if i < (i ^ r)]
    conditions = dict(new_tv_picks=[dict(id="X", round=2, teams=["A", "B"]),
                                    dict(id="Y", round=1, teams=["E", "F"], home="F")],
                      home_forbidden=[dict(id="Z", team="A", rounds=[3])])
    inst = season(names, before, **conditions)
    # Zamiana tylko cyklu ABCD. E-F zostaje w pierwszej kolejce. W trzeciej odwracamy A-D.
    after = []
    for r, h, a in before:
        if r in (1, 2) and h in "ABCD":
            r = 3 - r
        elif (h, a) in (("E", "F"), ("A", "D")):
            h, a = a, h
        after.append((r, h, a))
    assert count_changes(inst, after) == 6
    sm = RepairPairModel(inst, free_rounds={1, 2}, allow_flips=True)
    assert sm.cycles == (2 if compact else 0)
    sm.limit_changed_rounds(2, pairs_only=True)
    solve_pinned(sm, after)
    solve_pinned(RepairPairModel(inst, free_rounds={1, 2}), after, False)
    blocked = season(names, before, **conditions, forbidden_match=[dict(id="B", teams=["C", "D"], rounds=[2])])
    sm = RepairPairModel(blocked, free_rounds={1, 2}, allow_flips=True)
    assert search.new_solver(3, 1).solve(sm.m) == cp_model.INFEASIBLE


@pytest.mark.parametrize("compact", [False, True])
def test_bye_closes_cycle_but_cost_counts_only_matches(monkeypatch, compact):
    monkeypatch.setattr(v6, "K23_TWO_ROUNDS", compact)
    before = games(["BE CD", "CA DE", "DB EA", "EC AB", "AD BC"])
    inst = season("ABCDE", before, played=1,
                  new_tv_picks=[dict(id="T", round=3, teams=["C", "A"], home="A")],
                  home_forbidden=[dict(id="Z", team="E", rounds=[4])])
    # Zmiana kolejki i gospodarza spotkania CA liczy się raz. Obie pauzy kosztują zero.
    after = games(["BE CD", "DB EA", "AC DE", "CE AB", "AD BC"])
    assert count_changes(inst, after) == 5
    for pair_limit in (False, True):
        sm = RepairPairModel(inst, free_rounds={1, 2, 3}, allow_flips=True)
        assert sm.cycles == int(compact) and sm.opened == {2, 3}
        sm.limit_changed_rounds(2, pairs_only=pair_limit)
        solve_pinned(sm, after, pair_limit)
    sm = RepairPairModel(inst, free_rounds={2, 3}, allow_flips=True)
    sm.m.add(sm.home(sm.idx["C"], 2) == 1)  # C pauzuje
    solve_pinned(sm, after, False)


@pytest.mark.parametrize("compact", [False, True])
def test_separation_from_frozen_match_and_impossible_old_date(monkeypatch, compact):
    monkeypatch.setattr(v6, "K23_TWO_ROUNDS", compact)
    inst = season("ABCD", games(["AB CD", "AC BD", "AD BC"]), played=1,
                  separated_matches=[dict(id="R", matches=[["C", "D"], ["A", "C"]], min_gap=2)])
    sm = RepairPairModel(inst)
    # K16 względem rozegranego CD wymusza AC w trzeciej kolejce.
    assert sm.eliminated >= 1
    solve_pinned(sm, games(["AB CD", "AD BC", "AC BD"]))
    wrong = games(["BA CD", "AD BC", "AC BD"])
    solve_pinned(RepairPairModel(inst), wrong, False)


@pytest.mark.parametrize("required", ["tv", "stadium", "free"])
@pytest.mark.parametrize("flip", [True, False])
def test_host_is_home_and_can_only_change_when_allowed(required, flip):
    before = games(["AB CD", "AC BD", "AD BC"])
    pick = dict(id="T", round=2, teams=["A", "C"])
    conditions = {"tv_picks": [pick]}
    if required == "tv":
        pick["home"] = "A"
    if required == "stadium":
        conditions["home_required"] = [dict(id="H", team="A", rounds=[2])]
    inst = season("ABCD", before, played=1, **conditions)
    after = games(["AB CD", "CA BD" if flip else "AC BD", "AD BC"])
    allowed = not flip or required == "free"
    assert (not check_schedule(inst, after)) == allowed
    for sm in (ScheduleModel(inst, objective=CHANGES), RepairPairModel(inst)):
        solve_pinned(sm, after, allowed)
    if allowed:
        assert count_changes(inst, after) == int(flip)


def test_mandatory_home_cannot_be_a_bye():
    inst = season("ABC", games(["AB", "AC", "BC"]), played=1,
                  home_required=[dict(id="H", team="B", rounds=[2])])
    solve_pinned(RepairPairModel(inst), inst.previous, False)
    solve_pinned(RepairPairModel(inst), games(["AB", "BC", "AC"]))


@pytest.mark.parametrize("names,rows", [("ABC", ["AB", "AC", "BC"]), ("ABCD", ["AB CD", "AC BD", "AD BC"])])
@pytest.mark.parametrize("played", [0, 1])
def test_every_feasible_repair_and_every_cost(names, rows, played):
    """Pełna enumeracja małej ligi. Przy jednej rozegranej kolejce działa model cykli."""
    inst = season(names, games(rows), played)
    expected = {}
    for order in permutations(rows):
        original = games(order)
        for mask in product((False, True), repeat=len(original)):
            matches = [(r, a, h) if flip else (r, h, a) for (r, h, a), flip in zip(original, mask)]
            if not check_schedule(inst, matches):
                expected[frozenset(matches)] = count_changes(inst, matches)

    sm = RepairPairModel(inst)
    sm.m.clear_objective()
    actual = {}

    class Collect(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            ms = sm.decode(self.boolean_value)
            lost = sum(1 - self.value(x) for row in sm.kept.values() for x in row)
            actual[frozenset(ms)] = lost

    assert not sm.m.validate()
    s = search.new_solver(5, 1)
    s.parameters.enumerate_all_solutions = True
    assert s.solve(sm.m, Collect()) == cp_model.OPTIMAL
    assert expected and actual == expected


def test_pair_improvement_publishes_verified_answer(monkeypatch, capsys):
    monkeypatch.setattr(v6, "K23_PAIRS", "1")
    monkeypatch.setattr(search, "K23_FLIPS", True)
    inst = season("ABCD", games(["AB CD", "AC BD", "AD BC"]),
                  new_tv_picks=[dict(id="T", round=1, teams=["A", "B"], home="B")])
    published = []
    best = search.Best(inst, published.append, games(["BA DC", "CA DB", "DA CB"]))
    assert search.round_repair(inst, best, lambda: 3, 1, {1: 1})
    log = capsys.readouterr().err
    assert "K23 pairs:" in log and "K23 pairs failed" not in log
    assert best.value == 1 and not check_schedule(inst, best.matches)
    assert published[-1]["penalties"]["changes"] == 1


def test_unknown_in_capped_trials_leaves_full_search_open(monkeypatch):
    inst = season("ABC", games(["AB", "AC", "BC"]))
    seen = []

    def trial(s, cb, nominal, maximum, floor):
        assert isinstance(cb.sm, RepairPairModel)
        assert not cb.sm.m.validate()
        seen.append(cb.source)
        return cp_model.UNKNOWN

    monkeypatch.setattr(v6, "K23_PAIRS", "1")
    monkeypatch.setattr(search, "K23_FLIPS", True)
    monkeypatch.setattr(search, "_timed_trial", trial)
    monkeypatch.setattr(search, "open_search", lambda *args, **kwargs: seen.append("full"))
    search.improve(inst, games(["AB", "BC", "AC"]), lambda r: pytest.fail("unexpected answer"), lambda: 10, 1)
    assert seen == [f"repair in at most {k} rounds with pair changes" for k in range(4)] + ["full"]


def test_failed_pair_strategy_preserves_best_and_falls_back(monkeypatch):
    monkeypatch.setattr(v6, "K23_PAIRS", "1")
    inst = season("ABC", games(["AB", "AC", "BC"]))
    best = search.Best(inst, lambda r: None, inst.previous)
    attempts = []

    def strategy(inst, current, left, workers, minima, *, pairs):
        assert current is best
        attempts.append(pairs)
        if pairs:
            raise ValueError("invalid trial")
        return False

    monkeypatch.setattr(search, "_round_repair", strategy)
    assert not search.round_repair(inst, best, lambda: 3, 1)
    assert attempts == [True, False]
