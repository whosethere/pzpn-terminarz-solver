# Pomiary wersji V2: pełna bateria

Pomiar: 2026-12-12, 20:36-21:28, maszyna testowa (16 rdzeni / 32 wątki, świeżo po restarcie).
Każdy przebieg w kontenerze z limitami jury: bez sieci, 2 rdzenie, 1 GB, UID 10000, system
plików tylko do odczytu, zabicie po limicie czasu jury. Wyniki sprawdza walidator jury.

| Skrót | Znaczenie |
| --- | --- |
| baza | wersja bazowa (stan z 12 grudnia wieczorem), bez zmian w `src/` |
| V1 | pierwsza z kolejnych wersji strategii z nocy 12/13 grudnia |
| V2 | druga wersja: wzorce w K3 i L5, granice w K23 (opis: `../optymalizacje.md`) |

Wszystkie strategie V2 z ustawieniami domyślnymi (żadnych zmiennych `TERMINARZ_*`).

## Najkrócej

- **Punkty:** V2 ma 195,00 / 195 na 130 testach (45 jawnych + 85 z puli API), 0 testów
  z niepełną oceną, 0 zabitych po limicie. Tak samo baza.
- **K3:** remis trzech wersji. Suma przerw w 72 przebiegach: baza 3492, V1 3454, V2 3456.
- **K23:** remis. Suma zmian w 82 przebiegach: baza 1039, V1 1024, V2 1032. V2 nie jest
  lepsza od V1 (bezpośrednio 1 : 6 przy 75 remisach).
- **L5:** wynik identyczny we wszystkich wersjach (14 albo 16 przerw, zawsze cel jury).
  Różni się czas: w `L5_p02` baza kończy po 25 s, V2 po 11 s, V1 po 9 s.
- **Testy wydajnościowe V2:** 13 / 13 na wolnej maszynie. Zwykłe testy: 311 / 311.
- **Poprawność V2:** 540 dużych przypadków i 1500 małych lig bez żadnego zastrzeżenia.

## K3: 36 zapisanych lig, po 2 razy, trzy wersje na przemian

Przerwy, mniej = lepiej. Trzy wersje dostają ten sam przypadek jedna po drugiej, 4 kontenery
naraz, więc warunki są wspólne. Wszystkie przebiegi `FEASIBLE`, `PASS`, żaden nie zabity.

| Liga | przebiegów na wersję | baza, średnio | V1, średnio | V2, średnio | najgorszy: baza / V1 / V2 |
| --- | --- | --- | --- | --- | --- |
| 16 drużyn, 1 runda | 14 | 21,0 | 21,3 | 21,3 | 24 / 24 / 24 |
| 16 drużyn, 2 rundy | 10 | 54,0 | 54,0 | 54,2 | 62 / 62 / 62 |
| 18 drużyn, 1 runda | 2 | 22,0 | 26,0 | 24,0 | 22 / 26 / 26 |
| 18 drużyn, 2 rundy | 2 | 68,0 | 65,0 | 61,0 | 70 / 68 / 62 |
| 20 drużyn, 1 runda | 14 | 28,7 | 29,3 | 28,6 | 34 / 34 / 32 |
| 20 drużyn, 2 rundy | 4 | 70,5 | 72,0 | 68,5 | 80 / 78 / 76 |
| 22 drużyny, 1 runda | 6 | 32,3 | 35,3 | 35,0 | 38 / 40 / 40 |
| 22 drużyny, 2 rundy | 4 | 96,0 | 88,5 | 89,0 | 102 / 102 / 102 |
| 24 drużyny, 1 runda | 8 | 49,0 | 43,8 | 49,5 | 58 / 50 / 60 |
| 24 drużyny, 2 rundy | 8 | 103,0 | 102,5 | 101,2 | 112 / 128 / 116 |

Bezpośrednio (ten sam przypadek i powtórzenie, 72 pary):

| Para | lepsza pierwsza | lepsza druga | remis | suma przerw |
| --- | --- | --- | --- | --- |
| baza i V1 | 26 | 23 | 23 | 3492 i 3454 |
| baza i V2 | 27 | 23 | 22 | 3492 i 3456 |
| V1 i V2 | 22 | 28 | 22 | 3454 i 3456 |

