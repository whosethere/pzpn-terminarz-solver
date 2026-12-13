# Kandydat „V6b”: V6 z `TERMINARZ_K23_OPPONENTS=0` i `TERMINARZ_K23_BYE=0`

Kod bez zmian względem V6; dwa ustawienia podane jako zmienne środowiskowe w obrazie.
Pomiar: 2026-12-13, 03:22-04:10, serwer 24-rdzeniowy (AMD EPYC 7443P), kontenery z limitami jury;
dodatkowe pomiary na maszynie testowej (16 rdzeni / 32 wątki). baza = wersja bazowa (stan
z 12 grudnia wieczorem); V4 i V6 to kolejne wersje strategii z nocy 12/13 grudnia.
Kandydat V6b został przyjęty jako wersja końcowa (uzasadnienie: `podsumowanie.md`).

## Wynik: pełna bateria bez zastrzeżeń

| Obszar | Wynik V6b |
| --- | --- |
| Benchmark 130 testów, 2 rdzenie | 195,00 / 195, 0 z niepełną oceną, 0 zabitych, brak różnic statusu wobec bazy |
| K3, 36 lig × 2 (V4 / V6 / V6b na przemian) | remis: suma przerw V4 2822, V6 2818, V6b 2808; V4 i V6b 12 : 18 przy 42 remisach |
| K23, 41 przypadków × 2 | **V6b 1026**, V4 1048, V6 1060; V4 i V6b 2 : 14 przy 66 remisach; minimum trafione 70 / 82 |
| Powtórzenia testów jury ×3 | K3: 18 / 70 / 20 / 70 / 26 / 32 za każdym razem; L5: zawsze cel; K23: 21 / 11 / 16 / 10 / 9 / 13 |
| Zapisany zbiór 540 dużych przypadków | 0 zastrzeżeń, statusy identyczne z bazą |
| 1500 małych lig, ziarno 11 | 0 zastrzeżeń |
| **Świeże dane, ziarno 21:** 1500 małych lig | 0 zastrzeżeń |
| **Świeże dane, ziarno 21:** 200 dużych (dense, k23, k3, k4, league) | 0 zastrzeżeń |
| Odpowiedzi „brak rozwiązania” nierozstrzygnięte przez model kontrolny | 0 |
| `pytest -m perf`, wolna maszyna | 13 / 13 |
| `pytest` | 425 zaliczonych, 1 niezaliczony pod obciążeniem (opis niżej) |

## Który przełącznik K23 szkodzi (maszyna testowa, 41 przypadków × 2)

| Wariant V6 | suma zmian | średnio ponad minimum | trafione | 20 drużyn |
| --- | --- | --- | --- | --- |
| tylko `K23_OPPONENTS=0` | 1018 | 0,27 | 71 / 82 | 6 / 6 |
| tylko `K23_BYE=0` | 1053 | 0,70 | 58 / 82 | 4 / 6 |
| oba wyłączone (V6b) | 1022 | 0,32 | 71 / 82 | 6 / 6 |

Szkodzi wyłącznie `K23_OPPONENTS`. `K23_BYE` można zostawić włączone albo wyłączyć: bez różnicy.

## Uwagi

- **K23_02 (test jury, 25 drużyn):** V6b daje 11 zmian w każdym z 3 powtórzeń, V4 i baza 10
  (cel jury 13, ocena 1,0). Na 50 przebiegach lig 25 drużyn V6b jest mimo to najlepsza
  (średnio 0,52 ponad minimum, V4 0,96).
- **L5_p02 przy 1 rdzeniu:** na niezapchanej maszynie (maszyna testowa, 15 powtórzeń) V4 i V6b trafiają
  cel 15 / 15, baza 8 / 15. Przy 12 kontenerach naraz i 1 rdzeniu (serwer) chybiają wszystkie
  wersje (baza 18, V4 18, V6b 20). Wynik jest dwumodalny (kilka sekund i 16 albo 54 s i 18-20): we wcześniejszej serii 5 powtórzeń
  przy większym obciążeniu maszyny testowej V6b trafił cel 1 / 5, V4 2 / 5, V6b z `L5_EARLY=0` 4 / 5.
  Przy 2 rdzeniach każdy przebieg trafił cel.
- **Benchmark przy 1 rdzeniu, serwer:** baza K3_02 = 164 (cel jury 166), K3_p02 138, K3_p04 68;
  V4 70 / 68 / 32; V6b 72 / 70 / 34. Jedyny test z niepełną oceną w każdej wersji: L5_p02.
- **Dolna granica `K3 floor`:** na 36 zapisanych ligach żaden przebieg żadnej wersji nie zszedł
  poniżej granicy V6; w 2 ligach wynik jest jej równy. Brak kontrprzykładu, dowodu nie mamy.
- **Niezaliczony test:** `tests/test_inseason.py::test_require_fewer_changes_is_strict` (test
  z bazy, nie z V6). Wymaga dowodu sprzeczności w 20 s; przy pełnym obciążeniu serwera solver
  zwrócił `UNKNOWN`. Na wolnej maszynie cały plik przechodzi (4 / 4).
- **Różnice statusu w małych ligach (13 w raporcie):** dane odniesienia powstały na innej maszynie
  i generator wylosował w tych miejscach inne ligi. Każda odpowiedź w tym przebiegu była sprawdzona
  modelem kontrolnym na danych, które faktycznie dostał solver (0 zastrzeżeń).

