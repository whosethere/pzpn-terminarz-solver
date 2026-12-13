# Terminarz ligi: solver i aplikacja operatora

Rozwiązanie zespołu ArtificialTeam na Hackathon PZPN 2026, Challenge 1 „Ułóż terminarz ligi”.

Program czyta plik JSON z danymi ligi i zapisuje plik JSON z terminarzem (`FEASIBLE`) albo
z dowodem, że terminarza nie ma (`INFEASIBLE_PROVEN`, z nieredukowalnym zbiorem wykluczających
się warunków w polu `conflict`). Dane z nieparzystą liczbą drużyn bez zgody na pauzy albo
z błędną pozycją warunku dostają `INVALID_INPUT` z nazwą pola, o które chodzi.

Technologia: Python 3.12, OR-Tools CP-SAT 9.15.6755, obraz Dockera `python:3.12-slim`.

Dokument ma dwie części: **[1. Najważniejsze](#1-najważniejsze)** (wynik, uruchomienie, gdzie co jest, licencja)
i **[2. Szczegóły](#2-szczegóły)** (reguły, sposób działania, pomiary, testy, ograniczenia).

## 1. Najważniejsze

### Stan

| Część oceny | Punkty | Stan |
| --- | --- | --- |
| Testy automatyczne | 195 | 195 / 195 w podglądzie API jury (85 / 85 testów PASS, wszystkie oceny warunków 1,0) |
| K31: aplikacja operatora | 20 (jury) | `app/` |
| K32: kod i dokumentacja | 20 (jury) | `src/terminarz/`, ten plik, `docs/` |
| K33: testy własne | 15 (jury) | `tests/` (431 testów + 13 wydajnościowych), `tools/fuzz.py`, `tools/oracle.py` |
| Razem | 250 | |

Wersja końcowa to solver bazowy z dodanymi 12 i 13 grudnia strategiami poprawiania wyniku
(pliki `pairs.py`, `patterns.py`, `repair_pairs.py`, `slots.py`, `venues.py`, `v5.py`, `v6.py`
w `src/terminarz/`). Wersja bazowa jest na gałęzi `baza`. W raportach `docs/pomiary/` wersja
końcowa nazywa się „kandydat V6b”.

### Szybki start

Kontener, tak jak uruchamia jury (bez sieci, 2 rdzenie, 1 GB, UID 10000, system plików tylko do odczytu):

```
docker build -t terminarz .
docker run --rm --network=none --cpus=2 --memory=1g --user 10000 --read-only --tmpfs /tmp \
    -v "$PWD/dane":/dane terminarz --input /dane/data.json --output /dane/result.json
```

Wszystkie testy jawne w warunkach jury (każdy test w osobnym kontenerze, limit czasu jury,
walidator jury; tabela na ekranie i w pliku `wyniki_mac.txt`):

```
./test_mac.sh                # 45 testów jawnych, ok. 8-10 minut
./test_mac.sh base K3 L5     # tylko wybrane katalogi albo testy
```

Lokalnie (Python 3.11 lub nowszy i [uv](https://docs.astral.sh/uv/); obraz i pomiary używają
3.12; wersję OR-Tools 9.15.6755 przypina `uv.lock`):

```
uv sync
uv run pytest                            # testy własne
uv run pytest -m perf                    # testy wydajnościowe (2 wątki, progi czasu i jakości)
uv run python app/server.py              # aplikacja operatora: http://127.0.0.1:8787
TERMINARZ_K23_OPPONENTS=0 TERMINARZ_K23_BYE=0 \
    uv run solve --input pakiet/tests/base/base_01.input.json --output result.json
```

Dwa przełączniki strategii K23 są wyłączone w `Dockerfile` (`TERMINARZ_K23_OPPONENTS=0`,
`TERMINARZ_K23_BYE=0`), bo w pomiarze `K23_OPPONENTS` pogarszał wynik. Program uruchomiony poza
Dockerem potrzebuje tych samych zmiennych środowiskowych, żeby zachowywać się tak jak obraz.
Aplikacja operatora (`app/server.py`) ustawia je sama. Testy własne uruchomione samym
`uv run pytest` działają z domyślnymi wartościami przełączników (oba włączone); konfigurację
z obrazu sprawdza polecenie z sekcji „Testy”.

Opcje programu:

| Opcja | Znaczenie |
| --- | --- |
| `--input`, `--output` | plik z danymi i plik na wynik (zapis atomowy: plik tymczasowy w katalogu wyniku, potem zmiana nazwy) |
| `--time-limit S` | budżet czasu liczony od startu programu; domyślnie 8 s dla 8 drużyn, 16,5 s dla testów K3, K4, K23 i 54 s dla pozostałych (limity jury: 10, 20 i 60 s) |
| `--workers N` | liczba wątków solvera; domyślnie zmienna `TERMINARZ_WORKERS` albo 2 |
| `--rules K11,K21` | reguły, które mają obowiązywać dodatkowo, jakby ich kody były w polu `scored` danych |
| `--start PLIK` | wcześniejszy wynik (pole `matches`) jako punkt startowy do dalszego poprawiania |

Pierwszy poprawny wynik trafia do pliku zwykle w ciągu sekundy lub dwóch, a każdy lepszy go
zastępuje, więc zatrzymanie programu po limicie zostawia najlepszą dotychczasową odpowiedź.
Postęp i diagnostyka idą na standardowe wyjście błędów (wiersze `[terminarz] ...`).

### Co gdzie jest (mapa dla jury)

| Element | Gdzie |
| --- | --- |
| Solver oceniany automatycznie | `src/terminarz/`, `Dockerfile` |
| K31: aplikacja operatora | `app/` (opis ekranów i scenariusz pokazu w 10 minut: `app/README.md`) |
| K32: kod | `src/terminarz/` (podział na moduły niżej, w sekcji „Podział odpowiedzialności”) |
| K32: dokumentacja | ten plik; `docs/optymalizacje.md` i `docs/v3.md`, `docs/v4.md`, `docs/v5.md`, `docs/v6.md` (strategie poprawiania i ich przełączniki); `docs/pomiary/` (notatki z pomiarów kolejnych wersji); `docs/pigulka/index.html` (skrót wiedzy o rozwiązaniu: pojęcia, model, pytania i odpowiedzi) |
| K33: testy własne | `tests/` (pytest), `tools/fuzz.py` (generator testów), `tools/oracle.py` (niezależny model kontrolny) |
| Wyniki dla testów jawnych | `results/public/` (45 plików `<test>.result.json`, opis pod tabelą; tworzy je `tools/run_public.py`) |
| Przykłady danych | `examples/` (liga 18 drużyn z położeniem klubów, zadania dodatkowe z wynikami) |
| Materiały organizatora | `pakiet/` (karta zadania, walidator jury, testy jawne, klient API) |

`results/public/` zawiera po jednym pliku na test jawny: 30 terminarzy i 15 dowodów sprzeczności.
Wartości odpowiadają wersji końcowej, np. K3_01 18 i K3_02 70 przerw, K23_01 21 i K23_02 10 zmian,
L5_01 14 i L5_02 16 przerw. Pliki odtwarza polecenie
`TERMINARZ_K23_OPPONENTS=0 TERMINARZ_K23_BYE=0 uv run python tools/run_public.py`, które każdy
wynik sprawdza walidatorem jury.

### Licencja

Apache License 2.0 (pliki `LICENSE` i `NOTICE`). Katalog `pakiet/` to materiały organizatora
hackathonu, nieobjęte tą licencją (`pakiet/UWAGA.md`).

## 2. Szczegóły

### Obsługiwane reguły

Reguły ligi i warunki twarde z danych obowiązują zawsze. Warunki jakości i reguły dodatkowe
działają wtedy, gdy ich kod jest w polu `scored` danych albo w opcji `--rules`.

| Kod | Reguła | Gdzie w kodzie |
| --- | --- | --- |
| H1-H3, K1, K4 | jedna albo dwie rundy, lustro wiosny, pauzy przy nieparzystej liczbie drużyn | `model.py` (`_build_core`, `_build_rounds`) |
| H4, H5, K13-K17 | wybory telewizji, pary i grupy bezpieczeństwa, zakaz i nakaz gry u siebie, mecz zakazany w kolejce, odstęp między meczami | `model.py` (`_add_condition`) |
| H6, K18 | najdłuższa seria meczów u siebie albo na wyjeździe | `model.py` (`_add_streaks`) |
| K3, K5, L5 | jak najmniej przerw | `model.py` (`_add_quality_objective`), `search.py` (`k3_cascade`, `break_ladder`, `try_patterns`), `pairs.py`, `patterns.py`, `venues.py` |
| K6-K10, K12 | warunki miękkie: początek i koniec bez przerw, limit przerw drużyny, równowaga dom-wyjazd, styk rund, mecze czołówki, start beniaminka | `model.py` (`SOFT_RULES`) |
| K11, L6 | życzenia klubów; w L6 najpierw przerwy, potem życzenia | `model.py` (`quality_value`, `_add_quality_objective`) |
| K19, K20 | nieredukowalny konflikt w teście bez rozwiązania | `solver.py` (`_minimal_conflict`, `_conflict_core`) |
| K21 | propozycja naprawy: najmniej wyborów telewizji i par bezpieczeństwa do usunięcia, z terminarzem (pole `repair`) | `solver.py` (`_repair`) |
| K22, K23 | zmiana w sezonie: rozegrane kolejki bez zmian, jak najmniej zmienionych meczów | `search.py` (`round_repair`), `inseason.py` (`change_minima`), `repair_pairs.py` |
| K24, K25 | wycofanie drużyny (pole `withdrawn`); w K25 najpierw jak najkrótszy sezon | `model.py` (`_build_free_core`) |
| K26 | zamiana dwóch kolejek z wykryciem konfliktów albo przełożenie meczu (pole `change`) | `solver.py` (`_swap_rounds`), `check.py` |
| K27, K28 | obsada sędziów (pole `referee` przy meczu) | `officials.py` |
| K29 | godziny meczów (pole `kickoff` przy meczu) | `officials.py`, `model.py` |
| K30 | trzy warianty terminarza różniące się w co najmniej 10% meczów (pole `variants`) | `search.py` (`variants`) |
| X1 | spoza katalogu jury: wyjazdy w kolejkach w środku tygodnia (pole `travel`) | `travel.py` |

Warunki K9-K12, K21, K22, K24-K30, L3 i L6 nie mają testów jury, a karta opisuje je jednym
zdaniem. Przyjęte odczytanie każdego z nich jest w opisie odpowiedniej funkcji lub modułu,
a zachowanie pokazują testy w `tests/test_catalogue.py` i `tests/test_officials.py`.

Rozszerzenie X1: katalog jury nie zna położenia klubów. Reguła X1 dodaje je do danych razem
z listą kolejek granych w środku tygodnia; solver minimalizuje wtedy kilometry wyjazdów w takich
kolejkach (po przerwach i życzeniach), a opcjonalny `max_midweek_km` jest warunkiem twardym.

```
"travel": {"locations": {"Legia": [52.22, 21.04], ...}, "midweek_rounds": [6, 13, 23, 30], "max_midweek_km": 300}
```

Pokaz na lidze 18 drużyn (`examples/liga18_podroze.json`), bez limitów jury:
`uv run python tools/travel_demo.py --time-limit 300 --workers 8`.

### Jak to działa

1. **Warunki twarde.** Model CP-SAT ze zmiennymi „kto kogo podejmuje w której kolejce” dla
   pierwszej rundy; wiosna jest lustrem. Wynik to terminarz albo dowód sprzeczności. Pierwszy
   poprawny terminarz od razu trafia do pliku wyniku.
2. **Poprawianie** (`search.py`, funkcja `improve`), dopóki jest czas. Każda strategia jest
   opakowana zabezpieczeniem: jej błąd jest logowany, a program idzie dalej z najlepszym
   dotychczasowym terminarzem. Każdy terminarz z modelu uproszczonego przechodzi przed zapisem
   niezależny sprawdzacz (`check.py`) i ponowne przeliczenie przerw albo zmian.
   - **K3, duża parzysta liga** (`k3_cascade`, `pairs.py`): model par z jedną zmienną na parę
     i kolejkę i osobnym wyborem gospodarza. Kolejne próby dopuszczają najwyżej 2, potem 3,
     potem 4 przerwy na drużynę w pierwszej rundzie. Przy dwóch rundach dochodzą tabele wzorców
     dom-wyjazd, próby z trzecią przerwą dla jednej lub dwóch drużyn i dolna granica przerw
     wyliczona z warunków (`venues.py`, `slots.py`). Kaskada zużywa najwyżej 80% pozostałego
     czasu; reszta idzie na pełny model bez limitu.
   - **Drabina przerw** (`break_ladder`): pytanie o terminarz z dokładnie N-2, N, N+2, …
     przerwami. Ustalona liczba pozwala dopisać ograniczenia wynikające ze struktury układów
     dom-wyjazd, więc minimum dla 16 drużyn wychodzi w kilka sekund zamiast w ponad minutę.
   - **L5, 16 drużyn**: dolna granica z warunków; po wykluczeniu 14 przerw próba rozkładu
     2/12/2 (dwie drużyny bez przerw, dwanaście z jedną, dwie z dwiema) i dekompozycja
     na wzorce dom-wyjazd z osobnym przydziałem spotkań (`patterns.py`, `try_patterns`).
   - **K23, zmiana w sezonie** (`round_repair`, `inseason.py`, `repair_pairs.py`): dolna
     granica liczby zmian dla każdej kolejki; mały model w kolejkach, których dotyczą nowe
     warunki; pełny model z limitem liczby zmienianych kolejek; domknięcie każdej poprawy małym
     modelem. Gospodarza przyszłego meczu można zamienić, jedna para kosztuje najwyżej jedną
     zmianę. W lidze od 21 drużyn z pauzami działa model par, a przy dokładnie dwóch otwartych
     kolejkach wybór dotyczy całych cykli spotkań. Osiągnięcie sumy dolnych granic kończy naprawę.
   - **Pozostałe cele**: zwykła optymalizacja CP-SAT od pierwszego poprawnego terminarza.
3. **Sprzeczność.** Warunki usuwamy po kolei; warunek wypada z konfliktu tylko wtedy, gdy
   reszta jest nadal udowodnioną sprzecznością. W ligach większych niż 8 drużyn solver najpierw
   sam wskazuje rdzeń sprzeczności (warunki użyte w dowodzie; w przykładzie z 97 warunkami zostaje
   12 po 0,4 s), a usuwanie po jednym dotyczy już tylko rdzenia. `INFEASIBLE_PROVEN` zgłaszamy
   wyłącznie po dowodzie solvera dla pełnego modelu samych warunków twardych.

Szczegóły strategii, ich przełączniki (zmienne `TERMINARZ_...`) i sposób pomiaru:
`docs/optymalizacje.md` (wzorce K3 i L5, granice K23), `docs/v3.md` (kaskada K3, lustro),
`docs/v4.md` (tabele i wyjątki K3, adaptacyjny czas), `docs/v5.md` (dolne granice, zawężanie
terminów par), `docs/v6.md` (jedna runda K3, model par w K23). Te dokumenty powstawały przed
pomiarami kolejnych wersji i opisują stan z chwili pisania; wyniki końcowe są w sekcji niżej.

#### Podział odpowiedzialności

| Plik | Odpowiada za |
| --- | --- |
| `src/terminarz/cli.py` | punkt wejścia, zegar od startu programu, atomowy zapis, gorszy wynik nie nadpisuje lepszego |
| `src/terminarz/instance.py` | wczytanie i sprawdzenie danych (`INVALID_INPUT` z nazwą pola) |
| `src/terminarz/model.py` | model CP-SAT: reguły ligi, warunki z danych, cele |
| `src/terminarz/solver.py` | przebieg jednego testu od danych do wyniku, konflikt, naprawa |
| `src/terminarz/search.py` | strategie poprawiania terminarza i warianty |
| `src/terminarz/pairs.py` | model K3 z jedną zmienną na parę i kolejkę |
| `src/terminarz/patterns.py` | wzorce dom-wyjazd, przydział spotkań i wykluczanie sprzecznych decyzji w L5 i K3 |
| `src/terminarz/venues.py` | wymuszone strony gry i dolne granice przerw |
| `src/terminarz/slots.py` | możliwe terminy par w K3 i K23 oraz filtry wzorców K3 |
| `src/terminarz/repair_pairs.py` | naprawa par w K23, pauzy i zamiana cykli dwóch kolejek |
| `src/terminarz/inseason.py` | które kolejki poprzedniego terminarza łamią nowe warunki, dolne granice zmian |
| `src/terminarz/v5.py`, `src/terminarz/v6.py` | przełączniki strategii (zmienne środowiskowe) |
| `src/terminarz/check.py` | niezależny sprawdzacz terminarza (bez OR-Tools) z komunikatami o naruszeniach |
| `src/terminarz/officials.py` | sędziowie i godziny meczów na gotowym terminarzu |
| `src/terminarz/travel.py` | rozszerzenie X1: odległości i kolejki w środku tygodnia |

#### Jak dodać regułę

- **Twarda z identyfikatorem** (trafia też do raportu sprzeczności): nazwa pola w `ID_FIELDS`
  i funkcja sprawdzająca dane w `instance.py`, gałąź w `ScheduleModel._add_condition`
  w `model.py` oraz funkcja w `HARD_RULES` w `check.py`.
- **Miękka**: kod w `SOFT_CODES` w `instance.py`, funkcja w `SOFT_RULES` w `model.py`
  (dostaje model i literał, pod którym reguła obowiązuje) i w `SOFT_RULES` w `check.py`.
- **Nowy cel** (jak życzenia albo kilometry): wyrażenie i jego górne ograniczenie na liście
  `tiers` w `model.quality_value`. Model i `search.schedule_value` muszą przekazywać te same składniki.
- **Na gotowym terminarzu** (jak sędziowie): osobny moduł wołany z `solver.py`, wzorem `officials.py`.

Przykładem pełnej nowej reguły jest `travel.py` z testami w `tests/test_travel.py`.

### Wyniki pomiarów

Wszystkie liczby dotyczą obrazu końcowego. „Baza” to wersja z gałęzi `baza`.

Raporty, z których pochodzą te liczby: `docs/pomiary/podsumowanie.md` (wybór wersji końcowej)
i `docs/pomiary/v6b_kandydat.md` (pełna bateria). Surowe dzienniki i zbiory lig użyte w pomiarach
nie są w repozytorium. Bez klucza zespołu da się odtworzyć: 45 testów jawnych (`./test_mac.sh`
albo `tools/bench_docker.py --corpus public`), testy własne oraz kampanię generatora na nowych
danych (`tools/fuzz.py`). Wyniki na 85 testach z puli API wymagają klucza zespołu.

| Pomiar | Wynik |
| --- | --- |
| Benchmark 130 testów (45 jawnych + 85 z puli API) w limitach jury, przy 2 rdzeniach i przy 1 rdzeniu, po 3 powtórzenia | 195,00 / 195 w obu ustawieniach; 780 przebiegów, 0 niepełnych, 0 zabitych po limicie |
| API jury | 85 / 85 testów PASS, wszystkie oceny warunków 1,0, podgląd 195 / 195 |
| MacBook Air M1 (colima, 4 rdzenie, 6 GB), `./test_mac.sh` | 45 / 45 testów jawnych; pierwszy plik wyniku po 0,4-1,1 s; najdłuższy test 16,7 s z 20 s |

Testy z puli API pobiera `tools/api.py` z kluczem zespołu; nie są częścią repozytorium.

**K3 (przerwy).**

| Pomiar | Baza | Wersja końcowa |
| --- | --- | --- |
| 80 lig nieużywanych przy strojeniu, suma przerw | 4110 | 3220 (-22%); lepiej w 58 ligach, gorzej w 2 |
| 24 drużyny, 2 rundy: średnio / najgorszy przypadek | 113 / 130 | 71 / 78 |
| K3_02 przy 1 rdzeniu (cel jury 166) | 148-164 | 70-72 |

Testy jury w wersji końcowej: K3_01 18, K3_02 68-70, K3_p01 20, K3_p02 68-70, K3_p03 26,
K3_p04 30-32 przerw (testy z `_p` w nazwie pochodzą z puli API jury; nie ma ich w `pakiet/tests/`).

**K23 (zmiany w sezonie).** Na 63 przypadkach z minimum udowodnionym niezależnym modelem
wersja końcowa trafia minimum w 60 (baza w 57). Testy jury (K23_01 i K23_02
jawne oraz K23_p01-K23_p04 z puli API): 21, 10, 16, 10, 9 i 13 zmian; każdy z oceną warunku 1,0
w API jury.

**L5.** Zawsze cel jury (14 albo 16 przerw). Tam, gdzie cel to 16, wersja końcowa kończy po
3-4 s zamiast 10-25 s. Przy 1 rdzeniu baza trafiała cel L5_p02 w 8 z 15 przebiegów, wersja
końcowa w 15 z 15.

**Poprawność.** Kampania `tools/fuzz.py` z modelem kontrolnym `tools/oracle.py` na obrazie końcowym:

| Zbiór | Wynik |
| --- | --- |
| Zapisane dane: 540 dużych przypadków i 1500 małych lig | bez zastrzeżeń |
| Świeże dane: 7500 małych lig i 890 dużych przypadków | 1 zastrzeżenie (niżej) |
| Odpowiedzi `INFEASIBLE_PROVEN` nierozstrzygnięte przez model kontrolny | 0 |
| Dolna granica K3 wobec udowodnionego minimum, 152 ligi | ani razu za wysoka |

Jedyne zastrzeżenie: liga 17 drużyn ze 114 warunkami, konflikt nie został w pełni skrócony
w limicie 20 s (tak samo w wersji bazowej). Testy jury K19 i K20 mają 8 drużyn.

#### Co zmierzyliśmy i odrzuciliśmy

Strategie wybieramy pomiarem: te same dane, ten sam budżet (16,5 s, 2 wątki), warianty na
przemian, po kilka powtórzeń. Wiersze bez dopisku dotyczą eksperymentów na wersji bazowej.

| Pomysł | Wynik pomiaru | Decyzja |
| --- | --- | --- |
| K23: pełny model z limitem zmienianych kolejek + domknięcie małym modelem | w Dockerze z limitami jury, 41 przypadków z udowodnionym minimum po 2 razy: ligi 24-25 drużyn średnio 0,95 zmiany ponad minimum zamiast 2,32; ligi 16-20 drużyn 26/26 trafionych minimów zamiast 24/26 | wdrożone (`round_repair`) |
| K23: dokładanie po jednej kolejce do najlepszej naprawy | 352 zmiany zamiast 199 na 11 trudnych przypadkach: czas schodzi na dowody, że kolejka nic nie daje | odrzucone |
| K23: sąsiednie kolejki (poprzednia wersja) | najlepsze naprawy otwierają 2-6 kolejek odległych od wskazanych | zastąpione |
| K23: przełącznik `K23_OPPONENTS` (wersja końcowa) | 41 przypadków po 2 razy: suma zmian 1059 wobec 1024 po wyłączeniu; ligi 20 drużyn 4/6 trafionych minimów wobec 6/6 | wyłączony w `Dockerfile` razem z `K23_BYE` |
| K3: start od tabeli Bergera z dopasowaniem drużyn (dokładnym, CP-SAT) | start 125 przerw zamiast 210, ale wynik końcowy w granicach szumu | odrzucone |
| K3: poprawianie samych gospodarzy przy ustalonych parach | bez zysku | odrzucone |
| K3: własny LNS po kolejkach (4-6 kolejek wolnych, reszta zamrożona) | gorzej w 44 z 48 przebiegów; LNS wbudowany w CP-SAT jest lepszy | odrzucone |
| K3: oszczędny zapis przerw (1 zmienna zamiast 3) | wyraźnie gorzej | odrzucone |
| K3: inne ustawienia solvera, dłuższe szczeble drabiny, drabina w dół | bez zysku albo gorzej | odrzucone |

Te konkretne eksperymenty K3 nie dały zysku i to pozostaje prawdą. Wyciągnęliśmy z nich
wniosek, że w K3 przy 24 drużynach wynik zależy głównie od szybkości procesora. Ten wniosek
okazał się błędny: późniejsza kaskada „najwyżej 2 przerwy na drużynę” w modelu par zadziałała
(w lidze 24 drużyn na dwie rundy średnio 71 przerw zamiast 113) i jest dziś strategią K3.
Liczby w wierszach K3 tej tabeli pochodzą z wcześniejszych eksperymentów na innych danych i nie
są porównywalne z tabelą K3 wyżej.

### Testy

```
uv run pytest                 # 431 testów: reguły, cały program, przypadki brzegowe, testy własności
uv run pytest -m perf         # 13 testów wydajnościowych: 2 wątki, progi czasu i jakości
```

Testy uruchamiane jak wyżej działają z domyślnymi wartościami przełączników (oba przełączniki
K23 włączone; testy same ich nie ustawiają). Żeby sprawdzić konfigurację z obrazu, uruchom
`TERMINARZ_K23_OPPONENTS=0 TERMINARZ_K23_BYE=0 uv run pytest`. Spodziewany wynik domyślnego
uruchomienia: 431 zaliczonych, 13 pominiętych (znacznik `perf`). Stan końcowy repozytorium
sprawdziliśmy z ustawieniami jak w obrazie: 431 / 431 oraz 13 / 13 testów wydajnościowych,
a `tools/run_public.py --pin` dał 45 / 45 na testach jawnych.

| Plik | Co sprawdza |
| --- | --- |
| `tests/test_check.py` | każda reguła osobno na ręcznie ułożonych terminarzach; zgodność sprawdzacza z walidatorem jury na terminarzach wzorcowych i ich losowych zmianach (ziarno 20261212) |
| `tests/test_public.py` | cały program na jawnych testach jury dla 8 drużyn: werdykt walidatora, oceny warunków, konflikt |
| `tests/test_catalogue.py` | reguły katalogu bez testów jury: K9-K12, L6, K21, K22, K24-K30 |
| `tests/test_officials.py` | sędziowie i godziny meczów, w tym porównanie z pełnym przeszukaniem |
| `tests/test_travel.py` | rozszerzenie X1 |
| `tests/test_robustness.py` | śmieciowe dane, zgodność sprawdzania danych z walidatorem jury na 1500 losowych zmianach, drabina przerw kontra udowodnione minimum, awaria strategii, nieredukowalny konflikt w lidze 24 drużyn (`tests/data/`), cały program z wiersza poleceń |
| `tests/test_properties.py` | 80 losowych lig 4 drużyn: odpowiedź solvera kontra pełne przeszukanie 384 terminarzy; konflikt musi być sprzeczny i nieredukowalny |
| `tests/test_fuzz.py` | 12 lig z generatora własnych testów, każda z „bliźniakiem”; odpowiedź oceniają walidator jury i model kontrolny |
| `tests/test_inseason.py` | klocki naprawy w sezonie na teście K23_01 z udowodnionym minimum: limit zmienianych kolejek, „mniej zmian niż dotąd”, mały model |
| `tests/test_optimizations.py` | naprawy K23, próba L5, oba modele K3, wynik startowy i powtarzalność tasowania |
| `tests/test_patterns.py` | liczba wzorców dom-wyjazd, zgodność z terminarzami jury, odrzucanie konfliktów i koniec czasu przy przydziale spotkań |
| `tests/test_v3.py` | ograniczenia pomocnicze, lustro i naprawa dwóch kolejek |
| `tests/test_v4.py` | różne zapisy tych samych warunków dają to samo na przypiętych terminarzach |
| `tests/test_v5.py` | dolne granice obejmują wszystkie dopuszczalne poprawy, także z pauzami |
| `tests/test_v6.py` | strategie K3 i równoważność napraw K23 z pełną historią ligi |
| `tests/test_app.py` | aplikacja operatora: serwer uruchamia solver, werdykt walidatora, raport sprzeczności i naprawa, zapis terminarzy |
| `tests/test_performance.py` | (`-m perf`) znane trudne przypadki muszą osiągnąć próg jakości w progu czasu |

Przykłady błędów, które te testy wykryły w trakcie pracy (każdy ma dziś swój test):

| Błąd | Test |
| --- | --- |
| Pole dodatkowe z nietypową wartością (`"promoted": [{}]`) kończyło poprawny test odpowiedzią `UNKNOWN` | `test_robustness.py::test_junk_in_optional_fields_never_changes_the_status` |
| Plik wyniku zapisany w kontenerze miał prawa 0600 i był nieczytelny z zewnątrz | `test_robustness.py::test_cli_writes_one_clean_result_file` |
| K25: krótszy sezon był znajdowany, ale nie trafiał do pliku wyniku (porównanie wartości w różnych skalach) | `test_catalogue.py::test_k25_withdrawal_in_odd_league_shortens_the_season` |
| K24: skreślone mecze drużyny wycofanej liczyły się jako zmiany, a jej wybór telewizji jako naruszenie | `test_catalogue.py::test_k24_withdrawal_keeps_everything_else` |
| Liga 25 drużyn z pauzami: pierwszy zapis pauz nie mieścił się w limicie czasu | `test_performance.py::test_answer_time[K4_02]` |
| L5: zwykła optymalizacja nie dochodziła do 14 przerw w 60 s na 2 wątkach | `test_performance.py::test_quality_within_budget[L5_01]` |
| Wyjątek w jednej strategii poprawiania zostawiał terminarz startowy z ok. 100 przerwami | `test_robustness.py::test_failing_strategy_does_not_cancel_the_others` |
| Plik danych zapisany z BOM albo w UTF-16 kończył się odpowiedzią `UNKNOWN` | `test_robustness.py::test_cli_reads_input_saved_with_a_byte_order_mark` |
| Liga 24 drużyn z 97 warunkami bez rozwiązania: usuwanie warunków po jednym nie mieściło się w limicie i konflikt (45 warunków) dało się skrócić; znalazł to generator | `test_robustness.py::test_conflict_in_a_big_league_is_irreducible`, `test_performance.py::test_big_league_conflict_fits_the_short_limit` |

Sprawdzenie na materiałach jury i w warunkach jury:

```
TERMINARZ_K23_OPPONENTS=0 TERMINARZ_K23_BYE=0 \
    uv run python tools/run_public.py --pin                     # testy jawne + walidator jury, wyniki w results/public/
docker build -t terminarz . && uv run python tools/bench_docker.py --corpus public   # każdy test jawny w kontenerze z limitami jury
uv run python tools/api.py status                               # postęp zespołu w API jury
uv run python tools/api.py sweep                                # wszystkie testy punktowe przez API
```

`tools/bench_docker.py` zabija kontener po limicie czasu jury i podaje dla każdego testu werdykt,
czas do pierwszego pliku wyniku, czas całkowity, szczyt pamięci oraz szacunek punktów. Klucz
zespołu do API: zmienna `PZPN_API_KEY` albo plik `key.txt` (poza repozytorium).

#### Generator własnych testów

Testy jury znamy tylko z kilku przykładów na warunek, a testy ukryte będą inne. `tools/fuzz.py`
tworzy dowolnie wiele nowych lig w kształcie testów jury (te same liczby drużyn, rodzaje i liczby
warunków, do tego rozmiary „o oczko dalej”, np. 20 i 22 drużyny) i sprawdza odpowiedź programu
bez udziału samego solvera:

```
python tools/fuzz.py --family small --count 3000 --jobs 13                       # poprawność
python tools/fuzz.py --family k3 k4 k23 --count 40 --docker --cpus 1 --jobs 4    # czasy w warunkach jury
python tools/fuzz.py --family dense --count 60 --docker --jobs 4                 # ligi obłożone warunkami gęściej niż u jury
python tools/fuzz.py --family k3 k23 --count 20 --keep results/fuzz/corpus       # zapis wygenerowanych danych
python tools/fuzz.py --corpus results/fuzz/corpus --docker --cpus 1              # te same dane jeszcze raz
python tools/fuzz.py --replay results/fuzz/failures/<nazwa>                      # powtórka przypadku z zastrzeżeniem
python tools/oracle.py --self-test                                               # kontrola modelu kontrolnego
```

| Skąd wiadomo, że odpowiedź jest dobra | Co to wykrywa |
| --- | --- |
| Test „podłożony”: najpierw powstaje losowy poprawny terminarz, a warunki są z niego odczytane, więc rozwiązanie istnieje z definicji | fałszywe `INFEASIBLE_PROVEN` (u jury -1 pkt), `UNKNOWN` |
| Walidator jury na każdym terminarzu | naruszenie reguły, błędna liczba przerw w `penalties` |
| Model kontrolny `tools/oracle.py`: osobny, celowo najprostszy zapis reguł, napisany wyłącznie na podstawie karty i walidatora, bez wglądu w kod solvera | fałszywy brak rozwiązania, konflikt, który nie jest sprzeczny albo da się skrócić, liczba przerw albo zmian gorsza od udowodnionego minimum |
| „Bliźniak”: te same dane po przemianowaniu drużyn i przetasowaniu list | odpowiedź zależną od kolejności danych |
| Zatrzymanie programu po limicie jury | przekroczenie czasu |
| Szczyt pamięci kontenera (z `--docker`) | zbliżanie się do limitu 1 GB |

Rodzina `small` jest wyznaczona przez ziarno, o ile maszyna nie jest przeciążona. Duże ligi
powstają z terminarza szukanego przez ograniczony czas, więc do powtórzeń na tych samych danych
służą `--keep` i `--corpus`. Przypadki z zastrzeżeniami zapisują się w `results/fuzz/failures/`;
każdy potwierdzony błąd dostaje test w `tests/`. Katalogi `results/fuzz/...` powstają przy
uruchomieniu generatora; nie ma ich w repozytorium.

### Znane ograniczenia

- **K3 przy 14 drużynach w jednej rundzie.** Drabina przerw z wersji bazowej trafia tam
  udowodnione minimum częściej niż wersja końcowa: w 27 z 33 lig wobec 19 z 33.
- **Bardzo duże konflikty.** Przy 80 i więcej warunkach solver może nie skrócić konfliktu
  do końca w limicie 20 s. Odpowiedź `INFEASIBLE_PROVEN` jest wtedy poprawna, ale `conflict`
  nie musi być nieredukowalny.
- **L5_p02 przy 1 rdzeniu pod dużym obciążeniem maszyny** jest dwumodalny: program albo kończy
  w kilka sekund z celem 16, albo wykorzystuje cały czas i zostaje powyżej celu.
- **Ustawienia w obrazie.** Dwa przełączniki K23 są ustawione w `Dockerfile`, a nie w kodzie
  (patrz „Szybki start”).
