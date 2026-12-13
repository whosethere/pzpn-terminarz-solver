# Pomiary wersji V5: pełna bateria

Pomiar: 2026-12-13, 02:37-03:30, maszyna testowa (16 rdzeni / 32 wątki), kontenery z limitami jury.
baza = wersja bazowa (stan z 12 grudnia wieczorem); V4 i V5 to czwarta i piąta z kolejnych wersji
strategii z nocy 12/13 grudnia (opis V5: `../v5.md`).

## Najkrócej

- **Punkty przy 2 rdzeniach:** 195,00 / 195, 0 z niepełną oceną, 0 zabitych, żadnej różnicy statusu
  wobec bazy. Łączny czas 130 testów: V5 321 s, V4 373 s, baza 379 s.
- **K3:** remis z V4 (suma przerw 2792 i 2792; bezpośrednio 14 : 17 przy 41 remisach). Baza 3414.
  V5 naprawia K3_p03 (26, 26, 26 zamiast 28) i kończy przed czasem, gdy osiągnie własną dolną
  granicę (`K3 floor`): K3_01 po 1,4 s, K3_02 po 10,8 s, gdy trafi 68.
- **K23: gorzej niż V4.** Suma zmian V4 1034, V5 1055; bezpośrednio 14 : 6 dla V4. Ligi 20 drużyn:
  V4 trafia minimum 6 / 6, V5 4 / 6 (najgorszy +6). Przyczyna: `TERMINARZ_K23_OPPONENTS`
  i `TERMINARZ_K23_BYE` (patrz `v6_proba.md`).
- **L5 przy 2 rdzeniach:** te same wyniki, 3-4 razy szybciej tam, gdzie celem jest 16
  (L5_02 9,7 s → 2,5 s; L5_p02 11,4 s → 3,3 s; L5_p04 10,2 s → 2,8 s).
- **L5 przy 1 rdzeniu: regres.** L5_p02 kończy z 18 przerwami (ocena 0,9688); V4 i baza mają 16.
  To jedyny test z niepełną oceną w całej baterii (194,92 / 195 przy 1 rdzeniu). Jeden przebieg.
- **Poprawność:** 540 dużych przypadków i 1500 małych lig bez zastrzeżeń; statusy dużego zbioru
  identyczne z bazą. Własne testy: 399 / 399, wydajnościowe 13 / 13 na wolnej maszynie.

## K3: 36 zapisanych lig, po 2 razy, trzy wersje na przemian

| Liga | baza: średnio / najgorszy | V4 | V5 |
| --- | --- | --- | --- |
| 16 drużyn, 1 runda | 21,3 / 24 | 21,4 / 24 | 21,4 / 24 |
| 16 drużyn, 2 rundy | 53,4 / 62 | 51,2 / 62 | 51,2 / 62 |
| 18 drużyn, 1 runda | 22,0 / 22 | 24,0 / 24 | 22,0 / 22 |
| 18 drużyn, 2 rundy | 65,0 / 68 | 60,0 / 60 | 60,0 / 60 |
| 20 drużyn, 1 runda | 28,0 / 34 | 24,9 / 28 | 25,1 / 30 |
| 20 drużyn, 2 rundy | 74,0 / 80 | 59,0 / 60 | 59,0 / 60 |
| 22 drużyny, 1 runda | 34,7 / 38 | 27,7 / 30 | 27,0 / 28 |
| 22 drużyny, 2 rundy | 87,0 / 92 | 63,0 / 64 | 63,5 / 64 |
| 24 drużyny, 1 runda | 42,8 / 50 | 31,5 / 34 | 32,5 / 36 |
| 24 drużyny, 2 rundy | 102,8 / 144 | 69,8 / 72 | 69,0 / 72 |

Bezpośrednio (72 pary): baza i V4 9 : 49 przy 14 remisach (3414 i 2792); baza i V5 4 : 50 przy
18 remisach (3414 i 2792); V4 i V5 14 : 17 przy 41 remisach.

Testy jury K3, 3 powtórzenia V5: K3_01 18, 18, 18; K3_02 70, 70, 70; K3_p01 20, 20, 20;
K3_p02 68, 68, 68; K3_p03 26, 26, 26; K3_p04 32, 32, 30.

**Dolna granica `K3 floor` nie była w tym pomiarze zweryfikowana** (zrobiono to później na 152 ligach
z udowodnionym minimum, patrz `v6b_kandydat.md`: ani razu nie była za wysoka). Jeśli byłaby za wysoka, program
kończyłby szukanie, choć istnieje lepszy terminarz. Dotąd żadna wersja w żadnym przebiegu nie
zeszła poniżej wartości, przy których V5 kończy (K3_01: 18, K3_02: 68).

## K23: 41 przypadków z udowodnionym minimum, po 2 razy

| Liga | ponad minimum średnio: baza / V4 / V5 | trafione minimum |
| --- | --- | --- |
| 20 drużyn (6 przebiegów) | 0,50 / 0,00 / 1,50 | 5 / 6 / 4 |
| 25 drużyn (50) | 0,92 / 0,70 / 0,86 | 33 / 35 / 33 |

Sumy (82 przebiegi): baza 1045, V4 1034, V5 1055. Bezpośrednio V4 i V5: 14 : 6 przy 62 remisach.

## Benchmark przy 1 rdzeniu (połowa mocy jury)

| Miara | baza | V4 | V5 |
| --- | --- | --- | --- |
| Szacunek punktów | 195,00 | 195,00 | 194,92 |
| Zabite po limicie | 0 | 0 | 0 |
| Najpóźniejszy pierwszy plik | 2,56 s | 2,66 s | 2,81 s |
| K3_02 (cel jury 166) | 148 | 70 | 70 |
| K3_p02 | 116 | 68 | 70 |
| K3_p04 | 54 | 32 | 32 |
| K3_p03 | 32 | 28 | 28 |
| K23_02 | 10 | 10 | 11 |
| L5_p02 (cel 16) | 16 | 16 | **18** |

Przy 1 rdzeniu baza zbliża się w K3_02 do celu jury (148 wobec 166), a V4 i V5 trzymają 70.

## Dane surowe

Surowe dane pomiaru (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią repozytorium.
