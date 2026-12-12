"""Dane jednego testu (plik wejściowy JSON) w postaci wygodnej dla solvera.

Nazwy drużyn i identyfikatory warunków traktujemy jak nieprzezroczyste napisy:
API jury zmienia je przy każdym pobraniu testu.

Sprawdzanie danych ma dwa poziomy:

* pola z warunkami twardymi (ID_FIELDS) sprawdzamy dokładnie tak jak walidator jury;
  błąd oznacza odpowiedź INVALID_INPUT z opisem, którego pola dotyczy,
* pola reguł dodatkowych (życzenia, tabela, sędziowie, godziny) czytamy łagodnie:
  błędna pozycja wyłącza tylko swoją regułę i trafia do `Instance.notes`, bo karta
  pozwala takie pola pominąć, a ich dokładny format nie jest sprawdzany przez jury.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_STREAK = 3

# Pola z warunkami twardymi, które mają identyfikator (kandydaci do pola `conflict`).
ID_FIELDS = (
    "tv_picks",
    "security_pairs",
    "home_forbidden",
    "home_required",
    "forbidden_match",
    "separated_matches",
    "security_groups",
)

# Warunki miękkie w kolejności ważności (wcześniejszy wygrywa przy konflikcie).
SOFT_CODES = ("K6", "K7", "K8", "K10", "K12", "K9")
# Warunki, w których liczy się liczba przerw.
BREAK_CODES = ("K3", "K5", "L5", "L6")
# Warunki, w których liczy się liczba spełnionych życzeń klubów.
WISH_CODES = ("K11", "L6")
# Warunki etapu 2: jury daje na nie 20 s zamiast 10 albo 60.
STAGE_TWO_CODES = ("K3", "K4", "K23")
# Kody reguł: identyfikator warunku nie może być żadnym z nich (pole `conflict` byłoby niejednoznaczne).
RULE_CODES = frozenset({"H1", "H2", "H3", "H4", "H5", "H6", "MIRROR"}
                       | {f"K{k}" for k in range(1, 34) if k != 2} | {f"L{k}" for k in range(1, 7)})

Match = tuple[int, str, str]  # (kolejka, gospodarz, gość)


class InvalidInput(ValueError):
    """Dane niepoprawne: właściwa odpowiedź programu to INVALID_INPUT."""


class Unsupported(ValueError):
    """Dane poprawne, ale ta wersja solvera ich nie obsługuje: odpowiedź UNKNOWN."""


@dataclass(frozen=True)
class Condition:
    """Warunek twardy z identyfikatorem (pozycja jednej z list ID_FIELDS)."""

    id: str
    kind: str
    data: dict


@dataclass(frozen=True)
class Wish:
    """Życzenie klubu (K11): w kolejce `round` drużyna chce grać u siebie albo na wyjeździe."""

    id: str
    team: str
    round: int
    at_home: bool


@dataclass
class Instance:
    teams: list[str]
    legs: int = 1
    max_streak: int = DEFAULT_MAX_STREAK
    max_breaks_per_team: int | None = None
    scored: list[str] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)
    # Tryb zmiany w sezonie (K22, K23): poprzedni terminarz i liczba rozegranych kolejek.
    previous: list[Match] = field(default_factory=list)
    played_rounds: int = 0
    withdrawn: list[str] = field(default_factory=list)  # drużyny wycofane w trakcie sezonu (K24, K25)
    change: dict | None = None  # żądana zmiana operatora (K26): zamiana kolejek albo przełożenie meczu
    # Reguły jakości z katalogu: mecze czołówki (K10), życzenia (K11), start beniaminka (K12).
    top_matches: list[tuple[str, str]] = field(default_factory=list)
    wishes: list[Wish] = field(default_factory=list)
    promoted: list[str] = field(default_factory=list)
    bottom_half: list[str] = field(default_factory=list)
    # K29: (kolejka, drużyny, limit) - ile z tych drużyn może w tej kolejce grać u siebie,
    # żeby każdy mecz dostał dozwoloną godzinę (wylicza officials.host_limits).
    host_limits: list[tuple[int, list[str], int]] = field(default_factory=list)
    # Rozszerzenie X1 (moduł travel): odległości i kolejki w środku tygodnia; None = reguła wyłączona.
    travel: Any = None
    raw: dict = field(default_factory=dict, repr=False)
    notes: list[str] = field(default_factory=list)  # uwagi do danych, które nie blokują obliczeń

    @property
    def n(self) -> int:
        return len(self.teams)

    @property
    def has_byes(self) -> bool:
        """Nieparzysta liczba drużyn: w każdej kolejce jedna drużyna pauzuje."""
        return self.n % 2 == 1

    @property
    def in_season(self) -> bool:
        return bool(self.previous)

    @property
    def free_season(self) -> bool:
        """Zmiana w sezonie, w której wiosna nie musi być lustrem jesieni (dwie rundy, wycofanie)."""
        return self.in_season and (self.legs == 2 or bool(self.withdrawn))

    @property
    def rounds_per_leg(self) -> int:
        """N-1 kolejek przy parzystej liczbie drużyn, N przy pauzach."""
        return self.n if self.has_byes else self.n - 1

    @property
    def num_rounds(self) -> int:
        return self.legs * self.rounds_per_leg

    @property
    def condition_ids(self) -> list[str]:
        return [c.id for c in self.conditions]

    @property
    def soft_codes(self) -> list[str]:
        """Warunki miękkie oceniane w tym teście, dla których dane pozwalają je wymusić."""
        usable = {
            "K7": self.max_breaks_per_team is not None,
            "K9": self.legs == 2,
            "K10": bool(self.top_matches),
            "K12": bool(self.promoted) and bool(self.bottom_half),
        }
        return [c for c in SOFT_CODES if c in self.scored and usable.get(c, True)]

    @property
    def breaks_scored(self) -> bool:
        return any(c in self.scored for c in BREAK_CODES)

    @property
    def wishes_scored(self) -> bool:
        return bool(self.wishes) and any(c in self.scored for c in WISH_CODES)

    @property
    def wants_quality(self) -> bool:
        """Czy w tym teście cokolwiek zależy od jakości terminarza."""
        return (self.breaks_scored or self.wishes_scored or self.travel is not None
                or any(c in self.scored for c in SOFT_CODES))


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _is_name(x: Any) -> bool:
    return isinstance(x, str) and x != ""


class _Parser:
    """Sprawdza pola warunków twardych; pierwszy błąd kończy wczytywanie (InvalidInput)."""

    def __init__(self, inst: Instance):
        self.inst = inst
        self.teams = set(inst.teams)
        self.seen: dict[str, str] = {}

    @staticmethod
    def fail(where: str, what: str) -> None:
        raise InvalidInput(f"{where}: {what}")

    def team(self, x: Any, where: str) -> str:
        if not _is_name(x):
            self.fail(where, f"team name must be a non-empty string, got {x!r}")
        if x not in self.teams:
            self.fail(where, f"unknown team {x!r}")
        return x

    def pair(self, x: Any, where: str) -> tuple[str, str]:
        if not isinstance(x, list) or len(x) != 2:
            self.fail(where, f"expected a list of 2 teams, got {x!r}")
        a, b = self.team(x[0], where), self.team(x[1], where)
        if a == b:
            self.fail(where, f"a team cannot play itself ({a!r})")
        return a, b

    def round_no(self, x: Any, where: str) -> int:
        if not _is_int(x) or not 1 <= x <= self.inst.num_rounds:
            self.fail(where, f"round must be an integer 1..{self.inst.num_rounds}, got {x!r}")
        return x

    def rounds(self, x: Any, where: str) -> list[int]:
        if not isinstance(x, list) or not x:
            self.fail(where, f"'rounds' must be a non-empty list, got {x!r}")
        return sorted({self.round_no(r, where) for r in x})

    def item_id(self, item: dict, where: str, field_name: str) -> str:
        i = item.get("id")
        if not _is_name(i):
            self.fail(where, f"'id' must be a non-empty string, got {i!r}")
        if i in RULE_CODES:
            self.fail(where, f"id {i!r} is a rule code")
        if i in self.seen:
            self.fail(where, f"duplicate id {i!r} (also in {self.seen[i]})")
        self.seen[i] = field_name
        return i

    # -- pozycje list: zwracają oczyszczone dane warunku
    def tv_picks(self, item: dict, where: str) -> dict:
        r = self.round_no(item.get("round"), where)
        p = self.pair(item.get("teams"), where)
        home = item.get("home")
        if home is not None and home not in p:
            self.fail(where, f"home {home!r} is not one of {list(p)}")
        return {"round": r, "teams": list(p), "home": home}

    def security_pairs(self, item: dict, where: str) -> dict:
        return {"teams": list(self.pair(item.get("teams"), where))}

    def _team_rounds(self, item: dict, where: str) -> dict:
        return {"team": self.team(item.get("team"), where), "rounds": self.rounds(item.get("rounds"), where)}

    home_forbidden = home_required = _team_rounds

    def forbidden_match(self, item: dict, where: str) -> dict:
        return {"teams": list(self.pair(item.get("teams"), where)), "rounds": self.rounds(item.get("rounds"), where)}

    def separated_matches(self, item: dict, where: str) -> dict:
        ms, gap = item.get("matches"), item.get("min_gap")
        if not isinstance(ms, list) or len(ms) != 2:
            self.fail(where, f"'matches' must be a list of 2 matches, got {ms!r}")
        pa, pb = self.pair(ms[0], where), self.pair(ms[1], where)
        if not _is_int(gap) or gap < 1:
            self.fail(where, f"'min_gap' must be an integer >= 1, got {gap!r}")
        if set(pa) == set(pb):
            self.fail(where, f"both matches are the same pair {list(pa)}")
        return {"matches": [list(pa), list(pb)], "min_gap": gap}

    def security_groups(self, item: dict, where: str) -> dict:
        ts, mh = item.get("teams"), item.get("max_home")
        if not isinstance(ts, list) or len(ts) < 3:
            self.fail(where, f"'teams' must be a list of at least 3 teams, got {ts!r}")
        for t in ts:
            self.team(t, where)
        if len(set(ts)) != len(ts):
            self.fail(where, f"repeated team in group {ts!r}")
        if not _is_int(mh) or mh < 0:
            self.fail(where, f"'max_home' must be an integer >= 0, got {mh!r}")
        return {"teams": list(ts), "max_home": mh}

    def id_list(self, raw: dict, field_name: str, kind: str) -> None:
        if field_name not in raw:
            return
        items = raw[field_name]
        if not isinstance(items, list):
            self.fail(f"'{field_name}'", "must be a list")
        check = getattr(self, kind)
        for k, item in enumerate(items):
            where = f"{field_name}[{k}]"
            if not isinstance(item, dict):
                self.fail(where, f"expected an object, got {item!r}")
            cid = self.item_id(item, where, field_name)
            data = check(item, f"{field_name}[{cid}]")
            self.inst.conditions.append(Condition(id=cid, kind=kind, data=data))


def parse_instance(raw: Any, extra_codes: tuple[str, ...] = ()) -> Instance:
    """Wczytuje dane testu. Rzuca InvalidInput albo Unsupported.

    `extra_codes`: kody reguł, które mają obowiązywać dodatkowo, tak jakby były w `scored`
    (np. z aplikacji operatora albo z opcji --rules).
    """
    if not isinstance(raw, dict):
        raise InvalidInput("top level must be a JSON object")
    teams = raw.get("teams")
    if not isinstance(teams, list) or len(teams) < 2:
        raise InvalidInput("'teams' must be a list of at least 2 team names")
    if not all(_is_name(t) for t in teams):
        raise InvalidInput("team names must be non-empty strings")
    if len(set(teams)) != len(teams):
        raise InvalidInput("duplicate team names")
    legs = raw.get("legs", 1)
    if not _is_int(legs) or legs not in (1, 2):
        raise InvalidInput(f"'legs' must be 1 or 2, got {legs!r}")
    allow_byes = raw.get("allow_byes", False)
    if not isinstance(allow_byes, bool):
        raise InvalidInput(f"'allow_byes' must be true or false, got {allow_byes!r}")
    if len(teams) % 2 == 1 and not allow_byes:
        raise InvalidInput(f"H1: odd number of teams ({len(teams)}) without allow_byes")
    mode = raw.get("mode")
    if mode is not None and mode != "in_season":
        raise InvalidInput(f"unknown mode {mode!r}")

    inst = Instance(teams=list(teams), legs=legs, raw=raw)
    ms = raw.get("max_streak", DEFAULT_MAX_STREAK)
    if not _is_int(ms) or ms < 1:
        raise InvalidInput(f"'max_streak' must be an integer >= 1, got {ms!r}")
    inst.max_streak = ms
    if "max_breaks_per_team" in raw:
        mb = raw["max_breaks_per_team"]
        if not _is_int(mb) or mb < 0:
            raise InvalidInput(f"'max_breaks_per_team' must be an integer >= 0, got {mb!r}")
        inst.max_breaks_per_team = mb
    sc = raw.get("scored", [])
    if isinstance(sc, list):
        inst.scored = list(dict.fromkeys(c for c in sc if isinstance(c, str)))
    inst.scored += [c for c in extra_codes if c not in inst.scored]

    parser = _Parser(inst)
    for kind in ID_FIELDS:
        parser.id_list(raw, kind, kind)
    if "top_matches" in raw:  # K10: pole sprawdzane też przez walidator jury
        tm = raw["top_matches"]
        if not isinstance(tm, list):
            raise InvalidInput("'top_matches' must be a list of pairs")
        inst.top_matches = [parser.pair(x, f"top_matches[{k}]") for k, x in enumerate(tm)]
    if mode == "in_season":
        try:
            _parse_in_season(raw, inst)
        except (TypeError, AttributeError, KeyError) as e:  # np. lista w miejscu nazwy drużyny
            raise Unsupported(f"mode 'in_season': malformed data ({type(e).__name__}: {e})") from e
        parser.id_list(raw, "new_tv_picks", "tv_picks")  # nowe wybory telewizji obowiązują razem ze starymi
    for name, read in (("home_wishes", _parse_wishes), ("promoted/previous_standings", _parse_promoted)):
        try:
            read(raw, inst)
        except Exception as e:  # pole reguły dodatkowej nie może zepsuć zwykłego testu
            inst.notes.append(f"{name} ignored: malformed data ({type(e).__name__}: {e})")
    return inst


def _parse_in_season(raw: dict, inst: Instance) -> None:
    """Zmiana w trakcie sezonu: poprzedni terminarz i kolejki, których nie wolno ruszać.

    Dodatkowo `withdrawn` (K24, K25: nazwa drużyny albo lista nazw) i `change` (K26:
    {"type": "swap_rounds", "rounds": [5, 6]} albo {"type": "move_match", "teams": [a, b], "round": 7}).
    """
    played = raw.get("played_rounds")
    prev = raw.get("previous_schedule")
    if not _is_int(played) or not 0 <= played <= inst.num_rounds:
        raise Unsupported(f"mode 'in_season' needs 'played_rounds' in 0..{inst.num_rounds}")
    if not isinstance(prev, list) or not prev:
        raise Unsupported("mode 'in_season' needs 'previous_schedule'")
    teams = set(inst.teams)
    for m in prev:
        r, h, a = (m.get("round"), m.get("home"), m.get("away")) if isinstance(m, dict) else (None, None, None)
        if not _is_int(r) or not 1 <= r <= inst.num_rounds or h not in teams or a not in teams or h == a:
            raise Unsupported("mode 'in_season': bad match in 'previous_schedule'")
        inst.previous.append((r, h, a))
    inst.played_rounds = played
    withdrawn = raw.get("withdrawn")
    if withdrawn is not None:
        names = [withdrawn] if isinstance(withdrawn, str) else withdrawn
        if not isinstance(names, list) or not names or not all(t in teams for t in names):
            raise Unsupported("mode 'in_season': 'withdrawn' must be a team name or a list of team names")
        inst.withdrawn = list(dict.fromkeys(names))
    change = raw.get("change")
    if change is not None:
        inst.change = _parse_change(change, inst)


def _parse_change(change: Any, inst: Instance) -> dict:
    kind = change.get("type") if isinstance(change, dict) else None
    R = inst.num_rounds
    if kind == "swap_rounds":
        rounds = change.get("rounds")
        if (isinstance(rounds, list) and len(rounds) == 2 and all(_is_int(r) and 1 <= r <= R for r in rounds)
                and rounds[0] != rounds[1]):
            return {"type": kind, "rounds": list(rounds)}
        raise Unsupported(f"change 'swap_rounds' needs 'rounds': two different rounds 1..{R}")
    if kind == "move_match":
        pair, r = change.get("teams"), change.get("round")
        if (isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
                and all(t in inst.teams for t in pair) and _is_int(r) and 1 <= r <= R):
            return {"type": kind, "teams": list(pair), "round": r}
        raise Unsupported(f"change 'move_match' needs 'teams' (2 teams) and 'round' 1..{R}")
    raise Unsupported(f"unknown change type {kind!r}")


def _parse_wishes(raw: dict, inst: Instance) -> None:
    """K11: `home_wishes` = [{"id": "W1", "team": "Lech", "round": 5, "at_home": true}, ...]."""
    items = raw.get("home_wishes")
    if items is None:
        return
    if not isinstance(items, list):
        inst.notes.append("'home_wishes' is not a list; club wishes ignored")
        return
    teams = set(inst.teams)
    for k, w in enumerate(items):
        ok = (isinstance(w, dict) and w.get("team") in teams and _is_int(w.get("round"))
              and 1 <= w["round"] <= inst.num_rounds and isinstance(w.get("at_home", True), bool))
        if not ok:
            inst.notes.append(f"home_wishes[{k}] ignored: needs team, round 1..{inst.num_rounds} and at_home")
            continue
        wid = w.get("id") if _is_name(w.get("id")) else f"home_wishes[{k}]"
        inst.wishes.append(Wish(id=wid, team=w["team"], round=w["round"], at_home=w.get("at_home", True)))


def _parse_promoted(raw: dict, inst: Instance) -> None:
    """K12: `promoted` = beniaminkowie, `previous_standings` = {drużyna: miejsce} bez beniaminków.

    Dolna połowa tabeli to drużyny z miejsc dalszych niż połowa stawki (przy nieparzystej
    liczbie drużyn w tabeli środkowa należy do górnej połowy - wersja ostrożniejsza).
    """
    promoted, standings = raw.get("promoted"), raw.get("previous_standings")
    if promoted is None and standings is None:
        return
    teams = set(inst.teams)
    if not isinstance(promoted, list) or not all(t in teams for t in promoted):
        inst.notes.append("'promoted' must be a list of team names; K12 ignored")
        return
    if (not isinstance(standings, dict) or not standings
            or not all(t in teams and _is_int(p) for t, p in standings.items())):
        inst.notes.append("'previous_standings' must map team names to places; K12 ignored")
        return
    table = sorted((t for t in standings if t not in promoted), key=lambda t: standings[t])
    inst.promoted = list(dict.fromkeys(promoted))
    inst.bottom_half = table[(len(table) + 1) // 2:]
