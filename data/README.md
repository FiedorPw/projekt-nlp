# Snapshot MPZP Warszawa: opis danych

Zamrożony wycinek bazy GeoScan (PostGIS), wyeksportowany 2026-11-20 skryptem `scripts/export_snapshot.py`. Wszystko jest w jednym pliku `mpzp_warszawa.sqlite` (10 tabel). Geometria to tekst WKT w kolumnach `geom_wkt`, układ **EPSG:2180** (metry, kolejność: Wschód Północ). `txt/<uchwala_id>.txt` to te same teksty uchwał co w tabeli `uchwaly_tekst`. Wczytanie: `uv run fetch-data`.

**Skąd pochodzą kolumny** (ostatnia kolumna w tabelach niżej):

| Znacznik | Znaczenie | Skąd dokładnie (adres lub skrypt w repo GeoScan, `geoscan-api/`) |
|---|---|---|
| **MIASTO** | dane m.st. Warszawy, wczytane do GeoScan bez zmian | **Tereny:** `https://mapa.um.warszawa.pl/WebServices/PrzeznaczenieTerenow/WGS84/findByFunSymb/{symbol}` (serwis miasta, pobierany po symbolu, stała lista 36 symboli; skrypt `scripts/legacy_mpzp_loaders/przeznaczenia/repair_miasta_download.py`). **Rysunki planów:** `https://planowanie.um.warszawa.pl/mpzp/`. **Uchwały:** `https://bip.warszawa.pl/` (`documents/53790/…`) i `https://mapa.um.warszawa.pl/mapaApp/dane/Plany/`. **Wykaz planów:** `https://e-mapa.net/wykazplanow/`. **Granice planów (`plany`):** wgrane w IV–VI 2026 poleceniem `ogr2ogr`; adresu pobrania nie ma w repo |
| **EGiB** | ewidencja gruntów, wczytana do GeoScan bez zmian | krajowy eksport GUGiK (GeoParquet, EPSG:2180, odświeżany codziennie): `https://opendata.geoportal.gov.pl/InneDane/latest_exports/eziudp_wfs/PARQUET/0_dzialki.parquet`; skrypt `scripts/layers/sync_egib.py` |
| **DZIENNIK** | Dziennik Urzędowy Woj. Mazowieckiego | `https://edziennik.mazowieckie.pl/` (lista aktów: `api/positions?year=…`, PDF: `GetActPdf.ashx?year=…&book=…&position=…`); skrypt `scripts/spis_uchwal/spis_uchwal_mpzp.py` |
| **RUiPP** | Rejestr Urbanistyczny (tabela `ru_mpzp_rysunki`), bez zmian | usługa WFS `https://rejestr-urbanistyczny.gov.pl/uslugi-sieciowe`; skrypt `scripts/layers/sync_pog_rejestr.py sync-mpzp` |
| **GEOSCAN** | **wyliczone przez nas** (jak: w nawiasie), nie jest to dana urzędowa | skrypty: `scripts/spis_uchwal/spis_uchwal_mpzp.py` (dopasowanie aktów do planów), `scripts/fix_prefix_symbol.py` (symbol), `scripts/enrich_przeznaczenia_plan_links.py` (plan terenu), `scripts/migrations/20260826_build_dzialki_inwestycyjne.py` (działki) |
| **EKSPORT** | dodane lub policzone przy tworzeniu snapshotu | `data/scripts/export_snapshot.py` (zapytania SQL też w `catalog.json`) |
| **PUSTA** | kolumna w całości pusta | |

## Klucze

