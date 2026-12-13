"""Zmiana w trakcie sezonu (K22, K23): co w poprzednim terminarzu trzeba ruszyć."""
from __future__ import annotations

import math
from typing import Iterable

from .instance import Instance, Match
from .venues import fixed_venues, propagate


def complete_history(inst: Instance) -> bool:
    """Czy w poprzedniej pojedynczej rundzie każda para grała raz i H2 było spełnione?

    Liczba spotkań i rozłączność w kolejce wymuszają też komplet kolejek.
    W lidze nieparzystej każda drużyna miała wówczas dokładnie jedną pauzę.
    """
    if inst.legs != 1 or inst.withdrawn or len(inst.previous) != inst.n * (inst.n - 1) // 2:
        return False
    pairs, busy = set(), set()
    for r, h, a in inst.previous:
        pair = frozenset((h, a))
        if pair in pairs or (r, h) in busy or (r, a) in busy:
            return False
        busy.update(((r, h), (r, a)))
        pairs.add(pair)
    return True


def blocked_bye_swaps(inst: Instance) -> set[tuple[int, str]]:
    """Których starych par nie da się zastąpić w pojedynkę przez zmianę pauzy?

    Klucz (kolejka, dawny gospodarz) jednoznacznie oznacza mecz. Konieczna
    jest możliwość gry pauzującego z jednym z dwóch zwolnionych przeciwników.
    """
    if not inst.has_byes or not complete_history(inst):
        return set()
    idle = {r: set(inst.teams) for r in range(inst.played_rounds + 1, inst.num_rounds + 1)}
    played, booked, banned = set(), {}, set()
    picks = {}
    for r, h, a in inst.previous:
        if r <= inst.played_rounds:
            played.add(frozenset((h, a)))
        else:
            idle[r].difference_update((h, a))
    for c in inst.conditions:
        d = c.data
        if c.kind == "tv_picks":
            a, b = d["teams"]
            r = d["round"]
            picks[frozenset((a, b))] = r
            booked[r, a], booked[r, b] = b, a
        elif c.kind == "forbidden_match":
            banned.update((r, frozenset(d["teams"])) for r in d["rounds"])

    def possible(r: int, a: str, b: str) -> bool:
        pair = frozenset((a, b))
        return (pair not in played and (r, pair) not in banned and picks.get(pair, r) == r
                and booked.get((r, a), b) == b and booked.get((r, b), a) == a)

    blocked = set()
    for r, h, a in inst.previous:
        if r in idle:
            u, = idle[r]
            if not possible(r, u, h) and not possible(r, u, a):
                blocked.add((r, h))
    return blocked


def change_minima(inst: Instance, *, check_byes: bool = False, infer_venues: bool = False) -> dict[int, int]:
    """Dolne granice K23, liczone według oryginalnej kolejki każdego starego meczu.

    Koszt dotyczy utraty konkretnej trójki (kolejka, gospodarz, gość). Liczymy ją
    raz, także gdy jednocześnie koliduje z nowym wyborem TV i zamknięciem stadionu.
    """
    if not inst.in_season or inst.free_season or "K23" not in inst.scored:
        return {}
    rows = {r: [] for r in range(inst.played_rounds + 1, inst.num_rounds + 1)}
    for r, h, a in inst.previous:
        if r in rows:
            rows[r].append((h, a))

    by_pair = {}
    for r, games in rows.items():
        if len(games) != inst.n // 2 or len({t for pair in games for t in pair}) != 2 * len(games):
            return {}  # nie zakładamy kompletności niepoprawnego poprzedniego terminarza
        for h, a in games:
            pair = frozenset((h, a))
            if pair in by_pair:
                return {}
            by_pair[pair] = (r, h, a)

    # Gospodarz jednoznacznie wskazuje stary mecz w swojej kolejce.
    forced = {r: set() for r in rows}
    moved = set()
    blocked = blocked_bye_swaps(inst) if check_byes else set()
    need_two = set()

    def must_move(r: int, h: str) -> None:
        forced[r].add(h)
        moved.add(r)
        if (r, h) in blocked:
            need_two.add(r)

    if infer_venues and not inst.has_byes and complete_history(inst):
        fixed = fixed_venues(inst)
        propagate(inst, fixed)
        for r, games in rows.items():
            for h, a in games:
                first, second = fixed[h].get(r), fixed[a].get(r)
                if first is not None and first == second:
                    must_move(r, h)
                elif first == 0 or second == 1:
                    forced[r].add(h)
    groups = []
    for condition in inst.conditions:
        d = condition.data
        if condition.kind == "tv_picks":
            r, pair = d["round"], frozenset(d["teams"])
            old = by_pair.get(pair)
            if old and old[0] != r:
                must_move(old[0], old[1])
            for h, a in rows.get(r, ()):
                if {h, a} == pair:
                    if d.get("home") not in (None, h):
                        forced[r].add(h)
                elif h in pair or a in pair:
                    must_move(r, h)
        elif condition.kind == "forbidden_match":
            old = by_pair.get(frozenset(d["teams"]))
            if old and old[0] in d["rounds"]:
                must_move(old[0], old[1])
        elif condition.kind in ("home_forbidden", "home_required"):
            for r in d["rounds"]:
                if r not in rows:
                    continue
                required = condition.kind == "home_required"
                for h, a in rows[r]:
                    if (a if required else h) == d["team"]:
                        forced[r].add(h)
                if required and all(d["team"] not in game for game in rows[r]):
                    moved.add(r)  # dotychczasowa pauza musi przypaść innej drużynie
        elif condition.kind in ("security_pairs", "security_groups"):
            groups.append((set(d["teams"]), d.get("max_home", 1)))

    minima = {}
    for r, games in rows.items():
        count = len(forced[r])
        available = {h for h, _ in games} - forced[r]
        for members, limit in groups:
            excess = len(available & members) - limit
            if excess > 0:
                count += excess
                available -= members  # kolejne grupy mogą użyć tylko rozłącznych meczów
        # W pełnym skojarzeniu wymiana jednej pary wymaga ruszenia drugiej.
        # Przy pauzie jeden stary mecz może wystarczyć.
        if r in moved:
            count = max(count, 1 if inst.has_byes and r not in need_two else 2)
        if count:
            minima[r] = count
    return minima


