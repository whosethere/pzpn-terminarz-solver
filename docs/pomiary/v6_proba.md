# Pomiary wersji V6: szybka próba i analiza przełączników K23

Pomiar: 2026-12-13, 03:05-03:20. Maszyna: serwer 24-rdzeniowy (AMD EPYC 7443P, 48 wątków),
Docker 29, kontenery z limitami jury (bez sieci, 2 rdzenie, 1 GB, UID 10000, tylko do odczytu).
Start kontenera trwa tu ok. 2 s dłużej niż na maszynie testowej (16 rdzeni / 32 wątki), więc liczby bezwzględne są nieco gorsze;
porównywać tylko wersje liczone tu razem. V4, V5 i V6 to kolejne wersje strategii z nocy
12/13 grudnia (opis V6: `../v6.md`); baza = wersja bazowa (stan z 12 grudnia wieczorem).

## Najważniejsze

1. **Regres K23 wprowadziły dwa przełączniki V5: `TERMINARZ_K23_OPPONENTS` i `TERMINARZ_K23_BYE`.**
   Po ich wyłączeniu V6 jest najlepszą wersją K23 z dotychczasowych.
2. **Nowy model par V6 (`K23_PAIRS`, `K23_SLOTS`, `K23_TWO_ROUNDS`) pomaga**: bez niego wynik jest
   najgorszy z pięciu wariantów.
3. **K3 od V4 wzwyż jest na plateau**: V4, V5 i V6 różnią się w granicach remisu.
4. V6 domyślna: 195,00 / 195, 0 zabitych, żadnej różnicy statusu wobec V5.

## K23: pięć wariantów na przemian, 41 przypadków z udowodnionym minimum, po 2 razy

| Wariant | suma zmian | średnio ponad minimum | trafione minimum | najgorszy |
| --- | --- | --- | --- | --- |
| V4 | 1044 | 0,59 | 60 / 82 | +8 |
| V6 domyślna | 1059 | 0,77 | 64 / 82 | +6 |
| **V6, `K23_OPPONENTS=0`, `K23_BYE=0`** | **1024** | **0,34** | **69 / 82** | **+5** |
| V6, `K23_PAIRS=0`, `K23_SLOTS=0`, `K23_TWO_ROUNDS=0` | 1089 | 1,13 | 53 / 82 | +7 |
| V6, wszystkie pięć wyłączone | 1051 | 0,67 | 59 / 82 | +8 |

Według rozmiaru ligi (średnio ponad minimum / trafione):

| Liga | V4 | V6 domyślna | V6 bez OPPONENTS i BYE | V6 bez zmian K23 z V6 | V6 bez obu grup |
| --- | --- | --- | --- | --- | --- |
| 20 drużyn (6 przebiegów) | 0,00 / 6 | 2,00 / 4 | **0,00 / 6** | 2,00 / 4 | 0,00 / 6 |
| 24 drużyny (6) | 0,00 / 6 | 0,50 / 5 | 0,33 / 5 | 1,67 / 4 | 0,00 / 6 |
| 25 drużyn (50) | 0,96 / 28 | 0,96 / 35 | **0,52 / 38** | 1,42 / 25 | 1,10 / 27 |

Ligi 16 i 17 drużyn: każdy wariant trafia minimum zawsze. Wszystkie 410 przebiegów `FEASIBLE`,
`PASS`, żaden nie zabity. Który z dwóch przełączników (OPPONENTS, BYE) szkodzi, rozdziela pomiar
w `v6b_kandydat.md`.

Wcześniejszy pomiar bez przełączników (V4 / V5 / V6, te same dane): suma 1046 / 1078 / 1064;
V4 i V5 bezpośrednio 18 : 5, V5 i V6 5 : 19, V4 i V6 11 : 10.

## K3: V5 i V6 na przemian, 36 lig po 1 razie

Suma przerw: V5 1404, V6 1400; bezpośrednio 5 : 7 przy 24 remisach. Na maszynie testowej (72 pary):
V4 2792, V5 2792, bezpośrednio 14 : 17 przy 41 remisach; baza 3414.

| Liga | V5 | V6 |
| --- | --- | --- |
| 20 drużyn, 1 runda | 24,9 | 25,4 |
| 22 drużyny, 1 runda | 26,7 | 27,3 |
| 24 drużyny, 1 runda | 32,5 | 31,5 |
| 22 drużyny, 2 rundy | 64,0 | 64,0 |
| 24 drużyny, 2 rundy | 70,5 | 70,5 |

## Testy jury (jeden przebieg, V5 i V6 jednocześnie)

| Test | V5 | V6 |
| --- | --- | --- |
| K3_01 / K3_02 / K3_p01 / K3_p02 / K3_p03 / K3_p04 | 18 / 70 / 20 / 68 / 28 / 32 | 18 / 70 / 20 / 70 / 26 / 32 |
| K23_01 / _02 / _p01 / _p02 / _p03 / _p04 | 21 / 11 / 16 / 10 / 9 / 13 | 21 / 11 / 16 / 10 / 9 / 13 |
| L5 (6 testów) | 14 / 16 | 14 / 16 |

Benchmark 130 testów: V6 195,00 / 195, 0 z niepełną oceną, 0 zabitych, szczyt pamięci 247 MB.

## Co dalej

Pełna bateria kandydata „V6b” (V6 z `TERMINARZ_K23_OPPONENTS=0` i `TERMINARZ_K23_BYE=0`, kod bez
zmian) jest w `v6b_kandydat.md`: benchmark, K3 i K23 na przemian z V4 i V6, 540 + 1500 przypadków
poprawności, świeże dane z generatora i benchmark przy 1 rdzeniu.

Surowe dane pomiaru (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią repozytorium.