```
dzialki.id_dzialki      = udzialy.id_dzialki
udzialy.teren_id        = tereny.teren_id
tereny.numer_uchwaly_planu = plany.numer_uchwaly
plany.plan_gml_id       = plany_spis.plan_gml_id = uchwaly_plany.plan_gml_id
plany_spis.uchwala_id   = uchwaly.uchwala_id        (główna uchwała planu)
uchwaly.uchwala_id      = uchwaly_tekst.uchwala_id = uchwaly_plany.uchwala_id
uchwaly_dotyczy.dotyczy_uchwala_id = uchwaly.uchwala_id
```
Do łączenia planów używaj `plan_gml_id`, **nie** `plan_fid`. `plan_fid` to numer wiersza w tabeli planów w GeoScan. Po przeładowaniu tej tabeli plany dostały nowe numery (teraz 557 319–557 737), a inne tabele GeoScan trzymają stare (229 162–333 882), więc złączenie po `plan_fid` nie daje żadnych trafień. `plan_gml_id` nadaje rejestr, nie zmienia się i po nim złączenie działa (w tym snapshocie 355 z 369 powiązań w `uchwaly_plany` trafia w istniejący plan; pozostałe 14 wskazuje plany, których nie ma w tabeli `plany`, prawdopodobnie z innych gmin: to dopasowania `pelny_woj`).

## `dzialki` (34 237): działki ewidencyjne

Tylko działki, których dominujący teren to MW lub MU. Bez danych właścicielskich i bez naszych szacunków PUM.

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `id_dzialki` | identyfikator EGiB: `<TERYT>_<rodzaj>.<obręb>.<numer>`, np. `146506_8.0308.94/1` | EGiB |
| `numer_dzialki`, `nazwa_obrebu` | numer działki i kod obrębu (np. `4-03-08`) | EGiB |
| `dzielnica` | dzielnica Warszawy (w EGiB pole „gmina”) | EGiB |
| `pole_m2` | powierzchnia | GEOSCAN (`ST_Area` z geometrii, bo pole ewidencyjne jest puste dla Warszawy) |
| `centroid_lat`, `centroid_lon` | punkt wewnątrz działki, WGS84 | GEOSCAN (`ST_PointOnSurface`, nie środek ciężkości) |
| `geom_wkt` | obrys działki, EPSG:2180 | EGiB (naprawiona geometria), EKSPORT (WKT) |

## `udzialy` (44 948): działka × teren

Wynik nakładania obrysu działki na tereny planu. Jeden wiersz = „działka X ma `pole_przeciecia_m2` w terenie Y”. Przecięcia poniżej 1 m² pominięte.

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `id_dzialki`, `teren_id` | klucze do `dzialki` i `tereny` | EKSPORT |
| `pole_przeciecia_m2` | pole części wspólnej działki i terenu | EKSPORT (`ST_Area(ST_Intersection(...))`) |
| `udzial` | `pole_przeciecia_m2 / pole działki`, 0–1; suma dla działki ≈ 1 (0,9999 to błąd zaokrągleń granic) | EKSPORT |

## `tereny` (25 440): tereny planistyczne (symbole MPZP)

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `teren_id` | id terenu w GeoScan | GEOSCAN |
| `oznaczenie` | pełny symbol z rysunku planu, np. `A2.8 MW`, `13a KD-D` | MIASTO (`fun_symb`) |
| `symbol` | symbol bez numeracji, np. `MW`, `U/MW` | GEOSCAN (część po prefiksie i numerze, skrypt `fix_prefix_symbol.py`) |
| `opis_przeznaczenia` | opis słowny, np. „zabudowa wielorodzinna” | MIASTO (`fun_nazwa`) |
| `kategoria` (52 wart.), `kategoria_nadrzedna` (13), `grupa` (7) | klasyfikacja symbolu: `MW` → `MIESZKANIOWA` → `ZABUDOWA` | GEOSCAN (tabela klasyfikacji symboli) |
| `nazwa_planu` | pełny tytuł planu (krótka nazwa jest w `atrybuty_zrodlowe`) | nie sprawdzono, wygląda na GEOSCAN z dopasowanego planu |
| `numer_uchwaly`, `numer_uchwaly_planu` | numer uchwały planu; **w tym snapshocie identyczne we wszystkich wierszach** | `numer_uchwaly_planu`: GEOSCAN (złączenie przestrzenne: plan, w którego obrysie leży środek terenu) |
| `intensywnosc_zabudowy`, `max_wysokosc`, `pow_biologicznie_czynna` | parametry miasta jako **tekst** (`"1,5"`, `"20"`, `"25"`); wysokość w m, PBC w % | MIASTO (`inten_zab`, `max_wys`, `pow_bio`; puste → NULL) |
| `data_obowiazywania_od` | data wejścia planu w życie | MIASTO |
| `link_uchwala`, `link_rysunek` | adres uchwały i rysunku planu | GEOSCAN (to samo złączenie przestrzenne, z tabeli planów) |
| `atrybuty_zrodlowe` | surowy JSON miasta: `hilucs` (kod klasyfikacji użytkowania INSPIRE), `max_wys`, `pow_bio`, `inten_zab`, `licz_kond` (liczba kondygnacji), `fun_symb`, `fun_nazwa`, `nazwa_plan`, `objectid`. Puste wartości to spacja `" "`, nie `null` | MIASTO |
| `status` | nieużywana | PUSTA |
| `pole_m2`, `geom_wkt` | powierzchnia i obrys terenu | EKSPORT |

