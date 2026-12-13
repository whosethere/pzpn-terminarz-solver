# Pomiary wersji V4: pełna bateria

Pomiar: 2026-12-13, 01:35-02:27, maszyna testowa (16 rdzeni / 32 wątki). Każdy przebieg w kontenerze
z limitami jury (bez sieci, 2 rdzenie, 1 GB, UID 10000, system plików tylko do odczytu, zabicie
po limicie czasu jury), wynik sprawdza walidator jury. Ustawienia V4 domyślne.

| Skrót | Znaczenie |
| --- | --- |
| baza | wersja bazowa (stan z 12 grudnia wieczorem), bez zmian w `src/` |
| V3 | trzecia z kolejnych wersji strategii z nocy 12/13 grudnia (`v3_pelna_bateria.md`) |
| V4 | czwarta wersja: tabele wzorców i wyjątki w K3 (opis: `../v4.md`) |

## Najkrócej

- **Punkty:** 195,00 / 195 na 130 testach, 0 z niepełną oceną, 0 zabitych. Żadnej różnicy
  statusu, werdyktu ani oceny wobec bazy.
- **K3, dwie rundy: V4 lepsza od V3 o ok. 9%** w ligach 22-24 drużyn (70,0 wobec 77,2 oraz
  63,0 wobec 69,0); liga 24 drużyn kończy 4 przerwy nad dolnym ograniczeniem 66.
- **K3, jedna runda: V4 nie pomaga, miejscami lekko szkodzi** (22 drużyny 28,0 wobec 26,7;
  18 drużyn 24 wobec 22; test jury K3_p03 28 wobec 26, powtarzalnie).
- **K3 łącznie:** suma przerw baza 3436, V3 2884, V4 2800. V4 i V3 bezpośrednio: 27 : 14 przy
  31 remisach.
- **K23:** remis z V3 (6 : 6 przy 70 remisach; suma 1034 wobec 1031). L5: bez zmian.
- **Poprawność:** 540 dużych przypadków i 1500 małych lig bez zastrzeżeń.
- **Własne testy V4: 369 zaliczonych, 1 niezaliczony** (wada testu, opis niżej).
  Wydajnościowe: 13 / 13 na wolnej maszynie.
- **Pamięć:** szczyt 266 MB w benchmarku (V3: 210 MB), 289 MB w testach poprawności.

## K3: 36 zapisanych lig, po 2 razy, trzy wersje na przemian

Przerwy, mniej = lepiej. Wszystkie przebiegi `FEASIBLE`, `PASS`, żaden nie zabity, czasy do 17,4 s.

| Liga | przebiegów na wersję | baza: średnio / najgorszy | V3 | V4 |
| --- | --- | --- | --- | --- |
| 16 drużyn, 1 runda | 14 | 21,7 / 26 | **20,7 / 24** | 21,4 / 24 |
| 16 drużyn, 2 rundy | 10 | 53,6 / 62 | 51,6 / 62 | 51,2 / 62 |
| 18 drużyn, 1 runda | 2 | 23,0 / 24 | **22,0 / 22** | 24,0 / 24 |
| 18 drużyn, 2 rundy | 2 | 62,0 / 62 | 60,0 / 60 | 60,0 / 60 |
| 20 drużyn, 1 runda | 14 | 29,6 / 36 | 25,9 / 32 | **25,0 / 28** |
| 20 drużyn, 2 rundy | 4 | 68,5 / 70 | 61,0 / 64 | **59,0 / 60** |
| 22 drużyny, 1 runda | 6 | 33,3 / 42 | **26,7 / 28** | 28,0 / 30 |
| 22 drużyny, 2 rundy | 4 | 86,0 / 92 | 69,0 / 70 | **63,0 / 64** |
| 24 drużyny, 1 runda | 8 | 45,8 / 58 | 31,8 / 34 | 31,8 / 34 |
| 24 drużyny, 2 rundy | 8 | 103,5 / 122 | 77,2 / 78 | **70,0 / 72** |

Bezpośrednio (ten sam przypadek i powtórzenie, 72 pary):

| Para | lepsza pierwsza | lepsza druga | remis | suma przerw |
| --- | --- | --- | --- | --- |
| baza i V3 | 3 | 55 | 14 | 3436 i 2884 |
| baza i V4 | 5 | 51 | 16 | 3436 i 2800 |
| V3 i V4 | 14 | 27 | 31 | 2884 i 2800 |

Testy jury K3 (przerwy). V4 i baza: 3 powtórzenia w tym przebiegu; V3: 3 powtórzenia z przebiegu
o 00:42.

| Test | baza | V3 | V4 | cel jury |
| --- | --- | --- | --- | --- |
| K3_01 (16 dr., 1 r.) | 24 | 18, 18, 18 | 18, 18, 18 | 26 |
| K3_02 (24 dr., 2 r.) | 126 | 76, 74, 74 | **70, 70, 70** | 166 |
| K3_p01 (16 dr., 1 r.) | 22 | 20, 20, 20 | 20, 20, 20 | |
| K3_p02 (24 dr., 2 r.) | 124 | 74, 74, 72 | **68, 68, 68** | |
| K3_p03 (20 dr., 1 r.) | 28 | **26, 26, 26** | 28, 28, 28 | |
| K3_p04 (24 dr., 1 r.) | 44 | 30, 32, 32 | 32, 32, 32 | |

V4 daje ten sam wynik w każdym powtórzeniu, więc 2 przerwy straty w K3_p03 to nie szum.

**Wniosek do rozważenia:** nowe elementy V4 (tabele wzorców, wyjątki) dają zysk w dwóch rundach,
a w jednej rundzie V3 jest równa albo lepsza. Włączenie ich tylko dla `legs == 2` powinno wziąć
zysk z obu wersji.

