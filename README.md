# TAM Agent – transparent, reproducible market sizing

TAM Agent turns a question like *"What is the annual TAM for outsourced commercial office cleaning in the USA in 2025?"* into a market-size estimate you can defend. You get two independent sizing methods, a low/base/high range, a sensitivity view, and a source link and date for every external figure. The calculations are plain formulas you can audit. AI helps with interpretation and research. It never produces the number.

**Sector library – three fully sourced markets plus one deliberately incomplete one (default assumptions):**

| Template | Geography | Method A (supply-side) | Method B (independent build) | Gap | Primary TAM |
|---|---|---|---|---|---|
| Outsourced commercial janitorial (NAICS 561720) | United States | 55.6 | 59.6 (floorspace × price × outsourcing) | 7% | **USD 55.6 bn** |
| Contract security guard & patrol (NAICS 561612) | United States | 39.0 | 46.1 (guards × hours × wage ÷ wage share) | 17% | **USD 39.0 bn** |
| Staffing & recruitment (NAICS 5613) | Canada | 21.8 | 18.0 (agency payroll ÷ payroll share) | 19% | **CAD 21.8 bn ≈ USD 15.6 bn** |
| Commercial landscaping (NAICS 561730) | United States | – | – | – | *Incomplete: missing data is flagged, not guessed* |

Base year 2025, all figures in billions. Each sourced market has an interactive one-pager in `examples/` (`*.html`, with `.csv` audit trail and `.json`), and `examples/index.html` links them. The Canada template shows a different statistics agency, currency and exchange-rate conversion (Federal Reserve annual CAD/USD via FRED).

| Method | Base TAM | Low–High range | P10–P90 |
|---|---|---|---|
| A · Supply-side (Census industry revenue × commercial share × PPI × volume) | **USD 55.6 bn** | 44.4 – 74.8 | 52.1 – 62.7 |
| B · Demand-side (EIA floorspace × price/sq ft × intensity × outsourced share) | **USD 59.6 bn** | 20.7 – 132.4 | 44.7 – 76.0 |

The two methods differ by 7%, which means they triangulate well. The full output is in `examples/janitorial_us_2025.html` (an interactive one-pager), plus `.csv` (audit trail) and `.json`.

---

## 1. Quick start (Python 3.10+, VS Code)

```bash
pip install -r requirements.txt
streamlit run app.py          # opens http://localhost:8501
python -m pytest -q tests     # 22 tests, including hand-calculation checks for every sector
python cli.py --template janitorial_us --set outsourced_share=0.6 --export out   # headless run
```

## 2. Using the app

1. **Ask:** type the market question and click **Interpret question**. The AI (or the rule-based fallback) extracts the service, geography, segment and base year, then picks the matching template. Any ambiguities are listed.
2. **Inputs:** pick a template and base year in the sidebar.
3. **Change assumptions:** move the sliders. Every tab recalculates immediately. Sourced facts are locked by default, and a changed sourced value is labelled *User override*.
4. **Tabs**
   - **Result:** shows the TAM for each method, the low/base/high range, the Monte Carlo spread, which evidence types drive the uncertainty, and an AI explanation. Every number in the explanation is checked against the engine's output.
   - **Calculation trail:** each step shows its formula, then the formula with values filled in, then the result and unit.
   - **Inputs & sources:** lists every input with its evidence type, value, range, source link, data date, access date and supporting quote.
   - **Sensitivity:** a tornado chart and a two-way grid of the top two drivers.
   - **Gaps & uncertainty:** flags missing data, stale data (rolled forward), interpolated index years, user overrides and divergence between methods.
   - **AI research:** paste text from a public source. The AI proposes input values. A proposal is accepted only if its quote appears word for word in your text and the number appears inside that quote. Click **Apply** to load it into the model together with its URL and date.
   - **New sector:** the AI drafts a driver tree for any service × geography. All values start empty and are flagged as missing. You can also upload or download template YAML.
   - **All sectors:** runs every template through the same engine, side by side in local currency and USD, with method gaps and flag counts.
   - **Export:** the interactive HTML one-pager (it can be printed to PDF), the CSV audit trail, the JSON result and the template YAML.

## 3. AI setup (no paid tools or keys needed)

