# SignalWatch Technical Implementation Plan

**Status:** Developer handoff  
**Project root:** `D:\SignalWatch`  
**Primary package:** `stock_signal_scanner`  
**Target:** Evolve the existing scanner into an explainable event-intelligence platform  
**Implementation approach:** Incremental; keep the scanner operational after every milestone

---

## 1. Instructions for the implementing agent

Read the existing code and these files before making changes:

1. `README.md`
2. `docs/ARCHITECTURE.md`
3. `docs/ENHANCEMENTS.html`
4. `docs/LEVELFIELDS_BUILD_PLAN.html`
5. `stock_signal_scanner/main.py`
6. `stock_signal_scanner/config.py`
7. `stock_signal_scanner/storage/database.py`
8. Everything under `stock_signal_scanner/analysis/`
9. Everything under `stock_signal_scanner/collectors/`
10. Existing tests under `tests/`

Implementation rules:

- Preserve existing behavior unless a milestone explicitly replaces it.
- Keep `signalwatch run-once`, `signalwatch scheduler`, and `signalwatch accuracy-review` working until replacements are available.
- Do not perform live network calls in automated tests.
- Do not commit `.env`, API keys, databases, logs, generated reports, caches, or `.venv`.
- Do not scrape paid websites. Only integrate documented APIs and permitted first-party public sources.
- Treat all external input as untrusted. Validate every payload and tolerate missing fields.
- Store timestamps as timezone-aware UTC values. Convert to `America/Chicago` only for display.
- Never use an LLM result directly in financial calculations.
- Every score and event must remain explainable from stored evidence.
- Run the full test suite after every milestone.
- Make small commits organized by milestone if Git has been initialized.

Do not start with the web UI. Complete the event data model, evidence pipeline, market-data completeness, and outcome engine first.

---

## 2. MVP boundary

The first commercial-quality technical MVP must support:

- US-listed equities only.
- Six event types:
  - `earnings_beat`
  - `earnings_miss`
  - `guidance_raised`
  - `guidance_cut`
  - `buyback_announced`
  - `dividend_changed`
- SEC filings and official company releases as authoritative evidence.
- Existing licensed/configured news sources as secondary evidence.
- Evidence-aware company/ticker resolution.
- Story clustering so syndicated articles do not count as independent evidence.
- Complete price/volume snapshots through field-level provider merging.
- Forward returns for close, 1, 2, 5, 10, and 20 trading-day horizons.
- SPY-relative results.
- Event confidence, historical setup score, and market confirmation score.
- A read-only JSON API and internal web dashboard.
- Email and Telegram alerts after the core engine is stable.

Explicitly out of scope for the first MVP:

- Brokerage integration or automatic trading.
- Personalized investment recommendations.
- Options trade recommendations.
- SMS/mobile applications.
- International securities.
- Unconfirmed rumors.
- Fully autonomous LLM decisions.
- More than the six initial event types.
- Tick-level backtesting.

---

## 3. Current system constraints to correct

### 3.1 Market data stops at the first partial provider

`MarketDataCollector.fetch()` currently returns the first non-null provider result. Finnhub usually supplies price and market capitalization but not current or average volume. As a result, stored `relative_volume` and `avg_volume` values are null.

Required correction: providers return partial snapshots and a merger resolves each field independently.

### 3.2 Theme mapping produces unsupported ticker associations

`THEME_TO_TICKERS` expands one broad theme into several companies even when those companies are absent from the article.

Required correction: direct evidence and inferred related companies must be separate. Only direct associations can generate MVP events.

### 3.3 Accuracy is not a forward-return measurement

The current review compares the direction of daily percentage change at signal time with the direction at close.

Required correction: calculate returns from the first eligible post-event reference price to defined future horizons.

### 3.4 Run identifiers have incorrect timezone semantics

Current IDs use local Central time but end in `Z`, which implies UTC.

Required correction: generate UTC identifiers, for example `20260812T131700123456Z`, or use UUIDs plus stored timestamps.

### 3.5 Persistence has no explicit migration framework

The current database creates tables and conditionally adds columns.

Required correction: introduce ordered, repeatable schema migrations before adding event tables.

---

## 4. Target package layout

Evolve the package toward this structure. Existing modules may remain during migration.

```text
stock_signal_scanner/
├── main.py
├── config.py
├── cli.py
├── application/
│   ├── scan_service.py
│   ├── event_service.py
│   ├── outcome_service.py
│   ├── ranking_service.py
│   └── alert_service.py
├── domain/
│   ├── documents.py
│   ├── companies.py
│   ├── events.py
│   ├── market_data.py
│   ├── outcomes.py
│   └── rankings.py
├── collectors/
│   ├── base.py
│   ├── sec_edgar.py
│   ├── company_releases.py
│   ├── marketstack.py
│   ├── market_data.py
│   ├── multi_source.py
│   └── existing collectors...
├── analysis/
│   ├── document_normalizer.py
│   ├── story_clusterer.py
│   ├── entity_resolver.py
│   ├── event_detector.py
│   ├── event_validators.py
│   ├── market_enricher.py
│   ├── outcome_calculator.py
│   ├── scenario_engine.py
│   └── ranking.py
├── event_definitions/
│   ├── base.py
│   ├── earnings.py
│   ├── guidance.py
│   ├── buyback.py
│   └── dividend.py
├── storage/
│   ├── database.py
│   ├── repositories.py
│   ├── migrations.py
│   └── sql/
├── api/
│   ├── app.py
│   ├── dependencies.py
│   ├── schemas.py
│   └── routes/
├── alerts/
│   ├── base.py
│   ├── email.py
│   └── telegram.py
└── notifiers/
    └── existing HTML reporters...
```

