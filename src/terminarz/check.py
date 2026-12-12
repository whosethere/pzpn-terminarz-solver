"""Niezależne sprawdzanie gotowego terminarza (bez OR-Tools i bez kodu jury).

Moduł odpowiada na dwa pytania o listę meczów `(kolejka, gospodarz, gość)`:

* `check_schedule`: które warunki twarde są naruszone (pusta lista = terminarz poprawny),
* `soft_report`: które warunki miękkie (jakości) są spełnione, a które nie i dlaczego.

Korzystają z niego testy solvera, aplikacja operatora (czytelny raport konfliktów)
i zamiana kolejek w trakcie sezonu. Znaczenie każdej reguły jest takie samo jak
w walidatorze jury (`pakiet/validator/checks.py`); zgodność pilnują testy w
`tests/test_check.py`, które porównują oba programy na zepsutych terminarzach.

Jak dodać nową regułę:

* twardą: funkcja `_kod(s)` (reguła ligi) albo `_kod(s, d)` (warunek z danych, `d` to
  `Condition.data`) zwracająca kolejne znaleziska `(kolejka, drużyny, opis)` oraz jeden
  wiersz w słowniku `HARD_RULES`,
* miękką: funkcja `_soft_kod(s)` zwracająca opisy naruszeń oraz jeden wiersz w `SOFT_RULES`.

Dwa szczegóły przejęte z walidatora jury, o których łatwo zapomnieć:

* kolejka, w której drużyna nie gra (pauza albo brakujący mecz), przerywa serię i nie
  jest przerwą; nie liczy się ani jako mecz u siebie, ani na wyjeździe,
* gdy drużyna ma w kolejce dwa mecze (błąd H2), o miejscu gry decyduje pierwszy z listy,
* przy dwóch rundach H3 liczy mecze w całym sezonie (każda para raz u każdej z drużyn);
  tego, że oba mecze pary są w różnych rundach, pilnuje dopiero lustro.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from .instance import Instance, Match

HOME, AWAY = "H", "A"

# Znalezisko reguły: (kolejka albo None, drużyny, opis po angielsku).
Finding = tuple[int | None, tuple[str, ...], str]


@dataclass(frozen=True)
class Violation:
    """Jedno naruszenie warunku twardego."""

    code: str                # kod reguły: "H2", "H3", "MIRROR", "H4".."H6", "K13".."K17", "PLAYED"
    id: str | None           # identyfikator naruszonego warunku z danych (np. "TV3"); None dla reguł ligi
    round: int | None        # kolejka, w której widać problem (pierwsza, jeśli jest ich kilka)
    teams: tuple[str, ...]   # drużyny, których dotyczy
    message: str             # krótkie zdanie po angielsku

    def __str__(self) -> str:
        """Ten sam format co w raportach walidatora jury: "<KOD> [<id>]: <opis>"."""
        return f"{self.code} [{self.id}]: {self.message}" if self.id else f"{self.code}: {self.message}"


class _Season:
    """Terminarz w postaci wygodnej dla reguł. Mecze z błędami formalnymi odkłada na bok."""

    def __init__(self, inst: Instance, matches: Iterable[Match], mirror: bool = True):
        self.inst = inst
        self.mirror = mirror and inst.legs == 2  # czy obowiązuje lustro
        # Zmiana w sezonie z wyjątkami z karty (dwie rundy albo wycofana drużyna): każda para
        # czynnych drużyn gra raz w rundzie, gospodarz i układ kolejek mogą odbiegać od lustra.
        self.free = inst.free_season and not mirror
        self.gone = set(inst.withdrawn)
        self.R = inst.num_rounds
        self.L = inst.rounds_per_leg
        self.rounds = range(1, self.R + 1)
        self.matches: list[Match] = []      # tylko mecze poprawne formalnie
        self.malformed: list[Finding] = []  # mecze z nieznaną drużyną, złą kolejką albo "sam ze sobą"
        self.by_round: dict[int, list[tuple[str, str]]] = {r: [] for r in self.rounds}
        self.venue: dict[str, dict[int, str]] = {t: {} for t in inst.teams}  # brak wpisu = drużyna nie gra
        self.meet: dict[frozenset[str], list[int]] = defaultdict(list)       # para -> kolejki spotkań
        for match in matches:
            problem = self._problem(match)
            if problem:
                self.malformed.append(problem)
                continue
            r, h, a = match
            self.matches.append((r, h, a))
            self.by_round[r].append((h, a))
            self.meet[frozenset((h, a))].append(r)
            self.venue[h].setdefault(r, HOME)  # setdefault: przy dwóch meczach w kolejce liczy się pierwszy
            self.venue[a].setdefault(r, AWAY)

    def _problem(self, match: Match) -> Finding | None:
        """Błąd formalny meczu albo None. Takich meczów walidator jury w ogóle nie przyjmuje."""
        try:
            r, h, a = match
        except (TypeError, ValueError):
            return None, (), f"match {match!r} is not a (round, home, away) triple"
        known = [t for t in (h, a) if isinstance(t, str) and t in self.venue]
        for t in (h, a):
            if t not in known:
                return (r if isinstance(r, int) else None), tuple(known), f"unknown team {t!r} in match {h}-{a}"
        if isinstance(r, bool) or not isinstance(r, int) or not 1 <= r <= self.R:
            return None, (h, a), f"match {h}-{a} has round {r!r} out of range 1..{self.R}"
        if h == a:
            return r, (h,), f"{h} plays itself in round {r}"
        return None

    def side(self, t: str, r: int) -> str | None:
        """HOME, AWAY albo None, gdy drużyna t nie gra w kolejce r."""
        return self.venue[t].get(r)

    def games(self, a: str, b: str, r: int) -> list[tuple[str, str]]:
        """Mecze (gospodarz, gość) drużyn a i b w kolejce r, bez względu na to, kto jest gospodarzem."""
        return [(h, x) for h, x in self.by_round.get(r, []) if {h, x} == {a, b}]

    def meetings(self, a: str, b: str) -> list[int]:
        """Posortowane kolejki, w których a i b grają ze sobą (powtórzony mecz daje powtórzoną kolejkę)."""
        return sorted(self.meet.get(frozenset((a, b)), []))

    def leg_rounds(self, leg: int) -> range:
        """Kolejki rundy o numerze `leg` (0 = jesień, 1 = wiosna)."""
        return range(leg * self.L + 1, (leg + 1) * self.L + 1)

    def breaks_of(self, t: str) -> list[int]:
        """Kolejki r, w których drużyna t ma przerwę między r-1 i r (to samo miejsce gry dwa razy z rzędu)."""
        v = self.venue[t]
        return [r for r in range(2, self.R + 1) if r in v and v[r] == v.get(r - 1)]

    def runs(self, t: str) -> list[tuple[str, int, int]]:
        """Serie (miejsce, od, do) drużyny t; kolejka bez meczu kończy serię."""
        v = self.venue[t]
        out: list[tuple[str, int, int]] = []
        for r in self.rounds:
            if r not in v:
                continue
            if out and out[-1][0] == v[r] and out[-1][2] == r - 1:
                out[-1] = (v[r], out[-1][1], r)
            else:
                out.append((v[r], r, r))
        return out


def _join(rounds: Iterable[int]) -> str:
    return ", ".join(str(r) for r in rounds)


# ================================================================ reguły ligi
def _h2(s: _Season) -> Iterator[Finding]:
    """Każda drużyna gra raz w kolejce; przy pauzach pauzuje jedna drużyna na kolejkę i każda raz w rundzie.

    Bez lustra (zmiana w sezonie przy dwóch rundach) pauzy liczymy w całym sezonie, bo walidator
    jury pozwala wtedy przenosić kolejki między rundami.
    """
    yield from s.malformed
    if s.free:
        yield from _h2_free(s)
        return
    teams, byes = s.inst.teams, s.inst.has_byes
    for r in s.rounds:
        count = Counter(t for game in s.by_round[r] for t in game)
        for t in teams:
            if count[t] > 1:
                yield r, (t,), f"{t} plays {count[t]} times in round {r}"
        idle = [t for t in teams if not count[t]]
        if not byes:
            for t in idle:
                yield r, (t,), f"{t} does not play in round {r}"
        elif len(idle) != 1:
            yield r, tuple(idle), (f"{len(idle)} teams pause in round {r} ({', '.join(idle) or 'none'}); "
                                   f"exactly one must pause")
    if byes:
        # Walidator jury tego nie sprawdza osobno, bo wynika to z H3 (i z lustra); komunikat wprost
        # jest jednak czytelniejszy dla operatora niż lista brakujących meczów.
        per_leg = s.inst.legs == 1 or s.mirror
        spans = ([(f"leg {leg + 1}", s.leg_rounds(leg), 1) for leg in range(s.inst.legs)] if per_leg
                 else [("the season", s.rounds, s.inst.legs)])
        for name, rounds, wanted in spans:
            for t in teams:
                paused = [r for r in rounds if s.side(t, r) is None]
                if len(paused) != wanted:
                    yield (paused[0] if paused else None), (t,), (
                        f"{t} has {len(paused)} byes in {name}"
                        + (f" (rounds {_join(paused)})" if paused else "") + f"; exactly {wanted} required")


def _h2_free(s: _Season) -> Iterator[Finding]:
    """Wolny sezon: najwyżej jeden mecz drużyny w kolejce; wycofana nie gra po rozegranych kolejkach."""
    for r in s.rounds:
        count = Counter(t for game in s.by_round[r] for t in game)
        for t in s.inst.teams:
            if count[t] > 1:
                yield r, (t,), f"{t} plays {count[t]} times in round {r}"
            elif count[t] and t in s.gone and r > s.inst.played_rounds:
                yield r, (t,), f"{t} has withdrawn but plays in round {r}"


def _h3_free(s: _Season) -> Iterator[Finding]:
    """Wolny sezon: każda para czynnych drużyn gra dokładnie raz w każdej rundzie (gospodarz dowolny)."""
    active = [t for t in s.inst.teams if t not in s.gone]
    for leg in range(s.inst.legs):
        rounds = s.leg_rounds(leg)
        for i, a in enumerate(active):
            for b in active[i + 1:]:
                met = [r for r in s.meetings(a, b) if r in rounds]
                if len(met) != 1:
                    yield (met[0] if met else None), (a, b), (
                        f"{a}-{b} is played {len(met)} times in leg {leg + 1}"
                        + (f" (rounds {_join(met)})" if met else "") + "; exactly once required")


def _h3(s: _Season) -> Iterator[Finding]:
    """Żaden mecz się nie powtarza i żadnego nie brakuje.

    Jedna runda: każda para gra raz. Dwie rundy: każda para gra raz u każdej z drużyn.
    """
    if s.free:
        yield from _h3_free(s)
        return
    teams = s.inst.teams
    if s.inst.legs == 1:
        for i, a in enumerate(teams):
            for b in teams[i + 1:]:
                rounds = s.meetings(a, b)
                if not rounds:
                    yield None, (a, b), f"{a}-{b} is never played"
                elif len(rounds) > 1:
                    yield rounds[0], (a, b), f"{a}-{b} is played {len(rounds)} times (rounds {_join(rounds)})"
        return
    hosted: dict[tuple[str, str], list[int]] = defaultdict(list)  # (gospodarz, gość) -> kolejki
    for r, h, a in s.matches:
        hosted[h, a].append(r)
    for h in teams:
        for a in teams:
            rounds = sorted(hosted.get((h, a), []))
            if h == a or len(rounds) == 1:
                continue
            if not rounds:
                yield None, (h, a), f"{h}-{a} ({h} at home) is never played"
            else:
                yield rounds[0], (h, a), (f"{h}-{a} ({h} at home) is played {len(rounds)} times "
                                          f"(rounds {_join(rounds)})")


def _mirror(s: _Season) -> Iterator[Finding]:
    """Dwie rundy: kolejka r + L to kolejka r z zamienionymi gospodarzami (pauzy się powtarzają)."""
    if not s.mirror:
        return
    for r in s.leg_rounds(0):
        autumn, spring = set(s.by_round[r]), set(s.by_round[r + s.L])
        for h, a in sorted(autumn):
            if (a, h) not in spring:
                yield r + s.L, (a, h), f"round {r + s.L} must contain {a}-{h} (mirror of {h}-{a} in round {r})"
        for h, a in sorted(spring):
            if (a, h) not in autumn:
                yield r + s.L, (h, a), f"round {r + s.L} contains {h}-{a}, but round {r} lacks {a}-{h}"


def _h6(s: _Season) -> Iterator[Finding]:
    """Najwyżej `max_streak` meczów z rzędu u siebie albo na wyjeździe, licząc przez cały sezon."""
    limit = s.inst.max_streak
    for t in s.inst.teams:
        for side, start, end in s.runs(t):
            if end - start + 1 > limit:
                where = "home" if side == HOME else "away"
                yield start, (t,), (f"{t} plays {end - start + 1} {where} matches in a row "
                                    f"(rounds {start}-{end}); limit {limit}")


def _played(s: _Season) -> Iterator[Finding]:
    """Zmiana w sezonie: mecze z rozegranych kolejek muszą zostać w tej samej kolejce i z tym samym gospodarzem."""
    if not s.inst.in_season:
        return
    for r, home, away in sorted(set(s.inst.previous) - set(s.matches)):
        if r <= s.inst.played_rounds:
            yield r, (home, away), f"played match changed in round {r}: {home}-{away}"


# ================================================================ warunki z danych (mają identyfikator)
def _h4(s: _Season, d: dict) -> Iterator[Finding]:
    """Wybór telewizji: mecz w podanej kolejce, a jeśli wskazano gospodarza, to u niego."""
    (a, b), r, home = d["teams"], d["round"], d.get("home")
    games = s.games(a, b, r)
    if not games:
        yield r, (a, b), f"{a}-{b} is not played in round {r}"
    elif home and all(h != home for h, _ in games):
        yield r, (a, b), f"{a}-{b} in round {r} is hosted by {games[0][0]}, required host {home}"


def _h5(s: _Season, d: dict) -> Iterator[Finding]:
    """Para bezpieczeństwa: obie drużyny nie grają u siebie w tej samej kolejce."""
    a, b = d["teams"]
    for r in s.rounds:
        if s.side(a, r) == HOME and s.side(b, r) == HOME:
            yield r, (a, b), f"{a} and {b} both at home in round {r}"


def _k13(s: _Season, d: dict) -> Iterator[Finding]:
    """Zakaz gry u siebie we wskazanych kolejkach."""
    t = d["team"]
    for r in d["rounds"]:
        if s.side(t, r) == HOME:
            yield r, (t,), f"{t} plays at home in round {r} (forbidden)"


def _k14(s: _Season, d: dict) -> Iterator[Finding]:
    """Obowiązek gry u siebie we wskazanych kolejkach (pauza go nie spełnia)."""
    t = d["team"]
    for r in d["rounds"]:
        if s.side(t, r) != HOME:
            yield r, (t,), f"{t} does not play at home in round {r} (required)"


def _k15(s: _Season, d: dict) -> Iterator[Finding]:
    """Mecz pary zakazany we wskazanych kolejkach."""
    a, b = d["teams"]
    for r in d["rounds"]:
        if s.games(a, b, r):
            yield r, (a, b), f"{a}-{b} is played in round {r} (forbidden)"


def _k16(s: _Season, d: dict) -> Iterator[Finding]:
    """Każde spotkanie pierwszej pary i każde spotkanie drugiej dzieli co najmniej `min_gap` kolejek."""
    (a, b), (c, e) = d["matches"]
    gap = d["min_gap"]
    # zbiory kolejek, nie listy: mecz powtórzony w jednej kolejce (błąd H3) nie mnoży komunikatów
    for r1 in sorted(set(s.meetings(a, b))):
        for r2 in sorted(set(s.meetings(c, e))):
            if abs(r1 - r2) < gap:
                yield min(r1, r2), (a, b, c, e), (f"{a}-{b} (round {r1}) and {c}-{e} (round {r2}) are "
                                                  f"{abs(r1 - r2)} rounds apart; min_gap {gap}")


def _k17(s: _Season, d: dict) -> Iterator[Finding]:
    """Grupa bezpieczeństwa: najwyżej `max_home` drużyn z listy gra u siebie w jednej kolejce."""
    for r in s.rounds:
        hosts = [t for t in d["teams"] if s.side(t, r) == HOME]
        if len(hosts) > d["max_home"]:
            yield r, tuple(hosts), (f"{len(hosts)} teams of the group at home in round {r} "
                                    f"({', '.join(hosts)}); max_home {d['max_home']}")


# Kod reguły -> (rodzaj warunku w `Instance.conditions` albo None dla reguły ligi, funkcja).
# Kolejność wierszy to kolejność raportu (taka sama jak w walidatorze jury).
HARD_RULES: dict[str, tuple[str | None, Callable[..., Iterator[Finding]]]] = {
    "H2": (None, _h2),
    "H3": (None, _h3),
    "MIRROR": (None, _mirror),
    "H4": ("tv_picks", _h4),
    "H5": ("security_pairs", _h5),
    "H6": (None, _h6),
    "K13": ("home_forbidden", _k13),
    "K14": ("home_required", _k14),
    "K15": ("forbidden_match", _k15),
    "K16": ("separated_matches", _k16),
    "K17": ("security_groups", _k17),
    "PLAYED": (None, _played),
}


def check_schedule(inst: Instance, matches: Iterable[Match], *, mirror: bool = True,
                   active_ids: Iterable[str] | None = None) -> list[Violation]:
    """Naruszenia warunków twardych w terminarzu `matches`; pusta lista oznacza terminarz poprawny.

    `mirror=False` wyłącza regułę lustra (zmiany w trakcie sezonu); gdy dane opisują zmianę
    w sezonie przy dwóch rundach albo z wycofaną drużyną, obowiązują wtedy wyjątki z karty:
    para gra raz w rundzie u dowolnego gospodarza, a rywale wycofanej drużyny pauzują. `active_ids` ogranicza
    sprawdzane warunki z danych do podanych identyfikatorów (domyślnie wszystkie); reguły ligi
    obowiązują zawsze.
    """
    s = _Season(inst, matches, mirror)
    active = None if active_ids is None else set(active_ids)
    out: list[Violation] = []
    for code, (kind, rule) in HARD_RULES.items():
        if kind is None:
            out.extend(Violation(code, None, *found) for found in rule(s))
            continue
        for c in inst.conditions:
            if c.kind in ("tv_picks", "forbidden_match") and s.gone & set(c.data["teams"]):
                continue  # mecz drużyny wycofanej już się nie odbędzie
            if c.kind == kind and (active is None or c.id in active):
                out.extend(Violation(code, c.id, *found) for found in rule(s, c.data))
    return out


# Walidator jury zeruje ocenę pola `conflict`, gdy jest w nim napis spoza identyfikatorów testu
# i kodów z karty. "PLAYED" to nasz kod, więc w polu `conflict` zastępuje go kod karty K23.
CONFLICT_CODES = {"PLAYED": "K23"}


def conflict_ids(violations: Iterable[Violation]) -> list[str]:
    """Lista do pola `conflict`: identyfikatory naruszonych warunków z danych, potem kody naruszonych reguł ligi.

    Bez powtórzeń, w kolejności pierwszego wystąpienia.
    """
    violations = list(violations)
    ids = [v.id for v in violations if v.id is not None]
    codes = [CONFLICT_CODES.get(v.code, v.code) for v in violations if v.id is None]
    return list(dict.fromkeys(ids + codes))


# ================================================================ warunki miękkie
def _soft_k6(s: _Season) -> Iterator[str]:
    """Bez przerw między kolejkami 1-2 i między dwiema ostatnimi kolejkami sezonu."""
    for t in s.inst.teams:
        for r in s.breaks_of(t):
            if r in (2, s.R):
                yield f"{t} has a break between rounds {r - 1} and {r}"


def _soft_k7(s: _Season) -> Iterator[str]:
    """Żadna drużyna nie ma więcej przerw niż `max_breaks_per_team`."""
    limit = s.inst.max_breaks_per_team
    for t in s.inst.teams:
        k = len(s.breaks_of(t))
        if k > limit:
            yield f"{t} has {k} breaks; limit {limit}"


def _soft_k8(s: _Season) -> Iterator[str]:
    """Równowaga: w każdej połowie każdej rundy różnica meczów u siebie i na wyjeździe najwyżej 1.

    Pierwsza połowa to L // 2 kolejek, druga to reszta (przy nieparzystym L jest dłuższa).
    """
    half = s.L // 2
    for leg in range(s.inst.legs):
        whole = s.leg_rounds(leg)
        for name, rounds in (("first", whole[:half]), ("second", whole[half:])):
            for t in s.inst.teams:
                h = sum(1 for r in rounds if s.side(t, r) == HOME)
                a = sum(1 for r in rounds if s.side(t, r) == AWAY)
                if abs(h - a) > 1:
                    yield (f"{t} has {h} home and {a} away matches in the {name} half "
                           f"of leg {leg + 1} (rounds {rounds[0]}-{rounds[-1]})")


def _soft_k9(s: _Season) -> Iterator[str]:
    """Bez przerw na styku rund (ostatnia kolejka jesieni i pierwsza wiosny)."""
    r = s.L + 1
    for t in s.inst.teams:
        if r in s.breaks_of(t):
            yield f"{t} has a break between rounds {r - 1} and {r}"


def _soft_k10(s: _Season) -> Iterator[str]:
    """Najwyżej jeden mecz z listy `top_matches` w kolejce."""
    for r in s.rounds:
        top = [f"{a}-{b}" for a, b in s.inst.top_matches if s.games(a, b, r)]
        if len(top) > 1:
            yield f"{len(top)} top matches in round {r}: {', '.join(top)}"


def _soft_k11(s: _Season) -> Iterator[str]:
    """Życzenia klubów: jeden komunikat na każde niespełnione (pauza nie spełnia żadnego życzenia)."""
    for w in s.inst.wishes:
        if s.side(w.team, w.round) != (HOME if w.at_home else AWAY):
            wanted = "at home" if w.at_home else "away"
            yield f"wish {w.id}: {w.team} does not play {wanted} in round {w.round}"


def _soft_k12(s: _Season) -> Iterator[str]:
    """Beniaminek gra w 1. kolejce u siebie z drużyną z dolnej połowy poprzedniej tabeli."""
    bottom = set(s.inst.bottom_half)
    for t in s.inst.promoted:
        guests = [a for h, a in s.by_round.get(1, []) if h == t]
        if not any(a in bottom for a in guests):
            what = f"hosts {guests[0]}" if guests else ("plays away" if s.side(t, 1) else "has a bye")
            yield f"promoted {t} does not host a bottom-half team in round 1 ({what})"


# Kod -> (czy dane testu pozwalają ocenić regułę, funkcja zwracająca opisy naruszeń).
SOFT_RULES: dict[str, tuple[Callable[[Instance], bool], Callable[[_Season], Iterator[str]]]] = {
    "K6": (lambda inst: True, _soft_k6),
    "K7": (lambda inst: inst.max_breaks_per_team is not None, _soft_k7),
    "K8": (lambda inst: True, _soft_k8),
    "K9": (lambda inst: inst.legs == 2, _soft_k9),
    "K10": (lambda inst: bool(inst.top_matches), _soft_k10),
    "K11": (lambda inst: bool(inst.wishes), _soft_k11),
    "K12": (lambda inst: bool(inst.promoted) and bool(inst.bottom_half), _soft_k12),
}


def soft_report(inst: Instance, matches: Iterable[Match]) -> dict[str, list[str]]:
    """Dla każdej reguły miękkiej, do której test ma dane: lista opisów naruszeń (pusta = spełniona)."""
    s = _Season(inst, matches)
    return {code: list(rule(s)) for code, (applies, rule) in SOFT_RULES.items() if applies(inst)}
