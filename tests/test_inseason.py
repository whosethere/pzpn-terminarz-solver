"""Zmiana w sezonie (K23): klocki, z których składa się `search.round_repair`.

Naprawa szuka terminarza, który rusza jak najmniej kolejek: pełny model dostaje limit
"zmień najwyżej K kolejek", a mały model (reszta zamrożona) domyka każdą poprawę. Testy
sprawdzają same klocki na jawnym teście jury K23_01, którego minimum (21 zmian) jest udowodnione.

    uv run pytest tests/test_inseason.py -q
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from ortools.sat.python import cp_model

from terminarz.inseason import changed_rounds, touched_rounds
from terminarz.instance import parse_instance
from terminarz.model import CHANGES, ScheduleModel, count_changes
from terminarz.search import new_solver

TESTS = Path(__file__).resolve().parent.parent / "pakiet" / "tests"
MINIMUM = 21  # K23_01: udowodnione przez nasz solver i przez niezależny model (tools/oracle.py)


@pytest.fixture(scope="module")
def inst():
    return parse_instance(json.loads((TESTS / "K23" / "K23_01.input.json").read_text(encoding="utf-8")))


def solve_changes(inst, *, cap=None, fewer_than=None, free_rounds=None):
    sm = ScheduleModel(inst, objective=CHANGES, free_rounds=free_rounds)
    if cap is not None:
        sm.limit_changed_rounds(cap)
    if fewer_than is not None:
        sm.require_fewer_changes(fewer_than)
    solver = new_solver(20, 2)
    status = solver.solve(sm.m)
    matches = sm.decode(solver.boolean_value) if status == cp_model.OPTIMAL else None
    return status, matches


def test_changed_rounds_lists_only_unplayed_rounds_that_differ(inst):
    """Błąd, który ten test wykryłby: domknięcie naprawy zamraża kolejkę, w której coś się zmieniło
    (wtedy mały model nie może nawet odtworzyć najlepszej naprawy)."""
    assert changed_rounds(inst, inst.previous) == set()
    r = inst.played_rounds + 2
    first = next(m for m in inst.previous if m[0] == r)
    flipped = [m for m in inst.previous if m != first] + [(r, first[2], first[1])]
    assert changed_rounds(inst, flipped) == {r}
    played = next(m for m in inst.previous if m[0] == 1)
    touched_played = [m for m in inst.previous if m != played] + [(1, played[2], played[1])]
    assert changed_rounds(inst, touched_played) == set(), "rozegrana kolejka to nie zmiana do naprawy"


def test_round_limit_is_enforced_and_does_not_cut_the_optimum(inst):
    """Limit zmienianych kolejek ma naprawdę ograniczać, a przy pełnym limicie nic nie psuć.

    Błąd, który ten test wykryłby: zmienne `open` źle powiązane z meczami (limit bez skutku albo
    limit, który odcina najlepszą naprawę i daje fałszywe "nic lepszego nie ma").
    """
    unplayed = inst.num_rounds - inst.played_rounds
    status, matches = solve_changes(inst, cap=unplayed)
    assert status == cp_model.OPTIMAL and count_changes(inst, matches) == MINIMUM
    need = len(changed_rounds(inst, matches))
    for cap in (need, need + 1):
        status, matches = solve_changes(inst, cap=cap)
        assert status == cp_model.OPTIMAL and len(changed_rounds(inst, matches)) <= cap
    # W kolejkach, w których poprzedni terminarz łamie nowe warunki, coś zmienić trzeba.
    status, _ = solve_changes(inst, cap=len(touched_rounds(inst)) - 1)
    assert status == cp_model.INFEASIBLE


def test_require_fewer_changes_is_strict(inst):
    """Błąd, który ten test wykryłby: pomyłka o jeden w "mniej zmian niż najlepsza naprawa":
    naprawa uznaje wtedy wynik równy najlepszemu za poprawę i kręci się w miejscu, albo odrzuca
    naprawę lepszą o jedną zmianę."""
    status, _ = solve_changes(inst, fewer_than=MINIMUM)
    assert status == cp_model.INFEASIBLE
    status, matches = solve_changes(inst, fewer_than=MINIMUM + 1)
    assert status == cp_model.OPTIMAL and count_changes(inst, matches) == MINIMUM


def test_small_model_in_the_rounds_of_the_best_repair_reproduces_it(inst):
    """Mały model z zamrożoną resztą ma znaleźć to samo minimum co pełny, gdy dostanie kolejki
    najlepszej naprawy; w kolejkach wskazanych przez nowe warunki naprawy nie ma wcale.

    Błąd, który ten test wykryłby: zamrożenie kolejek obejmuje też wolne kolejki albo liczy
    zmiany tylko w części meczów.
    """
    _, best = solve_changes(inst)
    assert count_changes(inst, best) == MINIMUM
    status, matches = solve_changes(inst, free_rounds=changed_rounds(inst, best))
    assert status == cp_model.OPTIMAL and count_changes(inst, matches) == MINIMUM
    assert changed_rounds(inst, matches) <= changed_rounds(inst, best)
    status, _ = solve_changes(inst, free_rounds=touched_rounds(inst))
    assert status == cp_model.INFEASIBLE
