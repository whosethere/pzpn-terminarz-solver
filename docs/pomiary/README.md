# Pomiary

Raporty z pomiarów, na podstawie których wybrano wersję końcową solvera. „baza” to wersja bazowa
(gałąź `baza`, stan z 12 grudnia wieczorem); V1 ... V6 to kolejne wersje strategii z nocy
12/13 grudnia. Wersja końcowa to kandydat V6b: kod V6 z przełącznikami
`TERMINARZ_K23_OPPONENTS=0` i `TERMINARZ_K23_BYE=0` ustawionymi w `Dockerfile`. Liczby
obowiązujące dla wersji końcowej są w `podsumowanie.md`, `v6b_kandydat.md` i w sekcji „Wyniki
pomiarów” głównego README; raporty v2-v6 opisują wersje pośrednie i ich liczby nie dotyczą
wersji końcowej.

| Plik | Co mierzy |
| --- | --- |
| `podsumowanie.md` | wybór wersji końcowej: baza, V4 i kandydat V6b obok siebie, poprawność, znane słabości |
| `v2_pelna_bateria.md` | baza, V1 i V2: K3, K23, L5, benchmark 130 testów, poprawność; ocena szumu między przebiegami |
| `v3_pelna_bateria.md` | baza, V2 i V3: pierwszy wyraźny zysk w K3 (kaskada limitów przerw), K23, L5, poprawność |
| `v4_pelna_bateria.md` | baza, V3 i V4: zysk w K3 przy dwóch rundach, strata w jednej rundzie, pamięć, własne testy |
| `v5_pelna_bateria.md` | baza, V4 i V5: wcześniejsze kończenie K3 i L5, regres K23, benchmark przy 1 rdzeniu |
| `v6_proba.md` | V4, V5 i V6: szybka próba i pięć wariantów przełączników K23 |
| `v6b_kandydat.md` | kandydat V6b: pełna bateria, rozdzielenie przełączników K23, dane spoza strojenia, dolna granica K3, małe ligi |

## Metoda pomiaru

- Każdy przebieg działa w kontenerze Dockera z limitami jury: bez sieci, 2 rdzenie (osobno seria
  przy 1 rdzeniu), 1 GB pamięci, UID 10000, system plików tylko do odczytu, zabicie po limicie
  czasu. Wynik ocenia walidator jury (`tools/bench_docker.py`).
- Porównywane wersje dostają te same wejścia na przemian, jedna po drugiej, na tej samej maszynie
  i przy tym samym obciążeniu. Liczby bezwzględne z różnych maszyn nie są porównywane.
- Poprawność sprawdza generator `tools/fuzz.py` z niezależnym modelem kontrolnym
  `tools/oracle.py`: potwierdza on odpowiedzi „brak rozwiązania”, nieredukowalność konfliktów
  i minima K3 oraz K23 (liczone bez limitu jury).
- Zbiór strojenia (36 lig K3, 41 przypadków K23) służył do rozwijania wersji i wyboru
  przełączników. Wynik końcowy potwierdzono na zbiorze spoza strojenia: 80 lig K3 i 63 przypadki
  K23 z udowodnionym minimum.
- Maszyny: maszyna testowa (16 rdzeni / 32 wątki), serwer 24-rdzeniowy,
  MacBook Air M1 (colima, 4 rdzenie, 6 GB).
- Skróty commitów i nazwy obrazów z repozytorium roboczego zostały z raportów w tym katalogu
  usunięte. Surowe
  dane (pliki JSON, dzienniki) nie są częścią repozytorium.