## `plany` (419): granice planów miejscowych

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `plan_fid` | numer wiersza w GeoScan, **niestabilny** | GEOSCAN |
| `plan_gml_id` | stabilny identyfikator planu w rejestrze, np. `app.AktPlanowaniaPrzestrzennego.MPZP.32689` | MIASTO |
| `numer_uchwaly` | numer uchwały uchwalającej plan, różne formaty (`XCIV/2806/2010`, `886`) | MIASTO |
| `tytul_planu` | tytuł planu | MIASTO |
| `data` | data uchwalenia | MIASTO |
| `obowiazuje_od` | data wejścia w życie (po publikacji) | MIASTO |
| `link_uchwala`, `link_rysunek`, `link_legenda`, `link_gml` | adresy: uchwały, rysunku (GeoTIFF), legendy (PNG), wykazu planów w e-mapa.net | MIASTO |
| `zrodlo` | zawsze `warszawa` | GEOSCAN |
| `nazwa_uchwaly` | nieużywana | PUSTA |
| `pole_m2`, `geom_wkt` | powierzchnia i obrys planu | EKSPORT |

## `plany_spis` (419): który akt z dziennika odpowiada planowi

Cała tabela to **nasz wynik dopasowania** (skrypt `spis_uchwal_mpzp.py`: łączenie po gminie i znormalizowanym numerze uchwały).

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `plan_gml_id`, `numer_uchwaly` | plan i jego numer | MIASTO |
| `uchwala_id` | główna uchwała planu w `uchwaly`; **NULL dla 131 planów** (brak dopasowania) | GEOSCAN |
| `typ_aktu` | `plan` albo `zmiana` | GEOSCAN |
| `status_nadzor` | lista JSON: `rozstrzygniecie_czesc/calosc`, `wyrok_czesc/calosc/odrzuca`; `[]` = brak | GEOSCAN (z rozstrzygnięć i wyroków powiązanych z planem) |
| `klasa_tekstu` | `tekst` albo NULL, gdy brak uchwały | GEOSCAN |
| `n_oznaczen` | ile symbolów terenów planu zna warstwa miasta | GEOSCAN |
| `zgodnosc` | 0–1: ułamek tych symboli, które występują w tekście uchwały (bramka jakości, NULL gdy brak tekstu). Szuka w **całym** tekście, także w cudzych częściach | GEOSCAN |

## `uchwaly` (423): akty z dziennika urzędowego

Plany, zmiany planów, rozstrzygnięcia nadzorcze wojewody i wyroki sądu.

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `uchwala_id` | id aktu w GeoScan | GEOSCAN |
| `rok`, `poz` | rok i pozycja aktu w dzienniku | DZIENNIK |
| `journal` | numer dziennika; **0 od 2012 r.** (API go nie podaje) | DZIENNIK |
| `numer` | numer uchwały albo sygnatura wyroku (`IV SA/WA 805/08`) | DZIENNIK |
| `data_aktu`, `data_publikacji` | daty aktu i publikacji | DZIENNIK |
| `wydawca` | Rada Miasta, Wojewoda Mazowiecki (rozstrzygnięcia), WSA (wyroki) i inni | DZIENNIK |
| `tytul` | tytuł; 25 pustych, bywa samą nazwą wydawcy | DZIENNIK |
| `pdf_url` | adres PDF-a w e-dzienniku | DZIENNIK |
| `typ` | `plan`, `zmiana`, `rozstrzygniecie_czesc`, `rozstrzygniecie_calosc`, `wyrok` | GEOSCAN (klasyfikacja po tytule i treści) |
| `dopasowanie` | jak akt dopasowano do planu: `pelny` (gmina + numer), `pelny_woj` (numer w województwie, wymaga zgodnej daty); NULL = niedopasowany | GEOSCAN |
| `wynik` | skutek rozstrzygnięcia lub wyroku: `niewaznosc_czesc`, `niewaznosc_calosc`, `odrzuca`, `nieznany`; NULL dla planów | GEOSCAN (wyrażenia regularne po treści; „w części/§/załącznik” = część) |
| `klasa_tekstu` | `tekst` albo `skan` (poniżej 200 znaków na stronę, tekst szczątkowy, bez OCR) | GEOSCAN (PyMuPDF) |