def two_round_bound(inst: Instance, rounds: set[int]) -> int | float | None:
    """Dolna granica kosztu K23, gdy tylko w tych dwóch kolejkach wolno zmieniać pary.

    Dwa skojarzenia tworzą rozłączne cykle oraz przy pauzach jedną ścieżkę.
    Przeniesienie meczu wymusza przeniesienie sąsiednich, a więc całej składowej.
    Liczymy tylko prawdziwe mecze, bez pauz i bez kosztu zmian gospodarza.
    Nieskończoność oznacza sprzeczność tylko w tym wycinku. None wyłącza skrót.
    """
    if (len(rounds) != 2 or not inst.in_season or inst.free_season or "K23" not in inst.scored
            or min(rounds) <= inst.played_rounds or max(rounds) > inst.num_rounds):
        return None

    # Parser dopuszcza niepełny terminarz historyczny. Do dowodu potrzebujemy H2 i H3.
    if not complete_history(inst):
        return None
    where = {}
    incident = {t: set() for t in inst.teams}
    for r, h, a in inst.previous:
        pair = frozenset((h, a))
        where[pair] = r
        if r in rounds:
            incident[h].add(pair)
            incident[a].add(pair)

    move, stay = set(), set()
    for c in inst.conditions:
        if c.kind not in ("tv_picks", "forbidden_match"):
            continue
        pair = frozenset(c.data["teams"])
        old = where[pair]
        if c.kind == "tv_picks":
            new = c.data["round"]
            if old == new:
                stay.add(pair)
            elif {old, new} == rounds:
                move.add(pair)
            else:
                return math.inf
        else:
            banned = set(c.data["rounds"])
            if old in banned:
                if old not in rounds:
                    return math.inf
                move.add(pair)
            if old in rounds and (rounds - {old}) & banned:
                stay.add(pair)

    moved = set()
    while move:
        pair = move.pop()
        if pair in stay:
            return math.inf
        moved.add(pair)
        for t in pair:
            move.update(incident[t] - moved)
    return len(moved)


def touched_rounds(inst: Instance, *, pairs_only: bool = False) -> set[int]:
    """Nierozegrane kolejki, w których poprzedni terminarz łamie obecne warunki.

    Dla wyboru telewizji, który przenosi mecz, liczy się kolejka docelowa i ta, w której
    para grała dotąd. W trybie pairs_only liczymy wyłącznie pewne zmiany par.
    """
    where = {frozenset((h, a)): (r, h) for r, h, a in inst.previous}
    home_in = {(r, h) for r, h, _ in inst.previous}
    rounds: set[int] = set()
    for c in inst.conditions:
        d = c.data
        if c.kind == "tv_picks":
            before, host = where.get(frozenset(d["teams"]), (None, None))
            if before != d["round"]:
                rounds |= {d["round"], before}
            elif not pairs_only and d.get("home") and host != d["home"]:
                rounds.add(before)
        elif c.kind == "home_forbidden" and not pairs_only:
            rounds |= {r for r in d["rounds"] if (r, d["team"]) in home_in}
        elif c.kind == "home_required" and not pairs_only:
            rounds |= {r for r in d["rounds"] if (r, d["team"]) not in home_in}
        elif c.kind == "forbidden_match":
            before, _ = where.get(frozenset(d["teams"]), (None, None))
            if before in d["rounds"]:
                rounds |= {before} if pairs_only else {before - 1, before, before + 1}
    return {r for r in rounds if r is not None and inst.played_rounds < r <= inst.num_rounds}


def changed_rounds(inst: Instance, matches: Iterable[Match], *, pairs_only: bool = False) -> set[int]:
    """Nierozegrane kolejki, w których terminarz `matches` różni się od poprzedniego."""
    now, gone = set(matches), set(inst.withdrawn)
    if pairs_only:
        now |= {(r, a, h) for r, h, a in now}
    return {r for r, h, a in inst.previous
            if r > inst.played_rounds and (r, h, a) not in now and not {h, a} & gone}
