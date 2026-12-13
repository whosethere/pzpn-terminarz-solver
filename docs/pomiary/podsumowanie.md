# Wybór wersji końcowej: pomiary

Dokument zbiera pomiary, na podstawie których wybrano wersję końcową solvera. Szczegóły każdej
wersji są w pozostałych plikach tego katalogu (indeks i metoda pomiaru: `README.md`).

Skróty używane niżej:

| Skrót | Znaczenie |
| --- | --- |
| baza | wersja bazowa (stan z 12 grudnia wieczorem) |
| V1 ... V6 | kolejne wersje strategii z nocy 12/13 grudnia |
| kandydat V6b | V6 z dwoma wyłączonymi przełącznikami K23; to jest wersja końcowa |

## Decyzja

Wersją końcową jest **kandydat „V6b”**: kod V6 plus dwa ustawienia w `Dockerfile`
(`TERMINARZ_K23_OPPONENTS=0`, `TERMINARZ_K23_BYE=0`). Pomiar pokazuje, że szkodzi wyłącznie
`K23_OPPONENTS` (`v6b_kandydat.md`). Po tej decyzji solver nie jest już zmieniany.

Powody wyboru kandydata zamiast bazy:

- **K3, także na danych spoza strojenia:** 80 lig nieużywanych przy strojeniu, trzy wersje na
  przemian: baza 4110 przerw, V4 3216, kandydat 3220 (−22%); kandydat jest lepszy w 58 ligach,
  gorszy w 2.
- **Wolniejsza maszyna:** przy 1 rdzeniu baza ma w K3_02 148-164 przerw przy celu jury 166
  i trafia cel L5_p02 tylko w 8 z 15 przebiegów. Kandydat: 70-72 i 15 z 15.
- **Poprawność:** żadne sprawdzenie nie pokazuje różnicy na korzyść bazy (szczegóły niżej).

Argument za bazą, który przegrał: jest prostsza, a na znanych testach ma te same 195 punktów.

## Trzy wersje obok siebie

| Miara | baza | V4 | kandydat V6b (wersja końcowa) |
| --- | --- | --- | --- |
| Benchmark 130 testów, 2 rdzenie | 195,00 | 195,00 | 195,00 (390 przebiegów, 0 niepełnych) |
| Benchmark przy 1 rdzeniu, maszyna testowa (16 rdzeni / 32 wątki) | 195,00 | 195,00 | 195,00 (390 przebiegów, 0 niepełnych) |
| K3_02 przy 1 rdzeniu (cel jury 166) | 148-164 | 70 | 70-72 |
| K3, 36 lig strojenia × 2, suma przerw | 3414-3470 | 2792-2822 | 2808 |
| **K3, 80 lig spoza strojenia, suma przerw** | 4110 | 3216 | 3220 |
| K3, 24 drużyny, 2 rundy (spoza strojenia): średnio / najgorszy | 113 / 130 | 71,5 / 82 | 71,0 / 78 |
| K23, 41 przypadków strojenia × 2, suma zmian | ok. 1045 | 1044-1048 | 1022-1026 |
| **K23, 63 przypadki spoza strojenia, suma zmian** | 756 | 760 | 751 |
| K23 spoza strojenia: trafione udowodnione minimum | 57 / 63 | 56 / 63 | 60 / 63 |
| L5, czas przy celu 16 (2 rdzenie) | 10-25 s | 10-11 s | 3-4 s |
| API jury, 85 testów | 85 / 85 | nie uruchamiano | 85 / 85 `PASS`, wszystkie oceny 1,0, podgląd 195 / 195 |
| Własne testy w chwili pomiaru | 282 / 282 | 369 / 370 (wada testu, opis w `v4_pelna_bateria.md`) | 426 / 426, wydajnościowe 13 / 13 (także z ustawieniami jak w obrazie) |

Stan końcowy repozytorium to 431 testów (`pytest`) i 13 testów wydajnościowych (`pytest -m perf`).

Łącznie benchmark wersji końcowej to 780 przebiegów (130 testów × 3 powtórzenia przy 2 rdzeniach
i przy 1 rdzeniu): 0 z niepełną oceną, 0 zabitych po limicie.

K23: przewaga kandydata na zbiorze strojenia (na nim wybrano przełączniki) jest poza nim mała:
5 : 2 z bazą przy 56 remisach. W K23 kandydat jest co najmniej równy bazie.

Testy jury w wersji końcowej:

| Warunek | Wyniki |
| --- | --- |
| K3 (przerwy) | K3_01 18, K3_02 68-70, K3_p01 20, K3_p02 68-70, K3_p03 26, K3_p04 30-32 |
| K23 (zmienione mecze) | 21, 10, 16, 10, 9, 13 |
| L5 (przerwy) | zawsze cel jury (14 albo 16) |

MacBook Air M1 (colima, 4 rdzenie, 6 GB): 45 / 45 testów jawnych, pierwszy plik wyniku po
0,4-1,1 s, najdłuższy test 16,7 s z 20 s.

## Poprawność

