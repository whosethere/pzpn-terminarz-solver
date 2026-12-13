# Terminarz ligi: solver (Hackathon PZPN 2026, Challenge 1)

Gałąź `kandydat-v6b`: kandydat na wersję końcową (strategie K3/K23/L5 z gałęzi codex/v6-pary,
dwa przełączniki K23 wyłączone w Dockerfile). Gałąź `main`: wersja bazowa.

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
