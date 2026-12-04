# MPZP Multi-Agent Screening

System wieloagentowy, który dla działki w Warszawie wyciąga z uchwały MPZP ograniczenia planistyczne (z cytatem i paragrafem) i liczy orientacyjny PUM w trzech scenariuszach. Projekt porównuje cztery strategie orkiestracji (B, S, P, SL) pod względem jakości, kosztu i powtarzalności.

> Wynik to **wstępny screening działki**, a nie projekt architektoniczny ani opinia prawna. Modele czytają tekst, a liczy kod.

**Autorzy:** Mikołaj Fiedorczuk, Natalia Pieczko · **Stack:** Python 3.14, LangGraph, Claude (Anthropic API), Pydantic v2, LangSmith, uv

---

## Spis treści

- [Szybki start](#szybki-start)
- [Architektura](#architektura)
- [Strategie orkiestracji](#strategie-orkiestracji)
- [Krytyk](#krytyk)
- [Kontrakt danych](#kontrakt-danych)
- [Kalkulator chłonności](#kalkulator-chłonności)
- [Tracing i ewaluacja](#tracing-i-ewaluacja)
- [Struktura repo](#struktura-repo)
- [Plan prac i wycena czasowa](#plan-prac-i-wycena-czasowa)

---

## Szybki start

```bash
uv sync
cp .env.example .env                    # albo utwórz .env ręcznie (patrz niżej)
cp <GeoScan>/mpzp-snapshot-warszawa/mpzp_warszawa.sqlite data/
uv run mas S 146502_8.1111.16           # strategia (B, S, P, SL) na działce -> runs/<run_id>.{json,md}
uv run example                          # przewodnik po LangGraph na przykładowym §
uv run pytest
```

Każdy przebieg zapisuje kartę działki (`runs/<run_id>.md`), pełny `Report` (`.json`) i dopisuje `RunTrace` do `runs/traces.jsonl`. `run_id` jest tym samym identyfikatorem co trace w LangSmith.

`.env` w katalogu głównym repo (nie trafia do gita) wczytuje się sam przy imporcie pakietu:

```bash
ANTHROPIC_API_KEY=sk-ant-...
LANGSMITH_API_KEY=lsv2_...
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com
LANGSMITH_AGENT_ID=mas-nlp
LANGSMITH_AGENT_ENVIRONMENT=local
```

Modele, limity, progi i założenia scenariuszy są w [`config.yaml`](config.yaml). To jedno źródło prawdy dla wszystkich strategii.

---

## Architektura

Czterech agentów LLM, deterministyczny kod i graf LangGraph. Agenci zajmują się tym, co wymaga rozumienia tekstu. Wszystko, co da się policzyć albo sprawdzić jednoznacznie, robi kod.

```mermaid
flowchart TB
    IN([ID działki]) --> SRC[Agent Źródeł]
    DB[(snapshot SQLite)] -.-> SRC
    DB -.-> IDX[parser § + BM25]
    SRC -->|PlanContext| EXT[Agent Ekstrakcji]
    IDX -.->|top-k §| EXT
    EXT -->|Constraint unverified| CRIT[Krytyk]
    CRIT -->|Constraint + status| REP[Agent Raportu]
    REP -.->|tool| CALC[[Kalkulator PUM]]
    REP --> OUT([Report JSON + MD])

    classDef llm fill:#e8f0fe,stroke:#4a6fd1,color:#1a2b5c
    classDef code fill:#eef7ee,stroke:#4a9a4a,color:#1d3d1d
    class SRC,EXT,CRIT,REP llm
    class CALC,IDX,DB code
```

<sub>Niebieskie węzły to agenci LLM, zielone to deterministyczny kod.</sub>

| Agent | Robi | Wejście | Wyjście |
|---|---|---|---|
| **Źródeł** | plan obowiązujący, zmiany, rozstrzygnięcia nadzorcze i wyroki, tereny pod działką z udziałami; zgłasza braki zamiast pustego wyniku | ID działki | `PlanContext` |
| **Ekstrakcji** | ustalenia ogólne i szczegółowe dla każdego symbolu, z cytatem i § | `PlanContext` + paragrafy z BM25 | `Constraint[]` |
| **Krytyk** | `verify_quote()`, potem LLM: pominięte wyjątki, konflikty, jednostki | `Constraint[]` + tekst uchwał | statusy, `Feedback[]` |
| **Raportu** | wywołuje kalkulator, składa kartę działki | zweryfikowane `Constraint[]` | `Report` |

### Stan grafu

Agenci nie rozmawiają ze sobą bezpośrednio. Każdy czyta wspólny `RunState` ([`state.py`](src/projekt_nlp/state.py)) i pisze tylko do swoich pól:

| Pole | Pisze | Reducer |
|---|---|---|
| `context` | Źródeł | nadpisanie |
| `extracted` | Ekstrakcji | **append**, dzięki czemu P i SL nie nadpisują sobie wyników |
| `reviewed`, `feedback`, `iteration` | Krytyk | nadpisanie |
| `steps` | każdy węzeł | **append** |
| `report` | Raportu | nadpisanie |

---

## Strategie orkiestracji

Wszystkie strategie mają ten sam model, kontrakt i `config.yaml`. S, P i SL współdzielą też agentów i prompty, a różnią się **tylko grafem**. Dzięki temu różnicę w wynikach można przypisać orkiestracji.

<table>
<tr><th>B: pojedynczy agent (baseline)</th><th>S: sekwencyjna (prompt chaining)</th></tr>
<tr><td>

```mermaid
flowchart TB
    IN([działka]) --> B[Agent B<br/>wszystkie narzędzia] --> OUT([Report])
```

</td><td>

```mermaid
flowchart TB
    SRC[Źródeł] --> EXT[Ekstrakcji] --> CRIT[Krytyk] --> REP[Raportu]
```

</td></tr>
<tr><th>P: równoległa (sectioning)</th><th>SL: sekwencyjna z pętlą (evaluator-optimizer, opcjonalna)</th></tr>
<tr><td>

```mermaid
flowchart TB
    SRC[Źródeł] --> G[Ekstr. ogólne] & D[Ekstr. szczegółowe]
    G & D --> CRIT[Krytyk: scala] --> REP[Raportu]
```

</td><td>

```mermaid
flowchart TB
    SRC[Źródeł] --> EXT[Ekstrakcji] --> CRIT[Krytyk]
    CRIT -.->|Feedback, iter < max| EXT
    CRIT -->|ok / limit| REP[Raportu]
```

</td></tr>
</table>

| | Wzorzec | Hipoteza | Status |
|---|---|---|---|
| **B** | punkt odniesienia | H1 | wymagana |
| **S** | prompt chaining | H1, H2 | wymagana |
| **P** | sectioning | H3 | wymagana |
| **SL** | evaluator-optimizer | – | opcjonalna |

---

## Krytyk

Krytyk działa w dwóch etapach. Najpierw sprawdza kod, a dopiero potem model, bo bez zewnętrznej informacji zwrotnej LLM słabo poprawia własne odpowiedzi (Huang i in., 2024).

```mermaid
flowchart TB
    C[Constraint unverified] --> Q{verify_quote}
    Q -->|cytatu brak| F1[Feedback]
    Q -->|cytat OK| L{LLM: wyjątki,<br/>konflikty, jednostki}
    L --> V([verified]) & I([inferred]) & X([conflicting])
    L -->|uwaga| F2[Feedback]
```

Próg dopasowania cytatu (`quote_match_min_ratio`, po normalizacji białych znaków) jest w `config.yaml`. Status `missing` oznacza, że plan nie ustala parametru. Taki parametr nigdy nie dostaje wartości z domysłu.

---

## Kontrakt danych

Pełna definicja jest w [`contract.py`](src/projekt_nlp/contract.py). Reguły pilnuje walidacja, a nie prompt:

- `None` (brak danych) to coś innego niż `0`, a `missing` nie ma wartości ani źródła,
- każde ograniczenie inne niż `missing` musi mieć `quote` i `section`,
- parametry liczbowe mają dokładnie jedną dozwoloną jednostkę (np. PBC zawsze w `%`),
- do `Report` nie może trafić ograniczenie ze statusem `unverified`.

Diagramy pokazują tylko kluczowe pola.

```mermaid
classDiagram
    direction TB
    class Report {
        open_issues
        disclaimer
    }
    class PlanContext {
        parcel_id
        zones, gaps
    }
    class Constraint {
        parameter, applies_to
        value, unit
        quote, section
        status
    }
    class PumScenario {
        name, pum_m2
        binding_constraint
    }
    class RunTrace {
        strategy, model
        prompt_version
    }
    class Feedback {
        issue_type, evidence
        target_agent
    }
    Report *-- PlanContext
    Report *-- Constraint
    Report *-- PumScenario
    Report *-- RunTrace
    RunTrace *-- StepTrace
    Feedback ..> Constraint
```

```mermaid
stateDiagram-v2
    direction TB
    [*] --> unverified: ekstrakcja
    [*] --> missing: brak w planie
    unverified --> unverified: Feedback (SL)
    unverified --> verified
    unverified --> inferred
    unverified --> conflicting
```

---

## Kalkulator chłonności

Kalkulator to deterministyczna funkcja w Pythonie, którą Agent Raportu wywołuje jako narzędzie. Liczy osobno każdą część działki leżącą na innym terenie i sumuje wyniki. Dla części o powierzchni $A$:

$$
A_z = A \cdot \min(w_z,\ 1 - PBC_{min}) \qquad
n = \min\left(\left\lfloor \tfrac{H_{max}}{h_k} \right\rfloor,\ n_{max}\right)
$$

$$
P_c = \min(A \cdot I_{max},\ A_z \cdot n) \qquad
PUM = P_c \cdot k_{PUM}
$$

| Scenariusz | $h_k$ [m] | $k_{PUM}$ |
|---|---|---|
| ostrożny | 3,2 | 0,70 |
| bazowy | 3,0 | 0,75 |
| optymistyczny | 2,8 | 0,80 |

Jeśli potrzebny parametr ma status `missing` albo `conflicting`, kalkulator nie zwraca liczby. Podaje wtedy `no_result_reason`, czyli informację, czego brakuje. Raport wskazuje też `binding_constraint`, czyli ograniczenie, które zadziałało pierwsze.

---

## Tracing i ewaluacja

```mermaid
flowchart TB
    G[graf LangGraph] -->|auto| LS[(LangSmith)]
    G -->|RunTrace| J[(runs/*.jsonl)]
    J & GOLD[(data/gold)] --> M[metryki] --> CSV[CSV + wykresy]
    LS -->|błędy| AQ[anotacja MAST]
```

- **LangSmith:** podgląd i debugowanie każdego węzła, wywołania modelu i narzędzia. Przebiegi mają tagi `strategy`, `model` i `prompt_version`. Endpoint to EU, agent `mas-nlp`, środowisko `local`.
- **`RunTrace` → JSONL:** źródło prawdy dla metryk i kosztów. Działa offline i trafia do ZIP-a (darmowy LangSmith trzyma dane tylko 14 dni).
- **Metryki:** ograniczenie jest trafione, gdy wartość, jednostka i paragraf zgadzają się z anotacją. Precyzję i recall liczymy osobno dla wszystkich ograniczeń i dla krytycznych (H1). Odsetek cytatów nieistniejących i niepotwierdzających wartości liczymy przed Krytykiem i po nim (H2). Powtarzalność to zgodność wyników w 3 powtórzeniach (H3).

---

## Struktura repo

```text
.
├── config.yaml                  # modele, limity, progi, scenariusze PUM
├── prompts/v1/                  # prompty agentów, wersja = prompt_version w config.yaml
├── src/projekt_nlp/
│   ├── contract.py              # kontrakt Pydantic (Constraint, Report, RunTrace, ...)
│   ├── state.py                 # RunState grafu LangGraph
│   ├── config.py                # typowany odczyt config.yaml
│   ├── llm.py                   # model, prompty, wywołania strukturalne z ponowieniem
│   ├── tracing.py               # LangSmith: run_config (tagi, metadane, run_id), flush
│   ├── run.py                   # `uv run mas <strategia> <działka>`
│   ├── agents/
│   │   ├── shared/              # Źródeł, Ekstrakcji, Krytyk, Raportu (wspólne dla S, P, SL)
│   │   ├── b/                   # strategia B: jeden agent z narzędziami
│   │   ├── s/ p/ sl/            # grafy strategii na wspólnych agentach
│   │   └── example/             # przewodnik po mechanizmach LangGraph
│   └── tools/                   # deterministyczne: snapshot, parser §, BM25, verify_quote, kalkulator
├── data/                        # snapshot SQLite, data/gold (poza gitem)
├── runs/                        # raporty i traces.jsonl (poza gitem)
└── tests/
```

---

## Plan prac i wycena czasowa

Stan na 04.12.2026. Terminy: wstępne wyniki 15.12, oddanie 12.01.

**M** = Mikołaj, **N** = Natalia. Godziny to szacunek przy pisaniu z pomocą AI.

Założenia:
- kod jeszcze nie ruszył,
- anotacja idzie przez preanotację mocnym modelem i ręczne zatwierdzanie (nie pełne ręczne czytanie),
- dane wejściowe to snapshot `mpzp_warszawa.sqlite`.

Format: `#. Task — kto · godziny · zależy od`

### Do 15.12: wstępne wyniki

- [x] **1.** Repo, uv, `config.yaml` — M · 1 h · –
- [x] **2.** Kontrakt Pydantic (`PlanContext`, `Constraint`, `Feedback`, `Report`, `RunTrace`) — M · 2 h · 1
- [x] **3.** Klucz API Anthropic (Claude): konto w Console, limit wydatków, `.env`, test wywołania — M · 0,5 h · 1
- [x] **4.** LangSmith: tracing grafów LangGraph, projekt na strategię, tagi/metadane przebiegu — M · 0,5 h · 1
- [x] **5.** `RunTrace` do JSONL — M · 1 h · 2
- [ ] **6.** Dobór 5–10 terenów — N · 1 h · –
- [ ] **7.** Pobranie PDF-ów wybranych planów — M · 0,5 h · 6 _(niepotrzebne: numery stron są w tekście snapshotu, parser je odczytuje)_
- [x] **8.** Parser uchwały: paragrafy z § i stroną — M · 4 h · 7
- [x] **9.** Indeks BM25 — M · 1 h · 8
- [x] **10.** Agent Źródeł — M · 2 h · 2
- [x] **11.** Agent Ekstrakcji + prompt — M · 4 h · 2, 9
- [x] **12.** `verify_quote()` + testy — N · 2 h · 2
- [x] **13.** Krytyk-LLM — M · 3 h · 2, 12
- [x] **14.** Agent Raportu — N · 2 h · 2
- [x] **15.** Kalkulator: opakowanie `compute_site_yield` + testy — M · 2 h · 2 _(własna implementacja wzorów z dok. 3.5; uzgodnić z GeoScan)_
- [x] **16.** Graf B — M · 2 h · 11, 15
- [x] **17.** Graf S — M · 2 h · 10–15
- [x] **18.** Graf P — M · 2 h · 17
- [ ] **19.** Wytyczne anotacji — N · 1 h · 2
- [ ] **20.** Preanotacja modelem + arkusz — M · 2 h · 6, 8
- [ ] **21.** Weryfikacja 5 terenów, oboje niezależnie — M + N · 1,5 + 1,5 h · 19, 20
- [ ] **22.** Zgodność anotatorów — N · 0,5 h · 21
- [ ] **23.** Skrypt metryk + CSV — N · 4 h · 2
- [ ] **24.** Wiersz „dane miasta bez LLM” — N · 1 h · 23
- [ ] **25.** Przebieg B, S, P + debugowanie — M · 3 h · 16–18
- [ ] **26.** Tabela wyników, przypadek wyłapany przez Krytyka — M + N · 1 + 1 h · 23, 25
- [ ] **27.** Dokumentacja wstępnych wyników — M + N · 1 + 3 h · 26

**Razem:** M 36 h, N 17 h

### Do 12.01: oddanie

- [x] **28.** Graf SL (opcjonalny) — M · 3 h
- [ ] **29.** Opcjonalnie V, S0, A — M · 3 h
- [ ] **30.** Rozszerzenie do 15–20 terenów (preanotacja + zatwierdzanie) — M + N · 2,5 + 2,5 h
- [ ] **31.** 3–5 terenów przeczytanych w całości jako kontrola pominięć — N · 3 h
- [ ] **32.** Poprawki promptów na zbiorze dev — M · 3 h
- [ ] **33.** Pełne przebiegi × 3 powtórzenia — M · 3 h
- [ ] **34.** Bootstrap, wykresy jakość vs koszt — N · 4 h
- [ ] **35.** LLM-as-a-judge, kalibracja na 10 raportach — N · 3 h
- [ ] **36.** Analiza błędów MAST — M + N · 2 + 3 h
- [ ] **37.** Tabela porównania z literaturą — N · 3 h
- [ ] **38.** Wnioski, weryfikacja H1–H3 — M + N · 1 + 2 h
- [ ] **39.** README, `make run`, `make eval` — M · 2 h
- [ ] **40.** Dokumentacja końcowa — M + N · 2 + 4 h
- [ ] **41.** Prezentacja + ZIP — M + N · 2 + 2 h

**Razem:** M 23,5 h, N 26,5 h

**Łącznie:** Mikołaj ok. 59,5 h, Natalia ok. 44 h.

### Uwagi

- **Wyrównanie do 15.12:** Krytyk-LLM (#13, 3 h) i indeks BM25 (#9, 1 h) można przenieść do Natalii. Wtedy wychodzi M 32, N 21.
- **Ścieżka krytyczna:** #2 kontrakt → #8 parser → #11 Ekstraktor → #17 graf S. To 12 h pracy, zanim cokolwiek da się uruchomić od początku do końca. Przy 3 h dziennie pierwszy pełny przebieg wypada ok. 8–9.12.
- **Największe ryzyko to parser (#8).** Uchwały mają różną strukturę, a numery stron wymagają PDF-ów, których nie ma w snapshocie. Plan awaryjny: na 15.12 cytaty z samym numerem §, bez strony.
- **Plan B na 15.12:** oddać B i S, a P (#18) dokończyć po terminie.
- **Od razu równolegle mogą iść:** #6, #19, #23 (Natalia), bo zależą tylko od kontraktu i snapshotu.
- **Model do preanotacji (#20) musi być inny i mocniejszy niż model w eksperymencie**, inaczej system jest oceniany własnymi odpowiedziami.
- **Zdanie w dokumentacji (1.5)** „opisanych ręcznie przez członków zespołu” trzeba zmienić na „zweryfikowanych ręcznie”, skoro anotacja jest wspomagana modelem.
- **LangSmith (#4) nie zastępuje `RunTrace` (#5).** LangSmith służy do podglądu i debugowania, a JSONL jest źródłem prawdy dla metryk i kosztów, bo musi być w ZIP-ie i działać offline.
