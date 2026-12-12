"""Zmiana w trakcie sezonu (K22, K23): co w poprzednim terminarzu trzeba ruszyć."""
from __future__ import annotations

from typing import Iterable

from .instance import Instance, Match


def touched_rounds(inst: Instance) -> set[int]:
    """Nierozegrane kolejki, w których poprzedni terminarz łamie obecne warunki.

    Dla wyboru telewizji, który przenosi mecz, liczy się kolejka docelowa i ta, w której
    para grała dotąd. Od tych kolejek zaczyna się naprawa (`search.round_repair`): w nich coś zmienić trzeba.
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
            elif d.get("home") and host != d["home"]:
                rounds.add(before)
        elif c.kind == "home_forbidden":
            rounds |= {r for r in d["rounds"] if (r, d["team"]) in home_in}
        elif c.kind == "home_required":
            rounds |= {r for r in d["rounds"] if (r, d["team"]) not in home_in}
        elif c.kind == "forbidden_match":
            before, _ = where.get(frozenset(d["teams"]), (None, None))
            if before in d["rounds"]:
                rounds |= {before - 1, before, before + 1}
    return {r for r in rounds if r is not None and inst.played_rounds < r <= inst.num_rounds}


def changed_rounds(inst: Instance, matches: Iterable[Match]) -> set[int]:
    """Nierozegrane kolejki, w których terminarz `matches` różni się od poprzedniego."""
    now, gone = set(matches), set(inst.withdrawn)
    return {r for r, h, a in inst.previous
            if r > inst.played_rounds and (r, h, a) not in now and not {h, a} & gone}