**Uwaga o szumie.** W pierwszym przebiegu tego dnia (19:07, tylko baza i V1, przed restartem
maszyny) V1 wyglądała wyraźnie lepiej: 3472 wobec 3662 przerw, bezpośrednio 33 : 16, a w lidze
24 drużyn na 2 rundy 107,5 wobec 121,2. Drugi przebieg tego nie powtórzył (102,5 wobec 103,0).
Ten sam obraz bazy dał w tej grupie 121,2 w pierwszym przebiegu i 103,0 w drugim, czyli rozrzut
między przebiegami jest większy niż różnice między wersjami. Po połączeniu obu przebiegów:
V1 lepsza w 56 parach, baza w 42, remis w 46; suma 6926 wobec 7154 (3%). Przy 8 przebiegach na
grupę nie da się wykazać efektu poniżej ok. 10%.

Testy jury K3, 3 powtórzenia (przerwy):

| Test | baza | V2 | V1 (przebieg z 19:07) |
| --- | --- | --- | --- |
| K3_01 (16 dr., 1 r., cel 26) | 24, 24, 20 | 20, 20, 22 | 24, 22, 24 |
| K3_02 (24 dr., 2 r., cel 166) | 138, 118, 96 | 144, 98, 94 | 104, 120, 124 |
| K3_p01 | 20, 20, 20 | 20, 20, 20 | 20, 20, 20 |
| K3_p02 | 108, 94, 96 | 110, 120, 106 | 112, 104, 114 |
| K3_p03 | 30, 28, 28 | 32, 28, 34 | 28, 28, 30 |
| K3_p04 | 42, 64, 52 | 34, 74, 42 | 44, 66, 38 |

Każdy z tych przebiegów dostał ocenę 1,0.

## K23: 41 przypadków z udowodnionym minimum, po 2 razy, trzy wersje na przemian

Zmienione mecze, mniej = lepiej. Minimum każdego przypadku udowodnił niezależny model
(`tools/oracle.py`, 32 wątki, bez limitu jury). Wszystkie przebiegi `FEASIBLE`, `PASS`.

| Liga | przebiegów na wersję | ponad minimum średnio: baza / V1 / V2 | najwięcej ponad minimum | trafione minimum: baza / V1 / V2 |
| --- | --- | --- | --- | --- |
| 16 drużyn | 12 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 12 / 12 / 12 |
| 17 drużyn | 8 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 8 / 8 / 8 |
| 20 drużyn | 6 | 0,00 / 0,50 / 0,67 | 0 / 3 / 4 | 6 / 5 / 5 |
| 24 drużyny | 6 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 6 / 6 / 6 |
| 25 drużyn | 50 | 0,86 / 0,50 / 0,64 | 10 / 5 / 5 | 34 / 39 / 37 |

Bezpośrednio (82 pary): baza i V1: 2 : 11 przy 69 remisach (suma 1039 i 1024); baza i V2:
6 : 9 przy 67 remisach (1039 i 1032); V1 i V2: 6 : 1 przy 75 remisach (1024 i 1032).

Testy jury K23 dają w każdej wersji i każdym powtórzeniu te same liczby: K23_01 21, K23_02 10,
K23_p01 16, K23_p02 10, K23_p03 9, K23_p04 13.

Czasy (3 powtórzenia, sekundy od startu kontenera):

| Test | baza | V2 | V1 (19:07) |
| --- | --- | --- | --- |
| K23_01 | 14,5 / 14,7 / 14,8 | 16,9 / 16,8 / 16,9 | 17,0 / 16,9 / 17,0 |
| K23_p01 | 5,5 / 5,3 / 5,5 | 5,3 / 5,3 / 5,5 | 6,6 / 7,0 / 6,6 |
| K23_p03 | 2,1 / 2,1 / 2,0 | 1,8 / 2,0 / 1,9 | 2,3 / 2,3 / 2,3 |
| K23_02, K23_p02, K23_p04 | 16,9 | 16,9 | 17,0-17,3 |

W K23_01 baza kończy wcześniej (dowód minimum po ok. 14,6 s), V1 i V2 wykorzystują cały budżet.

## L5

Przerwy: we wszystkich wersjach i powtórzeniach L5_01 14, L5_02 16, L5_p01 14, L5_p02 16,
L5_p03 14, L5_p04 16 (zawsze cel jury, ocena 1,0).

