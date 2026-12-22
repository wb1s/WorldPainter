# WorldPainter

Aplikacja desktopowa (Python + PySide6) do rysowania map i prowincji, automatycznego wydzielania grafu sąsiedztwa oraz edycji dowolnych atrybutów tworzonych przez użytkownika.

## Uruchamianie

```bat
run.bat
```

lub bezpośrednio przez środowisko wirtualne:

```powershell
.venv\Scripts\python.exe main.py
```

Można także otworzyć zapisaną paczkę `.zip` z linii poleceń:

```powershell
.venv\Scripts\python.exe main.py sciezka\do\mapy.zip
```

## Przepływ pracy (4 etapy)

1. **Etap 1 — Obrys mapy:** wyznacza obszar aktywny mapy (poza obrysem znajduje się pustka wyłączona z gry). Obsługuje narzędzie **Prostokąt**, przycisk **Całe płótno (pełny prostokąt)** oraz swobodne rysowanie konturu z automatycznym wypełnieniem zamkniętego wnętrza.
2. **Etap 2 — Granice prowincji:** rysowanie wyłącznie wewnątrz obrysu przy użyciu **tylko dwóch kolorów**: czarnego (granica) i białego (teren prowincji), z opcjonalnym podkładem zaimportowanej mapy PNG (przełącznik widoczności i suwak krycia białego terenu).
3. **Etap 3 — Edytor prowincji (wierzchołki grafu):** po przejściu z Etapu 2 program automatycznie wydziela wszystkie prowincje, ich pozycje wewnętrzne, kontury, otwory oraz sąsiadów. Użytkownik definiuje własne atrybuty (brak zahardkodowanych atrybutów), przypisuje wartości wybranym prowincjom lub maluje atrybuty bezpośrednio na mapie.
4. **Etap 4 — Edytor granic (krawędzie grafu):** definiowanie własnych atrybutów dla krawędzi grafu (np. `typ = rzeka`) oraz przypisywanie ich klikaniem/malowaniem po granicach.

## Skalowanie / Upscaling mapy

Przycisk **Skaluj / Powiększ...** (dostępny w górnym pasku oraz w Etapie 4) pozwala w dowolnym momencie zmienić rozdzielczość mapy (np. narysować lekką mapę `200×200` i po ukończeniu powiększyć ją jednym kliknięciem `×10` do `2000×2000`):
- **Gładkie krawędzie — bez schodków (zalecane):** wykorzystuje upscaling bikubiczny per-etykieta (argmax), generuje czyste binarne granice o wybranej grubości (`1–20 px`) oraz zachowuje wszystkie ID prowincji, sąsiadów i atrybuty prowincji oraz krawędzi.
- **Pikselowy (Nearest):** dokładne powielenie pikseli bez wygładzania.

## Optymalizacja dla dużych map (4000×4000+)

- **Przyrostowe renderowanie (dirty-rect)** — podczas malowania aktualizowany jest wyłącznie zmieniony prostokąt płótna oraz pojedyncze prowincje przy malowaniu atrybutów.
- **Piramida podglądu** — dla płócien powyżej `1400 px` oddalony widok korzysta z lekkiego bufora podglądu (z zachowaniem widoczności 1-pikselowych czarnych granic).
- **Leniwy Undo kafelkowy (256×256)** — podczas pociągnięcia pędzlem zapisywane są wyłącznie dotknięte kafelki pamięciowe zamiast kopiowania całej mapy.
- **Szybka ekstrakcja** — rzadki BFS wzdłuż pikseli granic oraz podpróbkowany EDT dla dużych prowincji.

## Interfejs

Interfejs utrzymany jest w prostym, jasnym stylu inspirowanym MS Paint (prostokątne ramki bez zaokrągleń, czytelne przyciski i pasek stanu z pozycją kursora, wymiarami płótna oraz powiększeniem).

## Podświetlanie prowincji według atrybutu (Etap 3 i 4)

W górnej części panelu bocznego (**1. Podświetlenie na mapie według atrybutu**) można jednym wyborem pokolorować mapę według wybranego atrybutu użytkownika i na żywo zmieniać kolory klikając próbki w legendzie:
- **Lista opcji (`enum`):** każda opcja wyświetlana jest we własnym kolorze.
- **Liczba (`number`):** intensywność (alfa nad bielą) wybranego koloru bazowego — domyślnie czarny `#000000` (skala jasności od bardzo jasnego przy `min` do czystej czerni przy `max`), z możliwością zmiany na dowolny inny kolor oraz paskiem skali `min` / `max`.
- **Tak / Nie (`boolean`):** dwa niezależne kolory dla wartości `Tak` i `Nie`.
- Prowincje bez przypisanego wybranego atrybutu oznaczane są jasnoszarym kreskowaniem, a etykiety automatycznie dobierają kontrastowy kolor tekstu (biały na ciemnym tle, ciemny na jasnym).

## Skróty klawiszowe

- `W` / `A` / `S` / `D` oraz strzałki `↑` / `←` / `↓` / `→` — Przesuwanie widoku mapy (`+ Shift` przyspiesza 2×)
- `Ctrl+Z` / `Ctrl+Y` — Cofnij / Ponów (w etapach rysowania)
- `Ctrl+S` / `Ctrl+O` — Zapisz / Wczytaj paczkę `.zip`
- `B` — Pokaż / ukryj podkład PNG
- Kółko myszy — Powiększenie pod kursorem
- Środkowy przycisk myszy lub `Spacja + LPM` — Przesuwanie widoku
- `Shift + przeciągnięcie` (Etap 3 i 4) — Zaznaczanie prostokątem wielu prowincji/granic
- `Ctrl + kliknięcie` (Etap 3 i 4) — Dodawanie/odejmowanie elementów z zaznaczenia

## Format paczki `.zip`

Zapisany plik `.zip` zawiera:
- `map.json` — wymiary płótna, definicje atrybutów użytkownika, listę prowincji (`id`, `rgb_id`, `position`, `centroid`, `bbox`, `area_px`, `neighbors`, `contour`, `holes`, `attributes`) oraz listę krawędzi (`id`, `source`, `target`, `midpoint`, `length_px`, `border_polylines`, `attributes`).
- `outline_mask.png` — maska aktywnego obszaru mapy.
- `borders_bw.png` — czarno-biały obraz prowincji i granic wewnątrz obrysu.
- `border_layer_raw.png` — surowa warstwa granic umożliwiająca bezstratną dalszą edycję obrysu.
- `province_ids.png` — 24-bitowy obraz RGB kodujący ID prowincji.
- `preview_colored.png` — kolorowy podgląd mapy.
- `background.png` — zaimportowany podkład PNG (jeśli obecny).
