"""V4. Porównanie różnych zapisów tych samych warunków na przypiętych terminarzach."""
from __future__ import annotations

import json
from itertools import groupby, product
from pathlib import Path
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from terminarz import model, pairs, search, v6
from terminarz.check import check_schedule
from terminarz.inseason import complete_history
from terminarz.instance import parse_instance
from terminarz.model import CHANGES, ScheduleModel, count_breaks, count_changes
from terminarz.pairs import PairScheduleModel
from terminarz.patterns import fixed_venues, venue_patterns


def games(rows, mirror=False):
    first = [(r, h, a) for r, row in enumerate(rows, 1) for h, a in row.split()]
    return first + [(r + len(rows), a, h) for r, h, a in first] if mirror else first


def pin(sm, matches, feasible=True):
    sm.pin(matches)
    assert not sm.m.validate()
    s = search.new_solver(3, 1)
    assert s.solve(sm.m) == (cp_model.OPTIMAL if feasible else cp_model.INFEASIBLE)
    if feasible:
        assert set(sm.decode(s.boolean_value)) == set(matches)
    return s


@pytest.mark.parametrize("streak", [1, 2, 3])
def test_venue_tables_include_all_and_only_correct_rows(streak):
    # Niezależnie wyliczamy wszystkie układy krótkiej rundy razem ze stykiem.
    expected = set()
    for row in product((0, 1), repeat=7):
        if row[1] or sum(a == b for a, b in zip(row, row[1:])) > 2:
            continue
        season = row + tuple(1 - b for b in row)
        if max(len(list(g)) for _, g in groupby(season)) <= streak:
            expected.add(row)
    assert set(venue_patterns(7, streak, {2: 0}, mirror=True)) == expected
    assert len(set(venue_patterns(23, 3, {}, mirror=True))) == 508


@pytest.mark.parametrize("tables,profile", list(product((False, True), repeat=2)))
@pytest.mark.parametrize("last,cost", [("AD CB", 8), ("DA BC", 12)])
def test_mirrored_tables_filter_both_teams_and_keep_exact_cost(monkeypatch, tables, profile, last, cost):
    monkeypatch.setattr(pairs, "K3_TABLES", tables)
    monkeypatch.setattr(pairs, "K3_PROFILE", profile)
    monkeypatch.setattr(model, "H5_MIRROR", True)
    inst = parse_instance({
        "teams": list("ABCD"), "legs": 2, "scored": ["K3"],
        "security_pairs": [{"id": "P", "teams": ["A", "B"]}],
        "tv_picks": [{"id": "T", "round": 4, "teams": ["A", "B"], "home": "B"}],
        "home_forbidden": [{"id": "F", "team": "B", "rounds": [5]}],
        "home_required": [{"id": "R", "team": "C", "rounds": [1]}],
    })
    ms = games(["AB CD", "CA BD", last], mirror=True)
    assert fixed_venues(inst) == {"A": {1: 1}, "B": {1: 0, 2: 1}, "C": {1: 1}, "D": {}}
    assert not check_schedule(inst, ms)
    sm = PairScheduleModel(inst, cap=2)
    assert sm.table_sizes == ([2, 4, 8] if tables else [])
    s = pin(sm, ms)
    assert s.objective_value == s.value(sm.break_cost) == count_breaks(inst, ms) == cost


@pytest.mark.parametrize("third,needed", [("AD FB EC", 1), ("AD BF EC", 2)])
def test_only_selected_teams_can_have_three_breaks(monkeypatch, third, needed):
    monkeypatch.setattr(pairs, "K3_TABLES", True)
    inst = parse_instance({"teams": list("ABCDEF"), "scored": ["K3"], "max_streak": 5})
    ms = games(["AB CD EF", "AC BE DF", third, "AE DB CF", "FA BC DE"])
    assert not check_schedule(inst, ms)
    pin(PairScheduleModel(inst, cap=2), ms, False)
    for exceptions in (1, 2):
        sm = PairScheduleModel(inst, cap=3, exceptions=exceptions)
        assert not sm.table_sizes
        s = pin(sm, ms, exceptions >= needed)
        if exceptions >= needed:
            assert s.objective_value == count_breaks(inst, ms)


def test_exception_steps_end_in_unrestricted_search(monkeypatch):
    monkeypatch.setattr(v6, "K3_SINGLE_V3", False)
    inst = parse_instance({"teams": list("ABCDEFGHIJKL"), "scored": ["K3"]})
    best = search.Best(inst, lambda r: pytest.fail("unexpected publication"), [], 40)
    seen = []

    def trial(solver, cb, nominal, maximum, floor):
        assert not cb.sm.m.validate()
        assert 0 < nominal <= maximum <= 8.01
        seen.append((cb.sm.cap, cb.sm.exceptions))
        return cp_model.UNKNOWN

    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    monkeypatch.setattr(search, "K3_EXCEPTIONS", True)
    monkeypatch.setattr(search, "ADAPTIVE_TIME", True)
    monkeypatch.setattr(search, "_timed_trial", trial)
    monkeypatch.setattr(search, "open_search", lambda *args: seen.append("full"))
    search._improve_quality(inst, best, lambda: 10, 1)
    assert seen == [(2, None), (3, 1), (3, 2), (3, None), (4, None), "full"]


