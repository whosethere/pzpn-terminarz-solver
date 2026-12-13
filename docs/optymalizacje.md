# Porównanie optymalizacji terminarza

> Dokument z etapu rozwoju (noc 12/13 grudnia). Nazwy gałęzi i skróty commitów pochodzą
> z repozytorium roboczego i nie występują w historii tego repozytorium, więc polecenia
> `git archive` służą tylko jako opis metody. Tutaj strategie rozdziela się przełącznikami
> `TERMINARZ_*` na jednym obrazie. Wyniki pomiarów: [pomiary/](pomiary/README.md).

Porównujemy wersję V2 (gałąź robocza `wzorce-k23`) z poprzednią wersją V1 (`990af64`).
Pierwotna wersja (bazowa, stan z 12 grudnia wieczorem) jest na gałęzi `baza`. Wpływ zmian na punkty i czas wymaga pomiaru.

## Nowe strategie w wersji V2

Domyślnie wszystkie trzy strategie są aktywne. Włączają się dopiero po zapisaniu
poprawnego terminarza. Korzystają z dotychczasowego budżetu czasu.

### K3 i L5

Pierwszy model wybiera, kto w danej kolejce gra u siebie. Uwzględnia m.in. wymagania TV,
limity serii i bezpieczeństwo. Dla każdej pary wymaga przeciwnych stron w co najmniej
jednym terminie dostępnym po uwzględnieniu zakazów i rezerwacji TV. Drugi model próbuje
przydzielić wszystkie spotkania. Wybrane strony są w nim założeniami CP-SAT.

Jeśli przydział jest sprzeczny, solver wskazuje zbiór założeń wystarczających do
wykazania sprzeczności. Pierwszy model wyklucza ich jednoczesne wystąpienie i ponawia
próbę w pozostałym czasie. Przy `UNKNOWN` strony mogą posłużyć jako podpowiedź.
Do pliku wynikowego trafia dopiero sprawdzony terminarz z lepszą oceną.

- **K3** obejmuje samodzielny test K3 dla parzystej ligi od 12 do 26 drużyn.
  Model dom/wyjazd minimalizuje przerwy. W dwóch rundach uwzględnia też styk rund.
  Udowodniona dolna granica z modelu pomocniczego przechodzi do dalszego szukania.
- **L5** obejmuje samodzielny test L5 dla 16 drużyn grających jedną rundę.
  Po wykluczeniu 14 przerw na długim limicie solver próbuje osiągnąć 16.
  Generuje dla każdej drużyny do 212 wzorców z najwyżej dwiema przerwami
  i filtruje je według warunków. Niepowodzenie pozostawia w grze pozostałe
  układy z 16 przerwami, w tym wzorce z trzema przerwami u jednej drużyny.

### K23

Dla jednej rundy bez wycofań liczymy osobno w każdej kolejce, ile starych spotkań
musi ulec zmianie. Nowy wybór TV może wyprzeć mecze obu drużyn i wymusić przełożenie
ich wcześniejszego spotkania. Zamknięcie stadionu może dotyczyć tego samego meczu.
Liczymy taki mecz raz. W parzystej lidze zmiana jednej pary w kompletnej kolejce
wymusza zmianę przynajmniej jednej innej pary. Przy pauzie ta reguła nie obowiązuje.

Osiągnięcie sumy dolnych granic kończy naprawę. W przeciwnym razie, jeśli minimum
pozostaje nieznane, solver zachowuje część czasu na szukanie ściśle lepszego wyniku
bez limitu liczby zmienianych kolejek. Dowód braku poprawy potwierdza minimum.
Status zapisanego terminarza pozostaje `FEASIBLE`.

## Wcześniejsze zmiany w 990af64

- **K23**. Przy jednej rundzie bez wycofań mały model rozdziela między otwarte kolejki
  wyłącznie pozostające w nich pary. Dla pozostałych przyszłych spotkań może zmieniać
  gospodarza. Pełny model ogranicza liczbę kolejek, w których zmieniają się pary.
  W obu modelach zmiana gospodarza nadal kosztuje jeden mecz. Wszystkie rozegrane
  mecze pozostają na swoich miejscach.
- **L5**. W lidze bez pauz ze znanych miejsc gry można wywnioskować, między którymi
  kolejkami musi wystąpić przerwa. Dodatkowo, gdy solver wykluczy 14 przerw dla 16 drużyn,
  na długim limicie najpierw próbuje rozkładu 2/12/2. Dwie drużyny grają bez przerw,
  dwanaście z jedną, dwie z dwiema. Jeżeli próba się nie powiedzie, nadal szukamy 16 przerw
  bez tego założenia. Próba zużywa część budżetu tego samego kroku.
- **Lustro**. Przerwy wewnątrz rundy rewanżowej korzystają ze zmiennych z pierwszej rundy.
  Liczą się w sumie sezonu dwukrotnie. Styk rund ma osobne zmienne. Serie obejmujące styk
  nadal są sprawdzane.
- **Start**. Solver sprawdza poprzedni wynik podany przez `--start`, przelicza jego
  koszt według aktualnych reguł i od razu zapisuje poprawny terminarz. Przy błędnym
  terminarzu wraca do szukania pierwszego rozwiązania. Limit X1 uwzględnia kierunek
  wyjazdu także wtedy, gdy podano różne odległości dla obu kierunków.

