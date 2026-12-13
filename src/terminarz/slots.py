"""Dostępność terminów par w K3 i K23 oraz filtry wzorców K3 bez pauz.

Bit r-1 oznacza kolejkę jesienną r. W masce wzorca jedynka oznacza dom.
Każdy filtr zakłada wszystkie warunki twarde, nigdy nie obsługuje konfliktów.
"""
from __future__ import annotations

from collections.abc import Iterable
from itertools import combinations

from . import v5
from .instance import Instance, Match

Domains = list[set[int]]


def allowed_dates(
    inst: Instance, frozen: Iterable[Match] = (),
) -> tuple[list[list[int]], list[set[tuple[int, int]]]]:
    """Maski terminów po TV, K15 i K16 oraz rezerwacje TV w kolejnych terminach.

    W K23 jedna z par K16 może mieć już ustaloną kolejkę poza oknem naprawy.
    W K3 obie rundy są reprezentowane przez terminy jesienne.
    """
    L = inst.rounds_per_leg
    full = (1 << L) - 1
    slots = [[full] * inst.n for _ in inst.teams]
    fixed = [set() for _ in range(L)]
    index = {t: i for i, t in enumerate(inst.teams)}
    booked = [0] * inst.n
    picks = {tuple(sorted((index[h], index[a]))): r - 1 for r, h, a in frozen}
    for c in inst.conditions:
        d = c.data
        if c.kind not in ("tv_picks", "forbidden_match"):
            continue
        i, j = sorted(index[t] for t in d["teams"])
        if c.kind == "tv_picks":
            k = (d["round"] - 1) % L
            fixed[k].add((i, j))
            booked[i] |= 1 << k
            booked[j] |= 1 << k
            picks[i, j] = k
            slots[i][j] &= 1 << k
        else:
            for r in d["rounds"]:
                slots[i][j] &= ~(1 << ((r - 1) % L))
    for c in inst.conditions:
        if c.kind != "separated_matches":
            continue
        x, y = [tuple(sorted(index[t] for t in pair)) for pair in c.data["matches"]]
        for pair, (i, j) in ((x, y), (y, x)):
            if pair in picks:
                for k in range(L):
                    gap = abs(k - picks[pair])
                    if inst.legs == 2:
                        gap = min(gap, L - gap)
                    if gap < c.data["min_gap"]:
                        slots[i][j] &= ~(1 << k)
    for i, j in combinations(range(inst.n), 2):
        if (i, j) not in picks:
            slots[i][j] &= ~(booked[i] | booked[j])
        slots[j][i] = slots[i][j]
    return slots, fixed


def _sides(domain: set[int], full: int) -> tuple[int, int]:
    home = away = 0
    for row in domain:
        home |= row
        away |= full ^ row
    return home, away


def _supports(row: int, rivals: list[tuple[int, int]]) -> bool:
    """Każdy rywal potrzebuje co najmniej jednej daty, dwaj nie mogą wymagać tej samej."""
    used = 0
    for home, away in rivals:
        candidates = (row & away) | (~row & home)
        if not candidates:
            return False
        if candidates.bit_count() == 1:
            if used & candidates:
                return False
            used |= candidates
    return True


def _capacity(group: set[int], domains: Domains, fixed: list[set[tuple[int, int]]],
              sides: list[tuple[int, int]]) -> None:
    """Odejmij mecze TV i zajętych graczy. Oszacuj pojemność dla każdego wiersza.

    Po ustaleniu strony klubu w danej kolejce pojemność grupy może zmaleć
    najwyżej o jeden. Maski strat pozwalają sprawdzić wiersz bez pętli po datach.
    """
    required = len(group) * (len(group) - 1) // 2
    capacity = 0
    losses = {t: [0, 0] for t in group}
    for k, games in enumerate(fixed):
        free = group.copy()
        for i, j in games:
            if i in group and j in group:
                required -= 1
            free.discard(i)
            free.discard(j)
        bit = 1 << k
        homes = sum(bool(sides[t][0] & bit) for t in free)
        aways = sum(bool(sides[t][1] & bit) for t in free)
        maximum = min(len(free) // 2, homes, aways)
        capacity += maximum
        for t in free:
            if homes == maximum and sides[t][0] & bit:
                losses[t][0] |= bit  # wyjazd t zabiera jednego możliwego gospodarza
            if aways == maximum and sides[t][1] & bit:
                losses[t][1] |= bit
    slack = capacity - required
    for t, (away_loss, home_loss) in losses.items():
        domains[t] = {row for row in domains[t]
                      if ((~row & away_loss) | (row & home_loss)).bit_count() <= slack}


def narrow(inst: Instance, domains: Domains) -> dict[tuple[int, int], int]:
    """Zawęź listy w miejscu i zwróć wymuszone terminy. Pomijamy już wybrane TV."""
    if inst.has_byes or inst.in_season:
        raise ValueError("compact K3 only")
    full = (1 << inst.rounds_per_leg) - 1
    slots, fixed = allowed_dates(inst)
    sides = [_sides(d, full) for d in domains]
    if v5.K3_CAPACITY:
        for c in inst.conditions:
            if c.kind == "security_groups":
                _capacity({inst.teams.index(t) for t in c.data["teams"]}, domains, fixed, sides)
    if not v5.K3_SLOTS:
        return {}
    # Do poprawności wystarcza jedno przejście. Drugie wykorzystuje skutki pierwszego.
    for _ in range(2):
        sides = [_sides(d, full) for d in domains]
        changed = False
        for i, domain in enumerate(domains):
            rivals = []
            for j, (home, away) in enumerate(sides):
                if i == j:
                    continue
                mask = slots[i][j]
                # Co najmniej dwa terminy o obu możliwych kierunkach nie wymuszą daty.
                if (mask & home & away).bit_count() < 2:
                    rivals.append((mask & home, mask & away))
            if rivals:
                domains[i] = {row for row in domain if _supports(row, rivals)}
                changed |= len(domains[i]) != len(domain)
        if not changed:
            break
    sides = [_sides(d, full) for d in domains]
    forced = {}
    for i, j in combinations(range(inst.n), 2):
        h, a = sides[i]
        u, v = sides[j]
        mask = slots[i][j] & ((h & v) | (a & u))
        if not mask:
            domains[i].clear()
            return {}
        if mask.bit_count() == 1 and (i, j) not in fixed[mask.bit_length() - 1]:
            forced[i, j] = mask.bit_length()
    return forced