## K23: 41 przypadków z udowodnionym minimum, po 2 razy, trzy wersje na przemian

| Liga | przebiegów na wersję | ponad minimum średnio: baza / V3 / V4 | najwięcej | trafione minimum |
| --- | --- | --- | --- | --- |
| 20 drużyn | 6 | 0,50 / 0,83 / 0,00 | 3 / 5 / 0 | 5 / 5 / 6 |
| 25 drużyn | 50 | 0,98 / 0,56 / 0,76 | 9 / 6 / 6 | 32 / 36 / 34 |

Ligi 16, 17 i 24 drużyn: wszystkie wersje trafiają minimum w każdym przebiegu.
Bezpośrednio (82 pary): baza i V4: 5 : 11 przy 66 remisach (suma 1048 i 1034);
V3 i V4: 6 : 6 przy 70 remisach (1031 i 1034). Testy jury K23: te same liczby w każdej wersji
(21, 10, 16, 10, 9, 13). Wszystkie przebiegi `FEASIBLE`, `PASS`.

## L5

Przerwy identyczne we wszystkich wersjach (14 / 16 / 14 / 16 / 14 / 16, zawsze cel jury).

| Test | baza, czas [s] | V4, czas [s] |
| --- | --- | --- |
| L5_01 | 7,7 / 7,5 / 7,4 | 7,7 / 7,5 / 7,4 |
| L5_02 | 10,6 / 10,6 / 10,4 | 9,4 / 9,4 / 9,3 |
| L5_p01 | 7,1 / 7,2 / 7,2 | 7,2 / 7,3 / 7,2 |
| L5_p02 | 25,6 / 25,9 / 24,4 | 11,4 / 11,3 / 11,2 |
| L5_p03 | 7,6 / 7,9 / 7,5 | 7,7 / 7,5 / 7,7 |
| L5_p04 | 13,1 / 8,4 / 8,2 | 11,4 / 11,0 / 10,9 |

## Pełny benchmark V4

130 testów, baza i V4 jednocześnie (po 4 kontenery).

| Miara | baza | V4 |
| --- | --- | --- |
| Szacunek punktów | 195,00 / 195 | 195,00 / 195 |
| Testy bazowe | 10 / 10 | 10 / 10 |
| Testy z niepełną oceną / zabite po limicie | 0 / 0 | 0 / 0 |
| Najdłuższy przebieg K3/K4/K23 | 17,0 s | 17,0 s |
| Najpóźniejszy pierwszy plik wyniku | nie mierzono | 2,36 s |
| Szczyt pamięci | 226 MB | 266 MB |

## Poprawność V4 (generator `tools/fuzz.py`, w Dockerze)

| Zbiór | Przypadki | Zastrzeżenia | Statusy |
| --- | --- | --- | --- |
| zapisany zbiór dużych lig (dense, k23, k3, k4, league) | 540 | 0 | identyczne z bazą we wszystkich 540 |
| małe ligi, ziarno 11 | 1500 | 0 | 0 nierozstrzygniętych przez model kontrolny |

Każdą odpowiedź `INFEASIBLE_PROVEN` potwierdził niezależny model; każdy konflikt jest sprzeczny
i nieredukowalny. Szczyt pamięci 289 MB, najdłuższy czas 91% limitu. Raport pokazuje 4 małe ligi
ze statusem innym niż w przebiegu odniesienia bazy (`small_11_194`, `_733`, `_831`, `_865`).
Sprawdzone na odtworzonych, identycznych danych: baza, V4 i model kontrolny dają ten sam status
we wszystkich czterech; różnica pochodzi z danych wylosowanych pod obciążeniem w przebiegu
odniesienia.

## Własne testy V4

| Zestaw | Wynik |
| --- | --- |
| `pytest` | **369 zaliczonych, 1 niezaliczony**, 13 pominiętych (`perf`), 192 s |
| `pytest -m perf` | 13 zaliczonych, 91 s, wolna maszyna |

Niezaliczony: `tests/test_v4.py::test_exception_steps_end_in_unrestricted_search`.

```
assert seen == [(2, None), (3, 1), (3, 2), (3, None), (4, None), "full"]
AssertionError: assert [(2, None), 'full'] == [...]
[terminarz] K3 cascade failed (RuntimeError: solve() has not been called.); continuing with the best schedule so far
```

Przyczyna: test podmienia `search._timed_trial` atrapą, która nie uruchamia solvera, a zaraz po
niej kod w `search.py` odczytuje `s.wall_time` do logu. W OR-Tools 9.15.6755 (ta sama wersja
w środowisku testów i w obrazie) odczyt z nierozwiązanego solvera rzuca `RuntimeError`, więc
kaskada kończy się po pierwszym kroku. To wada testu, nie ścieżki produkcyjnej: w prawdziwym
przebiegu `_timed_trial` zawsze wywołuje `solve`, a 130 testów w Dockerze i 144 przebiegi K3
przechodzą z działającą kaskadą. Warto mimo to nie odczytywać statystyk solvera bezwarunkowo
(np. czas mierzyć własnym zegarem), bo ten sam wyjątek w produkcji po cichu wyłączyłby kaskadę.

Dwa ostrzeżenia pytest: `parametrize` dostaje iterator (`itertools.product`) w
`test_mirrored_tables_filter_both_teams_and_keep_exact_cost` i
`test_pair_cost_with_and_without_a_moving_bye`; wystarczy `list(...)`.

## Dane surowe

Surowe dane pomiaru (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią repozytorium.