Czasy do końca programu (3 powtórzenia, sekundy; limit 60 s):

| Test | baza | V2 | V1 (19:07) |
| --- | --- | --- | --- |
| L5_01 | 7,4 / 7,5 / 7,5 | 7,3 / 7,4 / 7,5 | 7,7 / 7,9 / 7,8 |
| L5_02 | 10,6 / 10,7 / 10,5 | 9,5 / 9,4 / 9,4 | 7,9 / 8,0 / 8,2 |
| L5_p01 | 7,1 / 7,2 / 7,1 | 7,2 / 7,5 / 7,6 | 7,6 / 8,0 / 7,5 |
| L5_p02 | 25,5 / 25,5 / 24,5 | 11,2 / 11,3 / 11,2 | 9,0 / 9,0 / 9,6 |
| L5_p03 | 7,6 / 7,5 / 7,5 | 7,5 / 7,8 / 7,9 | 8,0 / 8,4 / 7,9 |
| L5_p04 | 8,4 / 8,4 / 8,3 | 11,0 / 10,8 / 11,1 | 8,3 / 7,8 / 7,8 |

Czasy V1 pochodzą z innego przebiegu (inne obciążenie maszyny), więc porównanie V1 z V2 jest
orientacyjne. Baza i V2 liczyły się jednocześnie.

## Testy wydajnościowe i zwykłe (z repozytorium V2)

| Zestaw | Wynik | Warunki |
| --- | --- | --- |
| `pytest` | 311 zaliczonych, 13 pominiętych (znacznik `perf`), 178 s | w trakcie testów poprawności, maszyna obciążona |
| `pytest -m perf` | 13 zaliczonych, 87 s | po zakończeniu reszty, maszyna wolna |

Dla porównania V1: `pytest` 299 zaliczonych; `pytest -m perf` na wolnej maszynie 13 / 13.
Uruchomione przy pełnym obciążeniu maszyny testy wydajnościowe V1 dały 2 niezaliczone
(`test_quality_within_budget[K3_02]` i `test_big_league_conflict_fits_the_short_limit`,
16,7 s przy progu 15 s): progi czasu nie mają zapasu na zapchaną maszynę.

## Pełny benchmark V2

130 testów, baza i V2 jednocześnie (po 4 kontenery).

| Miara | baza | V2 |
| --- | --- | --- |
| Szacunek punktów | 195,00 / 195 | 195,00 / 195 |
| Testy bazowe | 10 / 10 | 10 / 10 |
| Testy z niepełną oceną / zabite po limicie | 0 / 0 | 0 / 0 |
| Najdłuższy czas względem limitu | 86% | 85% |
| Najpóźniejszy pierwszy plik wyniku | 1,91 s | 2,21 s |
| Szczyt pamięci | 226 MB | 227 MB |

Różnic w statusie, werdykcie ani ocenie warunku między bazą a V2 nie ma w żadnym teście.

## Poprawność V2 (generator `tools/fuzz.py`, wszystko w Dockerze)

| Zbiór | Przypadki | Zastrzeżenia | Statusy |
| --- | --- | --- | --- |
| zapisany zbiór dużych lig (rodziny dense, k23, k3, k4, league) | 540 | 0 | identyczne z bazą we wszystkich 540 |
| małe ligi, ziarno 11 | 1500 | 0 | 956 `FEASIBLE`, 544 `INFEASIBLE_PROVEN` |

Każdą odpowiedź `INFEASIBLE_PROVEN` potwierdził niezależny model, każdy konflikt jest sprzeczny
i nieredukowalny (0 nierozstrzygniętych). Szczyt pamięci 295 MB, najdłuższy czas 91% limitu.

W małych ligach raport pokazuje 4 przypadki ze statusem innym niż w przebiegu odniesienia bazy
(`small_11_133`, `_733`, `_831`, `_865`). To nie jest różnica między solverami: przebieg
odniesienia liczył się przy pełnym obciążeniu i generator wylosował w tych miejscach inne dane.
Na identycznych, odtworzonych danych baza, V2 i model kontrolny dają ten sam status we
wszystkich czterech.

## Dane surowe

Surowe dane pomiaru (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią repozytorium.