## Jak wykonać pomiar

Uruchom najpierw testy.

```sh
uv run pytest tests/test_patterns.py tests/test_optimizations.py tests/test_properties.py -q
uv run pytest
uv run pytest -m perf
```

Jeżeli masz pełną historię Git, zbuduj oba obrazy z zapisanych commitów.

```sh
git archive 990af64 | docker build -t terminarz:poprzedni -
git archive wzorce-k23 | docker build -t terminarz:wzorce -
```

Bez historii Git zbuduj nowy obraz z katalogu roboczego.
Jeśli nie masz obrazu poprzedniej wersji, porównaj w nowym obrazie strategie
wyłączone i włączone. Taki pomiar izoluje działanie strategii w bieżącym kodzie.

```sh
docker build -t terminarz:wzorce .
python3 tools/bench_docker.py K3 K23 L5 --corpus public --parallel 1 --all \
  --shuffle 2 --seed 20261212 --image terminarz:wzorce --json /tmp/pzpn-bez-wzorcow.json \
  --env TERMINARZ_K3_PATTERNS_SECONDS=0 --env TERMINARZ_L5_PATTERNS_SECONDS=0 \
  --env TERMINARZ_K23_BOUNDS=0
```

Do porównania obrazów użyj `tools/bench_docker.py`. Jeżeli masz już
pomiar z wyłączonymi strategiami, wystarczy drugie polecenie.

```sh
python3 tools/bench_docker.py K3 K23 L5 --corpus public --parallel 1 --all \
  --shuffle 2 --seed 20261212 --image terminarz:poprzedni --json /tmp/pzpn-poprzedni.json
python3 tools/bench_docker.py K3 K23 L5 --corpus public --parallel 1 --all \
  --shuffle 2 --seed 20261212 --image terminarz:wzorce --json /tmp/pzpn-wzorce.json
```

`--shuffle 2` oznacza oryginał i dwie permutacje kolejności danych. To nadal ta sama
liga. Ziarno steruje wyłącznie tasowaniem. Przy dwóch wątkach wynik CP-SAT może się różnić
między powtórzeniami. Powtórz pomiar w odwrotnej kolejności z innymi nazwami plików.

Jeżeli masz lokalne archiwum `runs/`, powtórz parę pomiarów z `--corpus api --api-selection latest`.
Użyj tego samego archiwum w obu pomiarach. Opcja `latest` wybiera ostatni zapisany PASS
każdego testu. Domyślne `best` wybiera PASS z najwyższą oceną. Narzędzie czyta pliki
lokalnie. Katalog `runs/` pozostaje poza Gitem.

## Jak rozdzielić efekty

Do polecenia z obrazem `terminarz:wzorce` dopisz po jednym przełączniku i zmień
nazwę pliku z wynikami. Dla K3 warianty dotyczą wyłącznie ligi parzystej ocenianej w samym K3.

| Przełącznik pomiaru | Efekt względem ustawień domyślnych gałęzi |
| --- | --- |
| `--env TERMINARZ_L5_PATTERNS_SECONDS=0` | Wyłącza wzorce w L5. Domyślny budżet to 4 s, najwyżej 20% czasu próby 16 przerw. |
| `--env TERMINARZ_K3_PATTERNS_SECONDS=0` | Wyłącza dekompozycję K3. Domyślny budżet to 2 s, najwyżej 20% pozostałego czasu. |
| `--env TERMINARZ_K23_BOUNDS=0` | Wyłącza nowe granice i rezerwę na końcowe szukanie poprawy. |
| `--env TERMINARZ_K23_RESERVE_SECONDS=0` | Pozostawia granice i pozwala naprawie lokalnej wykorzystać cały czas. Domyślna rezerwa to 1,5 s, najwyżej 20% pozostałego czasu. |
| `--env TERMINARZ_K23_FLIPS=0` | Zamraża także gospodarzy poza otwartymi kolejkami. Zachowuje mniejszy model lokalny. |
| `--env TERMINARZ_L5_PROFILE_SECONDS=0` | Pomija próbę 2/12/2. Domyślnie zajmuje ona do 4 s i najwyżej ćwierć czasu kroku. |
| `--env TERMINARZ_K3_PAIRS=1` | Włącza w zwykłej optymalizacji model z jedną zmienną na parę i kolejkę oraz osobnym wyborem gospodarza. |
| `--env TERMINARZ_K3_PROBE_SECONDS=2` | Przy dwóch rundach daje do 2 s na próbę z najwyżej dwiema przerwami na drużynę jesienią. Potem usuwa ten limit. |

Pole `strategy_log` w JSON z pomiaru zawiera przebieg prób, w tym błędy poszczególnych strategii.
Najpierw porównaj werdykty walidatora, przypadki bez pliku wyniku i czasy pierwszego zapisu.
Następnie zestaw po nazwie testu liczbę zmian w K23 oraz przerwy w K3 i L5.
Sprawdź, jak często L5 osiąga cel z danych testu, oraz medianę i najgorszy wynik
z powtórzeń. Przed połączeniem gałęzi sprawdź też pełny zestaw jawny przez
`--corpus public` bez filtra nazw.