Do not create empty architecture-only files. Add modules only when the milestone needs them.

---

## 5. Core domain contracts

Use immutable dataclasses for domain objects unless API validation requires Pydantic. Do not pass untyped nested dictionaries between pipeline stages.

### 5.1 Raw document

```python
@dataclass(frozen=True)
class RawDocument:
    provider: str
    provider_document_id: str | None
    source_name: str
    source_type: str  # filing, company_release, news, regulator
    title: str
    url: str
    published_at: datetime
    retrieved_at: datetime
    body_text: str
    summary: str
    supplied_tickers: tuple[str, ...] = ()
    supplied_ciks: tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)
```

Validation requirements:

- `published_at` and `retrieved_at` must be timezone-aware.
- `provider` and `source_name` cannot be blank.
- At least one of title, body, or summary must contain text.
- Normalize URLs before persistence.
- Compute a stable content hash after whitespace normalization.

### 5.2 Security identity

```python
@dataclass(frozen=True)
class SecurityIdentity:
    security_id: int
    company_id: int
    ticker: str
    exchange: str | None
    cik: str | None
    company_name: str
    aliases: tuple[str, ...]
    active_from: date | None
    active_to: date | None
```

Ticker mappings must be point-in-time capable. Do not assume a ticker permanently identifies one company.

### 5.3 Entity association

```python
class AssociationMethod(StrEnum):
    FILING_CIK = "filing_cik"
    OFFICIAL_RELEASE = "official_release"
    DIRECT_TICKER = "direct_ticker"
    EXACT_COMPANY_NAME = "exact_company_name"
    PROVIDER_TAG = "provider_tag"
    RELATED_THEME = "related_theme"

@dataclass(frozen=True)
class EntityAssociation:
    document_id: int
    security_id: int
    method: AssociationMethod
    confidence: float
    evidence_text: str
    is_direct: bool
```

Rules:

- Confidence must be between 0 and 1.
- `RELATED_THEME` must set `is_direct=False`.
- MVP event detection only uses direct associations.

### 5.4 Event candidate and verified event

```python
@dataclass(frozen=True)
class EventCandidate:
    event_type: str
    security_id: int
    occurred_at: datetime
    detected_at: datetime
    direction: str  # bullish, bearish, uncertain
    extracted_facts: Mapping[str, object]
    evidence_document_ids: tuple[int, ...]
    detector_name: str
    detector_version: str
    extraction_confidence: float

@dataclass(frozen=True)
class VerifiedEvent:
    event_id: int | None
    event_type: str
    security_id: int
    occurred_at: datetime
    first_seen_at: datetime
    confirmed_at: datetime | None
    direction: str
    status: str  # candidate, verified, rejected, superseded
    confidence: float
    facts: Mapping[str, object]
    evidence_document_ids: tuple[int, ...]
    independent_source_count: int
    version: int
```

### 5.5 Market data

```python
@dataclass(frozen=True)
class FieldValue[T]:
    value: T | None
    provider: str | None
    observed_at: datetime | None
    quality: str  # verified, normal, stale, missing, invalid

@dataclass(frozen=True)
class MarketSnapshot:
    ticker: str
    company_name: FieldValue[str]
    price: FieldValue[float]
    previous_close: FieldValue[float]
    daily_change_pct: FieldValue[float]
    volume: FieldValue[int]
    avg_volume_20d: FieldValue[int]
    market_cap: FieldValue[int]
    session: str  # premarket, regular, afterhours, closed, unknown

    @property
    def relative_volume(self) -> float | None:
        if self.volume.value is None or not self.avg_volume_20d.value:
            return None
        return self.volume.value / self.avg_volume_20d.value
```

If the project must remain compatible with Python 3.11, use `Generic`/`TypeVar` instead of Python 3.12 generic class syntax.

### 5.6 Event outcome

```python
@dataclass(frozen=True)
class EventOutcome:
    event_id: int
    horizon: str
    reference_time: datetime
    reference_price: float
    outcome_time: datetime
    outcome_price: float
    raw_return_pct: float
    spy_return_pct: float | None
    excess_return_pct: float | None
    maximum_favorable_excursion_pct: float | None
    maximum_adverse_excursion_pct: float | None
    data_quality: str
```

---

## 6. Configuration additions

Extend `Settings` with safe defaults:

```text
MARKETSTACK_API_KEY=
MARKETSTACK_ENABLED=false
MARKET_DATA_PROVIDERS=finnhub,marketstack,alpha_vantage,yfinance
MARKET_HISTORY_LOOKBACK_DAYS=35
AVERAGE_VOLUME_SESSIONS=20
MARKET_DATA_MAX_AGE_SECONDS=900

SEC_ENABLED=true
SEC_USER_AGENT=SignalWatch contact@example.com
SEC_POLL_SECONDS=1.0

EVENT_ENGINE_ENABLED=false
EVENT_TYPES=earnings_beat,earnings_miss,guidance_raised,guidance_cut,buyback_announced,dividend_changed
MIN_EVENT_CONFIDENCE=0.75
MIN_DIRECT_ENTITY_CONFIDENCE=0.80
MIN_SCENARIO_SAMPLE_SIZE=10

API_ENABLED=false
API_HOST=127.0.0.1
API_PORT=8000

TELEGRAM_ENABLED=false
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
EMAIL_ENABLED=false
```

Requirements:

- Validate ranges at application startup.
- Never log secret values.
- Fail with an actionable message when a specifically enabled provider lacks required configuration.
- Keep new functionality disabled until its milestone passes acceptance tests.

