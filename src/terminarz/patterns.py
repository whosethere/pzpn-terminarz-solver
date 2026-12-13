"""Dom/wyjazd, potem mecze. Logiczna dekompozycja Bendersa dla parzystej ligi.

Pierwszy model pomija zmienne meczów. Drugi sprawdza jego decyzje jako założenia
w zwykłym modelu wszystkich warunków twardych. Po dowodzie sprzeczności wystarczy
wykluczyć wspólne wystąpienie decyzji z rdzenia, nawet jeśli pozostałe się zmienią.

W K3 pierwszy model jest relaksacją. W L5 ograniczamy go do wzorców z najwyżej
dwiema przerwami. Można wykorzystać znaleziony terminarz albo podpowiedź do
pełnego modelu. Nie wyprowadzamy dolnej granicy z tej ograniczonej próby.
"""
from __future__ import annotations

from itertools import combinations

from .instance import Condition, Instance
from .model import QUALITY, ScheduleModel
from .venues import fixed_venues as fixed_venues

Sides = dict[tuple[int, int], int]  # (indeks drużyny, kolejka pierwszej rundy) -> dom=1


def venue_patterns(length: int, max_streak: int, fixed: dict[int, int], *, mirror: bool = False):
    """Do dwóch przerw w rundzie. Maksymalnie 212 układów dla 15 kolejek i 508 dla 23."""
    for count in range(3):
        for repeats in combinations(range(2, length + 1), count):
            for first in (0, 1):
                row = [first]
                streak = 1
                for r in range(2, length + 1):
                    same = r in repeats
                    streak = streak + 1 if same else 1
                    if streak > max_streak:
                        break
                    row.append(row[-1] if same else 1 - row[-1])
                else:
                    if mirror and row[-1] != row[0]:
                        # Pierwsza kolejka rewanżowa ma przeciwną stronę do row[0].
                        prefix = row.index(row[-1])
                        if prefix + streak > max_streak:
                            continue
                    if all(row[r - 1] == side for r, side in fixed.items()):
                        yield tuple(row)


class PatternModel(ScheduleModel):
    """Model pomocniczy wyłącznie dla celu złożonego z liczby przerw."""

    def __init__(self, inst: Instance):
        if (inst.has_byes or inst.in_season or inst.scored not in (["K3"], ["L5"])
                or inst.travel is not None or not 4 <= inst.n <= 26):
            raise ValueError("unsupported pattern instance")
        self.restricted = inst.scored == ["L5"]
        if self.restricted and (inst.n != 16 or inst.legs != 1):
            raise ValueError("L5 patterns require 16 teams and one leg")
        super().__init__(inst, objective=QUALITY, exact_breaks=16 if self.restricted else None)
        # Są tylko dwa naprzemienne wzorce. To samo wynika z porównań par,
        # ale postać liniowa pozwala ograniczyć rozkład przerw już na starcie.
        alternating = []
        for t in range(self.N):
            flag = self.m.new_bool_var(f"alternating_{t}")
            internal = sum(self.breaks[t, r] for r in range(2, self.L + 1))
            self.m.add(internal == 0).only_enforce_if(flag)
            self.m.add(internal >= 1).only_enforce_if(flag.negated())
            alternating.append(flag)
        self.m.add(sum(alternating) <= 2)

    def _build_core(self) -> None:
        rounds = range(1, self.L + 1)
        teams = range(self.N)
        for r in rounds:
            for t in teams:
                self.h[t, r] = self.m.new_bool_var(f"side_{t}_{r}")
            self.m.add(sum(self.h[t, r] for t in teams) == self.N // 2)

        # Jeśli TV zajmuje jedną z drużyn, ta para nie zagra w tej kolejce.
        # Wiosenny termin rezerwuje również odpowiadający mu termin jesienny.
        busy = {}
        banned = set()
        fixed = {t: {} for t in teams}
        for c in self.inst.conditions:
            d = c.data
            if c.kind == "tv_picks":
                a, b = self._pair(d["teams"])
                r = (d["round"] - 1) % self.L + 1
                busy[a, r], busy[b, r] = b, a
                if self.restricted and d.get("home") is not None:
                    for t in (a, b):
                        fixed[t][r] = int(self.inst.teams[t] == d["home"])
            elif c.kind == "forbidden_match":
                a, b = sorted(self._pair(d["teams"]))
                banned.update((a, b, (r - 1) % self.L + 1) for r in d["rounds"])
            elif self.restricted and c.kind in ("home_forbidden", "home_required"):
                for r in d["rounds"]:
                    fixed[self.idx[d["team"]]][r] = int(c.kind == "home_required")

        if self.restricted:
            for t in teams:
                rows = list(venue_patterns(self.L, self.inst.max_streak, fixed[t]))
                self.m.add_allowed_assignments([self.h[t, r] for r in rounds], rows)

        # W co najmniej jednym dostępnym terminie strony muszą być różne.
        # Dwie liczby binarne są równe dokładnie wtedy, gdy zgadza się każdy bit.
        for a, b in combinations(teams, 2):
            slots = [r for r in rounds if busy.get((a, r), b) == b and busy.get((b, r), a) == a
                     and (a, b, r) not in banned]
            self.m.add(sum((1 << k) * (self.h[a, r] - self.h[b, r])
                           for k, r in enumerate(slots)) != 0)

    def _add_condition(self, c: Condition, keep=None) -> None:
        if c.kind == "tv_picks":
            d = c.data
            a, b = self._pair(d["teams"])
            r = d["round"]
            self.m.add(self.home(a, r) + self.home(b, r) == 1)
            if d.get("home") is not None:
                self.m.add(self.home(self.idx[d["home"]], r) == 1)
        elif c.kind not in ("forbidden_match", "separated_matches"):
            super()._add_condition(c, keep)
        # K15 i K16 w całości sprawdzi model przydzielający mecze.

    def sides(self, solver) -> Sides:
        return {key: int(solver.boolean_value(var)) for key, var in self.h.items()}

    def exclude(self, conflict: Sides) -> None:
        """Zakazujemy tylko koniunkcji założeń, które razem prowadzą do sprzeczności."""
        if not conflict:
            raise ValueError("empty pattern conflict")
        self.m.add_bool_or([self.h[key].negated() if bit else self.h[key]
                            for key, bit in conflict.items()])


class FixtureModel(ScheduleModel):
    """Pełne warunki bez celu. Jeden model obsługuje kolejne układy dom/wyjazd."""

    def assume(self, sides: Sides) -> None:
        self.m.clear_assumptions()
        self.assumed = {}
        literals = []
        for key, bit in sides.items():
            literal = self.h[key] if bit else self.h[key].negated()
            literals.append(literal)
            self.assumed[literal.index] = (key, bit)
        self.m.add_assumptions(literals)

    def conflict(self, solver) -> Sides:
        indices = solver.sufficient_assumptions_for_infeasibility()
        return dict(self.assumed[i] for i in indices)
