"""First-review shortlist: rank open Upwork jobs that are cheap AND likely to end in a review.

Input: raw `find_jobs` search results from the connector, saved as JSON: either one response object with a
"jobs" list, a list of such responses, or a plain list of job objects. Several pages can simply be
concatenated. Nothing is stored: the script prints to stdout only. Keep the input file outside the
project's data/ folder (job IDs and client details are in it); the privacy rules of the skill apply.

Usage:
    python shortlist.py jobs.json [--lang ru|uk|en] [--max-fixed 300] [--max-hourly 30]
                        [--keywords mcp,claude] [--today 2026-12-10] [--json]

Per job it reads open slots, client history, proposals tier, budget and red-flag text, then puts the job
in one of three groups: best, backup, skip (with the reasons). The thresholds are in the constants below.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone

TIER_MID = {"Fewer than 5": 2.5, "<5": 2.5, "5 to 10": 7.5, "5-10": 7.5, "10 to 15": 12.5, "10-15": 12.5,
            "15 to 20": 17.5, "15-20": 17.5, "20 to 50": 35.0, "20-50": 35.0, "50+": 60.0}
MIN_POSTED_BEST = 5        # client history needed to trust "will leave a review"
MIN_REVIEW_RATE = 0.4      # reviews / posted jobs
MIN_RATING = 4.5           # when the client has a rating at all
BAD_RATING = 3.5           # below this, skip outright
STALE_DAYS = 21            # open this long with nobody hired = probably dead
NO_HISTORY_STALE_DAYS = 7  # a client with almost no history and a week-old job
TOKEN_FIXED = 20           # fixed budgets under this are "token": do it only as a tiny scoped job
TOKEN_HOURLY = 8
RED_FLAGS = [
    (r"\b(us|u\.s\.|united states|usa)\b[^.\n]{0,20}\b(and|&|or|/)\b[^.\n]{0,12}canada", "region-locked 'US/Canada only' (often an account-rental scheme)"),
    (r"only (from )?the (us|united states)", "region-locked to the US"),
    (r"\b(commission|affiliate|revenue share|rev share)\b", "commission/affiliate instead of pay"),
    (r"\b(research (study|interview)|paid study|user interview|survey|usability test)", "research interview or survey, not a build"),
    (r"\b(voice data|record(ing)? (speech|voice)|voice talent|voice[- ]over)\b", "voice recording, not development"),
]
LABELS = {
    "en": {"best": "Best candidates", "backup": "Backup (one weakness each)", "skip": "Skip",
           "cols": ["Job", "Budget", "Client", "Proposals", "Why"], "none": "none", "age": "d old",
           "summary": "{n} jobs read: {b} best, {k} backup, {s} skipped ({dupes} duplicates collapsed)."},
    "ru": {"best": "Лучшие кандидаты", "backup": "Запасные (по одной слабости)", "skip": "Пропустить",
           "cols": ["Заказ", "Бюджет", "Заказчик", "Отклики", "Почему"], "none": "нет", "age": "дн.",
           "summary": "Прочитано заказов: {n}. Лучшие: {b}, запасные: {k}, пропустить: {s} (дублей свёрнуто: {dupes})."},
    "uk": {"best": "Найкращі кандидати", "backup": "Запасні (по одній слабкості)", "skip": "Пропустити",
           "cols": ["Замовлення", "Бюджет", "Замовник", "Відгуки", "Чому"], "none": "немає", "age": "дн.",
           "summary": "Прочитано замовлень: {n}. Найкращі: {b}, запасні: {k}, пропустити: {s} (дублів згорнуто: {dupes})."},
}


def money(s):
    m = re.search(r"[\d,]+(?:\.\d+)?", str(s or ""))
    return float(m.group().replace(",", "")) if m else 0.0


def parse_budget(job):
    """-> (kind, low, high); kind is 'fixed', 'hourly' or None when the budget is hidden."""
    b = str(job.get("budget") or "")
    if not b:
        return None, 0.0, 0.0
    if "/hr" in b or job.get("job_type") == "hourly":
        nums = [float(x.replace(",", "")) for x in re.findall(r"[\d,]+(?:\.\d+)?", b)]
        return ("hourly", min(nums), max(nums)) if nums else (None, 0.0, 0.0)
    v = money(b)
    return ("fixed", v, v) if v else (None, 0.0, 0.0)


def age_days(job, today):
    raw = job.get("published_date") or job.get("created_date")
    if not raw:
        return 0.0
    dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    return max(0.0, (today - dt).total_seconds() / 86400)


def load_jobs(path):
    data = json.load(sys.stdin if path == "-" else open(path, encoding="utf-8"))
    pages = data if isinstance(data, list) else [data]
    jobs = []
    for p in pages:
        if isinstance(p, dict) and "jobs" in p:
            jobs.extend(p["jobs"])
        elif isinstance(p, dict) and ("title" in p or "id" in p):
            jobs.append(p)
    seen, unique = set(), []
    for j in jobs:  # the same job comes back from several queries
        key = str(j.get("id") or j.get("url") or id(j))
        if key not in seen:
            seen.add(key)
            unique.append(j)
    return unique


def evaluate(job, today, max_fixed, max_hourly, keywords):
    """Return a dict with group ('best'|'backup'|'skip'), reasons and the numbers behind them."""
    c = job.get("client") or {}
    act = job.get("job_activity") or {}
    posted = int(c.get("total_posted_jobs") or 0)
    reviews = int(c.get("total_reviews") or 0)
    spent = money(c.get("total_spent"))
    rating = c.get("rating")
    review_rate = min(1.0, reviews / posted) if posted else 0.0
    avg_ticket = spent / posted if posted else 0.0
    slots = int(job.get("freelancers_to_hire") or 1)
    open_slots = slots - int(act.get("total_hired") or 0)
    tier = job.get("proposals_tier") or ""
    tier_v = TIER_MID.get(tier, 35.0)
    kind, lo, hi = parse_budget(job)
    age = age_days(job, today)
    text = f"{job.get('title', '')} {job.get('description_snippet', '')}".lower()

    skip, weak, notes = [], [], []
    if keywords and not any(k in text or k in " ".join(job.get("skills") or []).lower() for k in keywords):
        skip.append("off-topic for the requested keywords")
    if open_slots <= 0:
        skip.append("all slots already hired")
    if int(act.get("total_offered") or 0) >= max(1, open_slots) and open_slots > 0:
        skip.append("offer already made")
    for pat, why in RED_FLAGS:
        if re.search(pat, text):
            skip.append(why)
    if c.get("verification_status") != "VERIFIED":  # the connector omits the field when payment is unverified
        skip.append("payment not verified")
    if rating is not None and rating < BAD_RATING:
        skip.append(f"client rating {rating}: freelancers report bad experiences")
    if age > STALE_DAYS and not act.get("total_hired"):
        skip.append(f"open {age:.0f} days with nobody hired")
    if posted <= 2 and age > NO_HISTORY_STALE_DAYS:
        skip.append("no-history client and a week-old post (likely abandoned)")
    if kind == "fixed" and hi > max_fixed:
        skip.append(f"fixed budget above ${max_fixed:.0f}")
    if kind == "hourly" and lo > max_hourly:
        skip.append(f"hourly rate above ${max_hourly:.0f}")

    if kind == "fixed" and hi < TOKEN_FIXED:
        weak.append(f"token budget ${hi:.0f}: offer a tiny scoped job and ask for the review")
    if kind == "hourly" and hi < TOKEN_HOURLY:
        weak.append(f"token rate ${hi:.0f}/h")
    if kind is None:
        notes.append("budget hidden")
    if tier == "50+":
        weak.append("50+ proposals")
    elif tier == "20 to 50":
        notes.append("20-50 proposals")
    if posted < MIN_POSTED_BEST:
        weak.append(f"thin history ({posted} jobs posted)")
    elif review_rate < MIN_REVIEW_RATE:
        weak.append(f"reviews on only {review_rate:.0%} of posted jobs")
    if rating is not None and rating < MIN_RATING:
        weak.append(f"client rating {rating}")
    if kind == "hourly":
        weak.append("hourly: review comes after the first paid weeks")
    if open_slots > 1:
        notes.append(f"{open_slots} slots open")

    score = 40 * review_rate + 20 * (1 - tier_v / 60) + (15 if posted >= MIN_POSTED_BEST else 0) \
        + (10 * (rating or 0) / 5) + (5 if open_slots > 1 else 0) + (10 if tier_v <= 17.5 else 0)
    group = "skip" if skip else ("best" if not weak else "backup")
    if group == "backup" and len(weak) > 2:
        group = "skip"
        skip = weak[:]  # too many weaknesses to recommend
        weak = []
    return {"job": job, "group": group, "reasons": skip or weak, "notes": notes, "score": score,
            "review_rate": review_rate, "avg_ticket": avg_ticket, "posted": posted, "reviews": reviews,
            "spent": spent, "rating": rating, "kind": kind, "lo": lo, "hi": hi, "age": age, "tier": tier,
            "country": c.get("country") or "?", "fp": (c.get("country"), posted, round(spent), reviews,
                                                        job.get("title"))}


def fmt_budget(r):
    if r["kind"] == "fixed":
        return f"${r['hi']:.0f}"
    if r["kind"] == "hourly":
        return f"${r['lo']:.0f}-{r['hi']:.0f}/h" if r["lo"] != r["hi"] else f"${r['hi']:.0f}/h"
    return "-"


def fmt_client(r):
    rate = f", {r['reviews']}/{r['posted']} reviews" if r["posted"] else ", no history"
    spent = f" ${r['spent']:,.0f}" if r["spent"] else ""
    rating = f", {r['rating']}" if r["rating"] else ""
    return f"{r['country']}{spent}{rate}{rating}"


def render(rows, lang, dupes):
    L = LABELS[lang]
    cnt = {g: sum(1 for r in rows if r["group"] == g) for g in ("best", "backup", "skip")}
    out = [L["summary"].format(n=len(rows) + dupes, b=cnt["best"], k=cnt["backup"], s=cnt["skip"], dupes=dupes), ""]
    for g in ("best", "backup", "skip"):
        out.append(f"### {L[g]}")
        sel = sorted((r for r in rows if r["group"] == g), key=lambda r: -r["score"])
        if not sel:
            out += [L["none"], ""]
            continue
        out += ["| " + " | ".join(L["cols"]) + " |", "|" + "---|" * len(L["cols"])]
        for r in sel:
            j = r["job"]
            jid = str(j.get("id") or "")
            link = j.get("url", "").split("?")[0] or (f"https://www.upwork.com/jobs/~02{jid}" if jid else "")
            title = str(j.get("title", "")).replace("|", "/")[:70]
            why = "; ".join(r["reasons"] + r["notes"]) or "-"
            out.append(f"| [{title}]({link}) ({r['age']:.0f} {L['age']}) | {fmt_budget(r)} | {fmt_client(r)} | "
                       f"{r['tier'] or '-'} | {why} |")
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("path", help="JSON with find_jobs results, or - for stdin")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--max-fixed", type=float, default=300)
    ap.add_argument("--max-hourly", type=float, default=30)
    ap.add_argument("--keywords", default="", help="comma-separated; a job must mention one (title, text, skills)")
    ap.add_argument("--today", help="YYYY-MM-DD, default now (use it to rerun a saved pull)")
    ap.add_argument("--json", action="store_true", help="print machine-readable rows instead of tables")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    today = datetime.fromisoformat(a.today).replace(tzinfo=timezone.utc) if a.today else datetime.now(timezone.utc)
    kws = [k.strip().lower() for k in a.keywords.split(",") if k.strip()]
    rows, seen_fp, dupes = [], set(), 0
    for job in load_jobs(a.path):
        r = evaluate(job, today, a.max_fixed, a.max_hourly, kws)
        if r["fp"] in seen_fp:  # the same client posting the same title several times
            dupes += 1
            continue
        seen_fp.add(r["fp"])
        rows.append(r)
    if a.json:
        print(json.dumps([{k: v for k, v in r.items() if k not in ("job", "fp")} | {"title": r["job"].get("title")}
                          for r in rows], ensure_ascii=False, indent=1))
    else:
        print(render(rows, a.lang, dupes))


if __name__ == "__main__":
    main()
