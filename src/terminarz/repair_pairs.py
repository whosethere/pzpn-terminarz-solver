"""K23 po pierwszym zapisie. Jedna zmienna na parę i dozwolony termin.

ScheduleModel obsługuje historię, zamrożone mecze, serie, warunki twarde
i koszt utraconych trójek. Podmieniamy wyłącznie przydział otwartych par.
"""
from __future__ import annotations

from collections.abc import Iterable

from . import v6
from .inseason import complete_history
from .instance import Instance, Match
from .model import CHANGES, ScheduleModel
from .slots import allowed_dates
from .venues import fixed_venues


def supported(inst: Instance) -> bool:
    return (inst.scored == ["K23"] and inst.in_season and inst.travel is None
            and inst.change is None and not inst.host_limits and complete_history(inst))


class RepairPairModel(ScheduleModel):
    def __init__(self, inst: Instance, *, free_rounds: Iterable[int] | None = None,
                 allow_flips: bool = False):
        if not supported(inst):
            raise ValueError("pair repair requires standalone K23 with a complete one-leg history")
        if free_rounds is None:
            free_rounds = range(inst.played_rounds + 1, inst.num_rounds + 1)
        self.pairs = {}
        self.cycles = 0
        self.eliminated = 0
        # Ten sam mechanizm zamrożenia dla pełnej naprawy i dla wycinka.
        super().__init__(inst, objective=CHANGES, free_rounds=free_rounds, allow_flips=allow_flips)

    def _build_rounds(self, rounds: list[int], opponents: list[list[int]]) -> None:
        self.opened = set(rounds)
        if not rounds:
            return
        masks = self._available() if v6.K23_SLOTS else None
        for r in rounds:
            for i in range(self.N):
                self.h[i, r] = self.m.new_bool_var(f"h_{i}_{r}")
            self.m.add(sum(self.h[i, r] for i in range(self.N)) == self.N // 2)

        if v6.K23_TWO_ROUNDS and len(rounds) == 2:
            self._two_rounds(*rounds)
            # Pojedynczy zakaz ustala wybór całej składowej.
            if masks is not None:
                for (i, j, r), game in self.pairs.items():
                    if not masks[i][j] & (1 << (r - 1)):
                        self.m.add(game == 0)
                        self.eliminated += 1
        else:
            self._assign_pairs(rounds, opponents, masks)

        for (i, j, r), game in self.pairs.items():
            a, b = self.h[i, r], self.h[j, r]
            self.m.add_bool_or([game.negated(), a, b])
            self.m.add_bool_or([game.negated(), a.negated(), b.negated()])
        if self.byes:
            for r in rounds:
                for i in range(self.N):
                    self.m.add(self.h[i, r] + self.bye[i, r] <= 1)

        # Cel i ograniczenia V4/V5 korzystają z x tylko dla dawnych trójek.
        # Dla meczu przeniesionego w inne miejsce kierunek nie zmienia już kosztu.
        for r, h, a in self.inst.previous:
            if r in self.opened:
                self.hosts(self.idx[h], self.idx[a], r)

    def _available(self) -> list[list[int]]:
        frozen = (m for m in self.inst.previous if m[0] not in self.opened)
        masks, _ = allowed_dates(self.inst, frozen)
        fixed = fixed_venues(self.inst)
        # K13 może oznaczać pauzę. Gdy para gra, jeden z klubów musi być
        # gospodarzem i dokładnie jeden gościem. Dwa zera wykluczają tę parę.
        for r in self.opened:
            for side in (0, 1):
                group = [i for i, t in enumerate(self.inst.teams) if fixed[t].get(r) == side]
                for pos, i in enumerate(group):
                    for j in group[pos + 1:]:
                        masks[i][j] &= ~(1 << (r - 1))
                        masks[j][i] = masks[i][j]
        return masks

    def _assign_pairs(self, rounds: list[int], opponents: list[list[int]], masks) -> None:
        incident = {(i, r): [] for i in range(self.N) for r in rounds}
        for i, rivals in enumerate(opponents):
            for j in rivals:
                if i >= j:
                    continue
                choices = []
                for r in rounds:
                    if masks is not None and not masks[i][j] & (1 << (r - 1)):
                        self.eliminated += 1
                        continue
                    game = self.pairs[i, j, r] = self.m.new_bool_var(f"pair_{i}_{j}_{r}")
                    choices.append(game)
                    incident[i, r].append(game)
                    incident[j, r].append(game)
                # Pusta lista oznacza sprzeczność tylko w tym wycinku.
                self.m.add_exactly_one(choices)
        if self.byes:
            # Zanim dodamy zmienne, w self.bye są tylko stałe dla zamkniętych kolejek.
            paused = {i for (i, _), idle in self.bye.items() if idle}
            for i in range(self.N):
                for r in rounds:
                    if i in paused:
                        self.bye[i, r] = 0
                    else:
                        idle = self.bye[i, r] = self.m.new_bool_var(f"bye_{i}_{r}")
                        incident[i, r].append(idle)
                if i not in paused:
                    self.m.add_exactly_one(self.bye[i, r] for r in rounds)
            for r in rounds:
                self.m.add_exactly_one(self.bye[i, r] for i in range(self.N) if i not in paused)
        for choices in incident.values():
            self.m.add_exactly_one(choices)

    def _two_rounds(self, first: int, second: int) -> None:
        """Suma dwóch pełnych skojarzeń to rozłączne cykle parzyste.

        W każdej składowej są dokładnie dwa przydziały terminów. Sztuczny
        klub N gra z pauzującym. Jego krawędzie nigdy nie trafiają do kosztu.
        """
        rows = {first: [], second: []}
        for r, h, a in self.inst.previous:
            if r in rows:
                rows[r].append(tuple(sorted((self.idx[h], self.idx[a]))))
        if self.byes:
            for r, row in rows.items():
                idle, = set(range(self.N)) - {t for pair in row for t in pair}
                row.append((idle, self.N))
                for i in range(self.N):
                    self.bye[i, r] = 0

        incident = [[] for _ in range(self.N + int(self.byes))]
        for row in rows.values():
            for i, j in row:
                incident[i].append(j)
                incident[j].append(i)
        switches = {}
        for start in range(len(incident)):
            if start in switches:
                continue
            switch = self.m.new_bool_var(f"swap_{self.cycles}")
            self.cycles += 1
            pending = [start]
            while pending:
                i = pending.pop()
                if i not in switches:
                    switches[i] = switch
                    pending.extend(incident[i])
        for old, other in ((first, second), (second, first)):
            for i, j in rows[old]:
                switch = switches[i]
                if j == self.N:
                    self.bye[i, old], self.bye[i, other] = switch.negated(), switch
                else:
                    self.pairs[i, j, old], self.pairs[i, j, other] = switch.negated(), switch

    def meets(self, a: int, b: int, r: int):
        if r not in self.opened:
            return super().meets(a, b, r)
        return self.pairs.get((min(a, b), max(a, b), r), 0)

    def hosts(self, a: int, b: int, r: int):
        if r not in self.opened:
            return super().hosts(a, b, r)
        key = a, b, r
        if key not in self.x:
            game = self.meets(a, b, r)
            if isinstance(game, int):
                self.x[key] = self.m.new_constant(0)
            else:
                host = self.x[key] = self.m.new_bool_var(f"host_{a}_{b}_{r}")
                home = self.h[a, r]
                self.m.add_implication(host, game)
                self.m.add_implication(host, home)
                self.m.add_bool_or([game.negated(), home.negated(), host])
        return self.x[key]

    def decode(self, value) -> list[Match]:
        teams = self.inst.teams
        games = [(r, teams[h], teams[a]) for h, a, r in self.fixed]
        for (h, a, r), var in self.x.items():
            if r not in self.opened and value(var):  # kierunki zamrożonych par
                games.append((r, teams[h], teams[a]))
        for (i, j, r), game in self.pairs.items():
            if value(game):
                h, a = (i, j) if value(self.h[i, r]) else (j, i)
                games.append((r, teams[h], teams[a]))
        return sorted(games, key=lambda match: (match[0], self.idx[match[1]]))

    def add_hint(self, matches: Iterable[Match]) -> None:
        games, homes, playing = set(), set(), set()
        for r, h, a in matches:
            i, j = self.idx[h], self.idx[a]
            games.add((min(i, j), max(i, j), r))
            homes.add((i, r))
            playing.update(((i, r), (j, r)))
        self.m.clear_hints()
        seen = set()

        def hint(var, bit: bool) -> None:
            # W cyklu ten sam bit występuje wielokrotnie, także w negacji.
            if not isinstance(var, int) and var.index >= 0 and var.index not in seen:
                self.m.add_hint(var, int(bit))
                seen.add(var.index)

        for key, var in self.pairs.items():
            hint(var, key in games)
        for key, var in self.h.items():
            hint(var, key in homes)
        for key, var in self.bye.items():
            hint(var, key not in playing)

    def pin(self, matches: Iterable[Match]) -> None:
        on = set(matches)
        if len(on) != len(self.inst.previous):
            self.m.add_bool_or([])
            return
        for r, h, a in sorted(on):
            self.m.add(self.hosts(self.idx[h], self.idx[a], r) == 1)
