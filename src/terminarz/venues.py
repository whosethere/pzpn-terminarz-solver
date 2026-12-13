"""Wnioskowanie o stronach gry przy wszystkich aktywnych warunkach, bez pauz.

Używane po znalezieniu poprawnego terminarza. Wnioski zależne od limitu przerw
obowiązują wyłącznie w próbie poprawy z tym limitem.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import v5
from .instance import Instance

Sides = dict[str, dict[int, int]]


def fixed_venues(inst: Instance) -> dict[str, dict[int, int]]:
    """Znane pozycje domowe. Przy pauzach 0 oznacza tylko brak gry u siebie."""
    fixed = {t: {} for t in inst.teams}
    length = inst.rounds_per_leg

    def put(team: str, r: int, home: bool) -> None:
        autumn = (r - 1) % length + 1
        bit = int(home) ^ int(r > length)
        # Wartość spoza 0/1 odrzuci każdy wzorzec w razie sprzecznych nakazów.
        fixed[team][autumn] = bit if fixed[team].get(autumn, bit) == bit else -1

    for c in inst.conditions:
        d = c.data
        if c.kind == "tv_picks" and d.get("home") is not None:
            for team in d["teams"]:
                put(team, d["round"], team == d["home"])
        elif c.kind in ("home_forbidden", "home_required"):
            for r in d["rounds"]:
                put(d["team"], r, c.kind == "home_required")
    return fixed


def propagate(inst: Instance, fixed: Sides, limits: dict[str, int] | None = None) -> None:
    """Domknij ustalone pozycje w pierwszej rundzie. Sprzeczność przerywa tylko tę próbę."""
    if inst.has_byes or inst.free_season:
        raise ValueError("venue inference requires a compact season without byes")
    L = inst.rounds_per_leg
    mirror = inst.legs == 2
    relations = []
    for c in inst.conditions:
        d = c.data
        if c.kind == "tv_picks":
            relations.append((d["teams"], [(d["round"] - 1) % L + 1], 1, 1))
        elif c.kind in ("security_pairs", "security_groups"):
            group, maximum = d["teams"], d.get("max_home", 1)
            minimum = max(0, len(group) - maximum) if mirror else 0
            relations.append((group, range(1, L + 1), minimum, maximum))
    half = inst.n // 2
    relations.append((inst.teams, range(1, L + 1), half, half))

    def put(team: str, r: int, side: int) -> None:
        key = (r - 1) % L + 1
        bit = side ^ int(r > L)
        if fixed[team].setdefault(key, bit) != bit:
            raise ValueError("conflicting sides in venue inference")

    for r, h, a in inst.previous:
        if r <= inst.played_rounds:
            put(h, r, 1)
            put(a, r, 0)
    k = inst.max_streak
    while True:
        before = sum(map(len, fixed.values()))
        for group, slots, lo, hi in relations:
            for r in slots:
                known = [fixed[t].get(r) for t in group]
                homes, unknown = known.count(1), known.count(None)
                if homes > hi or homes + unknown < lo:
                    raise ValueError("inconsistent venue count")
                if unknown and (homes == hi or homes + unknown == lo):
                    for t, bit in zip(group, known):
                        if bit is None:
                            put(t, r, int(homes < hi))
        for t, row in fixed.items():
            # H6 obejmuje styk. Okna leżące w całości wiosną są kopią jesieni.
            for start in range(1, min(L, inst.num_rounds - k) + 1):
                missing, seen = None, None
                for r in range(start, start + k + 1):
                    bit = row.get((r - 1) % L + 1)
                    if bit is None:
                        if missing is not None:
                            break
                        missing = r
                    else:
                        bit ^= int(r > L)
                        if seen is not None and bit != seen:
                            break
                        seen = bit
                else:
                    if missing is not None and seen is not None:
                        put(t, missing, 1 - seen)
            if limits is not None and row:
                # Między znanymi stronami dodatkowe przerwy pojawiają się parami.
                points = sorted(row)
                spare = limits[t] - minimum_breaks(row)
                if spare < 0:
                    raise ValueError("too few breaks for fixed sides")
                if spare == 0:
                    for r in range(1, points[0]):
                        put(t, r, row[points[0]] ^ ((points[0] - r) % 2))
                    for r in range(points[-1] + 1, L + 1):
                        put(t, r, row[points[-1]] ^ ((r - points[-1]) % 2))
                if spare < 2:
                    for a, b in zip(points, points[1:]):
                        if (row[a] ^ row[b]) == (b - a) % 2:
                            for r in range(a + 1, b):
                                put(t, r, row[a] ^ ((r - a) % 2))
        if sum(map(len, fixed.values())) == before:
            return


def minimum_breaks(row: dict[int, int]) -> int:
    points = sorted(row)
    return sum((row[a] ^ row[b]) != (b - a) % 2 for a, b in zip(points, points[1:]))


def cost(b: int, mirror: bool) -> int:
    return 2 * b + b % 2 if mirror else b


@dataclass
class BreakPlan:
    fixed: Sides
    minimum: dict[str, int]
    floor: int

    def limits(self, inst: Instance, target: int) -> dict[str, int]:
        """Górny limit b dla każdego klubu z budżetu całej ligi.

        Odliczamy wyłącznie udowodnione dopłaty innych klubów. Granica z grup
        uwzględnia już część z nich, więc nie dodajemy jej ponownie.
        """
        mirror = inst.legs == 2
        unit = cost(1, mirror)
        extra = {t: max(0, cost(b, mirror) - unit) for t, b in self.minimum.items()}
        spare = target - unit * (inst.n - 2) - sum(extra.values())
        if spare < 0:
            raise ValueError("target below the break budget")
        limits = {}
        for t in inst.teams:
            available = unit + spare + extra[t]
            limits[t] = max(b for b in range(inst.rounds_per_leg) if cost(b, mirror) <= available)
        if mirror:
            # Para ma b w tych samych miejscach. Dopłata za każdą następną
            # przerwę obciąża oba kluby. Działa też przy nierównych minimach.
            for c in inst.conditions:
                if c.kind == "security_pairs":
                    a, b = c.data["teams"]
                    available = unit + (spare + extra[a] + extra[b]) // 2
                    maximum = max(k for k in range(inst.rounds_per_leg) if cost(k, True) <= available)
                    limits[a] = limits[b] = min(limits[a], limits[b], maximum)
        return limits


def analyse(inst: Instance) -> BreakPlan:
    if inst.in_season or inst.has_byes:
        raise ValueError("break estimates require a compact league without byes")
    fixed = fixed_venues(inst)
    if v5.VENUE_PROPAGATION:
        propagate(inst, fixed)
    if any(x not in (0, 1) for row in fixed.values() for x in row.values()):
        raise ValueError("invalid fixed sides")
    minimum = {t: minimum_breaks(row) for t, row in fixed.items()}
    mirror = inst.legs == 2
    unit = cost(1, mirror)
    floor = unit * (inst.n - 2)
    if v5.BREAK_FLOOR:
        floor += sum(max(0, cost(b, mirror) - unit) for b in minimum.values())
        if not mirror and v5.K3_ENDPOINTS:
            floor = max(floor, group_floor(inst, fixed))
        floor += floor % 2
    return BreakPlan(fixed, minimum, floor)


def group_floor(inst: Instance, fixed: Sides) -> int:
    """Jedna runda. Każdy klub liczymy dokładnie raz, nakładające się grupy pomijamy.

    Dwa bity oznaczają zajęte wzorce naprzemienne zaczynające się W albo D.
    W całej lidze każdy taki wzorzec występuje najwyżej raz (H3).
    """
    if inst.legs != 1 or inst.has_byes or inst.in_season:
        raise ValueError("group floor requires one leg without byes")
    groups = []
    taken = set()
    for c in inst.conditions:
        if c.kind not in ("security_pairs", "security_groups"):
            continue
        teams = c.data["teams"]
        if len(teams) <= 4 and not taken.intersection(teams):
            groups.append((teams, c.data.get("max_home", 1)))
            taken.update(teams)
    groups.extend(([t], 1) for t in inst.teams if t not in taken)
    total = {0: 0}
    for group, limit in groups:
        options = _group_costs([fixed[t] for t in group], limit, inst.rounds_per_leg)
        merged = {}
        for used, old in total.items():
            for new, value in options.items():
                if not used & new:
                    mask = used | new
                    candidate = old + value
                    if mask not in merged or candidate < merged[mask]:
                        merged[mask] = candidate
        total = merged
    return min(total.values())


def _group_costs(rows: list[dict[int, int]], limit: int, length: int) -> dict[int, int]:
    """Najtańsze ciągi D/W w małej grupie. Relaksujemy przydział rywali i serie."""
    all_bits = (1 << len(rows)) - 1
    allowed = [m for m in range(all_bits + 1) if m.bit_count() <= limit]
    states = {}
    for r in range(1, length + 1):
        possible = [m for m in allowed if all(r not in row or ((m >> i) & 1) == row[r]
                                             for i, row in enumerate(rows))]
        if r == 1:
            states = {(m, all_bits): 0 for m in possible}
            continue
        nxt = {}
        for (prev, alternating), value in states.items():
            for current in possible:
                flips = current ^ prev
                key = current, alternating & flips
                candidate = value + len(rows) - flips.bit_count()
                if key not in nxt or candidate < nxt[key]:
                    nxt[key] = candidate
        states = nxt
    costs = {}
    for (last, alternating), value in states.items():
        # L jest nieparzyste, więc układ bez przerwy kończy się tam, gdzie zaczął.
        away, home = alternating & ~last, alternating & last
        if away.bit_count() > 1 or home.bit_count() > 1:
            continue
        mask = int(bool(away)) + 2 * int(bool(home))
        costs[mask] = min(costs.get(mask, value), value)
    return costs
