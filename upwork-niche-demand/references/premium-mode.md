# Premium mode: sub-niches that pay above market

Answers "where on Upwork does a given kind of work pay much more than usual?", by hourly rates and by fixed-price budgets (the way Solidity pays $70+/h while general programming pays far less). It measures **pay**, not demand. Tested 2026-12-01 on marketing and entrepreneurship.

## Filters this mode relies on

`find_jobs action=search` accepts `job_type=hourly`, `rate_min` / `rate_max`, `category` (e.g. `"Sales & Marketing"`), `experience_level`. `rate_min=X` is an **overlap** filter: it keeps jobs whose posted *maximum* is ≥ X, so "$5–50/hr" passes `rate_min=50`. Treat any share built on it as an upper bound, and judge real rates from the posted ranges.

## Steps (~22–28 calls)

1. **Market baseline** (6–7 calls).
   - Velocity of all hourly jobs in the category and of `rate_min=50` hourly jobs, with offset probes as in the main workflow (pick offsets that land 3–12 days back; the category moves ~2,000 hourly jobs a week, the `rate_min=50` slice ~200). Their ratio is the share of jobs that reach $50/h.
   - Median hourly rate: 2 pages of 10 hourly jobs in the category at different offsets. Take the midpoint of each posted range and the median of those (drop absurd outliers like "$10–750"). Marketing was ≈$13/h, far below what most people guess: measure it, don't assume.
   - Fixed baseline (2–3 calls): 2 pages of `job_type=fixed` jobs in the category give the fixed median (keep only real prices, `$50` and up). Two offset probes with `job_type=fixed`, one plain and one with `budget_min` ≈ 5× that median (round it), give fixed jobs a week and the share above that budget.
2. **Discover candidates, two ways.**
   - Hypotheses: roles (fractional, RevOps, media buyer, GTM engineer), tools (Braze, Marketo, Salesforce Marketing Cloud, Clay), entrepreneurship tasks (pitch deck, fundraising, financial model), languages and regions (DACH, GCC), verticals (Web3, legal, home services).
   - **The premium feed (do not skip):** 2–3 pages of the newest category jobs with `job_type=hourly, rate_min=60`. Group them by theme. Add 2 pages of `job_type=fixed, budget_min=<5× fixed median>`, grouped by deliverable. In testing the hourly feed found the real pattern (language/region, accountability, new money) that the hypotheses missed.
3. **Check each candidate:** one page of 10 newest jobs by `title` (leave `job_type` out so hourly and fixed come together) (add `category` when the word is generic, e.g. `hvac`, `mentor`). Record every posted hourly range as `"40-75/h"`, every fixed budget as `"$1500"` and every proposals tier. For a fixed-heavy candidate add one **peer** page: the same deliverable done generically ("investor pitch deck" vs "presentation design", "B2B landing page" vs "landing page"), and record its fixed budgets as `peer_fixed`. Drop off-topic jobs (a "fractional" search also returns accountants and CTOs).
4. Write `data/premium_<date>.json` (format below), optionally `data/premium_insights_<date>.json`, and run:

```bash
python <skill-dir>/scripts/premium.py data/premium_<date>.json \
  --insights data/premium_insights_<date>.json --lang ru --out report
```

## How the script classifies

- **premium**: median of posted midpoints ≥ 3× the market median
- **above**: ≥ 2× (paid more, not exceptional)
- **market**: below 2×
- **thin**: fewer than 3 posted rates; no verdict

Fixed budgets get the same 3× / 2× test against a reference: the niche's `peer_fixed` median when at least 3 peer budgets exist, otherwise the category fixed median (marked weak). Budgets under $50 are dropped as milestone stubs, absurd outliers (over 100× the median) too, and at least 4 fixed budgets are needed. The niche verdict is the stronger of the hourly and fixed verdicts, and the report shows which one decided (`basis`: hourly, fixed or both).

It also reports the share of ranges with a ceiling ≥ $50, with a floor ≥ $40, and the share of jobs under 15 proposals (with a Wilson interval). A niche can set `"verdict"` by hand; say why in `"why"`.

## Reading the results honestly

- A fixed budget has no hours: a low one can be the first milestone and a high one a large scope. Trust the peer comparison (same deliverable, generic version) over the category median, and say so when only the category median was available.
- A popular tool rarely carries a premium: offshore supply catches up fast. Compare a tool's median with its closest cheaper peer (Braze ≈ Klaviyo ≈ $30), not only with the market.
- The same title can hide two markets ("Fractional CMO" for small businesses ≈ $28 vs "fractional B2B/ABM strategist" ≈ $60). Split them.
- The richest jobs often hide the rate (commission roles, $100k/day ad budgets). Mention them as signals, never in the median.
- Competition here comes from fresh jobs and is understated. Volumes of small premium niches are a handful of jobs a week: call them signals.

## File format: `data/premium_<date>.json`

```json
{
  "snapshot_date": "2026-12-01T14:45:00Z",
  "niche": "Marketing & entrepreneurship",
  "source": "Upwork MCP find_jobs search, hourly jobs only, open jobs only; Basic plan",
  "baseline": {"category": "Sales & Marketing", "all_wk": 2143, "premium_wk": 198,
               "rate_min": 50, "median_rate": 13, "median_n": 11,
               "fixed_median": 250, "fixed_wk": 3000, "fixed_premium_wk": 240, "budget_min": 1250},
  "niches": [
    {"name": "Fractional B2B / GTM strategist", "group": "Role", "title": "fractional",
     "rates": ["50-70/h", "40-75/h", "65-120/h"], "tiers": ["20-50", "5-10"],
     "fixed": ["$2500", "$3000", "$1800", "$2200"], "peer_fixed": ["$400", "$500", "$300"], "peer": "generic strategy call",
     "volume": "~10 jobs in 13 h", "why": "Paid for owning results", "note": "", "verdict": null}
  ]
}
```

| Field | Meaning |
|---|---|
| `baseline.median_rate` | Measured market median, $/h (required for the verdicts; defaults to 20 if missing) |
| `baseline.all_wk`, `premium_wk`, `rate_min` | Optional: weekly hourly jobs overall and at `rate_min`; gives the baseline card |
| `rates` | Posted hourly ranges of the sampled, on-topic jobs (`"40-75/h"`, `"30/h"`); jobs without a rate are left out |
| `fixed` | Posted fixed budgets of the sampled, on-topic jobs (`"$1500"`); optional |
| `peer_fixed`, `peer` | Fixed budgets of the generic peer deliverable and its name; optional, at least 3 values to be used |
| `baseline.fixed_median` | Category fixed-budget median; the weak fallback reference |
| `baseline.fixed_wk`, `fixed_premium_wk`, `budget_min` | Optional: fixed jobs a week overall and at `budget_min`; gives the fixed baseline card |
| `tiers` | Proposals tiers of the same jobs (may include jobs without a rate) |
| `volume`, `why`, `note` | Free text for the table, in the report language |
| `verdict` | Optional manual override: `premium`, `above`, `market` or `thin` |

The insights file uses the same keys as the main mode (`title`, `cards`, `findings`, `actions`, `caveats`, `method`); the script adds the baseline and top-niche cards itself. The privacy rules of the main skill apply: no client names, job IDs, URLs or verbatim job text.