---

## 7. Persistence and migrations

### 7.1 Migration mechanism

For the current SQLite application, add an ordered migration runner using `PRAGMA user_version` or a `schema_migrations` table. Each migration must be:

- Ordered.
- Idempotent when practical.
- Transactional.
- Covered by upgrade tests from a copy of the current schema.

Do not delete or rewrite existing signal history.

### 7.2 New tables

Implement at least these tables.

#### `companies`

```sql
CREATE TABLE companies (
    id INTEGER PRIMARY KEY,
    cik TEXT UNIQUE,
    legal_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    sector TEXT,
    industry TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

#### `securities`

```sql
CREATE TABLE securities (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    ticker TEXT NOT NULL,
    exchange TEXT,
    active_from TEXT,
    active_to TEXT,
    is_primary INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE(ticker, exchange, active_from)
);
```

#### `company_aliases`

```sql
CREATE TABLE company_aliases (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    alias TEXT NOT NULL,
    normalized_alias TEXT NOT NULL,
    UNIQUE(company_id, normalized_alias)
);
```

#### `raw_documents`

```sql
CREATE TABLE raw_documents (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    provider_document_id TEXT,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    body_text TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(provider, provider_document_id),
    UNIQUE(content_hash)
);
```

For providers without an ID, allow a null provider ID and rely on the content hash. SQLite allows multiple nulls in a unique column pair.

#### `document_entities`

```sql
CREATE TABLE document_entities (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES raw_documents(id),
    security_id INTEGER NOT NULL REFERENCES securities(id),
    association_method TEXT NOT NULL,
    confidence REAL NOT NULL,
    evidence_text TEXT NOT NULL DEFAULT '',
    is_direct INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(document_id, security_id, association_method)
);
```

#### `story_clusters` and `cluster_documents`

```sql
CREATE TABLE story_clusters (
    id INTEGER PRIMARY KEY,
    canonical_title TEXT NOT NULL,
    cluster_key TEXT NOT NULL UNIQUE,
    earliest_published_at TEXT NOT NULL,
    latest_published_at TEXT NOT NULL,
    primary_document_id INTEGER REFERENCES raw_documents(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE cluster_documents (
    cluster_id INTEGER NOT NULL REFERENCES story_clusters(id),
    document_id INTEGER NOT NULL REFERENCES raw_documents(id),
    relationship TEXT NOT NULL,
    similarity REAL NOT NULL,
    PRIMARY KEY(cluster_id, document_id)
);
```

`relationship` values: `primary`, `independent_confirmation`, `syndicated`, `duplicate`, `related`.

#### `event_instances`, `event_facts`, and `event_evidence`

```sql
CREATE TABLE event_instances (
    id INTEGER PRIMARY KEY,
    event_key TEXT NOT NULL,
    event_type TEXT NOT NULL,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    occurred_at TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    confirmed_at TEXT,
    direction TEXT NOT NULL,
    status TEXT NOT NULL,
    confidence REAL NOT NULL,
    detector_name TEXT NOT NULL,
    detector_version TEXT NOT NULL,
    independent_source_count INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    supersedes_event_id INTEGER REFERENCES event_instances(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(event_key, version)
);

CREATE TABLE event_facts (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES event_instances(id),
    fact_name TEXT NOT NULL,
    value_json TEXT NOT NULL,
    unit TEXT,
    confidence REAL NOT NULL,
    source_document_id INTEGER REFERENCES raw_documents(id),
    UNIQUE(event_id, fact_name)
);

CREATE TABLE event_evidence (
    event_id INTEGER NOT NULL REFERENCES event_instances(id),
    document_id INTEGER NOT NULL REFERENCES raw_documents(id),
    evidence_role TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(event_id, document_id)
);
```

#### `market_bars`, `market_snapshots`, and `event_outcomes`

```sql
CREATE TABLE market_bars (
    id INTEGER PRIMARY KEY,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    provider TEXT NOT NULL,
    interval TEXT NOT NULL,
    bar_time TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume INTEGER,
    adjusted_close REAL,
    created_at TEXT NOT NULL,
    UNIQUE(security_id, provider, interval, bar_time)
);

CREATE TABLE market_snapshots (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    security_id INTEGER NOT NULL REFERENCES securities(id),
    observed_at TEXT NOT NULL,
    session TEXT NOT NULL,
    price REAL,
    previous_close REAL,
    daily_change_pct REAL,
    volume INTEGER,
    avg_volume_20d INTEGER,
    relative_volume REAL,
    market_cap INTEGER,
    field_sources_json TEXT NOT NULL,
    quality_json TEXT NOT NULL,
    UNIQUE(run_id, security_id)
);

CREATE TABLE event_outcomes (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES event_instances(id),
    horizon TEXT NOT NULL,
    reference_time TEXT NOT NULL,
    reference_price REAL NOT NULL,
    outcome_time TEXT NOT NULL,
    outcome_price REAL NOT NULL,
    raw_return_pct REAL NOT NULL,
    spy_return_pct REAL,
    excess_return_pct REAL,
    maximum_favorable_excursion_pct REAL,
    maximum_adverse_excursion_pct REAL,
    data_quality TEXT NOT NULL,
    calculated_at TEXT NOT NULL,
    UNIQUE(event_id, horizon)
);
```

#### `scenario_statistics`

```sql
CREATE TABLE scenario_statistics (
    id INTEGER PRIMARY KEY,
    scenario_key TEXT NOT NULL,
    event_type TEXT NOT NULL,
    horizon TEXT NOT NULL,
    filters_json TEXT NOT NULL,
    sample_size INTEGER NOT NULL,
    win_rate REAL,
    average_return_pct REAL,
    median_return_pct REAL,
    average_excess_return_pct REAL,
    p25_return_pct REAL,
    p75_return_pct REAL,
    worst_return_pct REAL,
    best_return_pct REAL,
    confidence_level TEXT NOT NULL,
    calculated_at TEXT NOT NULL,
    UNIQUE(scenario_key, horizon)
);
```

### 7.3 Indexes

Add indexes for:

- `raw_documents(published_at)`
- `raw_documents(source_type, published_at)`
- `securities(ticker, active_from, active_to)`
- `document_entities(security_id, confidence)`
- `event_instances(event_type, occurred_at)`
- `event_instances(security_id, occurred_at)`
- `event_instances(status, first_seen_at)`
- `market_bars(security_id, interval, bar_time)`
- `event_outcomes(event_id, horizon)`

---

## 8. Milestone A — Repository and quality foundation

### Tasks

1. Add `.gitignore` covering:
   - `.env`
   - `.venv/`
   - `__pycache__/`
   - `.pytest_cache/`
   - `*.pyc`
   - `*.db`, `*.db-shm`, `*.db-wal`
   - `logs/`
   - generated HTML reports
   - coverage and type-check caches
2. Add `.env.example` containing names and safe placeholder values only.
3. Reconcile Python version between README and `pyproject.toml`. Prefer Python 3.12 if the deployed environment supports it; otherwise write 3.11-compatible typing.
4. Add development dependencies:
   - `pytest`
   - `pytest-cov`
   - `respx` for `httpx` mocking
   - `ruff`
   - `mypy` or `pyright`
5. Configure linting and type checking in `pyproject.toml`.
6. Add a CI workflow once Git hosting is selected.
7. Add a clock/ID utility:

```python
def utc_now() -> datetime: ...
def new_run_id(now: datetime | None = None) -> str: ...
```

8. Replace direct timestamp construction in new code with the clock utility.
9. Add the schema migration runner and a migration test.

### Tests

- Secrets and generated files match `.gitignore` patterns.
- Settings parse valid/invalid values correctly.
- `new_run_id()` is UTC, sortable, and collision-resistant.
- Current database upgrades without losing articles, signals, or watchlists.
- A fresh database applies every migration successfully.

### Acceptance

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy stock_signal_scanner
```

All commands must pass, or documented narrow exclusions must exist with follow-up issues.

---

## 9. Milestone B — Complete market data

### 9.1 Define provider interface

Create `collectors/base.py`:

```python
class MarketDataProvider(Protocol):
    name: str

    def fetch_snapshot(self, ticker: str) -> PartialMarketSnapshot: ...
    def fetch_daily_bars(
        self, ticker: str, start: date, end: date
    ) -> list[MarketBar]: ...
```

`PartialMarketSnapshot` must allow every field to be missing and must include observation timestamps.

### 9.2 Implement field merger

Create a deterministic precedence policy:

```text
company_name       Finnhub profile → licensed provider → yfinance development fallback
price              Finnhub → Marketstack → Alpha Vantage → yfinance
previous_close     Finnhub → Marketstack → Alpha Vantage → yfinance
volume             Marketstack → Alpha Vantage → yfinance
avg_volume_20d     calculated from daily bars → yfinance reported average
market_cap         Finnhub profile → licensed provider → yfinance
```

The provider order must be configurable. The merger must:

- Preserve valid higher-priority fields.
- Skip invalid values.
- Mark stale fields.
- Derive daily change only when price and previous close are valid.
- Record a provider for every non-null resolved field.
- Continue querying only while required fields are missing.
- Avoid unnecessary API calls when a complete snapshot already exists.

### 9.3 Average volume

- Fetch at least 35 calendar days to obtain 20 completed trading sessions.
- Exclude the current incomplete session.
- Exclude bars with null or non-positive volume.
- Require at least 10 valid sessions; mark quality as degraded below 20.
- Use the most recent 20 valid completed sessions.
- Store the bars used so the value is reproducible.

### 9.4 Marketstack adapter

Add `collectors/marketstack.py` behind `MARKETSTACK_ENABLED`.

Requirements:

- Use the official documented API only.
- Map provider payloads into domain objects.
- Handle rate limits, timeouts, malformed JSON, empty data, unknown tickers, splits, and non-trading days.
- Never include the API key in logs or exception messages.
- Confirm exact endpoints and licensing before production use; do not hard-code assumptions from marketing pages.

### 9.5 Existing provider refactor

Refactor Finnhub, Alpha Vantage, Twelve Data, and yfinance methods into provider adapters. Remove the hard-coded Twelve Data `demo` credential from production fallback behavior.

### Tests

- Finnhub supplies price and cap; Marketstack supplies volume; merged snapshot contains both.
- Lower-priority data does not overwrite valid higher-priority data.
- Invalid zero/negative price or volume is rejected.
- Stale fields are labeled.
- Average volume uses completed sessions only.
- Relative volume handles missing/zero denominators.
- Rate-limit and timeout failures degrade gracefully.
- `fetch_many()` returns other tickers when one fails.
- No live HTTP requests occur in tests.

### Acceptance

- At least 95% of a configured test universe of liquid US tickers returns price, previous close, current volume, and a 20-day average volume during a controlled live validation.
- Every non-null field has provider and observation-time metadata.
- Existing scoring tests continue to pass.

---

## 10. Milestone C — Company/security master and SEC ingestion

### 10.1 Company/security master

Implement repositories for companies, securities, and aliases.

Seed/update from authoritative mapping data:

- SEC ticker-to-CIK data.
- Provider security reference data where licensed.
- Explicit project overrides for known ambiguity cases.

Normalization:

- Uppercase ticker symbols.
- Zero-pad CIK to 10 digits for comparison/storage.
- Normalize company suffixes only for matching, not display.
- Preserve ticker history and active date ranges.

### 10.2 SEC collector

Add `collectors/sec_edgar.py`.

Requirements:

- Send the configured descriptive SEC user agent.
- Respect SEC rate guidance and implement throttling.
- Cache submissions to avoid repeated downloads.
- Begin with relevant 8-K items and earnings exhibits.
- Store filing accession number as `provider_document_id`.
- Store filing URL, filing timestamp, form type, item numbers, exhibit metadata, CIK and supplied ticker mappings.
- Retain permitted filing text needed for evidence and event extraction.

Target 8-K items initially:

- Item 2.02 — Results of Operations and Financial Condition
- Item 5.02 — Departure/Election of Directors or Principal Officers
- Item 7.01 — Regulation FD Disclosure
- Item 8.01 — Other Events
- Item 9.01 — Financial Statements and Exhibits

The initial six-event MVP mainly consumes Item 2.02, 7.01, 8.01, and related exhibits.

### 10.3 Document adapter compatibility

Existing `Article` inputs should be adapted into `RawDocument` so old collectors can coexist during migration.

### Tests

- CIK normalization and ticker mapping.
- Ticker change history.
- Ambiguous company aliases do not auto-resolve incorrectly.
- SEC submissions parse from saved fixtures.
- Rate limiting is enforced with a fake clock.
- Duplicate accession numbers are idempotent.
- Existing articles adapt into raw documents without losing source information.

### Acceptance

- Given a list of known CIKs and saved filing fixtures, the collector stores documents and direct company associations deterministically.
- Re-running ingestion creates no duplicates.

---

## 11. Milestone D — Story clustering and entity resolution

### 11.1 Story clustering algorithm

Implement in stages:

1. Exact content-hash match → `duplicate`.
2. Normalized URL match → `duplicate`.
3. Known syndicated canonical/source URL → `syndicated`.
4. Same direct security + close publication time + high title/fact similarity → same cluster.
5. Semantic similarity may be added later, behind a feature flag.

Initial deterministic cluster window: 48 hours. Make it configurable by source/event category later.

Cluster similarity should combine:

```text
normalized title token overlap
direct security overlap
publication-time distance
detected numeric fact overlap
source/canonical relationship
```

Do not use title similarity alone for short generic headlines.

### 11.2 Entity resolver

Resolution order:

1. Filing CIK.
2. Official release domain/company ownership.
3. Provider-supplied ticker validated against security master.
4. Explicit cashtag/ticker mention.
5. Exact or strongly bounded company alias.
6. Provider entity tag validated against text.
7. Theme relationship recorded separately as indirect.

Store the method, confidence, evidence text, and direct/indirect flag.

Remove broad theme-to-ticker expansion from the event path. The legacy watchlist may keep it temporarily behind `LEGACY_THEME_MAPPING_ENABLED` until event ranking replaces it.

### Tests

- Five syndicated copies count as one origin.
- One official release plus one independent report counts as two independent sources.
- Two different events for the same company on the same day remain separate when facts differ.
- `CAT` as ordinary text does not resolve to Caterpillar.
- Explicit `$CAT` resolves when security master contains it.
- A theme-only association cannot create a verified event.
- Company aliases respect word boundaries and ambiguity rules.

### Acceptance

- On a labeled fixture set, report document-clustering precision/recall and entity-resolution precision.
- MVP direct entity resolution must achieve at least 95% precision on the reviewed fixture set.

---

## 12. Milestone E — Event detection and verification

### 12.1 Event definition interface

```python
class EventDefinition(Protocol):
    event_type: str
    version: str

    def detect(
        self,
        cluster: StoryCluster,
        associations: Sequence[EntityAssociation],
    ) -> list[EventCandidate]: ...

    def validate(self, candidate: EventCandidate) -> ValidationResult: ...
    def build_event_key(self, candidate: EventCandidate) -> str: ...
```

### 12.2 Deterministic-first detectors

Implement patterns and structured parsing before using an LLM.

#### Earnings beat/miss

Required:

- Security.
- Fiscal period.
- At least one reported metric.
- Comparison baseline when labeling beat/miss.

If consensus data is not licensed, do not infer “beat” or “miss” from unsupported headlines. Store a neutral `earnings_reported` candidate internally or rely on explicit authoritative wording until licensed estimates are available.

#### Guidance raised/cut

Required:

- Metric and fiscal period.
- Previous guidance range/value.
- New guidance range/value.
- Comparable units/currency.

Reject when only “strong outlook” or similarly vague wording exists.

#### Buyback

Required:

- Explicit authorization/expansion.
- Amount or share count where available.
- Announcement date.

Extract whether the program is new, increased, extended, completed, or canceled.

#### Dividend changed

Required:

- Previous and new amount when classifying increase/cut.
- Frequency.
- Declaration date.

Do not classify a routine unchanged dividend as a meaningful change.

### 12.3 LLM-assisted extraction

Only after deterministic extraction is working:

- Send evidence text, not arbitrary web content.
- Require JSON matching an event-specific schema.
- Include “unknown” rather than forcing a value.
- Validate every numeric value against supporting evidence.
- Store model, prompt version, response and validation errors.
- Never allow the LLM to create a ticker absent from entity-resolution candidates.

### 12.4 Confidence calculation

Initial transparent formula:

```text
primary source quality       0–30 points
direct entity confidence    0–20
required fact completeness  0–20
independent confirmation    0–15
cross-source agreement      0–10
timestamp confidence        0–5
total                       0–100
```

Apply penalties for:

- Contradictory sources.
- Missing required facts.
- Only indirect associations.
- Stale documents.
- Unconfirmed/ambiguous language.

Verification thresholds:

```text
90–100  high-confidence verified
75–89   verified
60–74   review/candidate only
<60     rejected or retained without alert
```

### Tests

- Positive and negative fixtures for every detector.
- Numeric range extraction and unit normalization.
- Missing baseline prevents unsupported beat/raise classification.
- Contradictions lower confidence.
- Event key is stable and prevents duplicates.
- New facts create a new event version rather than overwriting history.
- LLM malformed output is rejected without breaking the scan.

### Acceptance

- At least 100 labeled examples per initial event family if practical; otherwise no fewer than 30 with a plan to expand.
- At least 90% precision for verified events in every launched event family.
- Event recall is measured but precision takes priority for MVP alerts.

---

## 13. Milestone F — Forward outcomes and scenario statistics

### 13.1 Trading calendar

Add an exchange-calendar dependency or a tested US-market calendar abstraction. Handle:

- Weekends.
- Exchange holidays.
- Early closes.
- Daylight-saving changes.
- Pre-market and after-hours events.

### 13.2 Reference-price rules

```text
event before regular open → same-day official/opening eligible bar
event during regular hours → first complete bar after event timestamp
event after regular close  → next trading session open
unknown precise time       → next session open; quality=degraded
```

Daily-only MVP fallback:

- Use next-session open as the reference for all events whose precise tradable time cannot be proven.
- Clearly label daily-only statistics.

### 13.3 Horizon calculation

Calculate outcomes for:

- `close`
- `1d`
- `2d`
- `5d`
- `10d`
- `20d`

Definitions must be centralized and documented. Use trading sessions, not calendar days.

Return formula:

```python
raw_return_pct = (outcome_price / reference_price - 1.0) * 100.0
excess_return_pct = raw_return_pct - spy_return_pct
```

Use unrounded numbers in storage. Round only for display.

### 13.4 Scenario cohorts

Start with these dimensions:

- Event type.
- Direction.
- Horizon.
- Market-cap band: `<300M`, `300M–2B`, `2B–10B`, `>10B`.
- Sector when sample size permits.
- Event-confidence band.

Do not add additional dimensions until sample sizes support them.

### 13.5 Statistics

Compute:

- Count.
- Directional win rate.
- Mean and median returns.
- 25th and 75th percentiles.
- Best and worst return.
- Mean SPY-relative return.
- Confidence label based on sample size.

Do not use cumulative sums of percentage returns as portfolio performance. If a portfolio simulation is later added, define capital allocation, overlapping positions, transaction costs, and compounding explicitly.

### Tests

- Pre-market, regular, after-hours, holiday, and early-close references.
- No use of prices published before they were available.
- Correct trading-day horizons.
- Benchmark return uses the same timestamps/horizons.
- Missing outcome bars leave the job pending or mark unavailable; they do not become zero.
- Outcome calculation is idempotent.
- Percentiles and win rates match hand-calculated fixtures.
- Scenario filters use only facts known at event time.

### Acceptance

- A manually audited set of at least 20 events matches spreadsheet calculations within floating-point tolerance.
- No known look-ahead bias.
- Every displayed statistic includes sample size, horizon, date coverage, and confidence label.

---

## 14. Milestone G — Ranking

Create separate models.

### Event confidence

Use the verified event confidence from Milestone E.

### Historical setup score

Suggested initial components:

```text
sample adequacy              0–20
median excess return         0–25
directional win rate         0–20
outcome consistency          0–15
adverse excursion penalty  -20–0
current/cohort similarity    0–20
```

Cap to 0–100. Document every transformation and threshold.

### Market confirmation score

Suggested initial components:

```text
price reaction                0–25
relative volume               0–25
SPY-relative reaction         0–20
sector-relative reaction      0–15
liquidity/data quality        0–15
already-priced-in penalty   -20–0
```

### Overall research rank

Initial formula:

```python
overall = (
    event_confidence * 0.45
    + historical_setup * 0.30
    + market_confirmation * 0.25
)
```

This formula is a starting hypothesis, not an optimized model. Version it and test calibration before changing weights.

Persist ranking version, component values, overall score, and missing-data flags.

### Tests

- Score bounds.
- Determinism.
- Missing data does not silently become zero evidence.
- Higher evidence confidence improves rank while other values remain equal.
- Severe adverse outcomes reduce historical score.
- Every reason string matches the stored components.

---

## 15. Milestone H — Application orchestration and CLI

Refactor orchestration into services without breaking the old CLI.

```python
def run_event_scan() -> ScanResult:
    documents = ingest_documents()
    clusters = cluster_documents(documents)
    associations = resolve_entities(clusters)
    candidates = detect_events(clusters, associations)
    events = verify_and_persist_events(candidates)
    snapshots = enrich_events(events)
    scenarios = load_scenario_context(events)
    rankings = rank_events(events, snapshots, scenarios)
    deliveries = dispatch_eligible_alerts(rankings)
    return ScanResult(...)
```

Add CLI commands:

```text
signalwatch event-scan
signalwatch ingest-sec --since YYYY-MM-DD
signalwatch backfill-bars --ticker AAPL --start YYYY-MM-DD --end YYYY-MM-DD
signalwatch calculate-outcomes --as-of YYYY-MM-DD
signalwatch rebuild-scenarios
signalwatch serve-api
```

Every command must:

- Return a non-zero exit status on unrecoverable failure.
- Log a run ID.
- Print a concise completion summary.
- Be safe to rerun.

Keep `run-once` as the legacy watchlist command until the event dashboard replaces it.

---

## 16. Milestone I — Read-only API

Add FastAPI only after the core data pipeline is stable.

### Endpoints

```text
GET /health
GET /api/v1/events
GET /api/v1/events/{event_id}
GET /api/v1/scenarios
GET /api/v1/scenarios/{scenario_key}
GET /api/v1/securities/{ticker}
GET /api/v1/rankings/latest
GET /api/v1/provider-health
```

### `GET /api/v1/events` filters

- `event_type`
- `direction`
- `ticker`
- `sector`
- `min_confidence`
- `min_rank`
- `published_after`
- `published_before`
- Pagination cursor

### Event response shape

```json
{
  "id": 123,
  "ticker": "NVDA",
  "company_name": "NVIDIA Corporation",
  "event_type": "guidance_raised",
  "direction": "bullish",
  "occurred_at": "2026-08-12T12:15:00Z",
  "first_seen_at": "2026-08-12T12:16:04Z",
  "event_confidence": 92.0,
  "historical_setup_score": 72.0,
  "market_confirmation_score": 61.0,
  "overall_rank": 78.0,
  "facts": {},
  "evidence": [],
  "market_snapshot": {},
  "scenario_summary": {},
  "data_quality": []
}
```

Requirements:

- Version API paths.
- Use response schemas.
- Paginate collections.
- Prevent raw secret/provider payload exposure.
- Escape/sanitize evidence excerpts on display.
- Add caching headers where safe.
- Generate OpenAPI documentation.

### Tests

- Response validation.
- Filtering and pagination.
- Unknown resources return 404.
- Database errors return safe messages.
- No secret values appear in responses.

---

## 17. Milestone J — Internal dashboard

Build the smallest useful dashboard first.

### Pages

1. **Latest events**
   - Ranked table/cards.
   - Direction, type, ticker, detected time.
   - Three scores.
   - Evidence and data-quality badges.
2. **Event detail**
   - Structured facts.
   - Evidence timeline and source links.
   - Mapping reason.
   - Market snapshot and field sources.
   - Historical horizon table.
   - Comparable event list.
3. **Scenario explorer**
   - Event type and horizon filters.
   - Sample size, win rate, median and excess returns.
   - Outcome distribution.
4. **Operations view**
   - Provider health.
   - Rejected/candidate events.
   - Missing market fields.
   - Failed jobs.

Do not add charting complexity until the underlying statistics are verified.

If adding a separate frontend is premature, implement server-rendered templates first. The API contracts must remain reusable by a future React/Next.js frontend.

---

## 18. Milestone K — Alerts

### Alert rule contract

```python
@dataclass(frozen=True)
class AlertRule:
    user_id: int
    event_types: tuple[str, ...]
    tickers: tuple[str, ...]
    sectors: tuple[str, ...]
    min_event_confidence: float
    min_historical_score: float | None
    min_market_confirmation: float | None
    min_relative_volume: float | None
    channels: tuple[str, ...]
    quiet_hours_start: time | None
    quiet_hours_end: time | None
```

### Delivery lifecycle

```text
pending → sent → delivered/accepted → failed → retrying → dead_letter
```

Requirements:

- Unique idempotency key by user, rule, event, event version, and channel.
- Evidence updates use an update notification, not a duplicate new-event alert.
- Retry transient failures with bounded exponential backoff.
- Do not retry permanent recipient/configuration errors indefinitely.
- Store rendered subject/body or a template version and payload.
- Include unsubscribe/disable controls where required.

Start with email and Telegram. Keep tokens and SMTP credentials secret.

---

## 19. Observability

Each scan should emit a structured summary:

```json
{
  "run_id": "...",
  "started_at": "...",
  "completed_at": "...",
  "documents_received": 0,
  "documents_inserted": 0,
  "clusters_created": 0,
  "direct_entities_resolved": 0,
  "event_candidates": 0,
  "events_verified": 0,
  "events_rejected": 0,
  "market_snapshots_complete": 0,
  "alerts_sent": 0,
  "provider_failures": {},
  "elapsed_seconds": 0.0
}
```

Track:

- Provider latency, status and rate limits.
- Missing-field rates by provider.
- Event counts by type/status.
- Entity-resolution method and confidence distribution.
- Duplicate/cluster rates.
- Alert delivery failures.
- Outcome-job backlog.

Do not log API keys, complete request query strings containing tokens, user credentials, or unrestricted raw article bodies.

---

## 20. Testing strategy

### Unit tests

- URL/document normalization.
- Entity resolution.
- Event detectors and validators.
- Market field merging.
- Trading-calendar/reference logic.
- Outcome calculations.
- Scenario statistics.
- Ranking components.
- Alert matching and idempotency.

### Contract tests

Use saved, redacted provider fixtures to verify adapter mappings. Fixtures must include:

- Successful complete payload.
- Successful partial payload.
- Empty result.
- Unknown ticker.
- Rate-limit response.
- Provider error payload returned with HTTP 200.
- Malformed JSON.
- Timeout.

### Repository/integration tests

- Fresh database migration.
- Upgrade from current database schema.
- Idempotent document ingestion.
- Cluster + entity + detector + persistence pipeline.
- Market snapshot merge + ranking pipeline.
- Event + bars + outcomes + scenario statistics pipeline.
- API reads from a fixture database.
- Alert rule creates one delivery per event version.

### End-to-end test

One fully mocked test must execute:

```text
fixture documents
→ normalize and persist
→ cluster
→ resolve company
→ detect and verify event
→ merge fixture market data
→ rank event
→ persist result
→ expose through API
→ render alert
→ calculate a later fixture outcome
→ update scenario statistics
```

### Golden/labeled datasets

Maintain versioned labeled fixtures for each event type. Record expected:

- Event/no event.
- Event type.
- Security.
- Direction.
- Required facts.
- Evidence role.
- Expected rejection reason.

Do not tune using the full labeled set and then report that same set as unbiased accuracy. Split development and holdout fixtures.

---

## 21. Security and licensing implementation

### Secret handling

- `.env` is local development only.
- Hosted environments use a secret manager.
- Never return provider keys to clients.
- Redact tokens from URLs and logs.
- Rotate any credential that has been exposed outside its intended environment.

### Data-use registry

Add a provider configuration record or documentation table containing:

```text
provider
allowed environments
commercial use allowed
external display allowed
derived analytics allowed
alerts allowed
raw storage allowed
retention duration
attribution requirement
contract/reference location
reviewed date
```

Code must be capable of suppressing fields/content that are not licensed for external display.

### Product safeguards

- Label all outputs as research information.
- Show methodology and data-quality flags.
- Show failures and negative outcomes.
- Do not add “buy,” “sell,” position sizing, stop loss, or portfolio-specific recommendations in MVP.
- Obtain legal review before opening paid subscriptions.

---

## 22. Deployment stages

### Local development

- SQLite.
- APScheduler/manual CLI.
- Local HTML/internal API.
- Development API plans and fixtures.

### Private hosted beta

- PostgreSQL.
- Redis-backed jobs.
- Containerized API and worker.
- Managed secrets.
- HTTPS.
- Automated backups.
- Commercial/startup provider agreements.
- Restricted user access.

### Public product

- Authentication and authorization.
- Stripe subscriptions and entitlement checks.
- Rate limiting.
- Monitoring and incident alerting.
- Restore-tested backups.
- Data retention/deletion workflows.
- Published policies and methodology.
- Commercial data licensing approved for every displayed field.

Do not migrate to PostgreSQL and introduce the event model in the same pull request. First make repository interfaces database-independent, verify SQLite behavior, then add the hosted database adapter.

---

## 23. Work breakdown and dependency order

Execute in this order:

1. Repository safety and `.env.example`.
2. Test/lint/type baseline.
3. Clock and run-ID correction.
4. Migration runner and schema upgrade tests.
5. Market-data domain contracts.
6. Partial provider adapters and field merger.
7. Daily bars and average-volume calculation.
8. Company/security master.
9. Raw document model and legacy Article adapter.
10. SEC ingestion.
11. Story clustering.
12. Evidence-aware entity resolution.
13. Event schema framework.
14. Earnings/guidance detectors.
15. Buyback/dividend detectors.
16. Event persistence/versioning.
17. Trading calendar and reference-price policy.
18. Event outcome calculation.
19. Scenario statistics.
20. Three-part ranking model.
21. New application orchestration and CLI.
22. Read-only API.
23. Internal dashboard.
24. Alert rules and delivery.
25. Commercial provider/legal readiness.
26. Authentication, billing, and public launch work.

Do not begin a dependent item while its contract or persistence prerequisite is unstable.

---

## 24. Definition of done for the technical MVP

The MVP is complete only when all of the following are true:

- Six event types have versioned schemas, detectors, validators, and labeled tests.
- Verified-event precision is at least 90% per launched event type on a holdout fixture set.
- Direct entity-resolution precision is at least 95% on reviewed fixtures.
- Syndicated stories do not inflate independent-source counts.
- At least 95% of supported liquid US test tickers have complete required market data during live validation.
- Every market field records source, observation time, and quality.
- Relative volume is populated when valid data exists.
- Event reference prices follow documented market-session rules.
- Outcomes are calculated at defined trading-session horizons and are idempotent.
- Scenario results show sample size, date coverage, horizon, confidence, and benchmark-relative performance.
- No known look-ahead bias exists in cohort construction or outcome calculation.
- Rankings expose all component values and missing-data flags.
- The end-to-end mocked pipeline passes without network access.
- The API exposes events, evidence, market context, scenarios, and rankings without secrets.
- Alerts are deduplicated by event version.
- Existing historical database contents survive migration.
- Existing legacy commands continue working or have documented replacements.
- Full tests, linting, and type checks pass.
- Data rights are documented before any customer-facing display.
- Security and legal launch reviews are complete before accepting payment.

---

## 25. Expected implementation deliverables

The implementing agent should produce:

1. Source code for each completed milestone.
2. Schema migrations.
3. Unit, contract, integration, and end-to-end tests.
4. Redacted provider fixtures.
5. Updated `README.md` setup and commands.
6. Updated `docs/ARCHITECTURE.md` reflecting implemented—not planned—architecture.
7. `.env.example` with every configuration field.
8. A migration note for existing `stock_signal_scanner.db` users.
9. A provider/data-rights configuration document.
10. A milestone completion report containing:
    - Files changed.
    - Tests added and results.
    - Known limitations.
    - Data-quality metrics.
    - Deferred work.

---

## 26. First implementation assignment

The first coding assignment should include only Milestones A and B:

> Establish repository/test/migration foundations, then redesign market-data collection so partial provider responses are merged at field level and 20-session average volume/relative volume are populated with field provenance and quality flags. Add comprehensive mocked tests. Preserve all existing CLI commands and database history.

Do not combine event detection, API development, or UI work into the first assignment. Completing the market-data contract cleanly creates the foundation needed by every later milestone.