## `uchwaly_tekst` (423): treść aktów

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `uchwala_id` | klucz do `uchwaly` | GEOSCAN |
| `tekst` | tekst PDF-a ze stron sklejonych; numer strony tylko w stopkach dziennika (`– 48301 –`, `Poz. 6564`) | GEOSCAN (PyMuPDF, warstwa tekstowa bez OCR) |
| `strony`, `znaki` | liczba stron PDF-a i znaków tekstu | GEOSCAN |
| `plik` | ścieżka `txt/<uchwala_id>.txt` | EKSPORT |

## `uchwaly_plany` (369) i `uchwaly_dotyczy` (62): powiązania

| Tabela, kolumny | Znaczenie | Skąd |
|---|---|---|
| `uchwaly_plany(uchwala_id, plan_gml_id)` | który plan dotyczy akt (uchwała główna, zmiany, rozstrzygnięcia, wyroki) | GEOSCAN |
| `uchwaly_dotyczy(uchwala_id, dotyczy_uchwala_id)` | akt wskazuje inny akt, którego dotyczy (np. wyrok → uchwała planu) | GEOSCAN |

## `rysunki` (240): rysunki planów (tylko linki, plików nie ma)

| Kolumna | Znaczenie | Skąd |
|---|---|---|
| `gml_id`, `akt_id` | identyfikatory rysunku i aktu w rejestrze (`PL.ZIPPZP.4021/146501-MPZP/...`) | RUiPP |
| `tytul`, `opis` | tytuł planu, numer załącznika (`Załącznik 1`) | RUiPP |
| `link_rysunek`, `link_legenda` | adres GeoTIFF i legendy | RUiPP |
| `uklad`, `uklad_epsg` | układ rastra: prawie zawsze 2178 (inny niż 2180 wektorów!) | RUiPP |
| `rozdzielczosc` | 1000, 2000 lub 500 (wygląda na mianownik skali; nie sprawdzono) | RUiPP |
| `obowiazuje_od` | data obowiązywania rysunku | RUiPP |
| `obowiazuje_do` | nieużywana | PUSTA |

Brak klucza do `plany` poza adresem `link_rysunek` (pasuje dla 226 z 419 planów).

## Pułapki

1. **Zdublowane teksty.** 423 akty mają tylko 404 unikalne teksty. Np. akty `Poz. 6564–6568` mają ten sam tekst (1 229 278 znaków, 2360-stronicowy PDF), więc tekst „uchwały” zawiera kilka planów naraz. Dotyczy 19 planów z terenami MW/MU. Przed ekstrakcją trzeba wyciąć część właściwą planowi. `zgodnosc` jest przez to zawyżona.
2. **Brak tekstu.** 131 planów nie ma głównej uchwały (`plany_spis.uchwala_id` NULL), 20 aktów to skany.
3. **Parametry miasta** są tekstem z przecinkiem; puste = brak danych, a `"0"` dla dróg znaczy „nie dotyczy”, nie „0%”. To punkt odniesienia, nie prawda (miasto się myli).
4. **Złe przypisanie terenu do planu** jest możliwe: `numer_uchwaly_planu` powstał przez środek terenu w obrysie planu, więc przy nakładających się planach może wskazać zły. 68 terenów nie ma planu w ogóle.
5. **Artefakty geometrii:** 28 terenów ma poniżej 1 m² (10 ma 0). Zwykłe paski przy granicach.
