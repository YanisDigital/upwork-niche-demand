# Jobs that close before the snapshot

The search lists only **open** jobs. Jobs that were hired, closed or made private since posting are gone, so every velocity probe is a **floor**, and the deeper (older) the probe, the more it misses. The skill handles this in four layers, cheapest first. None of them changes the floor or the score; they add context next to it.

## 1. "Hires fast" flag (free)

With 2–3 probes at different depths, the script compares the deepest probe with the freshest. If the deep one is more than ~20% lower, the niche hires fast: the script uses the freshest probe and flags the row. Treat the flag as a finding (clients here do hire quickly) and never use windows longer than ~2 weeks. Jobs/week is always reported as "≥".

## 2. Already filled jobs (free)

Search rows carry `job_activity` (`total_hired`, `total_offered`) and `freelancers_to_hire`. Record the snapshot's `filled` list (see `snapshot-schema.md`): a job that has hired is still listed but is not a real window, so the script leaves it out of the share under 15 proposals and reports the share already filled. A high share is a direct sign of fast closing.

## 3. Model-based correction from the probes (free)

If jobs are posted at rate r a day and each stays open with probability e^(−λ·age), the number still listed younger than age a is N(a) = r·(1 − e^(−λa))/λ. With 3 probes at roughly 3, 6 and 10 days old (two probes must be at least 3 days apart; probes under 2 days old are ignored) the script fits r and λ and shows "≈ N/week" and "half of jobs close within ~H days" under the floor.

- Simulations recover the rate to about ±25% at 10% probe noise: quote it as a range, not a number.
- The estimate is capped at 2× the floor, dropped when the fit is unstable, and never enters the score.

## 4. Re-check 1–3 days later (direct measurement, +1–2 calls per niche)

Recommended for niches flagged "hires fast", optional otherwise. Tell the user up front that it needs a second visit.

1. On the first run, store `tracked` for the **whole fresh cohort** of the niche: every job on its first 1–2 pages, as `[short_hash, created_date]` pairs from `scripts/jobhash.py`. Never store raw IDs.
2. 24–72 hours later, rescan the same depth into `seen` (cover at least back to the oldest tracked job's date) and run `analyze.py` with `--previous <first snapshot>`.
3. The report shows the share of tracked jobs that disappeared and in how many days. The script turns it into a closing rate λ = −ln(1 − share)/days and a half-life, and uses that λ in the "≈" correction instead of the probe fit. "Gone" means hired, closed or made private; say so.

## What it does not fix

The competition sample is biased too: jobs still listed at 3–7 days are survivors, and quickly hired ones are missing from it. The share under 15 proposals is therefore usually optimistic in fast-hiring niches. The `filled` exclusion reduces this bias but does not remove it; say so in the caveats.
