"""Model CP-SAT terminarza.

Zmienne decyzyjne opisują tylko pierwszą rundę: x[i, j, r] = 1, gdy drużyna i
podejmuje drużynę j w kolejce r (1..L). Przy parzystej liczbie drużyn L = N-1,
przy nieparzystej L = N i w każdej kolejce jedna drużyna pauzuje. Przy dwóch rundach
druga jest lustrem pierwszej: kolejka r + L to kolejka r z zamienionymi gospodarzami
(pauzy się powtarzają).

Wszystkie warunki zapisujemy w numeracji kolejek całego sezonu (1..R) przez funkcje
`hosts(a, b, r)`, `home(t, r)` i `away(t, r)`. Dzięki temu wybory telewizji na wiosnę,
bezpieczeństwo, serie i warunki K13-K17 nie potrzebują osobnych przypadków.

Drugi układ zmiennych ("wolny sezon", `inst.free_season`) służy zmianom w trakcie sezonu,
w których karta dopuszcza odstępstwo od lustra (dwie rundy) albo wycofanie drużyny:
zmienne istnieją wtedy dla wszystkich kolejek sezonu, każda para gra raz w każdej rundzie,
a gospodarz i kolejność kolejek wiosny nie muszą być odbiciem jesieni.

Jak dodać nową regułę:

* twardą z identyfikatorem: pole w `ID_FIELDS` i funkcja sprawdzająca dane w instance.py
  oraz gałąź w `_add_condition` poniżej (wtedy sama trafia też do raportu sprzeczności),
* miękką: kod w `SOFT_CODES` w instance.py i funkcja w słowniku `SOFT_RULES` na końcu
  tego pliku; funkcja dostaje model i literał `on`, pod którym reguła ma obowiązywać.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

from ortools.sat.python import cp_model

from .instance import Condition, Instance, Match

QUALITY = "quality"  # warunki miękkie, przerwy i życzenia klubów w kolejności z `_add_quality_objective`
CHANGES = "changes"  # jak najmniej meczów zmienionych względem poprzedniego terminarza (K23)
REPAIR = "repair"    # jak najmniej usuniętych warunków spośród `removable` (K21)


class ScheduleModel:
    def __init__(self, inst: Instance, active_ids: Iterable[str] | None = None, *,
                 objective: str | None = None, free_rounds: Iterable[int] | None = None,
                 exact_breaks: int | None = None, removable: Iterable[str] = ()):
        """`active_ids`: identyfikatory warunków, które obowiązują (domyślnie wszystkie).

        `objective`: None (sama wykonalność), QUALITY, CHANGES albo REPAIR. Warunki miękkie
        w QUALITY można naruszyć za dużą karę, więc cel nigdy nie psuje modelu.

        `removable` (z REPAIR): identyfikatory warunków, z których solver może zrezygnować;
        po rozwiązaniu `removed(value)` podaje, z których zrezygnował.

        `free_rounds` (tryb zmiany w sezonie): kolejki, w których wolno coś zmienić; pozostałe
        zostają dokładnie takie jak w poprzednim terminarzu. None: wszystkie nierozegrane.

        `exact_breaks` (z QUALITY, jedna runda, parzysta liczba drużyn, bez warunków miękkich):
        zamiast minimalizować szukamy terminarza z dokładnie tyloma przerwami - patrz
        `_require_exact_breaks`.
        """
        self.inst = inst
        self.m = cp_model.CpModel()
        self.N = inst.n
        self.L = inst.rounds_per_leg
        self.R = inst.num_rounds
        self.byes = inst.has_byes
        self.free = inst.free_season  # zmienne dla całego sezonu, bez lustra
        self.X = self.R if self.free else self.L  # ostatnia kolejka, która ma własne zmienne
        self.idx = {t: k for k, t in enumerate(inst.teams)}
        self.out = {self.idx[t] for t in inst.withdrawn}  # drużyny wycofane
        active = set(inst.condition_ids if active_ids is None else active_ids)
        self.x: dict[tuple[int, int, int], cp_model.IntVar] = {}
        self.h: dict[tuple[int, int], cp_model.IntVar] = {}
        self.bye: dict[tuple[int, int], cp_model.IntVar] = {}  # tylko przy nieparzystej liczbie drużyn
        self.g: dict[tuple[int, int], cp_model.IntVar] = {}  # wolny sezon: drużyna gra na wyjeździe
        self.used: dict[int, cp_model.IntVar] = {}  # wolny sezon z wycofaną drużyną: kolejka w użyciu
        if self.free:
            self._build_free_core()
        else:
            self._build_core()
        self._add_streaks()
        if inst.in_season:
            self._pin_previous(None if free_rounds is None else set(free_rounds))
        # Warunek usuwalny obowiązuje tylko wtedy, gdy jego zmienna keep ma wartość 1.
        self.keep = {cid: self.m.new_bool_var(f"keep_{k}") for k, cid in enumerate(dict.fromkeys(removable))}
        for c in inst.conditions:
            if c.id in active:
                self._add_condition(c, self.keep.get(c.id))
        for r, names, limit in inst.host_limits:  # K29: godziny meczów ograniczają liczbę gospodarzy
            self.m.add(sum(self.home(self.idx[t], r) for t in names) <= limit)
        if inst.travel is not None and inst.travel.max_km is not None:  # X1: limit wyjazdu w środku tygodnia
            for (a, b), km in inst.travel.km.items():
                if km > inst.travel.max_km and a < b:
                    for r in inst.travel.midweek:
                        self.m.add(self.meets(self.idx[a], self.idx[b], r) == 0)
        self.breaks: dict[tuple[int, int], cp_model.IntVar] = {}
        self.relaxed: dict[str, cp_model.IntVar] = {}
        self.unmet: dict[str, object] = {}  # id życzenia -> wyrażenie 0/1 "niespełnione"
        self.kept: dict[int, list[cp_model.IntVar]] = {}  # cel CHANGES: mecze poprzedniego terminarza
        if objective == QUALITY:
            self._add_quality_objective(exact_breaks)
        elif objective == CHANGES:
            self._add_changes_objective()
        elif objective == REPAIR:
            self.m.minimize(len(self.keep) - sum(self.keep.values()))

    # ------------------------------------------------------------ pomocnicze
    def hosts(self, a: int, b: int, r: int):
        """Wyrażenie 0/1: drużyna a podejmuje drużynę b w kolejce r sezonu."""
        return self.x[a, b, r] if r <= self.X else self.x[b, a, r - self.L]

    def meets(self, a: int, b: int, r: int):
        """Wyrażenie 0/1: drużyny a i b grają ze sobą w kolejce r sezonu."""
        return self.hosts(a, b, r) + self.hosts(b, a, r)

    def home(self, t: int, r: int):
        """Wyrażenie 0/1: drużyna t gra u siebie w kolejce r sezonu."""
        return self.h[t, r] if r <= self.X else self.away(t, r - self.L)

    def away(self, t: int, r: int):
        """Wyrażenie 0/1: drużyna t gra na wyjeździe w kolejce r sezonu (pauza to ani dom, ani wyjazd)."""
        if r > self.X:
            return self.h[t, r - self.L]
        if self.free:
            return self.g[t, r]
        return 1 - self.h[t, r] - self.bye[t, r] if self.byes else 1 - self.h[t, r]

    def _pair(self, teams) -> tuple[int, int]:
        a, b = teams
        return self.idx[a], self.idx[b]

    # ------------------------------------------------------------ H2, H3, lustro, pauzy
    def _build_core(self) -> None:
        m, N, L = self.m, self.N, self.L
        for r in range(1, L + 1):
            for i in range(N):
                for j in range(N):
                    if i != j:
                        self.x[i, j, r] = m.new_bool_var(f"x_{i}_{j}_{r}")
        for r in range(1, L + 1):
            for t in range(N):
                at_home = [self.x[t, j, r] for j in range(N) if j != t]
                away = [self.x[j, t, r] for j in range(N) if j != t]
                h = m.new_bool_var(f"h_{t}_{r}")
                m.add(sum(at_home) == h)
                self.h[t, r] = h
                if self.byes:  # H2 z pauzą: jeden mecz albo pauza (pauza działa jak mecz z "nikim")
                    bye = m.new_bool_var(f"bye_{t}_{r}")
                    self.bye[t, r] = bye
                    m.add_exactly_one(at_home + away + [bye])
                else:  # H2: dokładnie jeden mecz w kolejce
                    m.add_exactly_one(at_home + away)
            if self.byes:  # w kolejce pauzuje dokładnie jedna drużyna
                m.add_exactly_one(self.bye[t, r] for t in range(N))
        if self.byes:  # każda drużyna pauzuje dokładnie raz w rundzie
            for t in range(N):
                m.add_exactly_one(self.bye[t, r] for r in range(1, L + 1))
        for i in range(N):
            for j in range(i + 1, N):  # H3: każda para dokładnie raz w rundzie
                m.add_exactly_one([self.x[i, j, r] for r in range(1, L + 1)]
                                  + [self.x[j, i, r] for r in range(1, L + 1)])

    # ------------------------------------------------------------ wolny sezon (zmiany w trakcie)
    def _build_free_core(self) -> None:
        """Zmienne dla każdej kolejki sezonu; każda para gra dokładnie raz w każdej rundzie.

        Przy pełnej stawce liczba meczów wymusza komplet w każdej kolejce (i jedną pauzę przy
        nieparzystej liczbie drużyn), więc wystarcza "najwyżej jeden mecz drużyny w kolejce".
        Drużyna wycofana nie gra w żadnej nierozegranej kolejce, a jej rywale wtedy pauzują.
        Gdy test ocenia K25, sezon ma się skończyć jak najwcześniej: ostatnia runda może
        zająć mniej kolejek (`used`), a nieużywane są na jej końcu.
        """
        m, N, L, R, inst = self.m, self.N, self.L, self.R, self.inst
        active = [t for t in range(N) if t not in self.out]
        for r in range(1, R + 1):
            for i in range(N):
                for j in range(N):
                    if i != j:
                        self.x[i, j, r] = m.new_bool_var(f"x_{i}_{j}_{r}")
            for t in range(N):
                at_home = [self.x[t, j, r] for j in range(N) if j != t]
                away = [self.x[j, t, r] for j in range(N) if j != t]
                self.h[t, r] = m.new_bool_var(f"h_{t}_{r}")
                self.g[t, r] = m.new_bool_var(f"g_{t}_{r}")
                m.add(sum(at_home) == self.h[t, r])
                m.add(sum(away) == self.g[t, r])
                m.add(self.h[t, r] + self.g[t, r] <= 1)  # H2: najwyżej jeden mecz w kolejce
                if t in self.out and r > inst.played_rounds:
                    m.add(self.h[t, r] + self.g[t, r] == 0)
        for leg in range(inst.legs):
            rounds = range(leg * L + 1, (leg + 1) * L + 1)
            for a in range(len(active)):
                for b in range(a + 1, len(active)):
                    i, j = active[a], active[b]
                    m.add_exactly_one([self.x[i, j, r] for r in rounds] + [self.x[j, i, r] for r in rounds])
        if self.out and "K25" in inst.scored:
            first_open = max(inst.played_rounds, (inst.legs - 1) * L) + 1
            for r in range(first_open, R + 1):
                self.used[r] = m.new_bool_var(f"used_{r}")
                for t in active:
                    m.add(self.h[t, r] + self.g[t, r] <= self.used[r])
                if r > first_open:
                    m.add(self.used[r] <= self.used[r - 1])

    # ------------------------------------------------------------ H6 / K18
    def _add_streaks(self) -> None:
        k = self.inst.max_streak
        for t in range(self.N):
            for start in range(1, self.R - k + 1):
                window = range(start, start + k + 1)
                self.m.add(sum(self.home(t, r) for r in window) <= k)  # nie k+1 z rzędu u siebie
                self.m.add(sum(self.away(t, r) for r in window) <= k)  # nie k+1 z rzędu na wyjeździe

    # ------------------------------------------------------------ K22, K23: kolejki bez zmian
    def _pin_previous(self, free_rounds: set[int] | None) -> None:
        """Kolejki rozegrane (i wszystkie spoza `free_rounds`) zostają jak w poprzednim terminarzu."""
        played = self.inst.played_rounds
        before = {(self.idx[h], self.idx[a], r) for r, h, a in self.inst.previous
                  if r <= played or not {self.idx[h], self.idx[a]} & self.out}
        for (i, j, r), var in self.x.items():
            if r <= played or (free_rounds is not None and r not in free_rounds):
                self.m.add(var == (1 if (i, j, r) in before else 0))

    # ------------------------------------------------------------ warunki z id
    def _add_condition(self, c: Condition, keep=None) -> None:
        d, R = c.data, self.R
        if c.kind in ("tv_picks", "forbidden_match") and set(d["teams"]) & set(self.inst.withdrawn):
            return  # mecz drużyny wycofanej już się nie odbędzie

        def post(constraint) -> None:
            ct = self.m.add(constraint)
            if keep is not None:
                ct.only_enforce_if(keep)

        if c.kind == "tv_picks":  # H4
            a, b = self._pair(d["teams"])
            r = d["round"]
            home = d.get("home")
            if home is None:
                post(self.meets(a, b, r) == 1)
            else:
                hi = self.idx[home]
                post(self.hosts(hi, b if hi == a else a, r) == 1)
        elif c.kind == "security_pairs":  # H5
            a, b = self._pair(d["teams"])
            for r in range(1, R + 1):
                post(self.home(a, r) + self.home(b, r) <= 1)
        elif c.kind == "home_forbidden":  # K13
            for r in d["rounds"]:
                post(self.home(self.idx[d["team"]], r) == 0)
        elif c.kind == "home_required":  # K14
            for r in d["rounds"]:
                post(self.home(self.idx[d["team"]], r) == 1)
        elif c.kind == "forbidden_match":  # K15
            a, b = self._pair(d["teams"])
            for r in d["rounds"]:
                post(self.meets(a, b, r) == 0)
        elif c.kind == "separated_matches":  # K16
            (a, b), (p, q) = (self._pair(x) for x in d["matches"])
            gap = d["min_gap"]
            for r1 in range(1, R + 1):
                for r2 in range(max(1, r1 - gap + 1), min(R, r1 + gap - 1) + 1):
                    post(self.meets(a, b, r1) + self.meets(p, q, r2) <= 1)
        elif c.kind == "security_groups":  # K17
            members = [self.idx[t] for t in d["teams"]]
            for r in range(1, R + 1):
                post(sum(self.home(t, r) for t in members) <= d["max_home"])
        else:  # pragma: no cover - lista rodzajów jest zamknięta (ID_FIELDS)
            raise ValueError(f"unknown condition kind {c.kind!r}")

    # ------------------------------------------------------------ cel: jakość
    def _add_quality_objective(self, exact_breaks: int | None = None) -> None:
        m, inst, N, R = self.m, self.inst, self.N, self.R
        for r in range(2, R + 1):
            home_breaks, away_breaks = [], []
            for t in range(N):
                at_home = self.home(t, r - 1) + self.home(t, r)
                on_road = self.away(t, r - 1) + self.away(t, r)
                hh = m.new_bool_var(f"hh_{t}_{r}")  # dwa razy z rzędu u siebie
                aa = m.new_bool_var(f"aa_{t}_{r}")  # dwa razy z rzędu na wyjeździe
                m.add(at_home == 2).only_enforce_if(hh)
                m.add(at_home <= 1).only_enforce_if(hh.negated())
                m.add(on_road == 2).only_enforce_if(aa)
                m.add(on_road <= 1).only_enforce_if(aa.negated())
                b = m.new_bool_var(f"b_{t}_{r}")
                m.add(b == hh + aa)
                self.breaks[t, r] = b
                home_breaks.append(hh)
                away_breaks.append(aa)
            if not self.byes and not self.free:
                # Wiedza o strukturze, której solver sam nie widzi: w każdej kolejce gra u siebie
                # dokładnie połowa drużyn, więc przerw "dom-dom" jest tyle samo co "wyjazd-wyjazd".
                m.add(sum(home_breaks) == sum(away_breaks))
        if not self.byes and not self.free:
            # Dolne ograniczenie (de Werra): bez przerw mogą grać najwyżej dwie drużyny, więc jedna
            # runda ma co najmniej N-2 przerw, a dwie rundy z lustrem co najmniej 3N-6.
            m.add(sum(self.breaks.values()) >= (N - 2 if inst.legs == 1 else 3 * N - 6))
        if exact_breaks is not None:
            self._require_exact_breaks(exact_breaks)
            return
        # Warunki miękkie: każdy można naruszyć (zmienna relaxed), ale kosztuje to więcej
        # niż wszystko, co jest niżej na liście celów.
        for code in inst.soft_codes:
            self.relaxed[code] = m.new_bool_var(f"relaxed_{code}")
            SOFT_RULES[code](self, self.relaxed[code].negated())
        if inst.wishes_scored:  # K11, L6
            for w in inst.wishes:
                t = self.idx[w.team]
                met = self.home(t, w.round) if w.at_home else self.away(t, w.round)
                self.unmet[w.id] = 1 - met
        # Cele od najważniejszego. K9 kłóci się z najmniejszą liczbą przerw (karta: "trzeba
        # wybrać"), więc gdy test ocenia przerwy, K9 schodzi poniżej nich. Życzenia są po
        # przerwach (kolejność z L6), po nich kilometry w środku tygodnia (X1); gdy przerw nikt
        # nie ocenia, zostają na końcu jako dogrywka.
        def count(terms) -> tuple[object, int]:
            return sum(terms), len(terms)  # (wyrażenie, jego największa możliwa wartość)

        demoted = [v for c, v in self.relaxed.items() if c == "K9" and inst.breaks_scored]
        primary = [v for v in self.relaxed.values() if all(v is not d for d in demoted)]
        breaks = count(list(self.breaks.values()))
        rest = [count(demoted), count(list(self.unmet.values())), self._midweek_km()]
        tiers = [count(primary)] + ([breaks] + rest if inst.breaks_scored else rest + [breaks])
        weight, objective = 1, 0
        for expr, top in reversed(tiers):  # waga poziomu przebija sumę wszystkich niższych poziomów
            if top:
                objective += weight * expr
                weight *= top + 1
        m.minimize(objective)

    def _midweek_km(self) -> tuple[object, int]:
        """X1: suma kilometrów wyjazdów w kolejkach w środku tygodnia i jej górne ograniczenie."""
        travel = self.inst.travel
        if travel is None:
            return 0, 0
        total, top = 0, 0
        for r in travel.midweek:
            for (a, b), km in travel.km.items():  # a podejmuje b: jedzie b
                total += km * self.hosts(self.idx[a], self.idx[b], r)
            top += sum(max(travel.km[a, b] for b in self.inst.teams if b != a) for a in self.inst.teams) // 2 + 1
        return total, top

    def _require_exact_breaks(self, target: int) -> None:
        """Terminarz z dokładnie `target` przerwami (jedna runda, parzysta liczba drużyn).

        Ustalona liczba przerw pozwala dopisać mocne ograniczenia, których przy otwartej
        minimalizacji nie da się użyć. Dwie drużyny nie mogą mieć identycznego układu
        dom-wyjazd (muszą kiedyś zagrać ze sobą), a układ z najwyżej jedną przerwą wyznaczają
        miejsce pierwszego meczu i kolejka przerwy. Stąd:
        * najwyżej dwie drużyny są bez przerw, więc "nadwyżka" przerw ponad jedną na drużynę
          to w sumie najwyżej target - (N - 2),
        * w jednej kolejce przerwę mają najwyżej dwie drużyny z jedyną przerwą i ewentualnie
          drużyny z nadwyżką: razem najwyżej 2 + target - (N - 2).
        Dla target = N - 2 każda drużyna ma więc najwyżej jedną przerwę i solver znajduje taki
        terminarz (albo dowód, że go nie ma) w ułamku czasu otwartej minimalizacji.
        """
        m, N, R = self.m, self.N, self.R
        if self.byes or self.free or self.inst.legs != 1:
            raise ValueError("exact_breaks needs one leg and an even number of teams")
        surplus = target - (N - 2)
        m.add(sum(self.breaks.values()) == target)
        extra = [m.new_int_var(0, surplus, f"extra_{t}") for t in range(N)] if surplus > 0 else [0] * N
        for t in range(N):
            m.add(sum(self.breaks[t, r] for r in range(2, R + 1)) <= 1 + extra[t])
        if surplus > 0:
            m.add(sum(extra) <= surplus)
        for r in range(2, R + 1):
            m.add(sum(self.breaks[t, r] for t in range(N)) <= 2 + max(surplus, 0))

    # ------------------------------------------------------------ cel: jak najmniej zmian
    def _add_changes_objective(self) -> None:
        """Mecz jest zmieniony, jeśli ma inną kolejkę albo innego gospodarza niż poprzednio."""
        open_matches = [(self.idx[h], self.idx[a], r) for r, h, a in self.inst.previous
                        if r > self.inst.played_rounds and not {self.idx[h], self.idx[a]} & self.out]
        for key in open_matches:  # kolejka -> zmienne "mecz został tam, gdzie był"
            self.kept.setdefault(key[2], []).append(self.x[key])
        changes = len(open_matches) - sum(self.x[key] for key in open_matches)
        # K25: najpierw jak najmniej kolejek, dopiero potem jak najmniej zmienionych meczów.
        self.m.minimize((len(open_matches) + 1) * sum(self.used.values()) + changes)

    # ------------------------------------------------------------ rozwiązanie
    def decode(self, value) -> list[Match]:
        """Lista meczów sezonu; `value(var)` zwraca wartość zmiennej w rozwiązaniu."""
        teams, L = self.inst.teams, self.L
        mirror = self.inst.legs == 2 and not self.free
        out: list[Match] = []
        for (i, j, r), var in self.x.items():
            if value(var):
                out.append((r, teams[i], teams[j]))
                if mirror:
                    out.append((r + L, teams[j], teams[i]))
        out.sort(key=lambda mt: (mt[0], self.idx[mt[1]]))
        return out

    def add_hint(self, matches: Iterable[Match]) -> None:
        """Podpowiada solverowi znany terminarz jako punkt startowy."""
        on = {(self.idx[h], self.idx[a], r) for r, h, a in matches if r <= self.X}
        self.m.clear_hints()
        for key, var in self.x.items():
            self.m.add_hint(var, 1 if key in on else 0)

    def removed(self, value) -> list[str]:
        """Warunki, z których solver zrezygnował (cel REPAIR)."""
        return [cid for cid, var in self.keep.items() if not value(var)]

    def require_difference(self, matches: Iterable[Match], need: int) -> None:
        """Co najmniej `need` meczów sezonu ma mieć inną kolejkę albo gospodarza niż w `matches` (K30)."""
        same = [self.x[self.idx[h], self.idx[a], r] for r, h, a in matches if r <= self.X]
        self.m.add(sum(same) <= len(same) - math.ceil(need * self.X / self.R))

    def require_fewer_changes(self, value: int) -> None:
        """Mniej zmienionych meczów niż `value` (cel CHANGES): szukamy tylko poprawy."""
        kept = [v for row in self.kept.values() for v in row]
        self.m.add(sum(kept) >= len(kept) - (value - 1))

    def limit_changed_rounds(self, cap: int) -> None:
        """Zmienić wolno najwyżej `cap` kolejek (cel CHANGES); które - wybiera solver.

        Najmniej zmian ma zwykle terminarz, który rusza tylko kilka kolejek, ale nie da się z góry
        powiedzieć które. Zmienna `open` kolejki ma wartość 1, gdy coś się w niej zmienia.
        """
        opened = []
        for r, row in self.kept.items():
            opened.append(self.m.new_bool_var(f"open_{r}"))
            for var in row:
                self.m.add_implication(opened[-1].negated(), var)
        self.m.add(sum(opened) <= cap)

    def require_breaks_at_least(self, bound: int) -> None:
        """Udowodnione dolne ograniczenie liczby przerw (z wcześniejszych kroków)."""
        self.m.add(sum(self.breaks.values()) >= bound)

    def pin(self, matches: Iterable[Match]) -> None:
        """Wymusza dokładnie podany terminarz (do testów modelu)."""
        on = {(self.idx[h], self.idx[a], r) for r, h, a in matches if r <= self.X}
        for key, var in self.x.items():
            self.m.add(var == (1 if key in on else 0))


# ---------------------------------------------------------------- warunki miękkie
def _soft_k6(sm: ScheduleModel, on) -> None:
    """Bez przerw między kolejkami 1-2 i między dwiema ostatnimi kolejkami sezonu."""
    for t in range(sm.N):
        for r in {2, sm.R}:
            sm.m.add(sm.breaks[t, r] == 0).only_enforce_if(on)


def _soft_k7(sm: ScheduleModel, on) -> None:
    """Żadna drużyna nie ma więcej przerw niż `max_breaks_per_team`."""
    for t in range(sm.N):
        sm.m.add(sum(sm.breaks[t, r] for r in range(2, sm.R + 1))
                 <= sm.inst.max_breaks_per_team).only_enforce_if(on)


def _soft_k8(sm: ScheduleModel, on) -> None:
    """Równowaga dom-wyjazd w pierwszej i drugiej połowie każdej rundy (różnica najwyżej 1)."""
    L, half = sm.L, sm.L // 2
    for leg in range(sm.inst.legs):
        parts = (range(leg * L + 1, leg * L + half + 1),
                 range(leg * L + half + 1, (leg + 1) * L + 1))
        for rounds in parts:
            for t in range(sm.N):
                diff = sum(sm.home(t, r) for r in rounds) - sum(sm.away(t, r) for r in rounds)
                sm.m.add(diff <= 1).only_enforce_if(on)
                sm.m.add(diff >= -1).only_enforce_if(on)


def _soft_k9(sm: ScheduleModel, on) -> None:
    """Bez przerw na styku rund (ostatnia kolejka jesieni i pierwsza wiosny)."""
    for t in range(sm.N):
        sm.m.add(sm.breaks[t, sm.L + 1] == 0).only_enforce_if(on)


def _soft_k10(sm: ScheduleModel, on) -> None:
    """Najwyżej jeden mecz z listy `top_matches` w kolejce."""
    pairs = [sm._pair(p) for p in sm.inst.top_matches]
    for r in range(1, sm.R + 1):
        sm.m.add(sum(sm.meets(a, b, r) for a, b in pairs) <= 1).only_enforce_if(on)


def _soft_k12(sm: ScheduleModel, on) -> None:
    """Beniaminek gra w 1. kolejce u siebie z drużyną z dolnej połowy poprzedniej tabeli."""
    bottom = [sm.idx[t] for t in sm.inst.bottom_half]
    for name in sm.inst.promoted:
        p = sm.idx[name]
        sm.m.add(sum(sm.hosts(p, q, 1) for q in bottom if q != p) == 1).only_enforce_if(on)


SOFT_RULES = {"K6": _soft_k6, "K7": _soft_k7, "K8": _soft_k8, "K9": _soft_k9, "K10": _soft_k10,
              "K12": _soft_k12}


def count_breaks(inst: Instance, matches: Iterable[Match]) -> int:
    """Liczba przerw policzona z listy meczów, tak jak robi to walidator jury (pauza nie jest przerwą)."""
    venue: dict[str, dict[int, bool]] = {t: {} for t in inst.teams}
    for r, h, a in matches:
        venue[h][r] = True
        venue[a][r] = False
    return sum(1 for v in venue.values() for r in range(2, inst.num_rounds + 1)
               if r in v and r - 1 in v and v[r] == v[r - 1])


def count_changes(inst: Instance, matches: Iterable[Match]) -> int:
    """Liczba meczów poprzedniego terminarza, które mają teraz inną kolejkę albo gospodarza.

    Nierozegrane mecze drużyny wycofanej nie liczą się: one się po prostu nie odbędą.
    """
    gone = set(inst.withdrawn)
    return sum(1 for m in set(inst.previous) - set(matches)
               if m[0] <= inst.played_rounds or not {m[1], m[2]} & gone)


def unmet_wishes(inst: Instance, matches: Iterable[Match]) -> list[str]:
    """Identyfikatory życzeń klubów (K11), których terminarz nie spełnia."""
    home = {(r, h) for r, h, _ in matches}
    away = {(r, a) for r, _, a in matches}
    return [w.id for w in inst.wishes if (w.round, w.team) not in (home if w.at_home else away)]
