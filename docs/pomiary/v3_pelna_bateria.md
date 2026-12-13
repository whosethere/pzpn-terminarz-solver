# Pomiary wersji V3: pełna bateria

Pomiar: 2026-12-13, 00:42-01:35, maszyna testowa (16 rdzeni / 32 wątki). Każdy przebieg w kontenerze
z limitami jury (bez sieci, 2 rdzenie, 1 GB, UID 10000, system plików tylko do odczytu, zabicie
po limicie czasu jury), wynik sprawdza walidator jury. Ustawienia V3 domyślne.

| Skrót | Znaczenie |
| --- | --- |
| baza | wersja bazowa (stan z 12 grudnia wieczorem), bez zmian w `src/` |
| V2 | druga z kolejnych wersji strategii z nocy 12/13 grudnia (`v2_pelna_bateria.md`) |
| V3 | trzecia wersja: kaskada limitów przerw w K3 (opis: `../v3.md`) |

## Najkrócej

- **Punkty:** 195,00 / 195 na 130 testach, 0 z niepełną oceną, 0 zabitych. Tak samo baza.
- **K3: pierwsza wyraźna wygrana dnia.** 36 zapisanych lig po 2 razy, trzy wersje na przemian:
  V3 lepsza od bazy w **53 parach, gorsza w 0, remis w 19**; suma przerw 2870 wobec 3470 (−17%).
  W ligach 20-24 drużyn −15 do −30%, a rozrzut między powtórzeniami spada niemal do zera.
- **K23:** V3 najlepsza, różnica mała: w ligach 25 drużyn średnio 0,40 zmiany ponad udowodnione
  minimum (baza 1,04, V2 0,54); bezpośrednio z bazą 15 : 4 przy 63 remisach.
- **L5:** te same wyniki (14 / 16), czasy jak u bazy.
- **Poprawność:** 540 dużych przypadków i 1500 małych lig bez zastrzeżeń; statusy na dużym
  zbiorze identyczne z bazą. Własne testy V3: 337 / 337, wydajnościowe 13 / 13 na wolnej maszynie.

## K3: 36 zapisanych lig, po 2 razy, trzy wersje na przemian

Przerwy, mniej = lepiej. Wszystkie przebiegi `FEASIBLE`, `PASS`, żaden nie zabity.

| Liga | przebiegów na wersję | baza: średnio / najgorszy | V2 | V3 |
| --- | --- | --- | --- | --- |
| 16 drużyn, 1 runda | 14 | 21,3 / 24 | 21,0 / 24 | 20,9 / 24 |
| 16 drużyn, 2 rundy | 10 | 53,6 / 62 | 54,4 / 62 | 51,4 / 62 |
| 18 drużyn, 1 runda | 2 | 25,0 / 26 | 22,0 / 22 | 22,0 / 22 |
| 18 drużyn, 2 rundy | 2 | 68,0 / 70 | 65,0 / 66 | 60,0 / 60 |
| 20 drużyn, 1 runda | 14 | 30,1 / 36 | 28,1 / 32 | **25,6 / 30** |
| 20 drużyn, 2 rundy | 4 | 68,5 / 72 | 70,0 / 76 | **60,0 / 60** |
| 22 drużyny, 1 runda | 6 | 36,7 / 42 | 35,3 / 40 | **27,3 / 30** |
| 22 drużyny, 2 rundy | 4 | 84,0 / 94 | 79,0 / 88 | **68,5 / 72** |
| 24 drużyny, 1 runda | 8 | 43,8 / 50 | 46,0 / 54 | **31,2 / 34** |
| 24 drużyny, 2 rundy | 8 | 106,0 / 136 | 100,5 / 118 | **76,8 / 78** |

Bezpośrednio (ten sam przypadek i powtórzenie, 72 pary):

| Para | lepsza pierwsza | lepsza druga | remis | suma przerw |
| --- | --- | --- | --- | --- |
| baza i V2 | 19 | 29 | 24 | 3470 i 3386 |
| baza i V3 | 0 | 53 | 19 | 3470 i 2870 |
| V2 i V3 | 3 | 48 | 21 | 3386 i 2870 |

Testy jury K3, 3 powtórzenia, baza i V3 jednocześnie (przerwy):

