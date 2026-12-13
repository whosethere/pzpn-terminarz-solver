# Terminarz ligi: solver (Hackathon PZPN 2026, Challenge 1)

Gałąź `main` to wersja końcowa solvera. Poprzednia wersja bazowa jest na gałęzi `baza`.

| Co | Wersja końcowa względem bazowej |
| --- | --- |
| Punkty na 130 testach w limitach jury (2 rdzenie i 1 rdzeń) | 195 / 195 w obu |
| API jury, 85 testów | 85 / 85 w obu |
| K3 (przerwy), 80 lig spoza strojenia | 22% mniej przerw; lepsza w 58 ligach, gorsza w 2 |
| K3_02 przy 1 rdzeniu (cel jury 166) | 70-72 zamiast 148-164 |
| K23 (zmiany w sezonie), 63 przypadki z udowodnionym minimum | minimum trafione w 60 zamiast 57 |
| L5 przy celu 16 przerw | 3-4 s zamiast 10-25 s |

Dwa przełączniki strategii K23 są wyłączone w `Dockerfile` (`TERMINARZ_K23_OPPONENTS=0`,
`TERMINARZ_K23_BYE=0`), bo w pomiarach pogarszały wynik. Program uruchomiony poza Dockerem
(`python -m terminarz.cli`) potrzebuje tych samych zmiennych środowiskowych, żeby zachowywać się
tak jak obraz.

Sam solver z obrazem Dockera, bez testów i narzędzi. Repozytorium służy do sprawdzenia, czy
program buduje się i mieści w limitach czasu na innym sprzęcie (np. Apple Silicon).

## Test w warunkach jury

```
./test_mac.sh                # wszystkie 45 testów jawnych, ok. 8-10 minut
./test_mac.sh base K3 L5     # tylko wybrane katalogi albo testy
```

Skrypt buduje obraz, pobiera pakiet testów ze strony organizatora, uruchamia każdy test
w osobnym kontenerze (bez sieci, 2 rdzenie, 1 GB, UID 10000, system plików tylko do odczytu)
z limitem czasu jury (10 s dla 8 drużyn, 20 s dla K3/K4/K23, 60 s dla reszty) i sprawdza wynik
walidatorem jury. Tabela trafia na ekran i do `wyniki_mac.txt`.

Na co patrzeć:

| Kolumna | Co powinno być |
| --- | --- |
| werdykt | `PASS` w każdym wierszu |
| 1. plik | 1-3 s: tyle mija do zapisania pierwszej poprawnej odpowiedzi |
| razem | poniżej limitu; testy K3/K4/K23 kończą po ok. 17 s, bo wykorzystują czas na poprawianie wyniku |

## Jedno uruchomienie

```
docker build -t terminarz .
docker run --rm --network=none --cpus=2 --memory=1g --user 10000 --read-only --tmpfs /tmp \
    -v "$PWD/dane":/dane terminarz --input /dane/data.json --output /dane/result.json
```

Kod prywatny, wszelkie prawa zastrzeżone (plik `LICENSE`).