| Sprawdzenie | Wynik dla wersji końcowej |
| --- | --- |
| Zapisany zbiór 540 dużych przypadków + 1500 małych lig | 0 zastrzeżeń, statusy dużego zbioru identyczne z bazą |
| Świeże dane (ziarna 21, 31, 32, 33): 7500 małych lig, 890 dużych przypadków | 1 zastrzeżenie, wspólne z bazą (niżej) |
| Odpowiedzi „brak rozwiązania” nierozstrzygnięte przez niezależny model | 0 |
| Dolna granica K3, przy której solver kończy szukanie: 152 ligi z udowodnionym minimum | ani razu za wysoka; 0 fałszywych ogłoszeń minimum na 56 |
| Małe ligi K3 (12-14 drużyn), 114 lig, trzy wersje | żadna wersja nie dała wyniku poniżej udowodnionego minimum |
| Niezależny przegląd zmian w kodzie decydującym o statusie (od wersji bazowej do końcowej) | brak znalezisk, które zmieniają status albo poprawność terminarza |

Uwagi do tej tabeli:

- **Zastrzeżenie `dense_31_11`** (17 drużyn, 114 warunków, limit 20 s): konflikt nie w pełni
  skrócony w czasie. Baza i V4 na tych samych danych: to samo. Znane ograniczenie przy bardzo
  dużych konfliktach; testy K19/K20 jury mają 8 drużyn.
- **Przebiegi wersji V1-V6b na zbiorze 540 nie sprawdzały jakości K23** względem minimum (ten
  pomiar był tylko w przebiegu bazy). „0 zastrzeżeń” znaczy tu: poprawne statusy, poprawne
  terminarze, nieredukowalne konflikty. Jakość K23 jest w tabeli wyżej.
- **Przegląd kodu** (czytanie, bez uruchamiania): przeróbki warunków twardych H5, K16, K17 i serii
  w rundzie rewanżowej są równoważne oryginałom; `INFEASIBLE_PROVEN` nadal pochodzi wyłącznie
  z dowodu na pełnym modelu; każdy terminarz z modeli uproszczonych jest sprawdzany przed zapisem;
  każda nowa strategia jest opakowana zabezpieczeniem. Sprawdzone doświadczalnie: błąd kontroli
  wewnątrz solvera wraca jako zwykły wyjątek i nie zabija programu. Nieprzeczytane dokładnie:
  wyliczanie dolnych granic (błąd tam kosztowałby jakość, nie poprawność; zweryfikowane pomiarem).
- **Dwa znaleziska o niskiej wadze:** przy niesymetrycznej tabeli odległości (rozszerzenie X1)
  limit wyjazdu jest słabszy niż w bazie; opcja `--start` z poprawnym terminarzem pomija pierwsze
  rozwiązanie (obraz Dockera jej nie używa).

## Znane słabości wersji końcowej

- **L5_p02 przy 1 rdzeniu jest dwumodalny.** Albo kończy w kilka sekund z celem 16, albo po 54 s
  z 18-20. Na maszynie testowej: w serii 15 powtórzeń przy małym obciążeniu kandydat i V4 15 / 15
  (baza 8 / 15); w serii 5 powtórzeń przy większym obciążeniu kandydat 1 / 5, V4 2 / 5,
  kandydat z `L5_EARLY=0` 4 / 5. Przy 2 rdzeniach (limit jury) każdy przebieg każdej wersji
  trafia cel.
- **K23_02 (test jury):** 11 zmian przy 1 rdzeniu i na serwerze 24-rdzeniowym, 10 przy 2 rdzeniach
  na maszynie testowej; baza i V4 dają 10. Cel jury to 13, ocena pełna.
- **K3 przy 14 drużynach w jednej rundzie:** kandydat trafia udowodnione minimum w 19 z 33 lig,
  baza w 27 (ma tam dokładną drabinę przerw). Łącznie w ligach 12-14 drużyn remis (97 i 100 ze 114),
  a przy 12 drużynach na dwie rundy kandydat 21 / 21, baza 16 / 21. Testy jury K3 mają 16-24 drużyny.
- **Bardzo duże konflikty** (80 i więcej warunków) nie są w pełni skracane w limicie 20 s.
- **Ustawienia tylko w obrazie.** Dwa przełączniki K23 są wyłączone w `Dockerfile`, a wartości
  domyślne w kodzie zostały bez zmian. Program uruchomiony poza Dockerem (`python -m terminarz.cli`)
  wymaga więc tych samych zmiennych środowiskowych; `app/server.py` ustawia je sam.
- **Ok. 4000 wierszy kodu strategii z jednej nocy.** Przeszły wszystkie sprawdzenia opisane wyżej
  i przegląd części decydującej o statusie; strategie poprawiania wyniku nie były czytane wiersz po
  wierszu.

## Dane surowe

Surowe dane pomiarów (pliki JSON, dzienniki, pełne raporty test po teście) nie są częścią
repozytorium. Pomiary można powtórzyć narzędziami `tools/bench_docker.py`, `tools/fuzz.py`
i `tools/oracle.py`.
