# upwork-niche-demand

A [Claude](https://claude.com/claude-code) skill that measures which freelance services are currently
in demand on [Upwork](https://www.upwork.com) for a given niche, and ranks its sub-niches by demand
vs. competition vs. pay.

Not affiliated with, endorsed by, or sponsored by Upwork Inc. "Upwork" is a trademark of Upwork Inc.,
used here only to describe compatibility with its marketplace.

## What it does

Given a niche (e.g. "email marketing", "SEO"), the skill:

1. Builds a map of 10–20 sub-niches (platforms, tools, services, one umbrella query).
2. Estimates **new jobs per week** for each, from Upwork job-search offset probes.
3. Samples **proposal competition** on mature job postings (≥ 3 days old) — average proposals,
   share of jobs with fewer than 15 proposals (a realistic "open window"), share with 50+.
4. Ranks sub-niches on a combined score (demand × low-competition share × pay) and writes an
   HTML + CSV report with findings, caveats, and a recommended positioning.

It also supports a **quick comparison** mode for 2–4 named options (e.g. "Webflow or Framer?"),
a **repeat-snapshot** mode that diffs a new pull against a previous one, and a **premium** mode
that finds sub-niches paying well above the market rate (measured market median, posted hourly
ranges and fixed budgets compared with a peer deliverable, a `rate_min` feed of high-paying jobs).
A **sample** mode answers questions about one service's jobs (what clients order together with it,
price per deliverable, why some jobs get few proposals): Claude labels the jobs, a script counts.
A **trend** script joins several snapshots into a series, and long runs can be collected by subagents
into per-query checkpoint files that a merge script turns into one snapshot. Reports open with a
decision summary (with a rule-based confidence level) and an opportunity map.

## Requirements

- An Upwork MCP connector connected to the Claude session running this skill.
- Python 3 (standard library only) to run `scripts/analyze.py`.

## Install

Drop the `upwork-niche-demand/` folder into your skills directory (e.g. `~/.claude/skills/`), or
package it with Anthropic's `skill-creator` and install the resulting `.skill` file.

## Layout

```
upwork-niche-demand/
├── SKILL.md                 workflow Claude follows
├── scripts/analyze.py       metrics, ranking, CSV + HTML + Markdown report (en/ru/uk)
├── scripts/premium.py       premium mode: pay vs market median, CSV + HTML report
├── scripts/sample.py        sample mode: tables of labelled jobs (shares, pay, price per unit)
├── scripts/trend.py         series across snapshots: demand and competition per sub-niche
├── scripts/merge.py         run-folder status and merge of per-query part files
├── scripts/jobhash.py       one-way job-ID hashes for closure tracking
├── scripts/common.py        shared helpers (sanitizer, CSV guard, tiers, budgets, Wilson interval)
├── references/              connector quirks, file schemas, closure method, benchmarks, sub-niche maps
└── evals/                   test cases (claude plugin eval compatible)
tests/                       unit and regression tests for the scripts (not part of the skill package)
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Standard library only. `tests/golden/` holds the expected CSV for the bundled example snapshot; if a change
is meant to move the numbers, regenerate it and say why in the commit. CI runs the tests on Linux and Windows.

See `upwork-niche-demand/SKILL.md` for the full methodology, and
`upwork-niche-demand/references/connector-notes.md` for the Upwork API quirks it works around.

## Privacy

Snapshots and reports are meant to hold **aggregated numbers only** — no client names, job URLs,
job IDs, or verbatim job text. `scripts/analyze.py` sanitizes report HTML and guards CSV cells
against spreadsheet-formula injection, but the skill's own instructions are the first line of
defense: see the "Privacy and untrusted content" section in `SKILL.md`.

## License

MIT — see [LICENSE](LICENSE).