| Mode | How | When |
|---|---|---|
| `ollama` (recommended) | Install [Ollama](https://ollama.com), run `ollama pull llama3.1:8b`, keep it running. The app detects it automatically. | A free open-weights model runs locally, so no data leaves the laptop. |
| `manual` | The app shows the exact prompt. Paste it into an assistant you are already approved to use (e.g. **GitHub Copilot Chat** in VS Code), then paste the JSON reply back. | When local models aren't allowed. |
| `openai` | Set `TAM_LLM_BASE_URL`, `TAM_LLM_MODEL` and optionally `TAM_LLM_API_KEY` for any OpenAI-compatible endpoint your firm has approved. | Corporate gateway. |
| `offline` | A deterministic keyword taxonomy plus regex. Always available. | Demo fallback. |

**Where AI is used:**
1. Turning the question into structured fields and choosing a template.
2. Extracting inputs from source text, with unit conversion.
3. Explaining the result.
4. Drafting driver trees for new sectors.

**Guardrails:**
- The AI never calculates the TAM.
- A quote must be found verbatim in the source, or the proposal is rejected.
- Numbers in the AI's narrative are checked against what the engine computed.
- Scaffolded templates contain no numbers.
- Formulas run through a whitelisted AST evaluator (no `eval`).

## 4. Methodology (janitorial example)

**TAM definition:** annual spend by U.S. commercial and institutional buildings on contracted janitorial services (NAICS 561720), in nominal USD of the base year. It excludes household cleaning, restoration and in-house custodial payroll.

**Method A – supply-side (primary)**
`TAM = Census SAS revenue 2022 × commercial share × (1 + non-employer uplift) × PPI(base)/PPI(2022) × (1 + real growth)^(base − 2022)`

- It starts from what contractors actually bill, which is the strongest evidence.
- The weakest link is the commercial share, which comes from a secondary source.

**Method B – demand-side (cross-check)**
`TAM = CBECS floorspace 2018 × (1+g)^(base−2018) × price/sq ft/month(2011) × 12 × PPI(base)/PPI(2011) × cleaning intensity × outsourced share`

- It is independent of the revenue data.
- The step before the outsourced share gives the "fully outsourced" demand pool (USD 119 bn) for context.

**Uncertainty**
- Every non-fact input carries a low/high range.
- The *low/high* figures set every input at the end that minimises or maximises the TAM, which is deliberately wide.
- *P10–P90* comes from 3,000 seeded triangular draws, so it is reproducible.
- Index years without data are interpolated geometrically and flagged. Years beyond the data are extrapolated and flagged.

**Key sources** (accessed 2026-12-10)

| Input | Value | Type | Source |
|---|---|---|---|
| Janitorial revenue, employer firms 2022 | USD 72,795 m | Sourced | Census Service Annual Survey via FRED [REVEF56172ALLEST](https://fred.stlouisfed.org/series/REVEF56172ALLEST) |
| PPI janitorial services, monthly | 2011–Oct 2026 | Sourced | BLS via FRED [PCU561720561720](https://fred.stlouisfed.org/series/PCU561720561720) |
| Commercial floorspace 2018 | 96,423 m sq ft | Sourced | EIA [CBECS 2018 Table B2](https://www.eia.gov/consumption/commercial/data/2018/bc/html/b2.php) |
| Floorspace growth | 1.75%/yr | Derived | EIA: +11% from 2012 to 2018 ([Today in Energy](https://www.eia.gov/todayinenergy/detail.php?id=46118)) |
| Commercial share of revenue | 65% (55–75%) | Estimate | IBISWorld public summary, Mar 2025 ("nearly two-thirds") |
| Contract price, large office | USD 0.09–0.14 per sq ft per month (2011) | Estimate | [CMM, W. R. Griffin](https://www.cmmonline.com/articles/what-does-cleaning-cost) |
| Real growth, non-employer uplift, cleaning intensity, outsourced share | see template | Assumption | Each has a range and a recorded gap note |

**Other sectors – key sources** (accessed 2026-12-10)

| Template | Input | Value | Type | Source |
|---|---|---|---|---|
| Security (US) | Guard & patrol revenue 2022 | USD 32,222 m | Sourced | Census SAS via FRED [REVEF561612ALLEST](https://fred.stlouisfed.org/series/REVEF561612ALLEST) |
| Security (US) | PPI security guards, monthly | 2018–Sep 2026 | Sourced | BLS via FRED [PCU561612561612](https://fred.stlouisfed.org/series/PCU561612561612) |
| Security (US) | Guards in investigation & security services, mean wage | 735,430; USD 18.64/h (May 2023) | Sourced | [BLS OEWS 33-9032](https://www.bls.gov/oes/2023/may/oes339032.htm) |
| Security (US) | Guard wage share of bill rate | 55–65% | Estimate | [SecurityInfoWatch](https://www.securityinfowatch.com/security-executives/article/12421714/getting-what-you-pay-for-with-contract-guards) |
| Staffing (CA) | Employment services revenue / expenses 2024 | CAD 24.3 bn / 23.2 bn | Sourced | [Statistics Canada, The Daily 2025-10-17](https://www150.statcan.gc.ca/daily-quotidien/251017/dq251017d-eng.htm) |
| Staffing (CA) | Sales mix 2024; wages share of expenses | 48.2% + 42.7%; 53.7% | Sourced / derived | [Statistics Canada](https://www.statcan.gc.ca/o1/en/app/8602-employment-services-2024-turning-point-staffing-industry) |
| Staffing (CA) | Payroll employment change Jan 2023–Nov 2024 | −26,400 (−12.4%) → level 186,503 | Sourced → derived | [Statistics Canada SEPH](https://www150.statcan.gc.ca/n1/daily-quotidien/250227/dq250227b-eng.htm) |
| Staffing (CA) | Average hourly wage 2024 | CAD 28.28 | Sourced | [ISED Canadian Industry Statistics (StatCan 14-10-0206-01)](https://ised-isde.canada.ca/app/ixb/cis/salaries-salaires/5613) |
| Staffing (CA) | 2025 revenue change | −1.3% | Estimate (trade press reporting StatCan) | [Staffing Industry Analysts](https://www.staffingindustry.com/news/global-daily-news/softening-canadian-labor-market-hits-employment-services-second-year) |
| Staffing (CA) | CAD per USD, annual | 1.3973 (2025) | Sourced | Federal Reserve via FRED [AEXCAUS](https://fred.stlouisfed.org/series/AEXCAUS) |

**Known gaps (flagged in the app):**
- Non-employer receipts were not retrieved, because the Census API needs a key.
- No free source was found for outsourced share or spend by building type.
- SAS stops at 2022, after which the survey moved into AIES.
- The next CBECS (2024) is still pending.

## 5. Adding a sector or geography (reuse)

A template is one YAML file in `templates/`. It has:

- **metadata:** `id, name, geography, segment, currency, base_year, keywords, tam_definition`
- **`inputs`:** each input has `id, label, value, low, high, unit, kind (sourced|derived|estimate|assumption|missing), source {title, publisher, url, data_date, accessed, quote}, notes, gap, editable, min/max/step`
- **`series`** (optional): monthly or annual index data, used in formulas as `idx(series_id, year)`; `extrapolate: flat` holds the last value instead of trending
- **`fx_series`** (optional): the id of a series of local currency per USD, which adds USD equivalents
- **`methods`:** ordered `steps` with arithmetic `formula`s over input ids, earlier step ids, and `base_year`

The loader validates templates. For example, a sourced input without a URL, or a formula that uses an unknown name, is rejected.

`templates/landscaping_us.yaml` is deliberately incomplete. It shows how missing data blocks a method and gets flagged instead of being filled with a guess. The **New sector** tab drafts this structure for any service × geography.

## 6. Project layout

```
app.py            Streamlit UI
cli.py            headless runner / batch reproduction
tam/model.py      engine: safe formulas, index series, ranges, tornado, Monte Carlo, flags
tam/ai.py         providers + interpret / extract / explain / scaffold with verification
tam/report.py     one-page interactive HTML, CSV audit trail, JSON
templates/        sector × geography templates (YAML)
examples/         example output + sample source text for the AI-research demo
tests/            22 pytest tests
```

## 7. Limitations
- Each sector × geography still needs its own sourcing (roughly a dozen lookups per template). The scaffold and AI research tab speed this up, but a person must confirm every figure.
- Method B is only partly independent for Canada staffing (the payroll ratio comes from the same StatCan survey as Method A), and security's paid-hours input has no public source yet.
- The outsourced share and cleaning intensity are proxy assumptions, which is why Method B's range is wide. Paywalled benchmarks (BSCAI, CleanLink) were not used.
- Small local models sometimes return invalid JSON. When that happens the app falls back to rules and says so.