| Test | baza | V3 | cel jury |
| --- | --- | --- | --- |
| K3_01 (16 dr., 1 r.) | 22, 22, 24 | 18, 18, 18 | 26 |
| K3_02 (24 dr., 2 r.) | 108, 96, 110 | 76, 74, 74 | 166 |
| K3_p01 (16 dr., 1 r.) | 20, 18, 20 | 20, 20, 20 | |
| K3_p02 (24 dr., 2 r.) | 104, 84, 132 | 74, 74, 72 | |
| K3_p03 (20 dr., 1 r.) | 32, 32, 30 | 26, 26, 26 | |
| K3_p04 (24 dr., 1 r.) | 44, 44, 44 | 30, 32, 32 | |

Dolne ograniczenie dla 24 drużyn w dwóch rundach to 66 (3N−6); V3 kończy 8-10 przerw nad nim.
W logu: `K3 cap 2: FEASIBLE, best 76 (9.22 s)`, czyli wynik powstaje w kaskadzie limitów
(najwyżej 2 przerwy na drużynę), a zwykła optymalizacja potem go nie poprawia.

## K23: 41 przypadków z udowodnionym minimum, po 2 razy, trzy wersje na przemian

| Liga | przebiegów na wersję | ponad minimum średnio: baza / V2 / V3 | najwięcej | trafione minimum |
| --- | --- | --- | --- | --- |
| 16 drużyn | 12 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 12 / 12 / 12 |
| 17 drużyn | 8 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 8 / 8 / 8 |
| 20 drużyn | 6 | 0,00 / 0,33 / 0,00 | 0 / 2 / 0 | 6 / 5 / 6 |
| 24 drużyny | 6 | 0,00 / 0,00 / 0,00 | 0 / 0 / 0 | 6 / 6 / 6 |
| 25 drużyn | 50 | 1,04 / 0,54 / 0,40 | 9 / 6 / 5 | 30 / 40 / 39 |

Bezpośrednio (82 pary): baza i V3: 4 : 15 przy 63 remisach (suma 1048 i 1017);
V2 i V3: 5 : 7 przy 70 remisach (1029 i 1017). Testy jury K23: te same liczby w każdej
wersji i powtórzeniu (21, 10, 16, 10, 9, 13).

## L5

Przerwy identyczne we wszystkich wersjach (14 / 16 / 14 / 16 / 14 / 16, zawsze cel jury).
Czasy V3 w sekundach: L5_01 7,7; L5_02 10,1; L5_p01 7,6; L5_p02 10,5; L5_p03 7,7; L5_p04 10,6
(baza: 7,4 / 10,6 / 7,1 / 25,5 / 7,6 / 8,4).

## Pełny benchmark V3

130 testów, baza i V3 jednocześnie (po 4 kontenery).

| Miara | baza | V3 |
| --- | --- | --- |
| Szacunek punktów | 195,00 / 195 | 195,00 / 195 |
| Testy bazowe | 10 / 10 | 10 / 10 |
| Testy z niepełną oceną / zabite po limicie | 0 / 0 | 0 / 0 |
| Najpóźniejszy pierwszy plik wyniku | 13% limitu | 16% limitu |
| Szczyt pamięci | 226 MB | 210 MB |

Różnic w statusie, werdykcie ani ocenie warunku między bazą a V3 nie ma w żadnym teście.

## Poprawność V3 (generator `tools/fuzz.py`, w Dockerze)

| Zbiór | Przypadki | Zastrzeżenia | Statusy |
| --- | --- | --- | --- |
| zapisany zbiór dużych lig (dense, k23, k3, k4, league) | 540 | 0 | identyczne z bazą we wszystkich 540 |
| małe ligi, ziarno 11 | 1500 | 0 | 0 nierozstrzygniętych przez model kontrolny |

Każdą odpowiedź `INFEASIBLE_PROVEN` potwierdził niezależny model; każdy konflikt jest sprzeczny
i nieredukowalny. Szczyt pamięci 282 MB, najdłuższy czas 92% limitu. W małych ligach raport
pokazuje 3 przypadki ze statusem innym niż w przebiegu odniesienia bazy (`small_11_194`,
`_831`, `_865`): te same trzy pojawiły się przy V1 i V2 i są sprawdzone na odtworzonych danych;
różnica pochodzi z danych wylosowanych pod obciążeniem w przebiegu odniesienia, nie z solvera.

## Własne testy V3

`pytest`: 337 zaliczonych, 13 pominiętych (`perf`), 186 s przy obciążonej maszynie.
`pytest -m perf`: 13 zaliczonych, 91 s na wolnej maszynie.

## Dane surowe

Surowe dane pomiaru (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią repozytorium.
