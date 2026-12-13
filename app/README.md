# Aplikacja operatora (K31)

Jedna strona w przeglądarce i mały serwer lokalny. Bez dodatkowych bibliotek i bez internetu:
serwer korzysta tylko z biblioteki standardowej Pythona, a strona nie pobiera niczego z sieci.

```bash
uv run python app/server.py              # http://127.0.0.1:8787
uv run python app/server.py --port 9000  # inny port
uv run python app/server.py --workers 8  # więcej wątków solvera na mocniejszej maszynie
```

Aplikacja uruchamia solver tak samo jak jury (`python -m terminarz.cli --input … --output …`),
więc pokazuje dokładnie ten program, który jest oceniany w testach. Nie jest częścią obrazu
Dockera (Dockerfile kopiuje tylko `src`).

## Ekran startowy: wiele terminarzy

- **Moje terminarze**: każdy ma nazwę ligi i sezon. „Nowy terminarz” pyta o ligę, sezon, liczbę drużyn
  (także nieparzystą, wtedy są pauzy), liczbę rund i nazwy drużyn. Warunki dodaje się potem w edytorze.
  Terminarz zapisuje się sam po każdej zmianie, razem z ostatnim ułożonym wynikiem i powodami warunków.
- **Presety**: gotowe dane przykładowe, wyraźnie oznaczone znaczkiem „Preset” na liście i w nagłówku
  edytora. Zmiany w presecie nie są zapisywane, dopóki operator nie kliknie „Zapisz jako własny”.
- **Wczytaj plik z danymi**: plik testu w formacie jury staje się nowym własnym terminarzem.
- Wszystko zapisuje się w lokalnej bazie SQLite `app/data/terminarze.db` (poza repozytorium; moduł
  `sqlite3` z biblioteki standardowej). Inny katalog: `--data ŚCIEŻKA`.

## Zmiany i wersje

- **Nic nie przelicza się samo.** Każda zmiana warunków (także mecz przeciągnięty do innej kolejki)
  trafia na listę „Zmiany czekają na przeliczenie” u góry ekranu, z opisem każdej zmiany.
  „Przelicz” ją wykonuje, „Cofnij zmiany” przywraca warunki sprzed zmian bez liczenia.
- **Każde ułożenie zapisuje wersję**: gotowy terminarz razem z warunkami, dla których powstał,
  i opisem, co się zmieniło względem poprzedniej. Zakładka „Historia” pokazuje wszystkie wersje;
  „Przywróć” cofa i warunki, i terminarz.
- **Powrót po odwołanym warunku.** Gdy po usunięciu warunku (telewizja się pomyliła, remont skończył
  się wcześniej) zestaw warunków jest taki sam jak w którejś wcześniejszej wersji, aplikacja od razu
  proponuje „Przywróć wersję N: te same warunki”, czyli dokładnie tamten terminarz, bez liczenia.

## Co potrafi

| Element oceny K31 | Gdzie w aplikacji |
| --- | --- |
| Wprowadzenie wyboru telewizji i przeliczenie | „Dodaj warunek” → Telewizja → „Ułóż terminarz”. Wynik poprawia się na żywo. |
| Czytelny raport sprzeczności | Lista kłócących się warunków pełnymi zdaniami, z powodami. „Usuń i przelicz” przy każdym, „Zaproponuj naprawę” wskazuje najmniejszy zbiór do usunięcia (K21). |
| Widok terminarza i macierzy dom–wyjazd | Zakładki „Terminarz” i „Dom–wyjazd” (drużyna × kolejka, przerwy, wybory telewizji). |
| Eksport do CSV | „Eksport CSV”: terminarz albo macierz, zależnie od otwartej zakładki. Plik otwiera się w Excelu (UTF-8 z BOM, separator `;`). |

Poza tym:

- **Zmiany w sezonie** (zakładka): rozegrane kolejki są zablokowane, a po zamknięciu stadionu,
  nowym wyborze telewizji albo przełożeniu meczu solver zmienia jak najmniej meczów (K22, K23, K26).
  Zmienione mecze są oznaczone i policzone.
- **Przeciąganie**: mecz przeciągnięty do innej kolejki czeka tam na potwierdzenie; po „Przelicz”
  zostaje przypięty, a solver zmienia jak najmniej pozostałych meczów. To samo robi kliknięcie meczu.
- **Powód warunku**: tekst dla operatora, widoczny w raporcie sprzeczności. Nie trafia do solvera.
- **Walidator jury**: każdy gotowy terminarz serwer sprawdza walidatorem z `pakiet/` i pokazuje werdykt.
- **Nazwy drużyn** można zmienić w każdej chwili („Nazwa ligi i drużyny” w opcjach); liczbę drużyn
  tylko wtedy, gdy terminarz nie ma jeszcze warunków.

## Pokaz w 10 minut

1. Preset „Liga 16 drużyn” → „Ułóż terminarz”. Licznik przerw spada na żywo.
2. „Dodaj warunek” → Telewizja: wybrać parę i kolejkę → „Ułóż terminarz”.
3. Zakładka „Dom–wyjazd”: macierz z przerwami. „Eksport CSV”.
4. Preset „Sprzeczne warunki” → „Ułóż terminarz”: raport sprzeczności → „Zaproponuj naprawę” → „Zastosuj naprawę”.
5. Preset „Zmiana w trakcie sezonu” → „Przelicz zmiany”: liczba zmienionych meczów i ich oznaczenie.

## Pliki

| Plik | Rola |
| --- | --- |
| `server.py` | serwer: strona, przykłady, uruchamianie solvera w osobnym procesie, odczyt postępu z pliku wyniku, baza terminarzy i wersji |
| `index.html` | cała strona: widoki, formularz warunku, raport sprzeczności, eksport |
| `scenarios/` | przykładowe dane (kopie testów jawnych jury) |

Czas liczenia ustawia się w opcjach (domyślnie 10 s). Serwer słucha tylko na `127.0.0.1`.