## Jak to ustawienie trafiło do wersji końcowej

Oba przełączniki są wyłączone w `Dockerfile` (`TERMINARZ_K23_OPPONENTS=0`, `TERMINARZ_K23_BYE=0`).
Wartości domyślne w kodzie zostały bez zmian, więc program uruchamiany poza Dockerem wymaga tych
samych zmiennych środowiskowych; `app/server.py` ustawia je sam.


## Dodatkowe sprawdzenia kandydata (05:30)

| Sprawdzenie | Wynik |
| --- | --- |
| API jury, 85 testów, obraz kandydata | 85 / 85 `PASS`, wszystkie oceny 1,0, podgląd 195 / 195 |
| Obraz zbudowany z kodu wersji końcowej, 3 × pełny benchmark przy 2 rdzeniach | 390 przebiegów, 0 niepełnych ocen, 0 zabitych |
| To samo przy 1 rdzeniu | 390 przebiegów, 0 niepełnych ocen, 0 zabitych |
| `pytest` / `pytest -m perf` na wolnej maszynie | 426 / 426 i 13 / 13 |
| Świeże dane, ziarna 31-33: 6000 małych lig | 0 zastrzeżeń |
| Świeże dane, ziarno 31: 690 dużych (dense, k4, league, k23, k3) | 1 zastrzeżenie: `dense_31_11`, konflikt nie w pełni skrócony w 16,5 s (17 drużyn, 114 warunków); baza i V4 tak samo |
| Dolna granica `K3 floor` kontra minimum udowodnione modelem kontrolnym, 152 ligi 12-14 drużyn | granica ani razu za wysoka; 0 fałszywych „minimum proven” na 56 ogłoszeń; granica równa minimum w 95 / 152 |

### Małe ligi K3: baza, V4 i V6b na tych samych 114 ligach z udowodnionym minimum

| Liga | baza: trafione / średnio ponad minimum | V4 | V6b |
| --- | --- | --- | --- |
| 12 drużyn, 1 runda (60) | 57 / 0,10 | 54 / 0,20 | 57 / 0,10 |
| 12 drużyn, 2 rundy (21) | 16 / 0,48 | 21 / 0,00 | 21 / 0,00 |
| 14 drużyn, 1 runda (33) | **27 / 0,36** | 17 / 1,09 | 19 / 0,85 |
| razem (114) | 100 / 0,25 | 92 / 0,42 | 97 / 0,30 |

**Znana słabość:** przy 14 drużynach w jednej rundzie baza (dokładna drabina przerw od N−2) trafia
minimum częściej niż kaskada. Możliwa poprawa: dla małych lig jednej rundy zostawić drabinę bazy
albo dać jej część czasu. Wersja końcowa tego nie robi.

## Dane spoza strojenia, testy z ustawieniami obrazu, przegląd kodu (06:00)

Zbiory 36 lig K3 i 41 przypadków K23 służyły do strojenia kolejnych wersji i do wyboru
przełączników, więc porównanie powtórzono na przypadkach, których przy tym nie używano
(zapisany zbiór generatora `tools/fuzz.py`, ziarno 11), na maszynie testowej, baza / V4 / obraz
wersji końcowej na przemian.

| Zbiór | baza | V4 | V6b |
| --- | --- | --- | --- |
| K3, 80 lig: suma przerw | 4110 | 3216 | 3220 |
| K3: bezpośrednio z bazą (lepsza / gorsza / remis) | nie dotyczy | 61 / 2 / 17 | 58 / 2 / 20 |
| K3, 24 drużyny, 2 rundy (12 lig): średnio / najgorszy | 112,8 / 130 | 71,5 / 82 | 71,0 / 78 |
| K3, 24 drużyny, 1 runda (12 lig) | 47,0 / 60 | 31,3 / 34 | 31,8 / 36 |
| K23, 63 przypadki z udowodnionym minimum: suma zmian | 756 | 760 | 751 |
| K23: trafione minimum | 57 / 63 | 56 / 63 | 60 / 63 |
| K23, 25 drużyn (28 przypadków): trafione minimum | 22 | 22 | 26 |

Wniosek: zysk w K3 utrzymuje się poza zbiorem strojenia (−22% przerw). W K23 kandydat jest
co najmniej równy bazie (5 : 2 przy 56 remisach); duża przewaga z 41 przypadków była częściowo
efektem doboru przełączników na tych samych danych.

- `pytest` i `pytest -m perf` z `TERMINARZ_K23_OPPONENTS=0 TERMINARZ_K23_BYE=0`: 426 / 426 i 13 / 13.
- Przegląd zmian od wersji bazowej do końcowej w kodzie decydującym o statusie: bez znalezisk zmieniających
  status albo poprawność. Do rozważenia: wywołanie zwrotne w `search.py` zgłasza `ValueError` z wnętrza
  wywołania zwrotnego solvera (sprawdzone doświadczalnie w obrazie: wyjątek wraca do wywołującego,
  proces żyje); `model.py` (X1) przy niesymetrycznej tabeli odległości blokuje tylko jeden
  kierunek; strategie włączają się tylko dla list `scored` z dokładnie jednym kodem
  (`["K3"]`, `["L5"]`, `["K23"]`), przy dwóch kodach działa ścieżka bazowa.