@pytest.mark.parametrize("objective", [None, CHANGES])
def test_only_unplayed_matches_have_variables(monkeypatch, objective):
    folder = Path(__file__).resolve().parents[1] / "pakiet" / "tests" / "K23"
    inst = parse_instance(json.loads((folder / "K23_02.input.json").read_text(encoding="utf-8")))
    assert complete_history(inst)
    monkeypatch.setattr(model, "K23_COMPACT", True)
    sm = ScheduleModel(inst, objective=objective)
    assert len(sm.x) == 8664 and len(sm.fixed) == 72
    assert all(r > 6 for _, _, r in sm.x)
    assert not sm.m.validate()
    monkeypatch.setattr(model, "K23_COMPACT", False)
    assert len(ScheduleModel(inst, objective=objective).x) == 15000


def repair(teams, rows, streak=5):
    return parse_instance({
        "teams": list(teams), "mode": "in_season", "played_rounds": 1, "allow_byes": True,
        "scored": ["K23"], "max_streak": streak,
        "previous_schedule": [dict(round=r, home=h, away=a) for r, h, a in games(rows)],
    })


@pytest.mark.parametrize("compact,bounds", list(product((False, True), repeat=2)))
@pytest.mark.parametrize("teams,rows,cost", [("ABC", ["AB", "AC", "BC"], 2),
                                           ("ABCD", ["AB CD", "CA BD", "AD CB"], 4)])
def test_pair_cost_with_and_without_a_moving_bye(monkeypatch, compact, bounds, teams, rows, cost):
    monkeypatch.setattr(model, "K23_COMPACT", compact)
    monkeypatch.setattr(model, "K23_PAIR_BOUNDS", bounds)
    inst = repair(teams, rows)
    ms = games([rows[0], rows[2], rows[1]])
    sm = ScheduleModel(inst, objective=CHANGES)
    sm.limit_changed_rounds(2, pairs_only=True)
    sm.require_fewer_changes(cost + 1)
    s = pin(sm, ms)
    assert s.objective_value == count_changes(inst, ms) == cost
    assert bool(sm.pair_changed) == bounds
    if bounds:
        assert all(s.boolean_value(x) for x in sm.pair_changed.values())
        assert sum(s.value(x) for x in sm.bye_changes) == (2 if inst.has_byes else 0)


def test_flipping_host_does_not_consume_a_pair_change(monkeypatch):
    monkeypatch.setattr(model, "K23_PAIR_BOUNDS", True)
    inst = repair("ABCD", ["AB CD", "CA BD", "AD CB"])
    sm = ScheduleModel(inst, objective=CHANGES)
    sm.limit_changed_rounds(0, pairs_only=True)
    sm.require_fewer_changes(2)
    s = pin(sm, games(["AB CD", "AC BD", "AD CB"]))
    assert s.objective_value == 1
    assert all(not s.boolean_value(x) for x in sm.pair_changed.values())


def test_compact_keeps_played_round_in_streak_and_rejects_bad_history(monkeypatch):
    monkeypatch.setattr(model, "K23_COMPACT", True)
    monkeypatch.setattr(model, "K23_PAIR_BOUNDS", True)
    inst = repair("ABCD", ["AB CD", "CA DB", "AD BC"], streak=2)
    pin(ScheduleModel(inst), games(["AB CD", "AC BD", "AD CB"]), False)
    inst.previous[-1] = inst.previous[0]
    assert not complete_history(inst)
    sm = ScheduleModel(inst, objective=CHANGES)
    assert not sm.fixed and not sm.pair_changed


@pytest.mark.parametrize("progress,extend", [((0, 0, 40), False), ((1, 7, 40), False),
                                            ((3, 7, 40), True), ((1, 7, 12), True),
                                            ((3, 10, 10), False)])
def test_time_decision_depends_on_frequency_recency_and_gap(progress, extend):
    assert search._productive(progress, now=10, elapsed=10, floor=10) is extend


@pytest.mark.parametrize("improving", [True, False])
def test_time_extension_and_timer_cleanup_without_waiting(monkeypatch, improving):
    events = []

    class Timer:
        def __init__(self, delay, fn):
            assert delay == 2
            self.fn = fn

        def start(self):
            self.fn()

        def cancel(self):
            events.append("cancel")

        def join(self):
            events.append("join")

    monkeypatch.setattr(search.threading, "Timer", Timer)
    monkeypatch.setattr(search.time, "monotonic", lambda: 10)
    s = SimpleNamespace(solve=lambda m, cb: cp_model.UNKNOWN, stop_search=lambda: events.append("stop"))
    cb = SimpleNamespace(sm=SimpleNamespace(m=None), source="trial", progress=(int(improving), 10, 20))
    assert search._timed_trial(s, cb, 2, 3, 10) == cp_model.UNKNOWN
    assert events == ([] if improving else ["stop"]) + ["cancel", "join"]
