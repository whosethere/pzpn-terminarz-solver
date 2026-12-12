"""Rozszerzenie spoza katalogu jury (kod X1): geografia i wyjazdy w środku tygodnia.

Katalog jury nie zna położenia klubów. W prawdziwej lidze część kolejek wypada w środku
tygodnia i wtedy daleki wyjazd jest kłopotem dla drużyn i kibiców. Reguła X1 dodaje do
danych położenie klubów i listę takich kolejek:

    "travel": {
      "locations": {"Legia": [52.23, 21.01], "Lech": [52.41, 16.93], ...},   # szerokość, długość
      "midweek_rounds": [5, 14, 22, 31],
      "max_midweek_km": 400                                                  # opcjonalnie
    }

Zamiast `locations` można podać gotowe odległości drogowe:
`"distances": {"Legia": {"Lech": 310, ...}, ...}` (wystarczy jedna strona każdej pary).

Co robi reguła (działa tylko wtedy, gdy test o nią prosi: kod X1 w `scored` albo --rules X1):

* cel: jak najmniej kilometrów wyjazdów w kolejkach w środku tygodnia; w kolejności celów
  jest po warunkach miękkich, przerwach i życzeniach klubów (`ScheduleModel._add_quality_objective`),
* `max_midweek_km` to warunek twardy: w takiej kolejce nie gra się meczu, na który gość
  miałby dalej niż podany limit.

Odległość z `locations` to odległość w linii prostej (wzór haversine) zaokrąglona do kilometra;
droga jest zwykle o 20-30% dłuższa, więc limit warto podawać z zapasem albo użyć `distances`.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from .instance import Instance, Match

CODE = "X1"
EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class Travel:
    km: dict[tuple[str, str], int]  # odległość dla obu kolejności pary
    midweek: tuple[int, ...]        # kolejki w środku tygodnia (numeracja sezonu)
    max_km: int | None              # twardy limit wyjazdu w takiej kolejce

    def trip(self, home: str, away: str) -> int:
        return self.km[home, away]


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> int:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return round(2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h)))


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def parse(inst: Instance) -> Travel | None:
    """Dane reguły X1 albo None, gdy ich nie ma lub są niepełne (powód trafia do `inst.notes`)."""
    raw = inst.raw.get("travel")
    if raw is None:
        return None

    def off(why: str) -> None:
        inst.notes.append(f"travel: {why}; rule X1 ignored")

    if not isinstance(raw, dict):
        return off("must be an object")
    rounds = raw.get("midweek_rounds")
    if (not isinstance(rounds, list) or not rounds
            or not all(isinstance(r, int) and not isinstance(r, bool) and 1 <= r <= inst.num_rounds for r in rounds)):
        return off(f"'midweek_rounds' must be a non-empty list of rounds 1..{inst.num_rounds}")
    km: dict[tuple[str, str], int] = {}
    teams = inst.teams
    if isinstance(raw.get("distances"), dict):
        table = raw["distances"]
        for a in teams:
            for b in teams:
                if a == b:
                    continue
                d = (table.get(a) or {}).get(b) if isinstance(table.get(a), dict) else None
                if d is None and isinstance(table.get(b), dict):
                    d = table[b].get(a)
                if not _number(d) or d < 0:
                    return off(f"no distance between {a!r} and {b!r}")
                km[a, b] = round(d)
    else:
        where = raw.get("locations")
        if not isinstance(where, dict):
            return off("needs 'locations' or 'distances'")
        for t in teams:
            p = where.get(t)
            if not (isinstance(p, list) and len(p) == 2 and all(_number(v) for v in p)
                    and -90 <= p[0] <= 90 and -180 <= p[1] <= 180):
                return off(f"no [latitude, longitude] for {t!r}")
        for a in teams:
            for b in teams:
                if a != b:
                    km[a, b] = haversine_km(tuple(where[a]), tuple(where[b]))
    limit = raw.get("max_midweek_km")
    if limit is not None and (not _number(limit) or limit < 0):
        return off("'max_midweek_km' must be a number >= 0")
    return Travel(km=km, midweek=tuple(sorted(set(rounds))), max_km=None if limit is None else int(limit))


def midweek_trips(travel: Travel, matches: Iterable[Match]) -> list[tuple[int, str, str, int]]:
    """Wyjazdy w kolejkach w środku tygodnia: (kolejka, gospodarz, gość, kilometry), od najdłuższego."""
    days = set(travel.midweek)
    trips = [(r, h, a, travel.trip(h, a)) for r, h, a in matches if r in days]
    return sorted(trips, key=lambda t: -t[3])


def midweek_km(travel: Travel, matches: Iterable[Match]) -> int:
    return sum(t[3] for t in midweek_trips(travel, matches))
