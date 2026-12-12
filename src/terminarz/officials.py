"""Sędziowie (K27, K28) i godziny meczów (K29): obróbka gotowego terminarza.

Terminarz (lista meczów `Match = (kolejka, gospodarz, gość)`) powstaje gdzie indziej. Ten moduł
tylko dopisuje do meczów sędziego i godzinę oraz podaje modelowi terminarza te ograniczenia K29,
które zależą od tego, kto gra u siebie (`host_limits`). Jury nie ma dla tych reguł ani testów,
ani walidatora, więc jedyną specyfikacją są jednozdaniowe definicje z karty zadania. Poniżej
nasze odczytanie miejsc niejednoznacznych.

K29, godziny meczów (twardy)
  * Godziny porównujemy jako minuty od północy, nie jako napisy; w wyniku oddajemy pisownię
    z `allowed_times`. Listę porządkujemy rosnąco, a powtórzoną godzinę liczymy raz (inaczej
    powtórzenie podwajałoby pojemność godziny).
  * `latest_kickoff[drużyna][kolejka]` dotyczy stadionu tej drużyny, czyli działa tylko wtedy,
    gdy drużyna jest w tej kolejce gospodarzem. „Nie później niż” rozumiemy łącznie z podaną
    godziną. Granica nie musi być jedną z dozwolonych godzin ("13:00" dopuszcza tylko "12:30").
  * Granica wcześniejsza niż pierwsza dozwolona godzina oznacza, że drużyna nie może być w tej
    kolejce gospodarzem (`host_limits` daje wtedy krotkę z max_home = 0).
  * „Najwyżej 2 mecze o tej samej godzinie” liczymy osobno w każdej kolejce. Jeśli kolejka ma
    więcej meczów niż 2 x liczba godzin, K29 nie da się spełnić w żadnym terminarzu: nie robimy
    z tego ograniczenia dla modelu (terminarz byłby sprzeczny z powodu, który od niego nie
    zależy), tylko wpis w `inst.notes`, a `assign_kickoffs` zwraca None.

K27, obsada sędziów (twardy)
  * Każdy mecz dostaje dokładnie jednego sędziego.
  * „Drużyna ze swojego miasta” dotyczy obu drużyn meczu: gospodarza i gościa.
  * Miasta porównujemy bez rozróżniania wielkości liter i zbędnych spacji. Drużyna spoza
    `team_cities` i sędzia bez pola `city` nie mają miasta i nigdy nie kolidują.
  * K27 nie wiąże kolejek ze sobą, więc o wykonalności rozstrzyga dokładnie skojarzenie
    w grafie dwudzielnym mecze-sędziowie, liczone osobno w każdej kolejce (bez solvera).

K28, wyrównana obsada (miękki)
  * Różnicę liczymy po wszystkich sędziach z danych, także tych bez żadnego meczu.
  * „Dwie kolejne kolejki” to kolejki o numerach r i r+1. Jeśli drużyna w jednej z nich
    pauzuje, warunku dla tej pary kolejek nie ma. Naruszenie liczymy osobno dla każdej pary
    (drużyna, r -> r+1).
  * Gdy obu części nie da się spełnić naraz, najpierw zmniejszamy nadwyżkę różnicy ponad 1
    (wyrównanie jest tytułem reguły), a dopiero potem liczbę powtórek sędziego.

Dane czytamy łagodnie, tak jak inne pola reguł dodatkowych: błędna pozycja jest pomijana
i opisana w `inst.notes` (każda uwaga najwyżej raz, bo parsery są wołane z kilku miejsc).

Znaczenie None: `parse_*` zwraca None, gdy w danych nie ma użytecznego pola. `assign_kickoffs`
i `assign_referees` zwracają None także wtedy, gdy dla tego terminarza przydział nie istnieje;
powód braku sędziów podaje `referee_conflict`.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from ortools.sat.python import cp_model

from .instance import Instance, Match

PER_TIME = 2  # K29: najwyżej tyle meczów o tej samej godzinie w jednej kolejce

_TIME = re.compile(r"(\d{1,2}):(\d{2})")


def _note(inst: Instance, text: str) -> None:
    """Dopisuje uwagę do danych, o ile jeszcze jej nie ma."""
    if text not in inst.notes:
        inst.notes.append(text)


def _minutes(x: Any) -> int | None:
    """"HH:MM" -> minuty od północy; None, gdy to nie jest poprawna godzina."""
    m = _TIME.fullmatch(x.strip()) if isinstance(x, str) else None
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return int(m[1]) * 60 + int(m[2])


def _round_no(x: Any, num_rounds: int) -> int | None:
    """Numer kolejki 1..R zapisany jako liczba albo napis (klucze JSON są napisami)."""
    if isinstance(x, str) and x.strip().isdecimal():
        x = int(x)
    if isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= num_rounds:
        return x
    return None


def _by_round(matches: list[Match]) -> dict[int, list[Match]]:
    out: dict[int, list[Match]] = defaultdict(list)
    for m in matches:
        out[m[0]].append(m)
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------- K29: godziny


@dataclass(frozen=True)
class KickoffData:
    """Dane K29: dozwolone godziny (rosnąco) i najpóźniejsze godziny na stadionach bez światła."""

    times: tuple[str, ...]  # pisownia z danych
    minutes: tuple[int, ...]  # te same godziny w minutach od północy
    latest: dict[tuple[str, int], int] = field(default_factory=dict)  # (gospodarz, kolejka) -> minuty

    def slots(self, host: str, rnd: int) -> int:
        """Ile najwcześniejszych dozwolonych godzin wolno użyć, gdy `host` gra u siebie w `rnd`."""
        lim = self.latest.get((host, rnd))
        return len(self.times) if lim is None else bisect_right(self.minutes, lim)


def parse_kickoff_data(inst: Instance) -> KickoffData | None:
    """Czyta `allowed_times` i `latest_kickoff`. None, gdy nie ma żadnej poprawnej godziny."""
    raw = inst.raw
    allowed = raw.get("allowed_times")
    if allowed is None:
        if raw.get("latest_kickoff") is not None:
            _note(inst, "'latest_kickoff' given without 'allowed_times'; K29 ignored")
        return None
    if not isinstance(allowed, list):
        _note(inst, "'allowed_times' is not a list; K29 ignored")
        return None
    by_minute: dict[int, str] = {}
    for k, t in enumerate(allowed):
        mins = _minutes(t)
        if mins is None:
            _note(inst, f"allowed_times[{k}] ignored: {t!r} is not a time 'HH:MM'")
        else:
            by_minute.setdefault(mins, t.strip())
    if not by_minute:
        _note(inst, "'allowed_times' has no valid time; K29 ignored")
        return None
    minutes = tuple(sorted(by_minute))
    data = KickoffData(times=tuple(by_minute[m] for m in minutes), minutes=minutes)

    per_round = inst.n // 2
    if per_round > PER_TIME * len(minutes):
        _note(inst, f"K29: {per_round} matches per round but only {PER_TIME * len(minutes)} kickoff slots "
                    f"({len(minutes)} allowed times x {PER_TIME}); kickoff times cannot be assigned")

    latest = raw.get("latest_kickoff")
    if latest is None:
        return data
    if not isinstance(latest, dict):
        _note(inst, "'latest_kickoff' is not an object; kickoff limits ignored")
        return data
    teams = set(inst.teams)
    for team, per_team in latest.items():
        if team not in teams:
            _note(inst, f"latest_kickoff[{team!r}] ignored: unknown team")
            continue
        if not isinstance(per_team, dict):
            _note(inst, f"latest_kickoff[{team!r}] ignored: expected an object round -> time")
            continue
        for rk, t in per_team.items():
            rnd, mins = _round_no(rk, inst.num_rounds), _minutes(t)
            if rnd is None or mins is None:
                _note(inst, f"latest_kickoff[{team!r}][{rk!r}] ignored: needs a round 1..{inst.num_rounds} "
                            f"and a time 'HH:MM'")
                continue
            data.latest[team, rnd] = mins
    return data


def host_limits(inst: Instance) -> list[tuple[int, list[str], int]]:
    """K29 jako ograniczenia dla modelu terminarza: krotki (kolejka, drużyny, max_home).

    Krotka znaczy: w tej kolejce najwyżej `max_home` z podanych drużyn może grać u siebie.
    Przy godzinach T1 < ... < Tk i 2 meczach na godzinę gospodarze, których granica w danej
    kolejce jest wcześniejsza niż T(j+1), mieszczą się tylko w T1..Tj, więc u siebie może grać
    najwyżej 2*j z nich (j = 0: żaden). Terminarz spełnia wszystkie krotki dokładnie wtedy, gdy
    `assign_kickoffs` znajduje godziny (o ile kolejka w ogóle mieści się w 2*k miejscach).
    Zwracamy tylko krotki, które coś ograniczają.
    """
    data = parse_kickoff_data(inst)
    if data is None:
        return []
    k, per_round = len(data.times), inst.n // 2
    order = {t: i for i, t in enumerate(inst.teams)}
    limited: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for team, rnd in data.latest:
        d = data.slots(team, rnd)
        if d < k:
            limited[rnd].append((d, team))
    out: list[tuple[int, list[str], int]] = []
    for rnd in sorted(limited):
        prev: list[str] | None = None
        for j in range(k):
            group = sorted((t for d, t in limited[rnd] if d <= j), key=order.__getitem__)
            cap = PER_TIME * j
            # Ta sama grupa z mniejszym limitem już jest na liście; mała grupa niczego nie ogranicza.
            if group != prev and len(group) > cap and per_round > cap:
                out.append((rnd, group, cap))
            prev = group
    return out


def assign_kickoffs(inst: Instance, matches: list[Match]) -> dict[Match, str] | None:
    """Godziny dla gotowego terminarza; None, gdy brak danych K29 albo przydział nie istnieje.

    Kolejki są niezależne. W kolejce idziemy od najpóźniejszej godziny do najwcześniejszej
    (lustrzane „najpierw najbliższy termin”, tutaj dokładne): godzinę Tj mogą dostać tylko
    mecze z granicą >= Tj, a musi ich tam trafić tyle, żeby reszta zmieściła się w 2*(j-1)
    wcześniejszych miejscach. Ponad to minimum rozkładamy mecze równo po godzinach, a późne
    godziny dostają w pierwszej kolejności mecze bez granicy.
    """
    data = parse_kickoff_data(inst)
    if data is None:
        return None
    k = len(data.times)
    out: dict[Match, str] = {}
    for rnd, ms in _by_round(matches).items():
        if len(ms) > PER_TIME * k:
            return None
        # Rosnąco po liczbie dostępnych godzin; na końcu (brane najpierw) mecze bez granicy.
        pool = sorted(ms, key=lambda m: (data.slots(m[1], rnd), (m[1], rnd) not in data.latest))
        for j in range(k, 0, -1):
            rest = len(pool)
            eligible = sum(1 for m in pool if data.slots(m[1], rnd) >= j)
            if eligible < rest - PER_TIME * (j - 1):
                return None  # za dużo meczów musi się skończyć przed Tj
            for _ in range(min(PER_TIME, eligible, -(-rest // j))):
                out[pool.pop()] = data.times[j - 1]
        if pool:
            return None  # gospodarz z granicą wcześniejszą niż pierwsza dozwolona godzina
    return out


def check_kickoffs(inst: Instance, matches: list[Match], kickoffs: dict[Match, str]) -> list[str]:
    """Niezależne sprawdzenie K29. Pusta lista = reguła spełniona."""
    data = parse_kickoff_data(inst)
    if data is None:
        return ["K29: no usable 'allowed_times' in the input"]
    minute_of = dict(zip(data.times, data.minutes))
    errors: list[str] = []
    used: Counter[tuple[int, str]] = Counter()
    for m in matches:
        rnd, home, away = m
        t = kickoffs.get(m)
        if t is None:
            errors.append(f"K29: round {rnd}, {home} - {away}: no kickoff time")
            continue
        if t not in minute_of:
            errors.append(f"K29: round {rnd}, {home} - {away}: {t!r} is not an allowed time")
            continue
        used[rnd, t] += 1
        lim = data.latest.get((home, rnd))
        if lim is not None and minute_of[t] > lim:
            errors.append(f"K29: round {rnd}, {home} - {away}: kickoff {t} is later than the limit "
                          f"{lim // 60:02d}:{lim % 60:02d} of {home}")
    for (rnd, t), cnt in sorted(used.items()):
        if cnt > PER_TIME:
            errors.append(f"K29: round {rnd}: {cnt} matches at {t} (at most {PER_TIME})")
    return errors


# --------------------------------------------------------------------------- K27, K28: sędziowie


def _city(x: Any) -> str | None:
    """Miasto w postaci do porównań (bez wielkości liter i zbędnych spacji)."""
    if not isinstance(x, str) or not x.strip():
        return None
    return " ".join(x.split()).casefold()


@dataclass(frozen=True)
class Referee:
    id: str
    city: str | None = None  # postać do porównań, None = brak miasta
    unavailable: frozenset[int] = frozenset()  # kolejki niedostępności


@dataclass(frozen=True)
class RefereeData:
    """Dane K27-K28: sędziowie i miasta drużyn (miasta w postaci do porównań)."""

    referees: tuple[Referee, ...]
    team_cities: dict[str, str] = field(default_factory=dict)

    def eligible(self, ref: Referee, match: Match) -> bool:
        """Czy K27 pozwala temu sędziemu prowadzić ten mecz (bez limitu meczów w kolejce)."""
        rnd, home, away = match
        if rnd in ref.unavailable:
            return False
        return ref.city is None or ref.city not in (self.team_cities.get(home), self.team_cities.get(away))


@dataclass
class RefereeAssignment:
    """Obsada sędziów spełniająca K27 oraz to, jak wyszły obie części K28."""

    referees: dict[Match, str]  # mecz -> identyfikator sędziego
    counts: dict[str, int]  # sędzia -> liczba meczów (wszyscy sędziowie z danych)
    spread: int  # różnica między najczęściej a najrzadziej obsadzanym sędzią
    repeats: int  # ile par (drużyna, kolejki r i r+1) ma tego samego sędziego
    optimal: bool  # czy dowiedziono, że K28 nie da się spełnić lepiej

    @property
    def balanced(self) -> bool:
        return self.spread <= 1

    @property
    def k28_ok(self) -> bool:
        return self.balanced and self.repeats == 0


def parse_referee_data(inst: Instance) -> RefereeData | None:
    """Czyta `referees` i `team_cities`. None, gdy nie ma żadnego poprawnego sędziego."""
    raw = inst.raw
    items = raw.get("referees")
    if items is None:
        return None
    if not isinstance(items, list):
        _note(inst, "'referees' is not a list; K27 and K28 ignored")
        return None
    refs: dict[str, Referee] = {}
    for k, item in enumerate(items):
        rid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(rid, str) or not rid:
            _note(inst, f"referees[{k}] ignored: needs a non-empty string 'id'")
            continue
        if rid in refs:
            _note(inst, f"referees[{k}] ignored: duplicate id {rid!r}")
            continue
        if item.get("city") is not None and _city(item["city"]) is None:
            _note(inst, f"referees[{rid}]: 'city' is not a name; the referee has no city")
        rounds = item.get("unavailable_rounds", [])
        if not isinstance(rounds, list):
            _note(inst, f"referees[{rid}]: 'unavailable_rounds' is not a list; ignored")
            rounds = []
        unavailable = set()
        for r in rounds:
            rnd = _round_no(r, inst.num_rounds)
            if rnd is None:
                _note(inst, f"referees[{rid}]: unavailable round {r!r} ignored: not in 1..{inst.num_rounds}")
            else:
                unavailable.add(rnd)
        refs[rid] = Referee(id=rid, city=_city(item.get("city")), unavailable=frozenset(unavailable))
    if not refs:
        _note(inst, "'referees' has no valid referee; K27 and K28 ignored")
        return None

    cities: dict[str, str] = {}
    team_cities = raw.get("team_cities")
    if team_cities is not None and not isinstance(team_cities, dict):
        _note(inst, "'team_cities' is not an object; teams have no cities")
    elif team_cities:
        teams = set(inst.teams)
        for team, city in team_cities.items():
            if team not in teams or _city(city) is None:
                _note(inst, f"team_cities[{team!r}] ignored: needs a known team and a city name")
            else:
                cities[team] = _city(city)
    return RefereeData(referees=tuple(refs.values()), team_cities=cities)


def _match_round(ms: list[Match], eligible: dict[Match, list[str]]) -> dict[Match, str]:
    """Największe skojarzenie mecze-sędziowie w jednej kolejce (ścieżki powiększające)."""
    owner: dict[str, Match] = {}  # sędzia -> mecz

    def place(m: Match, seen: set[str]) -> bool:
        for s in eligible[m]:
            if s not in seen:
                seen.add(s)
                if s not in owner or place(owner[s], seen):
                    owner[s] = m
                    return True
        return False

    for m in ms:
        place(m, set())
    return {m: s for s, m in owner.items()}


def _k27_base(matches: list[Match],
              eligible: dict[Match, list[str]]) -> tuple[dict[Match, str] | None, str | None]:
    """Obsada spełniająca K27 albo (None, powód), gdy takiej nie ma.

    W każdej kolejce najpierw próbujemy sędziów, którzy dotąd mieli najmniej meczów, żeby obsada
    awaryjna (gdy solver nie zdąży) była w miarę wyrównana.
    """
    out: dict[Match, str] = {}
    load: Counter[str] = Counter()
    for rnd, ms in _by_round(matches).items():
        for _, home, away in ms:
            if not eligible[rnd, home, away]:
                return None, (f"K27: round {rnd}: no eligible referee for {home} - {away} "
                              f"(city clash or unavailable)")
        got = _match_round(ms, {m: sorted(eligible[m], key=load.__getitem__) for m in ms})
        if len(got) < len(ms):
            return None, (f"K27: round {rnd}: {len(ms)} matches but the eligible referees can cover only "
                          f"{len(got)} (one match per round, city clashes, unavailable rounds)")
        out.update(got)
        load.update(got.values())
    return out, None


def _eligible(data: RefereeData, matches: list[Match]) -> dict[Match, list[str]]:
    return {m: [ref.id for ref in data.referees if data.eligible(ref, m)] for m in matches}


def referee_conflict(inst: Instance, matches: list[Match]) -> str | None:
    """Dlaczego `assign_referees` zwraca None dla tego terminarza; None, gdy obsada K27 istnieje."""
    data = parse_referee_data(inst)
    if data is None:
        return "no usable 'referees' in the input"
    return _k27_base(matches, _eligible(data, matches))[1]


def assign_referees(inst: Instance, matches: list[Match], *, time_limit: float = 5.0,
                    workers: int = 2) -> RefereeAssignment | None:
    """Obsada sędziów dla gotowego terminarza: K27 twardo, K28 najlepiej jak się da.

    None, gdy brak danych o sędziach albo K27 jest dla tego terminarza niewykonalne (powód:
    `referee_conflict`). O tym rozstrzyga skojarzenie liczone bez solvera, więc limit czasu
    nigdy nie zamienia wykonalnej obsady w None: gdyby CP-SAT nie zdążył, oddajemy obsadę ze
    skojarzenia, poprawną dla K27, z policzonymi naruszeniami K28.

    Model: z[mecz, sędzia] tylko dla par dozwolonych przez K27. Cel leksykograficzny w jednej
    sumie ważonej: najpierw nadwyżka różnicy obciążeń ponad 1, potem liczba powtórek sędziego
    u tej samej drużyny w kolejnych kolejkach. Dolne ograniczenie celu to 0, więc solver kończy
    od razu po znalezieniu obsady spełniającej całe K28.
    """
    data = parse_referee_data(inst)
    if data is None:
        return None
    matches = list(dict.fromkeys(matches))
    eligible = _eligible(data, matches)
    base, _reason = _k27_base(matches, eligible)
    if base is None:
        return None
    ids = [ref.id for ref in data.referees]
    if not matches:
        return RefereeAssignment({}, dict.fromkeys(ids, 0), 0, 0, True)

    model = cp_model.CpModel()
    z: dict[tuple[Match, str], cp_model.IntVar] = {}
    for m in matches:
        for s in eligible[m]:
            z[m, s] = model.new_bool_var(f"z_{len(z)}")
        model.add_exactly_one(z[m, s] for s in eligible[m])
    for ms in _by_round(matches).values():  # K27: najwyżej jeden mecz sędziego w kolejce
        for s in ids:
            in_round = [z[m, s] for m in ms if (m, s) in z]
            if len(in_round) > 1:
                model.add_at_most_one(in_round)

    # K28a: różnica obciążeń. Średnia leży między najmniejszym a największym obciążeniem.
    total, num = len(matches), len(ids)
    hi = model.new_int_var(-(-total // num), total, "hi")
    lo = model.new_int_var(0, total // num, "lo")
    for s in ids:
        load = sum(z[m, s] for m in matches if (m, s) in z)
        model.add(load <= hi)
        model.add(load >= lo)
    excess = model.new_int_var(0, total, "excess")
    model.add(excess >= hi - lo - 1)

    # K28b: ten sam sędzia u tej samej drużyny w kolejkach r i r+1 (jedna zmienna na parę kolejek).
    plays = {(t, m[0]): m for m in matches for t in m[1:]}
    repeat_vars = []
    for (team, rnd), m1 in plays.items():
        m2 = plays.get((team, rnd + 1))
        common = [s for s in eligible[m1] if (m2, s) in z] if m2 else []
        if common:
            b = model.new_bool_var(f"rep_{len(repeat_vars)}")
            repeat_vars.append(b)
            for s in common:
                model.add_bool_or([z[m1, s].negated(), z[m2, s].negated(), b])
    model.minimize((len(repeat_vars) + 1) * excess + sum(repeat_vars))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(float(time_limit), 0.01)
    solver.parameters.num_workers = max(int(workers), 1)
    solver.parameters.random_seed = 20261212
    status = solver.solve(model)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        chosen = {m: s for (m, s), var in z.items() if solver.boolean_value(var)}
    else:
        chosen = base

    # Liczniki K28 liczymy z samej obsady, a nie z wartości zmiennych celu.
    counts = dict.fromkeys(ids, 0)
    for s in chosen.values():
        counts[s] += 1
    repeats = sum(1 for (team, rnd), m1 in plays.items()
                  if (team, rnd + 1) in plays and chosen[m1] == chosen[plays[team, rnd + 1]])
    return RefereeAssignment(referees=chosen, counts=counts, spread=max(counts.values()) - min(counts.values()),
                             repeats=repeats, optimal=status == cp_model.OPTIMAL)


def check_referees(inst: Instance, matches: list[Match], referees: dict[Match, str]) -> dict[str, list[str]]:
    """Niezależne sprawdzenie obsady: {"K27": [...], "K28": [...]}, puste listy = reguły spełnione."""
    data = parse_referee_data(inst)
    if data is None:
        msg = "no usable 'referees' in the input"
        return {"K27": [f"K27: {msg}"], "K28": [f"K28: {msg}"]}
    known = {ref.id: ref for ref in data.referees}
    k27: list[str] = []
    k28: list[str] = []

    per_round: Counter[tuple[int, str]] = Counter()
    load = dict.fromkeys(known, 0)
    for m in matches:
        rnd, home, away = m
        where = f"round {rnd}, {home} - {away}"
        rid = referees.get(m)
        if rid is None:
            k27.append(f"K27: {where}: no referee")
            continue
        ref = known.get(rid)
        if ref is None:
            k27.append(f"K27: {where}: unknown referee {rid!r}")
            continue
        load[rid] += 1
        per_round[rnd, rid] += 1
        if rnd in ref.unavailable:
            k27.append(f"K27: {where}: referee {rid} is unavailable in round {rnd}")
        for team in (home, away):
            city = data.team_cities.get(team)
            if ref.city is not None and city == ref.city:
                k27.append(f"K27: {where}: referee {rid} is from the city of {team}")
    for (rnd, rid), cnt in sorted(per_round.items()):
        if cnt > 1:
            k27.append(f"K27: round {rnd}: referee {rid} has {cnt} matches")

    most, least = max(load, key=load.get), min(load, key=load.get)
    if load[most] - load[least] > 1:
        k28.append(f"K28: referee {most} has {load[most]} matches and {least} has {load[least]} "
                   f"(difference at most 1)")
    last: dict[str, tuple[int, str]] = {}  # drużyna -> (kolejka, sędzia) jej poprzedniego meczu
    for m in sorted(matches):
        rid = referees.get(m)
        for team in m[1:]:
            if rid is not None and last.get(team) == (m[0] - 1, rid):
                k28.append(f"K28: referee {rid} has {team} in rounds {m[0] - 1} and {m[0]}")
            if rid is not None:
                last[team] = (m[0], rid)
            else:
                last.pop(team, None)
    return {"K27": k27, "K28": k28}
