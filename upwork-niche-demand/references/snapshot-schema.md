# File formats

## Snapshot: `data/niches_<YYYY-MM-DD>.json`

```json
{
  "snapshot_date": "2026-11-30T15:00:00Z",
  "niche": "Email marketing",
  "source": "Upwork MCP find_jobs search, title match, newest first, open jobs only; Basic plan (proposals_tier)",
  "niches": [
    {
      "name": "Klaviyo (e-commerce email/SMS)",
      "group": "Platforms",
      "title": "klaviyo",
      "relevance": 1.0,
      "velocity": [[40, "2026-11-23T22:32"], [151, "2026-11-03T20:09"]],
      "tiers": ["20-50", "50+", "10-15", "<5"],
      "budgets": ["$1500", "25-60/h", "-"],
      "note": "optional free text shown under the name"
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `name` | Display name of the sub-niche (report language) |
| `group` | Free label for grouping: e.g. Umbrella / Platforms / Services / Adjacent |
| `title` | The exact title query used, so the next run can repeat it |
| `relevance` | Share (0–1) of on-topic jobs in the samples; multiplies velocity |
| `velocity` | `[offset, created_date]` pairs from probes. Jobs at offset N are N jobs back from the newest |
| `velocity_override` | Optional jobs/week estimated by hand (already relevance-adjusted) |
| `tiers` | Proposal tiers of **mature jobs only (≥3 days old)**, off-topic jobs removed |
| `budgets` | Budget strings of sampled jobs (`"8-15/h"`, `"15/h"`, `"$400"`, `"-"`) |
| `quality` | Optional list of booleans, parallel to `tiers`: `true` = credible client (verified payment or spend history, non-token budget). Gives "low competition and credible client" per row |
| `filled` | Optional list parallel to `tiers`: `"hired"`, `"offer"` or `""` from each job's `job_activity`. Filled jobs are left out of the share <15 and the report shows the share already filled |
| `fresh` | Optional `[[created_date, tier], ...]` of jobs younger than 3 days seen during the run (first pages, dropped head of mature pages). Not used for competition; pooled over the run they give the "how fast proposals arrive" and "when jobs are posted" tables |
| `tracked` | Optional `[[short_hash, created_date], ...]`, hashed with `scripts/jobhash.py` (no raw IDs). For the re-check store the whole fresh cohort (every job on the niche's first 1–2 pages), not only the sampled mature jobs |
| `seen` | Optional `[[short_hash, created_date], ...]` of every job on the pages rescanned this run. With `--previous`, tracked jobs absent from `seen` count as gone (only those at least as new as the oldest `seen` job are eligible) |
| `note` | Optional caveat for this row |

A sub-niche with an empty `tiers` list is shown for scale but not ranked (use this for the adjacent market).

## Insights: `data/insights_<YYYY-MM-DD>.json`

Written by Claude after seeing the computed numbers, in the report language. Values may contain simple inline HTML (`<b>`, `<code>`).

```json
{
  "title": "What clients buy on Upwork: email marketing and adjacent niches",
  "cards": [
    {"k": "Most jobs", "v": "GoHighLevel · Klaviyo", "meta": "≈56 / 40 new jobs a week"}
  ],
  "findings": ["<b>Volume.</b> …", "…"],
  "actions": ["…"],
  "caveats": ["…"],
  "method": ["…"],
  "changes_html": "optional extra HTML block, e.g. a table of what changed after refining"
}
```

All keys are optional; missing sections are omitted from the report. 3–4 cards and 6–10 findings read best.
