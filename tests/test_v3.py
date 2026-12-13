"""V3. Regresje ograniczeń pomocniczych, lustra oraz naprawy dwóch kolejek."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from ortools.sat.python import cp_model

from terminarz import model, pairs, search
from terminarz.check import check_schedule
from terminarz.inseason import two_round_bound
from terminarz.instance import parse_instance
from terminarz.model import QUALITY, REPAIR, ScheduleModel, count_breaks
from terminarz.pairs import PairScheduleModel


def games(rows, legs=1):
    first = [(r, h, a) for r, row in enumerate(rows, 1) for h, a in row.split()]
    return first if legs == 1 else first + [(r + len(rows), a, h) for r, h, a in first]


def previous(matches):
    return [dict(round=r, home=h, away=a) for r, h, a in matches]


def pinned(sm, matches, feasible=True):
    sm.pin(matches)
    assert not sm.m.validate()
    s = search.new_solver(3, 1)
    status = s.solve(sm.m)
    assert status == (cp_model.OPTIMAL if feasible else cp_model.INFEASIBLE)
    return s


@pytest.mark.parametrize("parity", [True, False])
@pytest.mark.parametrize("last,total", [("AD CB", 8), ("DA BC", 12)])
def test_cap_counts_join_and_preserves_complementary_hints(monkeypatch, parity, last, total):
    # Jesień daje odpowiednio 0/0/2/2 lub 1/1/1/1. Drugi układ ma 4 przerwy na styku.
    monkeypatch.setattr(model, "K3_PARITY", parity)
    monkeypatch.setattr(model, "H5_MIRROR", True)
    inst = parse_instance({"teams": list("ABCD"), "legs": 2, "scored": ["K3"],
                           "security_pairs": [{"id": "P", "teams": ["A", "B"]}]})
    ms = games(["AB CD", "CA BD", last], 2)
    assert not check_schedule(inst, ms)
    sm = PairScheduleModel(inst, cap=2)
    assert sm.h[0, 1].index == sm.h[1, 1].negated().index
    sm.add_hint(ms)
    s = pinned(sm, ms)
    assert set(sm.decode(s.boolean_value)) == set(ms)
    assert s.objective_value == count_breaks(inst, ms) == total
    assert s.boolean_value(sm.breaks[0, 4]) == (total == 12)


def test_cap_does_not_remove_stricter_streaks_or_apply_to_looser_caps(monkeypatch):
    monkeypatch.setattr(pairs, "K3_SKIP_STREAKS", True)
    inst = parse_instance({"teams": list("ABCD"), "scored": ["K3"], "max_streak": 2})
    pinned(PairScheduleModel(inst, cap=2), games(["AB CD", "CA BD", "AD CB"]), False)
    inst = parse_instance({"teams": list("ABCDEF"), "scored": ["K3"], "max_streak": 3})
    sm = PairScheduleModel(inst, cap=3)
    for r in range(1, 5):
        sm.m.add(sm.home(0, r) == 1)
    assert search.new_solver(3, 1).solve(sm.m) == cp_model.INFEASIBLE


def test_cap_restricts_autumn_only():
    inst = parse_instance({"teams": list("ABCDEF"), "scored": ["K3"], "legs": 2, "max_streak": 10})
    ms = games(["AB CD EF", "AC BE DF", "AD BF CE", "AE BD CF", "AF BC DE"], 2)
    assert not check_schedule(inst, ms)
    pinned(PairScheduleModel(inst, cap=2), ms, False)
    s = pinned(PairScheduleModel(inst, cap=4), ms)
    assert s.objective_value == count_breaks(inst, ms)


def test_no_lp_cascade_publishes_only_checked_improvements(monkeypatch):
    monkeypatch.setattr(search, "K3_NO_LP", True)
    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    inst = parse_instance({"teams": list("ABCD"), "scored": ["K3"]})
    published = []
    best = search.Best(inst, published.append, games(["AB CD", "CA BD", "AD CB"]))
    assert best.value == 4
    search.k3_cascade(inst, best, lambda: 5, 2, 2)
    assert best.value == 2 and not check_schedule(inst, best.matches)
    assert [r["penalties"]["breaks"] for r in published] == [2]


def test_caps_never_prove_global_failure(monkeypatch):
    monkeypatch.setattr(search, "K3_EXCEPTIONS", False)
    monkeypatch.setattr(search, "ADAPTIVE_TIME", False)
    inst = parse_instance({"teams": list("ABCDEFGHIJKL"), "scored": ["K3"]})
    best = search.Best(inst, lambda r: pytest.fail("unexpected publication"), [], 40)
    seen = []
    statuses = iter([cp_model.INFEASIBLE, cp_model.UNKNOWN, cp_model.INFEASIBLE])

    class Trial:
        wall_time = 0.0
        parameters = cp_model.CpSolver().parameters

        def solve(self, m, callback):
            assert not m.validate()
            seen.append(callback.sm.cap)
            assert callback.sm.cap == self.parameters.random_seed
            return next(statuses)

        def status_name(self, status):
            return str(status)

    monkeypatch.setattr(search, "K3_CAP_SHARE", 0.8)
    monkeypatch.setattr(search, "new_solver", lambda *args: Trial())
    monkeypatch.setattr(search, "open_search", lambda *args: seen.append("full"))
    search._improve_quality(inst, best, lambda: 10, 1)
    assert seen == [2, 3, 4, "full"]
    assert best.value == 40


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("legs,second,expected", [(1, "AF", True), (2, "AF", False), (2, "AD", True)])
def test_k16_gap_checks_the_nearest_return(monkeypatch, compact, legs, second, expected):
    monkeypatch.setattr(model, "K16_ROUNDS", compact)
    inst = parse_instance({"teams": list("ABCDEF"), "legs": legs, "max_streak": 10,
                           "separated_matches": [{"id": "G", "min_gap": 2,
                                                  "matches": [list("AB"), list(second)]}]})
    ms = games(["AB CD EF", "AC BE DF", "AD BF CE", "AE BD CF", "AF BC DE"], legs)
    assert (not check_schedule(inst, ms)) == expected
    pinned(ScheduleModel(inst), ms, expected)


@pytest.mark.parametrize("gap", [1, 2])
def test_k16_removable_zero_or_impossible_gap(monkeypatch, gap):
    monkeypatch.setattr(model, "K16_ROUNDS", True)
    inst = parse_instance({"teams": list("ABCD"), "legs": 2,
                           "separated_matches": [{"id": "G", "min_gap": gap,
                                                  "matches": [list("AB"), list("CD")]}]})
    sm = ScheduleModel(inst, objective=REPAIR, removable=["G"])
    s = pinned(sm, games(["AB CD", "CA BD", "AD CB"], 2))
    assert sm.removed(s.boolean_value) == ["G"]


def test_security_equalities_require_mirror_and_no_byes(monkeypatch):
    monkeypatch.setattr(model, "H5_MIRROR", True)
    monkeypatch.setattr(model, "K17_MIRROR", True)
    inst = parse_instance({"teams": list("ABCDE"), "legs": 2, "max_streak": 10, "allow_byes": True,
                           "security_pairs": [{"id": "P", "teams": ["B", "D"]}],
                           "security_groups": [{"id": "G", "teams": list("ABCD"), "max_home": 2}]})
    ms = games(["BE CD", "CA DE", "DB EA", "EC AB", "AD BC"], 2)
    assert not check_schedule(inst, ms)
    pinned(ScheduleModel(inst), ms)
    # W pierwszej kolejce B i D są gośćmi. Jedna runda pozwala na taki układ.
    inst = parse_instance({"teams": list("ABCD"), "security_pairs": [{"id": "P", "teams": ["B", "D"]}]})
    pinned(ScheduleModel(inst), games(["AB CD", "CA BD", "AD CB"]))


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("row,allowed", [("AC BE FD", True), ("AC EB FD", False)])
def test_k17_counts_guests_as_return_hosts(monkeypatch, compact, row, allowed):
    monkeypatch.setattr(model, "K17_MIRROR", compact)
    inst = parse_instance({"teams": list("ABCDEF"), "legs": 2, "max_streak": 10,
                           "security_groups": [{"id": "G", "teams": list("ABCD"), "max_home": 2}]})
    ms = games(["AB CD EF", row, "AD BF EC", "EA BD CF", "AF BC ED"], 2)
    assert (not check_schedule(inst, ms)) == allowed
    pinned(ScheduleModel(inst), ms, allowed)
    pinned(ScheduleModel(inst, active_ids=[]), ms)


@pytest.mark.parametrize("mirror", [True, False])
def test_k8_skips_only_a_real_mirror(monkeypatch, mirror):
    monkeypatch.setattr(model, "K8_MIRROR", True)
    data = {"teams": list("ABCD"), "scored": ["K8"], "legs": 2, "max_streak": 6}
    ms = games(["AB CD", "CA DB", "AD BC"], 2)
    if not mirror:
        data.update(mode="in_season", played_rounds=0, previous_schedule=previous(ms))
        ms[-2:] = [(6, "A", "D"), (6, "B", "C")]
    sm = ScheduleModel(parse_instance(data), objective=QUALITY)
    sm.m.add(sm.relaxed["K8"] == 0)
    pinned(sm, ms, mirror)


@pytest.mark.parametrize("case,rounds,bound", [("01", {8, 13}, math.inf), ("02", {13, 17}, 24)])
def test_k23_public_cycles_are_local(case, rounds, bound, monkeypatch):
    folder = Path(__file__).resolve().parents[1] / "pakiet" / "tests" / "K23"
    inst = parse_instance(json.loads((folder / f"K23_{case}.input.json").read_text(encoding="utf-8")))
    assert two_round_bound(inst, rounds) == bound
    assert two_round_bound(inst, rounds | {11}) is None
    monkeypatch.setattr(search, "K23_CYCLES", True)
    best = search.Best(inst, lambda r: None, [], 10)
    assert search._skip_two_rounds(inst, rounds, best)
    assert not search._skip_two_rounds(inst, rounds | {11}, best)
    if case == "02":
        best.value = 25
        assert not search._skip_two_rounds(inst, rounds, best)
    inst.previous.pop()
    assert two_round_bound(inst, rounds) is None


def test_two_rounds_charge_only_forced_cycles_and_no_flips():
    # W kolejkach 1 i 2 są niezależne cykle ABCD oraz EFGH.
    names = "ABCDEFGH"
    ms = [(r, names[i], names[i ^ r]) for r in range(1, 8) for i in range(8) if i < (i ^ r)]
    data = {"teams": list(names), "mode": "in_season", "previous_schedule": previous(ms),
            "played_rounds": 0, "scored": ["K23"], "max_streak": 7,
            "new_tv_picks": [{"id": "X", "round": 2, "teams": ["A", "B"]},
                             {"id": "Y", "round": 1, "teams": ["E", "F"], "home": "F"}]}
    assert two_round_bound(parse_instance(data), {1, 2}) == 4
    data["forbidden_match"] = [{"id": "B", "teams": ["C", "D"], "rounds": [2]}]
    assert two_round_bound(parse_instance(data), {1, 2}) == math.inf
