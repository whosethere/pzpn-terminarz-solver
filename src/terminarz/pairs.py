"""Eksperymentalny model optymalizacji K3 dla lig parzystych.

Jedna zmienna na parę i kolejkę. Kierunek meczu wynika z dwóch zmiennych dom/wyjazd.
Reguły pochodzą z ScheduleModel. W próbie z limitem dwóch przerw i lustrem można
wyrazić ten sam koszt przez liczbę drużyn z zerem i dwiema przerwami jesienią.
Model służy tylko do poprawy zapisanego terminarza.
"""
from __future__ import annotations

import os
from collections.abc import Iterable

from . import slots, v5
from .instance import Instance, Match
from .model import QUALITY, ScheduleModel
from .patterns import venue_patterns
from .venues import BreakPlan, fixed_venues, propagate

K3_SKIP_STREAKS = os.getenv("TERMINARZ_K3_SKIP_STREAKS", "1") != "0"
K3_TABLES = os.getenv("TERMINARZ_K3_TABLES", "1") != "0"
K3_PROFILE = os.getenv("TERMINARZ_K3_PROFILE", "1") != "0"


class PairScheduleModel(ScheduleModel):
    def __init__(self, inst: Instance, *, cap: int | None = None, exceptions: int | None = None,
                 plan: BreakPlan | None = None, limits: dict[str, int] | None = None,
                 use_tables: bool = True):
        if inst.has_byes or inst.in_season or inst.scored != ["K3"]:
            raise ValueError("pair model requires a standalone K3 instance")
        if exceptions is not None and (cap != 3 or exceptions not in (1, 2)):
            raise ValueError("exceptions require cap=3 and one or two exceptions")
        self.cap = cap
        self.exceptions = exceptions
        super().__init__(inst, objective=QUALITY)
        self.break_cost = sum(self.breaks.values())
        self.table_sizes = []
        self.forced_slots = 0
        self.venue_limits = limits or {}
        tables = use_tables and cap == 2 and K3_TABLES and self.N <= 26
        fixed = plan.fixed if plan is not None else None
        if limits and fixed is not None and v5.VENUE_PROPAGATION:
            fixed = {t: dict(row) for t, row in fixed.items()}
            # Wnioski zależne od celu nie mogą przejść do następnego modelu.
            try:
                propagate(inst, fixed, limits)
            except ValueError:
                # Pełne warunki nadal są w modelu. Najwyżej stracimy skrót.
                fixed = plan.fixed
        if plan is not None:
            for i, t in enumerate(inst.teams):
                if plan.minimum[t] or (limits and limits[t] < (cap or self.L)):
                    count = sum(self.breaks[i, r] for r in range(2, self.L + 1))
                    if plan.minimum[t]:
                        self.m.add(count >= plan.minimum[t])
                    if limits and limits[t] < (cap or self.L):
                        self.m.add(count <= limits[t])
                if fixed and v5.VENUE_PROPAGATION and not tables:
                    for r, bit in fixed[t].items():
                        self.m.add(self.h[i, r] == bit)
        if tables:
            self._add_venue_tables(fixed)
        if cap == 2 and self.full_mirror and K3_PROFILE:
            # 0, 1 i 2 przerwy jesienią kosztują odpowiednio 0, 3 i 4 w sezonie.
            zero, two = self._break_profile()
            self.m.add(sum(zero) <= 2)  # są tylko dwa różne układy naprzemienne
            self.break_cost = 3 * (self.N - sum(zero)) + sum(two)
            self.m.minimize(self.break_cost)
        elif cap == 2 and not self.full_mirror and plan is not None and v5.K3_ENDPOINTS:
            zero, two = self._break_profile()
            self._single_leg_endpoints(zero, two)
        elif exceptions is not None:
            extra = []
            for t in range(self.N):
                third = self.m.new_bool_var(f"third_{t}")
                autumn = sum(self.breaks[t, r] for r in range(2, self.L + 1))
                self.m.add(autumn <= 2 + third)
                self.m.add(autumn == 3).only_enforce_if(third)
                extra.append(third)
            self.m.add(sum(extra) <= exceptions)
        elif cap is not None:
            for t in range(self.N):
                self.m.add(sum(self.breaks[t, r] for r in range(2, self.L + 1)) <= cap)

    def _single_leg_endpoints(self, zero, two) -> None:
        """Bez przerw najwyżej jeden klub na każdy start. H5 nie wymusza tu lustra."""
        starts = []
        for i, z in enumerate(zero):
            home = self.m.new_bool_var(f"alternating_home_{i}")
            self.m.add(home <= z)
            self.m.add(home <= self.h[i, 1])
            self.m.add(home >= z + self.h[i, 1] - 1)
            starts.append(home)
        self.m.add(sum(starts) <= 1)
        self.m.add(sum(zero) - sum(starts) <= 1)
        for c in self.inst.conditions:
            if c.kind not in ("security_pairs", "security_groups"):
                continue
            group = [self.idx[t] for t in c.data["teams"]]
            # Jedna przerwa daje dokładnie jeden dom w dwóch skrajnych terminach.
            # Idealny start D daje dwa, idealny W lub dwie przerwy dają co najmniej 0.
            self.m.add(sum(1 - zero[i] - two[i] + 2 * starts[i] for i in group)
                       <= 2 * c.data.get("max_home", 1))

    def _add_venue_tables(self, fixed: dict[str, dict[int, int]] | None) -> None:
        """Jedna tabela na niezależny układ H5, tylko przy ścisłym limicie dwóch."""
        if fixed is not None and (v5.K3_SLOTS or v5.K3_CAPACITY or self.venue_limits):
            self._filtered_tables(fixed)
            return
        fixed = fixed if fixed is not None else fixed_venues(self.inst)
        rows = list(venue_patterns(self.L, self.inst.max_streak, {}, mirror=self.full_mirror))
        tables = {}
        for i, team in enumerate(self.inst.teams):
            sides = [self.h[i, r] for r in range(1, self.L + 1)]
            inverted = sides[0].index < 0
            if inverted:
                # H5 odwraca cały wiersz. W tabeli używamy wyłącznie dodatnich zmiennych.
                sides = [v.negated() for v in sides]
            _, required = tables.setdefault(sides[0].index, (sides, []))
            required.extend((r - 1, bit ^ inverted) for r, bit in fixed[team].items())
        for sides, required in tables.values():
            allowed = [row for row in rows if all(row[k] == bit for k, bit in required)]
            self.table_sizes.append(len(allowed))
            if not allowed:
                self.m.add_bool_or([])
                return
            self.m.add_allowed_assignments(sides, allowed)

    def _filtered_tables(self, fixed: dict[str, dict[int, int]]) -> None:
        """Maski terminów są pomocnicze. Do CP-SAT trafiają zwykłe dodatnie bity D/W."""
        full = (1 << self.L) - 1
        rows = {sum(bit << k for k, bit in enumerate(row)): row
                for row in venue_patterns(self.L, self.inst.max_streak, {}, mirror=self.full_mirror)}
        counts = {mask: sum(a == b for a, b in zip(row, row[1:])) for mask, row in rows.items()}
        domains = []
        for t in self.inst.teams:
            known = sum(1 << (r - 1) for r in fixed[t])
            homes = sum(bit << (r - 1) for r, bit in fixed[t].items())
            limit = self.venue_limits.get(t, 2)
            domains.append({mask for mask in rows if mask & known == homes and counts[mask] <= limit})
        if v5.K3_SLOTS or v5.K3_CAPACITY:
            forced = slots.narrow(self.inst, domains)
            self.forced_slots = len(forced)
            for (i, j), r in forced.items():
                self.m.add(self.meets(i, j, r) == 1)
        if v5.K3_CAPACITY:
            singles = [i for i, d in enumerate(domains) if d and all(counts[row] <= 1 for row in d)]
            self._short_windows(singles)
        tables = {}
        for i, domain in enumerate(domains):
            sides = [self.h[i, r] for r in range(1, self.L + 1)]
            if sides[0].index < 0:
                sides = [v.negated() for v in sides]
                domain = {full ^ mask for mask in domain}
            key = sides[0].index
            if key in tables:
                tables[key][1].intersection_update(domain)
            else:
                tables[key] = (sides, domain)
        for sides, domain in tables.values():
            self.table_sizes.append(len(domain))
            if not domain:
                self.m.add_bool_or([])
                return
            self.m.add_allowed_assignments(sides, [row for mask, row in rows.items() if mask in domain])

    def _short_windows(self, singles: list[int]) -> None:
        """Tylko kluby z najwyżej jedną przerwą, bez dodatkowych zmiennych."""
        if len(singles) < 3:
            return
        at = {r: sum(self.breaks[i, r] for i in singles) for r in range(2, self.L + 1)}
        for r in at:
            # Dwa możliwe początki. Powtarzający się układ narusza H3.
            self.m.add(at[r] <= 2)
            if len(singles) > 4 and r + 2 <= self.L:
                # Trzy takie same początki z przerwami w trzech kolejnych
                # miejscach wymagałyby trzech wzajemnych meczów w dwóch terminach.
                self.m.add(at[r] + at[r + 1] + at[r + 2] <= 4)

    def _add_streaks(self) -> None:
        # Cztery kolejne mecze po tej samej stronie wymagają trzech sąsiednich
        # przerw. Przy dwóch jesienią styk w lustrze jest bez przerwy. Przy jednej
        # jej kopia jest oddalona o L >= 3, więc nawet ze stykiem nie ma trzech.
        if K3_SKIP_STREAKS and self.cap == 2 and self.inst.max_streak >= 3 and self.L >= 3:
            return
        super()._add_streaks()

    def _build_core(self) -> None:
        m = self.m
        teams = range(self.N)
        rounds = range(1, self.L + 1)
        self.pairs = {}
        # Modele z limitem mają zawsze wszystkie warunki aktywne. Przy lustrze
        # H5 pozwala użyć negacji tej samej zmiennej. Pozostałe (także nakładające
        # się) warunki nadal sprawdza wspólna metoda _add_condition.
        opposite = {}
        if self.cap is not None and self.opposite_hosts:
            for c in self.inst.conditions:
                if c.kind == "security_pairs":
                    a, b = sorted(self._pair(c.data["teams"]))
                    opposite[b] = a
        for r in rounds:
            for i in teams:
                self.h[i, r] = (self.h[opposite[i], r].negated() if i in opposite
                                else m.new_bool_var(f"h_{i}_{r}"))
            m.add(sum(self.h[i, r] for i in teams) == self.N // 2)
            for i in teams:
                for j in range(i + 1, self.N):
                    game = self.pairs[i, j, r] = m.new_bool_var(f"pair_{i}_{j}_{r}")
                    if self.cap is None:
                        m.add(self.h[i, r] + self.h[j, r] == 1).only_enforce_if(game)
                    elif opposite.get(j) != i:
                        u, v = self.h[i, r], self.h[j, r]
                        m.add_bool_or([game.negated(), u, v])
                        m.add_bool_or([game.negated(), u.negated(), v.negated()])
            for i in teams:
                m.add_exactly_one(self.meets(i, j, r) for j in teams if i != j)
        for i in teams:
            for j in range(i + 1, self.N):
                m.add_exactly_one(self.pairs[i, j, r] for r in rounds)

    def meets(self, a: int, b: int, r: int):
        return self.pairs[min(a, b), max(a, b), r if r <= self.L else r - self.L]

    def hosts(self, a: int, b: int, r: int):
        # Tylko gdy warunek wymaga kierunku, np. TV wskazuje gospodarza.
        if r > self.L:
            a, b, r = b, a, r - self.L
        if (a, b, r) not in self.x:
            host = self.x[a, b, r] = self.m.new_bool_var(f"host_{a}_{b}_{r}")
            both = self.meets(a, b, r) + self.h[a, r]
            self.m.add(both == 2).only_enforce_if(host)
            self.m.add(both <= 1).only_enforce_if(host.negated())
        return self.x[a, b, r]

    def decode(self, value) -> list[Match]:
        teams = self.inst.teams
        matches = []
        for (i, j, r), game in self.pairs.items():
            if value(game):
                h, a = (i, j) if value(self.h[i, r]) else (j, i)
                matches.append((r, teams[h], teams[a]))
                if self.inst.legs == 2:
                    matches.append((r + self.L, teams[a], teams[h]))
        return sorted(matches, key=lambda match: (match[0], self.idx[match[1]]))

    def _assignment(self, matches: Iterable[Match]):
        games, homes = set(), set()
        for r, h, a in matches:
            if r <= self.L:
                i, j = self.idx[h], self.idx[a]
                games.add((min(i, j), max(i, j), r))
                homes.add((i, r))
        for variables, selected in ((self.pairs, games), (self.h, homes)):
            for key, var in variables.items():
                yield var, int(key in selected)

    def add_hint(self, matches: Iterable[Match]) -> None:
        self.m.clear_hints()
        seen = set()
        for var, value in self._assignment(matches):
            # H5 może współdzielić zmienną. Podwójna podpowiedź unieważnia model.
            if var.index >= 0 and var.index not in seen:
                self.m.add_hint(var, value)
                seen.add(var.index)

    def pin(self, matches: Iterable[Match]) -> None:
        for var, value in self._assignment(matches):
            self.m.add(var == value)
