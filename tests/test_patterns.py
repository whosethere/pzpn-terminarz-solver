"""Dekompozycja na wzorce dom/wyjazd i przydział spotkań."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from ortools.sat.python import cp_model

from terminarz import search
from terminarz.check import check_schedule
from terminarz.instance import parse_instance
from terminarz.model import count_breaks
from terminarz.patterns import FixtureModel, PatternModel, venue_patterns


def pattern(inst, matches):
    homes = {(r, h) for r, h, _ in matches}
    return {(i, r): int((r, t) in homes) for i, t in enumerate(inst.teams)
            for r in range(1, inst.rounds_per_leg + 1)}


def assume_master(master, sides):
    master.m.clear_assumptions()
    master.m.add_assumptions([master.h[key] if bit else master.h[key].negated()
                              for key, bit in sides.items()])


def test_pattern_generation_counts_and_filters():
    assert len(set(venue_patterns(15, 3, {}))) == 212
    assert len(list(venue_patterns(15, 1, {}))) == 2
    # Dwie przerwy wymagane między trzema meczami domowymi w odstępach 5 oraz 3.
    rows = list(venue_patterns(15, 3, {3: 1, 8: 1, 11: 1}))
    assert len(rows) == 15
    assert all(row[2] == row[7] == row[10] == 1 for row in rows)


@pytest.mark.parametrize("name", ["K3_01", "K3_02"])
def test_k3_relaxation_accepts_official_schedule_with_same_cost(name):
    folder = Path(__file__).resolve().parents[1] / "pakiet" / "tests" / "K3"
    inst = parse_instance(json.loads((folder / f"{name}.input.json").read_text(encoding="utf-8")))
    ref = json.loads((folder / f"{name}.expected.json").read_text(encoding="utf-8"))
    matches = [(m["round"], m["home"], m["away"]) for m in ref["reference_solution"]]
    master = PatternModel(inst)
    assert not master.x
    for key, bit in pattern(inst, matches).items():
        master.m.add(master.h[key] == bit)
    s = search.new_solver(3, 1)
    assert s.solve(master.m) == cp_model.OPTIMAL
    assert s.objective_value == count_breaks(inst, matches)


def test_l5_tables_admit_a_profile_other_than_two_twelve_two():
    # Tabela kołowa. Odwrócenie pierwszego meczu daje każdej drużynie po jednej przerwie.
    inst = parse_instance({"teams": list("ABCDEFGHIJKLMNOP"), "scored": ["L5"]})
    matches = []
    for k in range(15):
        fixed = (inst.teams[k], inst.teams[-1])
        h, a = fixed if k and k % 2 == 0 else fixed[::-1]
        matches.append((k + 1, h, a))
        for offset in range(1, 8):
            pair = inst.teams[(k + offset) % 15], inst.teams[(k - offset) % 15]
            h, a = pair if offset % 2 else pair[::-1]
            matches.append((k + 1, h, a))
    assert not check_schedule(inst, matches)
    assert count_breaks(inst, matches) == 16
    master = PatternModel(inst)
    for key, bit in pattern(inst, matches).items():
        master.m.add(master.h[key] == bit)
    assert search.new_solver(3, 1).solve(master.m) == cp_model.OPTIMAL
    master.require_l5_profile()
    assert search.new_solver(3, 1).solve(master.m) == cp_model.INFEASIBLE


def test_conflict_cut_excludes_bad_pattern_and_preserves_a_valid_one():
    # K16 wymusza A-D w środku. W pierwszym wzorcu w tej kolejce obie grają w domu.
    inst = parse_instance({"teams": list("ABCD"), "scored": ["K3"], "separated_matches": [
        {"id": "G", "min_gap": 2, "matches": [["A", "B"], ["A", "C"]]}]})
    bad = [(1, "A", "B"), (1, "C", "D"), (2, "A", "C"), (2, "D", "B"),
           (3, "D", "A"), (3, "B", "C")]
    good = [(r if r == 1 else 5 - r, h, a) for r, h, a in bad]
    assert not check_schedule(inst, good)
    master, fixtures = PatternModel(inst), FixtureModel(inst)
    s = search.new_solver(3, 1)
    assume_master(master, pattern(inst, bad))
    assert s.solve(master.m) == cp_model.OPTIMAL
    fixtures.assume(master.sides(s))
    assert s.solve(fixtures.m) == cp_model.INFEASIBLE
    core = fixtures.conflict(s)
    assert core and core.items() <= pattern(inst, bad).items()
    master.exclude(core)
    assert s.solve(master.m) == cp_model.INFEASIBLE
    assume_master(master, pattern(inst, good))
    assert s.solve(master.m) == cp_model.OPTIMAL
    fixtures.assume(master.sides(s))
    assert s.solve(fixtures.m) == cp_model.OPTIMAL
    assert not check_schedule(inst, fixtures.decode(s.boolean_value))


def test_two_stages_publish_a_checked_improvement():
    inst = parse_instance({"teams": list("ABCD"), "scored": ["K3"]})
    initial = [(1, "A", "B"), (1, "C", "D"), (2, "A", "C"), (2, "D", "B"),
               (3, "D", "A"), (3, "B", "C")]
    published = []
    best = search.Best(inst, published.append, initial)
    assert best.value == 4
    bound, hint = search.try_patterns(inst, best, 1, time.monotonic() + 5)
    assert bound == best.value == 2 and hint is None
    assert not check_schedule(inst, best.matches)
    assert len(published) == 1 and published[0]["penalties"]["breaks"] == 2


def test_unresolved_fixture_search_only_passes_a_hint(monkeypatch):
    inst = parse_instance({"teams": list("ABCD"), "scored": ["K3"]})
    best = search.Best(inst, lambda r: pytest.fail("unverified schedule"), [], float("inf"))
    first = search.new_solver(3, 1)

    class Timeout:
        wall_time = 0.0

        def solve(self, model):
            return cp_model.UNKNOWN

        def status_name(self, status):
            return "UNKNOWN"

    trials = iter([first, Timeout()])
    monkeypatch.setattr(search, "new_solver", lambda *args: next(trials))
    bound, hint = search.try_patterns(inst, best, 1, time.monotonic() + 5)
    assert bound == 2 and len(hint) == 12 and best.matches == []
