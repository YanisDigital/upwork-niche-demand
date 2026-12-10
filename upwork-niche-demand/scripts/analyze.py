"""Rank Upwork sub-niches by demand, competition and pay from a snapshot JSON.

Usage:
    python analyze.py data/niches_YYYY-MM-DD.json [--insights data/insights_YYYY-MM-DD.json]
                      [--previous data/niches_OLDER.json] [--lang en|ru|uk] [--out report]

Writes <out>/upwork_niche_demand_<date>.csv and .html and prints the ranked table.
Standard library only. See references/snapshot-schema.md for input formats.
"""
import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a legacy codepage and choke on Cyrillic notes
    sys.stdout.reconfigure(encoding="utf-8")
import argparse
import copy
import csv
import json
import math
import re
import statistics
from pathlib import Path

from common import (LOW_LIMIT, TIER_MID, age_days, credible, csv_safe, esc, is_low, is_mature, md_text,  # noqa: F401
                    parse_budget, safe_html, tier_value, utc as _utc, wilson)

WEIGHTS = {"demand": 0.45, "low": 0.35, "pay": 0.20}
MIN_SCORED = 5  # fewer ranked rows than this -> no composite score
MIN_PROBE_DAYS = 2.0  # velocity probes younger than this are ignored
DECAY_FLAG = 0.20  # deepest probe >20% below the freshest one -> niche hires fast, demand under-counted
MIN_TRACKED = 5  # fewer re-checkable tracked jobs than this -> no closure rate
MAX_CLOSED_SHARE = 0.95  # cap on the share gone when turning a re-check into a closing rate
MIN_LAM = 0.02  # per day: below this the half-life is longer than ~5 weeks and not worth quoting
FIT_MAX_ERR = 0.15  # relative RMS error of the probe fit above which the correction is dropped
MAX_CORRECTION = 2.0  # the corrected demand is never more than twice the plain floor
FILLED_STATES = {"hired", "offer"}  # job_activity says the job is already (being) filled
# A row is an umbrella if its group is one of these words (en/ru/uk) or it sets "umbrella": true.
UMBRELLA_WORDS = {"umbrella", "зонтик", "зонтичная", "парасолька", "парасолькова"}

LABELS = {
    "en": {
        "wk": "/wk", "ph": "/h",
        "map": "Opportunity map", "map_x": "Jobs/week (log scale)", "map_y": "Share under 15 proposals",
        "map_note": ("Each circle is a ranked sub-niche: further right = more jobs, higher = less competition, bigger = higher median $/h "
                     "(hollow = no hourly data). The vertical line is the 90% interval of the share. Dashed lines are the medians of this run; "
                     "the top-right corner is where volume and low competition meet."),
        "decision": "Decision summary", "best": "Best balance", "tie": "statistical tie with: {names}",
        "most_win": "Most windows a week", "conf": "Confidence", "conf_high": "high", "conf_mid": "medium", "conf_low": "low",
        "why_n": "competition sample n={n}", "why_ci": "interval {w} pp wide", "why_tie": "{k} rows within {g} points",
        "why_pay": "pay rests on {n} values", "positioning": "Recommended positioning",
        "rel_solid": "solid sample", "rel_fair": "fair sample", "rel_thin": "thin sample",
        "legend_rel": "Dot colour under the share: green = n≥15 and interval ≤30 pp, amber = n≥8, red = thinner (an anecdote, not a rate).",
        "title": "Upwork niche demand", "snapshot": "Snapshot",
        "findings": "Key findings", "ranking": "Sub-niche ranking", "actions": "What to do",
        "caveats": "Data limitations", "method": "Method",
        "col_niche": "Sub-niche", "col_demand": "Jobs/week", "col_avgp": "Avg proposals",
        "col_low": "Share <15 prop.", "col_slots": "Windows/week", "col_rate": "Median $/h",
        "col_fixed": "Median fixed", "col_score": "Score", "col_delta": "vs previous",
        "legend": ("Windows/week = jobs per week with fewer than 15 proposals, where a new profile has a real chance. "
                   "Score = 45% demand (log) + 35% low-competition share + 20% hourly rate. Under the share: 90% Wilson "
                   "interval and sample size; overlapping intervals mean the difference is not proven. "
                   "Pay medians show how many values they rest on (n). Umbrella rows and rows without a proposal sample are shown for scale and not ranked. "
                   "Jobs/week is a floor (≥): only open jobs are listed, so jobs already hired or closed are missing."),
        "title_q": "title", "new": "new", "ref": "reference row, overlaps the sub-niches, not ranked",
        "fast": "hires fast: freshest probe used (deep probe {p}% lower), real demand is higher",
        "closed": "{s}% of {n} tracked jobs gone in {d} days",
        "qual": "with credible client: {s}% ({w}/wk)", "qual_short": "credible client: {s}% · {w}/wk",
        "est": "≈{e}/wk corrected for jobs that closed early", "half": "half of jobs close within ~{h} d ({src})",
        "src_recheck": "re-check", "src_probes": "probe fit", "filled": "already hired or offered: {s}% ({k}/{n})",
        "overlap": "Overlapping sub-niches", "pair": "Sub-niches", "shared": "Shared jobs", "of_smaller": "Share of the smaller",
        "overlap_note": "The same job matched both title queries. Volumes of overlapping rows must not be added together; a high share also shows what clients ask for together.",
        "speed": "How fast proposals arrive", "age": "Job age", "jobs": "Jobs", "under15": "Under 15 proposals", "over20": "20+ proposals",
        "age_0-6": "under 6 h", "age_6-12": "6–12 h", "age_12-24": "12–24 h", "age_24-72": "1–3 days", "age_mature": "3–7 days (competition sample)",
        "speed_note": ("Pooled over all sub-niches: fresh jobs from the first pages, mature jobs from the competition samples. "
                       "Where the share under 15 proposals falls, a late proposal is one of many: apply while it is still high."),
        "post": "When jobs are posted (UTC)", "block": "Hours, UTC", "share": "Share of jobs",
        "post_note": ("{n} jobs posted between {a} and {b}, by posting hour in UTC. One snapshot covers only a few days, "
                      "so weekday patterns need repeated snapshots."),
        "legend_est": ("≈ is an estimate of the real posting rate if jobs did not close before the snapshot (fit of the probes, or the re-check when there is one); it never exceeds 2x the floor and does not feed the score. "
                       "Already hired or offered jobs are excluded from the share under 15 proposals."),
    },
    "ru": {
        "wk": "/нед", "ph": "/ч",
        "map": "Карта возможностей", "map_x": "Вакансий/нед (логарифмическая шкала)", "map_y": "Доля <15 откликов",
        "map_note": ("Каждый круг — ниша из рейтинга: правее = больше вакансий, выше = меньше конкуренция, крупнее = выше медиана $/ч "
                     "(пустой круг — нет почасовых данных). Вертикальная черта — 90% интервал доли. Пунктир — медианы этого среза; "
                     "правый верхний угол — где сходятся объём и низкая конкуренция."),
        "decision": "Итог по данным", "best": "Лучший баланс", "tie": "статистическая ничья с: {names}",
        "most_win": "Больше всего «окон» в неделю", "conf": "Уверенность", "conf_high": "высокая", "conf_mid": "средняя", "conf_low": "низкая",
        "why_n": "выборка конкуренции n={n}", "why_ci": "интервал шириной {w} п.п.", "why_tie": "{k} ниш в пределах {g} баллов",
        "why_pay": "оплата по {n} значениям", "positioning": "Рекомендуемое позиционирование",
        "rel_solid": "надёжная выборка", "rel_fair": "средняя выборка", "rel_thin": "мало данных",
        "legend_rel": "Цвет точки под долей: зелёный = n≥15 и интервал ≤30 п.п., жёлтый = n≥8, красный = меньше (это иллюстрация, а не показатель).",
        "title": "Спрос на Upwork по нишам", "snapshot": "Снимок",
        "findings": "Главные выводы", "ranking": "Рейтинг ниш", "actions": "Что делать",
        "caveats": "Ограничения данных", "method": "Методика",
        "col_niche": "Ниша", "col_demand": "Вакансий/нед", "col_avgp": "Ср. откликов",
        "col_low": "Доля <15 откл.", "col_slots": "«Окна»/нед", "col_rate": "Медиана $/ч",
        "col_fixed": "Медиана fixed", "col_score": "Балл", "col_delta": "к прошлому срезу",
        "legend": ("«Окна»/нед — вакансий в неделю с меньше чем 15 откликами: там у нового профиля реальный шанс. "
                   "Балл = 45% спрос (лог) + 35% доля слабой конкуренции + 20% ставка. Под долей — 90% интервал "
                   "Уилсона и размер выборки: если интервалы перекрываются, разница не доказана. "
                   "Под медианами ставок указано число значений (n). Зонтичные строки и строки без выборки откликов показаны для масштаба и не ранжируются. "
                   "Вакансий/нед — нижняя граница (≥): в поиске только открытые вакансии, уже нанятые и закрытые не видны."),
        "title_q": "title", "new": "новая", "ref": "справочная строка: пересекается с поднишами, не ранжируется",
        "fast": "нанимают быстро: взята самая свежая проба (глубокая на {p}% ниже), реальный спрос выше",
        "closed": "{s}% из {n} отслеживаемых вакансий исчезли за {d} дн.",
        "qual": "с надёжным клиентом: {s}% ({w}/нед)", "qual_short": "надёжный клиент: {s}% · {w}/нед",
        "est": "≈{e}/нед с поправкой на рано закрытые вакансии", "half": "половина вакансий закрывается за ~{h} дн ({src})",
        "src_recheck": "повторная проверка", "src_probes": "по пробам", "filled": "уже наняли или сделали оффер: {s}% ({k}/{n})",
        "overlap": "Пересечения ниш", "pair": "Ниши", "shared": "Общих вакансий", "of_smaller": "Доля от меньшей",
        "overlap_note": "Одна и та же вакансия нашлась по обоим запросам. Объёмы пересекающихся строк нельзя складывать; высокая доля заодно показывает, что клиенты заказывают вместе.",
        "speed": "Как быстро приходят отклики", "age": "Возраст вакансии", "jobs": "Вакансий", "under15": "До 15 откликов", "over20": "20+ откликов",
        "age_0-6": "до 6 ч", "age_6-12": "6–12 ч", "age_12-24": "12–24 ч", "age_24-72": "1–3 дня", "age_mature": "3–7 дней (выборка конкуренции)",
        "speed_note": ("Сводно по всем нишам: свежие вакансии с первых страниц, зрелые из выборок конкуренции. "
                       "Где доля «до 15 откликов» падает, поздний отклик теряется среди многих: откликайтесь, пока она высокая."),
        "post": "Когда публикуют вакансии (UTC)", "block": "Часы, UTC", "share": "Доля вакансий",
        "post_note": ("{n} вакансий, опубликованных с {a} по {b}, по часу публикации в UTC. Один срез охватывает всего несколько дней, "
                      "поэтому закономерности по дням недели видны только на повторных срезах."),
        "legend_est": ("≈ — оценка реального потока, если бы вакансии не закрывались до среза (по пробам или по повторной проверке, если она есть); не больше 2× нижней границы и в балл не входит. "
                       "Вакансии, где уже наняли или сделали оффер, не считаются в доле с <15 откликами."),
    },
    "uk": {
        "wk": "/тижд", "ph": "/год",
        "map": "Карта можливостей", "map_x": "Вакансій/тижд (логарифмічна шкала)", "map_y": "Частка <15 відгуків",
        "map_note": ("Кожне коло — ніша з рейтингу: правіше = більше вакансій, вище = менша конкуренція, більше коло = вища медіана $/год "
                     "(порожнє коло — немає погодинних даних). Вертикальна риска — 90% інтервал частки. Пунктир — медіани цього зрізу; "
                     "правий верхній кут — де сходяться обсяг і низька конкуренція."),
        "decision": "Підсумок за даними", "best": "Найкращий баланс", "tie": "статистична нічия з: {names}",
        "most_win": "Найбільше «вікон» на тиждень", "conf": "Впевненість", "conf_high": "висока", "conf_mid": "середня", "conf_low": "низька",
        "why_n": "вибірка конкуренції n={n}", "why_ci": "інтервал шириною {w} в.п.", "why_tie": "{k} ніш у межах {g} балів",
        "why_pay": "оплата за {n} значеннями", "positioning": "Рекомендоване позиціонування",
        "rel_solid": "надійна вибірка", "rel_fair": "середня вибірка", "rel_thin": "мало даних",
        "legend_rel": "Колір точки під часткою: зелений = n≥15 та інтервал ≤30 в.п., жовтий = n≥8, червоний = менше (це ілюстрація, а не показник).",
        "title": "Попит на Upwork за нішами", "snapshot": "Знімок",
        "findings": "Головні висновки", "ranking": "Рейтинг ніш", "actions": "Що робити",
        "caveats": "Обмеження даних", "method": "Методика",
        "col_niche": "Ніша", "col_demand": "Вакансій/тижд", "col_avgp": "Сер. відгуків",
        "col_low": "Частка <15 відг.", "col_slots": "«Вікна»/тижд", "col_rate": "Медіана $/год",
        "col_fixed": "Медіана fixed", "col_score": "Бал", "col_delta": "до минулого зрізу",
        "legend": ("«Вікна»/тижд — вакансій на тиждень, де менше 15 відгуків: там новий профіль має реальний шанс. "
                   "Бал = 45% попит (лог) + 35% частка слабкої конкуренції + 20% ставка. Під часткою — 90% інтервал "
                   "Вілсона й розмір вибірки: якщо інтервали перетинаються, різницю не доведено. "
                   "Під медіанами ставок указано кількість значень (n). Парасолькові рядки та рядки без вибірки відгуків показано для масштабу, вони не ранжуються. "
                   "Вакансій/тижд — нижня межа (≥): у пошуку лише відкриті вакансії, уже найняті й закриті не видно."),
        "title_q": "title", "new": "нова", "ref": "довідковий рядок: перетинається з піднішами, не ранжується",
        "fast": "наймають швидко: взято найсвіжішу пробу (глибока на {p}% нижча), реальний попит вищий",
        "closed": "{s}% із {n} відстежуваних вакансій зникли за {d} дн.",
        "qual": "з надійним клієнтом: {s}% ({w}/тижд)", "qual_short": "надійний клієнт: {s}% · {w}/тижд",
        "est": "≈{e}/тижд з поправкою на рано закриті вакансії", "half": "половина вакансій закривається за ~{h} дн ({src})",
        "src_recheck": "повторна перевірка", "src_probes": "за пробами", "filled": "уже найняли або зробили оффер: {s}% ({k}/{n})",
        "overlap": "Перетини ніш", "pair": "Ніші", "shared": "Спільних вакансій", "of_smaller": "Частка від меншої",
        "overlap_note": "Та сама вакансія знайшлася за обома запитами. Обсяги рядків, що перетинаються, не можна додавати; висока частка заразом показує, що клієнти замовляють разом.",
        "speed": "Як швидко надходять відгуки", "age": "Вік вакансії", "jobs": "Вакансій", "under15": "До 15 відгуків", "over20": "20+ відгуків",
        "age_0-6": "до 6 год", "age_6-12": "6–12 год", "age_12-24": "12–24 год", "age_24-72": "1–3 дні", "age_mature": "3–7 днів (вибірка конкуренції)",
        "speed_note": ("Зведено за всіма нішами: свіжі вакансії з перших сторінок, зрілі з вибірок конкуренції. "
                       "Де частка «до 15 відгуків» падає, пізній відгук губиться серед багатьох: відгукуйтеся, поки вона висока."),
        "post": "Коли публікують вакансії (UTC)", "block": "Години, UTC", "share": "Частка вакансій",
        "post_note": ("{n} вакансій, опублікованих з {a} по {b}, за годиною публікації в UTC. Один зріз охоплює лише кілька днів, "
                      "тому закономірності за днями тижня видно лише на повторних зрізах."),
        "legend_est": ("≈ — оцінка реального потоку, якби вакансії не закривалися до зрізу (за пробами або за повторною перевіркою, якщо вона є); не більше 2× нижньої межі й у бал не входить. "
                       "Вакансії, де вже найняли або зробили оффер, не враховуються в частці з <15 відгуків."),
    },
}


def weekly_velocity(points, snapshot):
    """points: [[offset, created_iso], ...]; offset N = N jobs are newer than that one.

    Only open jobs are listed, so a deep probe (old job) misses everything that was hired or closed
    since: it under-counts, and the more so the faster a niche hires. If the deepest probe is much
    lower than the freshest one, the niche hires fast and the freshest probe is the better estimate.
    Returns (jobs_per_week, decay_pct, fast_hiring).
    """
    pts = []
    for offset, iso in points:
        days = (snapshot - _utc(iso)).total_seconds() / 86400
        if days >= MIN_PROBE_DAYS:  # a probe younger than this is too noisy: it inflated demand 1.5-2x in testing
            pts.append((days, offset / days * 7))
    pts.sort()  # youngest probe first
    if not pts:
        return 0.0, None, False
    mean = statistics.mean(r for _, r in pts)
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 2 or pts[-1][1] <= 0:
        return mean, None, False
    young = statistics.mean(r for d, r in pts if d - pts[0][0] <= 1)
    decay = 1 - pts[-1][1] / young  # how far the deepest probe falls below the freshest
    if decay > DECAY_FLAG:
        return young, round(decay * 100), True
    return mean, round(decay * 100), False


def closure(cur, prev, snap, prev_snap):
    """Share of the previous run's tracked jobs that are no longer listed (hired or closed).

    prev["tracked"] and cur["seen"] hold [short_hash, created_iso] pairs (see jobhash.py). Only
    tracked jobs at least as new as the oldest job seen now are eligible: older ones may simply sit
    beyond the pages scanned this time.
    """
    tracked, seen = (prev or {}).get("tracked"), cur.get("seen")
    if not tracked or not seen:
        return None
    oldest = min(_utc(c) for _, c in seen)
    present = {h for h, _ in seen}
    elig = [h for h, c in tracked if _utc(c) >= oldest]
    if len(elig) < MIN_TRACKED:
        return None
    gone = sum(h not in present for h in elig)
    days = (snap - prev_snap).total_seconds() / 86400
    share = gone / len(elig)
    out = {"closed_share": round(share, 2), "closed_n": len(elig), "closed_days": round(days, 1),
           "lam": None, "half_life_days": None}
    if days > 0:
        # Constant-hazard model: a share s gone after d days means each day a job closes with
        # probability 1 - exp(-lam); capped so a niche that emptied completely stays finite.
        lam = -math.log(1 - min(share, MAX_CLOSED_SHARE)) / days
        out["lam"] = lam
        out["half_life_days"] = round(math.log(2) / lam, 1) if lam > MIN_LAM else None
    return out


def estimate_rate(points, snapshot, lam=None):
    """Posting rate corrected for jobs that closed before the snapshot.

    A job posted a days ago is still listed with probability exp(-lam * a), so the number of jobs
    newer than the probe is N(a) = r * (1 - exp(-lam * a)) / lam, with r the real posting rate per
    day. Fit r (and lam, unless the re-check measured it) on the probes. Returns
    (jobs_per_week, lam_per_day, source) or None when the data cannot support a fit: fewer than two
    probes, probes too close in age (under 3 days apart for two probes, under 2 for three or more), or an unstable fit. The caller caps the result against
    the plain floor from weekly_velocity.
    """
    pts = []
    for offset, iso in points:
        days = (snapshot - _utc(iso)).total_seconds() / 86400
        if days >= MIN_PROBE_DAYS and offset > 0:
            pts.append((days, float(offset)))
    pts.sort()
    # Two probes fix both unknowns exactly, so noise passes straight through: ask for a wider spread then.
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < (3 if len(pts) == 2 else 2):
        return None

    def g(a, lm):
        return a if lm < 1e-9 else (1 - math.exp(-lm * a)) / lm

    def fit(lm):
        # least squares on relative errors: minimise sum(((N - r*g)/N)^2) over r
        num = sum(g(a, lm) / n for a, n in pts)
        den = sum((g(a, lm) / n) ** 2 for a, n in pts)
        r = num / den
        err = math.sqrt(sum(((n - r * g(a, lm)) / n) ** 2 for a, n in pts) / len(pts))
        return r, err

    if lam is not None:
        r, err = fit(lam)
        return r * 7, lam, "recheck"
    best = None
    for i in range(0, 151):  # lam from 0 to 1.5 per day
        lm = i / 100
        r, err = fit(lm)
        if best is None or err < best[2] - 1e-12:
            best = (r, lm, err)
    r, lm, err = best
    if err > FIT_MAX_ERR or lm >= 1.49:  # lam at the grid edge: the probes do not pin it down
        return None
    return r * 7, lm, "probes"


def parse_budgets(items):
    hourly, fixed = [], []
    for b in items:
        b = str(b).replace(",", "").strip()
        if b in ("-", ""):
            continue
        m = re.match(r"\$?([\d.]+)(?:-([\d.]+))?/h", b)
        if m:
            lo = float(m.group(1))
            hi = float(m.group(2) or lo)
            hourly.append((lo + hi) / 2)
            continue
        m = re.match(r"\$([\d.]+)", b)
        if m:
            fixed.append(float(m.group(1)))
    return hourly, fixed


AGE_BUCKETS = [("0-6", 0, 6), ("6-12", 6, 12), ("12-24", 12, 24), ("24-72", 24, 72)]  # hours
MIN_FRESH = 15  # fewer fresh jobs in the whole run than this -> no "how fast proposals arrive" table
MIN_POSTED = 40  # fewer distinct posting times than this -> no posting-hours table
POST_BLOCK = 4  # hours per block in the posting-hours table


def _age_h(snapshot, iso):
    return (snapshot - _utc(iso)).total_seconds() / 3600


def response_window(data):
    """Share of jobs still under 15 proposals (and already at 20+) by job age, pooled over the run.

    Fresh jobs ([created, tier] pairs under 3 days old, from the first pages every run fetches anyway)
    give the young buckets; the mature competition samples give the 3-7 day bucket. Returns a list of
    {"key", "n", "low", "over20"} or None when the run recorded too few fresh jobs.
    """
    snap = _utc(data["snapshot_date"])
    fresh = []
    for n in data["niches"]:
        for item in n.get("fresh") or []:
            try:
                fresh.append((_age_h(snap, item[0]), tier_value(item[1])))
            except (ValueError, TypeError, IndexError):
                continue
    if len(fresh) < MIN_FRESH:
        return None
    out = []
    for key, lo, hi in AGE_BUCKETS:
        vals = [v for a, v in fresh if lo <= a < hi]
        if vals:
            out.append({"key": key, "n": len(vals), "low": sum(v < LOW_LIMIT for v in vals) / len(vals),
                        "over20": sum(v >= 20 for v in vals) / len(vals)})
    mature = [tier_value(t) for n in data["niches"] for t in n.get("tiers", []) if not n.get("umbrella")
              and str(n.get("group", "")).strip().lower() not in UMBRELLA_WORDS]
    if mature:
        out.append({"key": "mature", "n": len(mature), "low": sum(v < LOW_LIMIT for v in mature) / len(mature),
                    "over20": sum(v >= 20 for v in mature) / len(mature)})
    return out


def posting_hours(data):
    """Distribution of posting times (UTC) in POST_BLOCK-hour blocks, from every job date in the run.

    Dates come from fresh jobs, tracked and seen cohorts and velocity probes; duplicates are dropped.
    Returns {"n", "first", "last", "blocks": [share per block]} or None when there are too few dates.
    """
    seen = set()
    for n in data["niches"]:
        for key in ("fresh", "tracked", "seen"):
            for item in n.get(key) or []:
                if isinstance(item, (list, tuple)):
                    seen.add(str(item[0] if key == "fresh" else item[1]))
        for p in n.get("velocity") or []:
            seen.add(str(p[1]))
    times = []
    for s in seen:
        try:
            times.append(_utc(s))
        except ValueError:
            continue
    if len(times) < MIN_POSTED:
        return None
    blocks = [0] * (24 // POST_BLOCK)
    for t in times:
        blocks[t.hour // POST_BLOCK] += 1
    return {"n": len(times), "first": min(times).strftime("%Y-%m-%d"), "last": max(times).strftime("%Y-%m-%d"),
            "blocks": [b / len(times) for b in blocks]}


MIN_OVERLAP_N = 5  # both niches need this many on-topic jobs before their overlap is shown
MIN_OVERLAP = 0.2  # show pairs sharing at least this share of the smaller niche's jobs


def niche_jobs(data, n):
    """Job rows (snapshot v2) found by this niche's title query."""
    q = n.get("title")
    return [j for j in data.get("jobs") or [] if q and q in (j.get("queries") or [])]


def expand_jobs(data):
    """Snapshot v2: build each niche's tiers, budgets, quality, filled, fresh, tracked/seen and relevance
    from the job rows, unless the niche already gives them (v1 lists win). Returns a new dict.

    Competition lists use mature jobs only (3-14 days old); pay uses every on-topic job; quality comes
    from the rule in common.credible, so it no longer depends on the model's judgement.
    """
    if not data.get("jobs"):
        return data
    data = copy.deepcopy(data)
    snap = _utc(data["snapshot_date"])
    for n in data["niches"]:
        js = niche_jobs(data, n)
        if not js:
            continue
        on = [j for j in js if not j.get("off")]
        mature = [j for j in on if j.get("tier") and 3 <= age_days(j, snap) <= 14]
        n.setdefault("tiers", [j["tier"] for j in mature])
        n.setdefault("budgets", [j.get("budget") or "-" for j in on])
        n.setdefault("filled", [j.get("filled") or "" for j in mature])
        quals = [credible(j) for j in mature]
        if mature and all(q is not None for q in quals):
            n.setdefault("quality", quals)
        n.setdefault("fresh", [[j["created"], j["tier"]] for j in on if j.get("tier") and age_days(j, snap) < 3])
        if all(j.get("h") for j in on):
            pairs = [[j["h"], j["created"]] for j in on]
            n.setdefault("tracked", pairs)
            n.setdefault("seen", pairs)
        if "relevance" not in n:
            n["relevance"] = round(len(on) / len(js), 2)
    return data


def overlap_pairs(data):
    """Pairs of ranked niches whose on-topic jobs overlap: [(a, b, shared, n_a, n_b), ...], biggest share first."""
    if not data.get("jobs"):
        return []
    sets = []
    for n in data["niches"]:
        if n.get("umbrella") or str(n.get("group", "")).strip().lower() in UMBRELLA_WORDS:
            continue
        hs = {j.get("h") or id(j) for j in niche_jobs(data, n) if not j.get("off")}
        if len(hs) >= MIN_OVERLAP_N:
            sets.append((n["name"], hs))
    out = []
    for i, (a, sa) in enumerate(sets):
        for b, sb in sets[i + 1:]:
            k = len(sa & sb)
            if k and k / min(len(sa), len(sb)) >= MIN_OVERLAP:
                out.append((a, b, k, len(sa), len(sb)))
    out.sort(key=lambda t: -t[2] / min(t[3], t[4]))
    return out


def analyze(data, prev_data=None):
    data = expand_jobs(data)
    prev_data = expand_jobs(prev_data) if prev_data else prev_data
    snap = _utc(data["snapshot_date"])
    prev_by = {}
    if prev_data:
        for pn in prev_data["niches"]:
            prev_by[pn.get("title") or pn["name"]] = pn
    rows = []
    for n in data["niches"]:
        clo = None
        if prev_data:
            pn = prev_by.get(n.get("title") or n["name"])
            clo = closure(n, pn, snap, _utc(prev_data["snapshot_date"])) if pn else None
        decay, fast = None, False
        demand_est, lam_used, lam_src = None, None, None
        rel = n.get("relevance", 1.0)
        if n.get("velocity_override") is not None:
            demand = float(n["velocity_override"])
        else:
            rate, decay, fast = weekly_velocity(n.get("velocity", []), snap)
            demand = rate * rel
            # Optional correction for jobs that closed before the snapshot (the floor stays the main number).
            est = estimate_rate(n.get("velocity", []), snap, clo["lam"] if clo and clo["lam"] is not None else None)
            if est and rate > 0:
                demand_est = min(est[0], MAX_CORRECTION * rate) * rel
                demand_est = max(demand_est, demand)
                lam_used, lam_src = est[1], est[2]
        half_life = round(math.log(2) / lam_used, 1) if lam_used and lam_used > MIN_LAM else None
        tiers = n.get("tiers", [])
        # Optional parallel list: "hired" / "offer" / "" from each job's job_activity. A job that already
        # hired is listed but is not a real window, so it does not count towards "fewer than 15 proposals".
        filled = n.get("filled")
        has_f = bool(tiers) and isinstance(filled, list) and len(filled) == len(tiers)
        is_open = [not (has_f and str(f) in FILLED_STATES) for f in (filled if has_f else [""] * len(tiers))]
        k = sum(is_low(t) and o for t, o in zip(tiers, is_open))
        filled_n = (len(tiers) - sum(is_open)) if has_f else None
        # Optional parallel list: true when the client looks credible (verified payment, spend
        # history, non-token budget). Weak-client jobs have few proposals because nobody wants them.
        qual = n.get("quality")
        has_q = bool(tiers) and isinstance(qual, list) and len(qual) == len(tiers)
        kq = sum(is_low(t) and bool(q) and o for t, q, o in zip(tiers, qual, is_open)) if has_q else None
        low_q = kq / len(tiers) if has_q else None
        avg_p = statistics.mean(tier_value(t) for t in tiers) if tiers else None
        low = k / len(tiers) if tiers else None
        over50 = sum(tier_value(t) >= 50 for t in tiers) / len(tiers) if tiers else None
        hourly, fixed = parse_budgets(n.get("budgets", []))
        rows.append({
            "name": n["name"], "group": n.get("group", ""), "title": n.get("title", ""),
            "demand_wk": round(demand, 1),
            "avg_proposals": round(avg_p, 1) if avg_p is not None else None,
            "low_comp_share": round(low, 2) if low is not None else None,
            "low_ci": wilson(k, len(tiers)) if tiers else None,
            "share_50plus": round(over50, 2) if over50 is not None else None,
            "open_slots_wk": round(demand * low, 1) if low is not None else None,
            "hourly_median": round(statistics.median(hourly), 1) if hourly else None,
            "fixed_median": round(statistics.median(fixed)) if fixed else None,
            "sample_n": len(tiers), "note": n.get("note", ""),
            "hourly_n": len(hourly), "fixed_n": len(fixed),
            "decay_pct": decay, "fast_hiring": fast,
            "low_quality_share": round(low_q, 2) if low_q is not None else None,
            "quality_slots_wk": round(demand * low_q, 1) if low_q is not None else None,
            "closed_share": clo["closed_share"] if clo else None,
            "closed_n": clo["closed_n"] if clo else None,
            "closed_days": clo["closed_days"] if clo else None,
            "demand_est_wk": round(demand_est, 1) if demand_est is not None else None,
            "half_life_days": half_life, "half_life_src": lam_src if half_life else None,
            "filled_share": round(filled_n / len(tiers), 2) if filled_n is not None else None,
            "filled_n": filled_n,
            # An umbrella query (e.g. "seo") overlaps every sub-niche: show it as a reference row,
            # but keep it out of the ranking and out of the score normalisation.
            "umbrella": bool(n.get("umbrella")) or str(n.get("group", "")).strip().lower() in UMBRELLA_WORDS,
        })
    scored = [r for r in rows if r["avg_proposals"] is not None and not r["umbrella"]]

    def norm(vals):
        lo, hi = min(vals), max(vals)
        return [(v - lo) / (hi - lo) if hi > lo else 0.5 for v in vals]

    # Min-max scaling only means something across a real spread of niches; with 2-3 rows it turns
    # tiny differences into 0-vs-100 scores. Below MIN_SCORED rows, compare the raw metrics instead.
    if len(scored) >= MIN_SCORED:
        rates = [r["hourly_median"] for r in scored if r["hourly_median"]]
        fallback = statistics.median(rates) if rates else 15.0
        d = norm([math.log1p(r["demand_wk"]) for r in scored])
        # If every ranked row has client-quality flags, score on "low competition AND credible client".
        use_q = all(r["low_quality_share"] is not None for r in scored)
        a = norm([r["low_quality_share"] if use_q else r["low_comp_share"] for r in scored])
        p = norm([r["hourly_median"] or fallback for r in scored])
        for r, x, y, z in zip(scored, d, a, p):
            r["score"] = round(100 * (WEIGHTS["demand"] * x + WEIGHTS["low"] * y + WEIGHTS["pay"] * z))
    rows.sort(key=lambda r: (r["umbrella"], r.get("score") is not None, r.get("score") or 0, r["demand_wk"]),
              reverse=True)
    return rows


def attach_previous(rows, prev_rows):
    """Add demand / low-share deltas against an earlier snapshot (matched by title query, then name)."""
    by_title = {r["title"]: r for r in prev_rows if r["title"]}
    by_name = {r["name"]: r for r in prev_rows}
    for r in rows:
        p = by_title.get(r["title"]) or by_name.get(r["name"])
        if not p:
            r["delta"] = None
            continue
        r["delta"] = {
            "demand_pct": round((r["demand_wk"] / p["demand_wk"] - 1) * 100) if p["demand_wk"] else None,
            "low_pp": (round((r["low_comp_share"] - p["low_comp_share"]) * 100)
                       if r["low_comp_share"] is not None and p["low_comp_share"] is not None else None),
        }


CSV_KEYS = ["name", "group", "title", "demand_wk", "fast_hiring", "decay_pct", "avg_proposals",
            "low_comp_share", "low_ci", "share_50plus", "open_slots_wk", "low_quality_share",
            "quality_slots_wk", "hourly_median", "hourly_n", "fixed_median", "fixed_n",
            "closed_share", "closed_n", "closed_days", "demand_est_wk", "half_life_days", "half_life_src",
            "filled_share", "score", "sample_n", "note"]


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(CSV_KEYS + ["demand_change_pct", "low_share_change_pp"])
        for r in rows:
            vals = []
            for k in CSV_KEYS:
                v = r.get(k)
                vals.append(f"{v[0]}-{v[1]}%" if k == "low_ci" and v else ("" if v is None else v))
            d = r.get("delta") or {}
            vals += [d.get("demand_pct", ""), d.get("low_pp", "")]
            w.writerow([csv_safe(v) for v in vals])


def fmt(v, prefix="", suffix=""):
    return "—" if v is None else f"{prefix}{v}{suffix}"


def est_text(r, L):
    """'≈N/wk corrected ... · half of jobs close within ~H d' for a row, or '' when nothing was corrected."""
    e = r.get("demand_est_wk")
    if e is None or e <= r["demand_wk"] * 1.05:
        return ""
    s = L["est"].format(e=e)
    if r.get("half_life_days"):
        s += " · " + L["half"].format(h=r["half_life_days"], src=L["src_" + r["half_life_src"]])
    return s


def filled_text(r, L):
    if r.get("filled_share") is None:
        return ""
    return L["filled"].format(s=round(r["filled_share"] * 100), k=r["filled_n"], n=r["sample_n"])


def speed_rows(rw, L):
    """[(age label, n, under-15 %, 20+ %), ...] for the response-window table."""
    return [(L["age_" + b["key"]], b["n"], round(b["low"] * 100), round(b["over20"] * 100)) for b in rw]


def post_rows(ph):
    """[("00–04", share %), ...] for the posting-hours table."""
    return [(f"{i * POST_BLOCK:02d}–{(i + 1) * POST_BLOCK:02d}", round(v * 100)) for i, v in enumerate(ph["blocks"])]


def extras_html(data, L):
    out = []
    rw = response_window(data)
    if rw:
        def cell(label, v):
            return f'<td class="num" data-label="{esc(label)}"><div class="v">{v}</div></td>'
        trs = "".join(f'<tr><td class="nm">{esc(a)}</td>{cell(L["jobs"], n)}{cell(L["under15"], f"{lo}%")}{cell(L["over20"], f"{o}%")}</tr>'
                      for a, n, lo, o in speed_rows(rw, L))
        out.append(f'<h2>{L["speed"]}</h2><div class="tbl narrow"><table class="small"><thead><tr><th>{L["age"]}</th><th class="num">{L["jobs"]}</th>'
                   f'<th class="num">{L["under15"]}</th><th class="num">{L["over20"]}</th></tr></thead><tbody>{trs}</tbody></table></div>'
                   f'<p class="meta">{L["speed_note"]}</p>')
    ov = overlap_pairs(data)
    if ov:
        trs = "".join(f'<tr><td class="nm">{esc(x)} + {esc(y)}</td><td class="num" data-label="{esc(L["shared"])}"><div class="v">{k}</div></td>'
                      f'<td class="num" data-label="{esc(L["of_smaller"])}"><div class="v">{round(k / min(na, nb) * 100)}%</div></td></tr>'
                      for x, y, k, na, nb in ov)
        out.append(f'<h2>{L["overlap"]}</h2><div class="tbl narrow"><table class="small"><thead><tr><th>{L["pair"]}</th>'
                   f'<th class="num">{L["shared"]}</th><th class="num">{L["of_smaller"]}</th></tr></thead><tbody>{trs}</tbody></table></div>'
                   f'<p class="meta">{L["overlap_note"]}</p>')
    ph = posting_hours(data)
    if ph:
        top = max(ph["blocks"]) or 1
        trs = "".join(f'<tr><td class="nm">{b}</td><td class="num" data-label="{esc(L["share"])}"><div class="v">{v}%</div></td>'
                      f'<td><div class="hbar"><span style="width:{v / (top * 100) * 100:.0f}%"></span></div></td></tr>'
                      for b, v in post_rows(ph))
        out.append(f'<h2>{L["post"]}</h2><div class="tbl narrow"><table class="small"><thead><tr><th>{L["block"]}</th><th class="num">{L["share"]}</th><th></th></tr></thead>'
                   f'<tbody>{trs}</tbody></table></div><p class="meta">{L["post_note"].format(n=ph["n"], a=ph["first"], b=ph["last"])}</p>')
    return "".join(out)


def extras_md(data, L):
    out = []
    rw = response_window(data)
    if rw:
        out += [f"## {L['speed']}", "", f"| {L['age']} | {L['jobs']} | {L['under15']} | {L['over20']} |", "|---|---:|---:|---:|"]
        out += [f"| {a} | {n} | {lo}% | {o}% |" for a, n, lo, o in speed_rows(rw, L)]
        out += ["", f"*{L['speed_note']}*", ""]
    ov = overlap_pairs(data)
    if ov:
        out += [f"## {L['overlap']}", "", f"| {L['pair']} | {L['shared']} | {L['of_smaller']} |", "|---|---:|---:|"]
        out += [f"| {md_text(x)} + {md_text(y)} | {k} | {round(k / min(na, nb) * 100)}% |" for x, y, k, na, nb in ov]
        out += ["", f"*{L['overlap_note']}*", ""]
    ph = posting_hours(data)
    if ph:
        out += [f"## {L['post']}", "", f"| {L['block']} | {L['share']} |", "|---|---:|"]
        out += [f"| {b} | {v}% |" for b, v in post_rows(ph)]
        out += ["", f"*{L['post_note'].format(n=ph['n'], a=ph['first'], b=ph['last'])}*", ""]
    return out


TIE_GAP = 10  # score points: rows closer than this to the leader are a statistical tie
REL_SOLID_N, REL_FAIR_N, REL_SOLID_CI = 15, 8, 30


def reliability(r):
    """'solid' / 'fair' / 'thin' from the competition sample size and the width of its interval."""
    n, ci = r.get("sample_n") or 0, r.get("low_ci")
    width = ci[1] - ci[0] if ci else 100
    if n >= REL_SOLID_N and width <= REL_SOLID_CI:
        return "solid"
    return "fair" if n >= REL_FAIR_N else "thin"


def decision(rows):
    """What the numbers alone say: the best-balanced row, rows tied with it, the most windows, and a confidence level.

    Confidence is rule-based so it reads the same in every run: high = leader has a solid sample, no tie and pay
    from at least 3 values; low = leader's sample is thin or 3+ rows are tied; medium otherwise.
    """
    ranked = [r for r in rows if r.get("score") is not None]
    if not ranked:
        return None
    best = max(ranked, key=lambda r: r["score"])
    ties = [r for r in ranked if r is not best and best["score"] - r["score"] < TIE_GAP]
    win = max((r for r in ranked if r.get("open_slots_wk") is not None), key=lambda r: r["open_slots_wk"], default=None)
    rel = reliability(best)
    pay_n = max(best.get("hourly_n") or 0, best.get("fixed_n") or 0)
    if rel == "thin" or len(ties) >= 2:
        conf = "low"
    elif rel == "solid" and not ties and pay_n >= 3:
        conf = "high"
    else:
        conf = "mid"
    ci = best.get("low_ci")
    return {"best": best, "ties": ties, "win": win, "conf": conf, "pay_n": pay_n,
            "ci_w": ci[1] - ci[0] if ci else None}


def decision_html(dec, ins, L):
    if not dec:
        return ""
    b = dec["best"]
    why = [L["why_n"].format(n=b["sample_n"])]
    if dec["ci_w"] is not None:
        why.append(L["why_ci"].format(w=dec["ci_w"]))
    if dec["ties"]:
        why.append(L["why_tie"].format(k=len(dec["ties"]) + 1, g=TIE_GAP))
    why.append(L["why_pay"].format(n=dec["pay_n"]))
    low = "—" if b["low_comp_share"] is None else f'{round(b["low_comp_share"] * 100)}%'
    nums = f'≥{b["demand_wk"]}{L["wk"]} · {low} &lt;15 · {fmt(b["hourly_median"], "$")}{L["ph"]}'
    tie = (f'<div class="meta">{esc(L["tie"].format(names=", ".join(r["name"] for r in dec["ties"])))}</div>'
           if dec["ties"] else "")
    win = ""
    if dec["win"] is not None and dec["win"] is not b:
        win = (f'<div class="card"><div class="k">{L["most_win"]}</div><div class="v">{esc(dec["win"]["name"])}</div>'
               f'<div class="meta">{dec["win"]["open_slots_wk"]}{L["wk"]}</div></div>')
    pos = ins.get("positioning")
    pos_html = (f'<div class="card wide"><div class="k">{L["positioning"]}</div><div class="v">{safe_html(pos)}</div></div>'
                if pos else "")
    return (f'<h2>{L["decision"]}</h2><div class="cards">{pos_html}'
            f'<div class="card"><div class="k">{L["best"]}</div><div class="v">{esc(b["name"])}</div><div class="meta">{nums}</div>{tie}</div>'
            f'{win}<div class="card"><div class="k">{L["conf"]}</div><div class="v"><span class="conf {dec["conf"]}">'
            f'{L["conf_" + dec["conf"]]}</span></div><div class="meta">{esc("; ".join(why))}</div></div></div>')


def decision_md(dec, ins, L):
    if not dec:
        return []
    b = dec["best"]
    out = [f"## {L['decision']}", ""]
    if ins.get("positioning"):
        out.append(f"- **{L['positioning']}:** {md_text(ins['positioning'])}")
    low = "—" if b["low_comp_share"] is None else f"{round(b['low_comp_share'] * 100)}%"
    line = f"- **{L['best']}:** {md_text(b['name'])} (≥{b['demand_wk']}{L['wk']}, {low} <15, {fmt(b['hourly_median'], '$')}{L['ph']})"
    if dec["ties"]:
        line += "; " + md_text(L["tie"].format(names=", ".join(r["name"] for r in dec["ties"])))
    out.append(line)
    if dec["win"] is not None and dec["win"] is not b:
        out.append(f"- **{L['most_win']}:** {md_text(dec['win']['name'])} ({dec['win']['open_slots_wk']}{L['wk']})")
    why = [L["why_n"].format(n=b["sample_n"])]
    if dec["ci_w"] is not None:
        why.append(L["why_ci"].format(w=dec["ci_w"]))
    if dec["ties"]:
        why.append(L["why_tie"].format(k=len(dec["ties"]) + 1, g=TIE_GAP))
    why.append(L["why_pay"].format(n=dec["pay_n"]))
    out += [f"- **{L['conf']}:** {L['conf_' + dec['conf']]} ({'; '.join(why)})", ""]
    return out


def opportunity_svg(rows, L):
    """Bubble chart: x = jobs/week (log), y = share under 15 with its interval, size = median $/h. Ranked rows only."""
    pts = [r for r in rows if r.get("score") is not None and r["low_comp_share"] is not None and r["demand_wk"] > 0]
    if len(pts) < 3:
        return ""
    W, H, ml, mr, mt, mb = 760, 400, 56, 24, 16, 46
    lo_d, hi_d = min(r["demand_wk"] for r in pts), max(r["demand_wk"] for r in pts)
    lx0, lx1 = math.log10(lo_d) - 0.1, math.log10(hi_d) + 0.1
    ymax = min(100, max(10, math.ceil(max((r["low_ci"] or (0, 0))[1] for r in pts) / 10) * 10))

    def X(d):
        return ml + (math.log10(d) - lx0) / (lx1 - lx0) * (W - ml - mr)

    def Y(p):
        return mt + (1 - p / ymax) * (H - mt - mb)
    rates = [r["hourly_median"] for r in pts if r["hourly_median"] is not None]
    rmin, rmax = (min(rates), max(rates)) if rates else (0, 0)
    out = [f'<svg class="omap" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(L["map"])}">']
    for p in range(0, ymax + 1, 10 if ymax <= 60 else 20):
        out.append(f'<line class="grid" x1="{ml}" x2="{W - mr}" y1="{Y(p):.1f}" y2="{Y(p):.1f}"/>'
                   f'<text class="ax" x="{ml - 6}" y="{Y(p) + 4:.1f}" text-anchor="end">{p}%</text>')
    for d in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if lx0 <= math.log10(d) <= lx1:
            out.append(f'<line class="grid" x1="{X(d):.1f}" x2="{X(d):.1f}" y1="{mt}" y2="{H - mb}"/>'
                       f'<text class="ax" x="{X(d):.1f}" y="{H - mb + 16}" text-anchor="middle">{d}</text>')
    md_ = statistics.median(r["demand_wk"] for r in pts)
    ml_ = statistics.median(r["low_comp_share"] for r in pts) * 100
    out.append(f'<line class="med" x1="{X(md_):.1f}" x2="{X(md_):.1f}" y1="{mt}" y2="{H - mb}"/>'
               f'<line class="med" x1="{ml}" x2="{W - mr}" y1="{Y(ml_):.1f}" y2="{Y(ml_):.1f}"/>')
    out.append(f'<text class="ax" x="{(ml + W - mr) / 2}" y="{H - 8}" text-anchor="middle">{esc(L["map_x"])}</text>'
               f'<text class="ax" transform="translate(14 {(mt + H - mb) / 2}) rotate(-90)" text-anchor="middle">{esc(L["map_y"])}</text>')
    for r in sorted(pts, key=lambda r: -(r["hourly_median"] or 0)):
        x, y = X(r["demand_wk"]), Y(r["low_comp_share"] * 100)
        if r["low_ci"]:
            out.append(f'<line class="ci" x1="{x:.1f}" x2="{x:.1f}" y1="{Y(min(ymax, r["low_ci"][1])):.1f}" y2="{Y(r["low_ci"][0]):.1f}"/>')
        rate = r["hourly_median"]
        rad = 6 if rate is None or rmax == rmin else 6 + 12 * math.sqrt((rate - rmin) / (rmax - rmin))
        cls = "dot" if rate is not None else "dot empty"
        tip = f'{r["name"]}: ≥{r["demand_wk"]}{L["wk"]}, {round(r["low_comp_share"] * 100)}% <15, {fmt(rate, "$")}{L["ph"]}'
        out.append(f'<circle class="{cls}" cx="{x:.1f}" cy="{y:.1f}" r="{rad:.1f}"><title>{esc(tip)}</title></circle>')
        name = r["name"] if len(r["name"]) <= 26 else r["name"][:25] + "…"
        left = x > W * 0.72
        out.append(f'<text class="lb" x="{x + (-rad - 4 if left else rad + 4):.1f}" y="{y + 4:.1f}" '
                   f'text-anchor="{"end" if left else "start"}">{esc(name)}</text>')
    out.append("</svg>")
    return (f'<h2>{L["map"]}</h2><div class="mapbox">{"".join(out)}</div><p class="meta">{L["map_note"]}</p>')


def render_html(rows, data, ins, lang, path, has_prev):
    L = LABELS[lang]
    max_d = max((r["demand_wk"] for r in rows), default=1) or 1
    trs = []
    rank = 0
    for r in rows:
        score = r.get("score")
        if score is not None:
            rank += 1
        bar = int(r["demand_wk"] / max_d * 100)
        low = r["low_comp_share"]
        cls = "" if low is None else ("good" if low >= 0.35 else "mid" if low >= 0.2 else "bad")
        ci = r.get("low_ci")
        rel = reliability(r)
        ci_html = (f'<div class="sub"><span class="rel {rel}" title="{esc(L["rel_" + rel])}">●</span> '
                   f'{ci[0]}–{ci[1]}% · n={r["sample_n"]}</div>') if ci else ""
        sub = f'{esc(r["group"])} · {L["title_q"]}: «{esc(r["title"])}»'
        if r["umbrella"]:
            sub += f' · {L["ref"]}'
        if r["note"]:
            sub += f' · {esc(r["note"])}'
        # Long flags go under the niche name, so the number columns stay narrow and the table fits the page.
        flags = ""
        if r["fast_hiring"]:
            flags += f'<div class="flag">{L["fast"].format(p=r["decay_pct"])}</div>'
        if r["closed_share"] is not None:
            flags += (f'<div class="flag">{L["closed"].format(s=round(r["closed_share"] * 100), n=r["closed_n"], d=r["closed_days"])}</div>')
        slots_sub = ""
        if r["low_quality_share"] is not None:
            slots_sub = f'<div class="sub">{L["qual_short"].format(s=round(r["low_quality_share"] * 100), w=r["quality_slots_wk"])}</div>'

        def pay(v, k, prefix="$"):
            n_ = r[k]
            return (f'{fmt(v, prefix)}<div class="sub">n={n_}</div>' if v is not None else "—")

        def td(label, inner, cls="num"):
            return f'<td class="{cls}" data-label="{esc(label)}"><div class="v">{inner}</div></td>'
        delta_td = ""
        if has_prev:
            d = r.get("delta")
            if d is None:
                delta_td = td(L["col_delta"], f'<span class="sub">{L["new"]}</span>')
            else:
                parts = []
                if d["demand_pct"] is not None:
                    parts.append(f'{d["demand_pct"]:+d}%')
                if d["low_pp"] is not None:
                    parts.append(f'<span class="sub">{d["low_pp"]:+d} pp</span>')
                delta_td = td(L["col_delta"], "<br>".join(parts) or "—")
        trs.append(
            f'<tr><td class="num rk">{rank if score is not None else ""}</td>'
            f'<td class="niche"><div class="nm">{esc(r["name"])}</div><div class="sub">{sub}</div>{flags}</td>'
            + td(L["col_demand"], f'≥{r["demand_wk"]}' + (f'<div class="sub">{est_text(r, L)}</div>' if est_text(r, L) else "")
                 + f'<div class="bar"><span style="width:{bar}%"></span></div>')
            + td(L["col_avgp"], fmt(r["avg_proposals"]))
            + td(L["col_low"], f'<span class="pill {cls}">{fmt(None if low is None else round(low * 100), suffix="%")}</span>{ci_html}'
                 + (f'<div class="sub">{filled_text(r, L)}</div>' if filled_text(r, L) else ""))
            + td(L["col_slots"], f'{fmt(r["open_slots_wk"])}{slots_sub}')
            + td(L["col_rate"], pay(r["hourly_median"], "hourly_n"))
            + td(L["col_fixed"], pay(r["fixed_median"], "fixed_n"))
            + delta_td
            + td(L["col_score"], f'<b>{fmt(score)}</b>')
            + '</tr>'
        )

    def lst(key):
        items = ins.get(key) or []
        return "".join(f"<li>{safe_html(x)}</li>" for x in items)

    def section(key, title):
        return f"<h2>{title}</h2><ul>{lst(key)}</ul>" if ins.get(key) else ""

    cards = "".join(
        f'<div class="card"><div class="k">{esc(c.get("k", ""))}</div><div class="v">{safe_html(c.get("v", ""))}</div>'
        f'<div class="meta">{safe_html(c.get("meta", ""))}</div></div>' for c in ins.get("cards", []))
    title = safe_html(ins.get("title") or (L["title"] + (f': {data["niche"]}' if data.get("niche") else "")))
    delta_th = f'<th class="num">{L["col_delta"]}</th>' if has_prev else ""
    side = "".join(x for x in (section("actions", L["actions"]), section("caveats", L["caveats"])) if x)
    doc = f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(L['title'])}</title>
<style>
:root{{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e3de;--acc:#2f6f4f;--accs:#d9ebe1;--mid:#f3e6c4;--bad:#f4d6d2}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151614;--card:#1e201d;--ink:#ecebe6;--mute:#9b9a94;--line:#33352f;--acc:#7cc29b;--accs:#23402f;--mid:#4a3f22;--bad:#4a2a26}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:28px 16px 60px}}
h1{{font-size:28px;margin:0 0 4px}}h2{{font-size:19px;margin:34px 0 10px}}.meta{{color:var(--mute);font-size:13px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:20px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}}
.card .k{{font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}}.card .v{{font-size:20px;font-weight:650;margin:4px 0}}
.tbl{{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}}
table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{padding:9px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
tbody tr:last-child td{{border-bottom:0}}
th{{font-size:11.5px;line-height:1.3;color:var(--mute);font-weight:600;background:var(--card);vertical-align:bottom}}
td.num,th.num{{text-align:right}}td.num{{white-space:nowrap}}td.num .sub{{white-space:normal;min-width:64px}}
td.niche{{min-width:180px}}.rk{{color:var(--mute)}}
.nm{{font-weight:600;overflow-wrap:anywhere}}.sub{{font-size:12px;line-height:1.35;color:var(--mute);overflow-wrap:anywhere}}
.flag{{font-size:12px;line-height:1.35;color:var(--ink);background:var(--mid);border-radius:6px;padding:2px 6px;margin-top:4px;display:inline-block}}
.bar{{width:56px;height:5px;background:var(--line);border-radius:3px;margin:5px 0 0 auto}}.bar span{{display:block;height:100%;background:var(--acc);border-radius:3px}}
@media(max-width:820px){{
 .tbl{{border:0;background:none;overflow:visible}}table,tbody,tr,td{{display:block;width:100%}}thead{{display:none}}
 tr{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:6px 12px;margin-bottom:10px}}
 td{{border:0;padding:5px 0}}td.niche{{min-width:0;padding-bottom:8px;border-bottom:1px solid var(--line)}}td.rk:empty{{display:none}}
 td.rk::before{{content:"#"}}td.rk{{text-align:left;font-size:12px;padding-bottom:0}}
 td[data-label]{{display:flex;justify-content:space-between;gap:12px;white-space:normal}}
 td[data-label]::before{{content:attr(data-label);color:var(--mute);font-size:12.5px;text-align:left;flex:0 0 46%}}
 td[data-label] .v{{text-align:right;min-width:0}}td[data-label] .sub{{min-width:0}}.bar{{display:none}}
}}
.pill{{padding:2px 8px;border-radius:10px}}.pill.good{{background:var(--accs)}}.pill.mid{{background:var(--mid)}}.pill.bad{{background:var(--bad)}}
ul{{padding-left:20px}}li{{margin:6px 0}}code{{background:var(--line);padding:1px 5px;border-radius:4px;font-size:13px}}
table.small{{font-size:13.5px}}.tbl.narrow{{max-width:620px}}.hbar{{width:160px;height:6px;background:var(--line);border-radius:3px}}.hbar span{{display:block;height:100%;background:var(--acc);border-radius:3px}}
.rel{{font-size:10px}}.rel.solid{{color:#2f8f5b}}.rel.fair{{color:#c9932b}}.rel.thin{{color:#c4553f}}
.conf{{padding:2px 10px;border-radius:10px}}.conf.high{{background:var(--accs)}}.conf.mid{{background:var(--mid)}}.conf.low{{background:var(--bad)}}
.card.wide{{grid-column:1/-1}}.card.wide .v{{font-size:17px;font-weight:600}}
.mapbox{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px;overflow-x:auto}}.omap{{display:block;width:100%;min-width:560px;height:auto}}
.omap .grid{{stroke:var(--line)}}.omap .med{{stroke:var(--mute);stroke-dasharray:4 4}}.omap .ax{{fill:var(--mute);font-size:11px}}
.omap .ci{{stroke:var(--acc);stroke-width:2;opacity:.45}}.omap .dot{{fill:var(--acc);fill-opacity:.35;stroke:var(--acc);stroke-width:1.5}}
.omap .dot.empty{{fill:none}}.omap .lb{{fill:var(--ink);font-size:11.5px;paint-order:stroke;stroke:var(--card);stroke-width:3px}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}@media(max-width:760px){{.two{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>{title}</h1>
<div class="meta">{L['snapshot']} {esc(data['snapshot_date'][:10])} · {esc(data.get('source', ''))}</div>
{f'<div class="cards">{cards}</div>' if cards else ''}
{section('findings', L['findings'])}
{decision_html(decision(rows), ins, L)}
<h2>{L['ranking']}</h2>
<div class="tbl"><table><thead><tr><th class="num rk">#</th><th>{L['col_niche']}</th><th class="num">{L['col_demand']}</th><th class="num">{L['col_avgp']}</th><th class="num">{L['col_low']}</th><th class="num">{L['col_slots']}</th><th class="num">{L['col_rate']}</th><th class="num">{L['col_fixed']}</th>{delta_th}<th class="num">{L['col_score']}</th></tr></thead>
<tbody>{''.join(trs)}</tbody></table></div>
<p class="meta">{L['legend']}{(' ' + L['legend_est']) if any(est_text(r, L) or filled_text(r, L) for r in rows) else ''} {L['legend_rel']}</p>
{opportunity_svg(rows, L)}
{extras_html(data, L)}
{safe_html(ins.get('changes_html', ''))}
{f'<div class="two">{side}</div>' if side else ''}
{section('method', L['method'])}
</div></body></html>"""
    Path(path).write_text(doc, encoding="utf-8")


def render_md(rows, data, ins, lang, path, has_prev):
    """Markdown twin of the HTML report: same cards, findings, ranking table and notes."""
    L = LABELS[lang]
    title = md_text(ins.get("title") or (L["title"] + (f': {data["niche"]}' if data.get("niche") else "")))
    out = [f"# {title}", "", f"{L['snapshot']} {data['snapshot_date'][:10]} · {md_text(data.get('source', ''))}", ""]
    for c in ins.get("cards", []):
        out.append(f"- **{md_text(c.get('k', ''))}:** {md_text(c.get('v', ''))} — {md_text(c.get('meta', ''))}")
    if ins.get("cards"):
        out.append("")

    def bullets(key, head):
        if ins.get(key):
            out.extend([f"## {head}", ""] + [f"- {md_text(x)}" for x in ins[key]] + [""])

    bullets("findings", L["findings"])
    out.extend(decision_md(decision(rows), ins, L))
    head = ["#", L["col_niche"], L["col_demand"], L["col_avgp"], L["col_low"], L["col_slots"], L["col_rate"], L["col_fixed"]]
    if has_prev:
        head.append(L["col_delta"])
    head.append(L["col_score"])
    out.extend([f"## {L['ranking']}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)])
    rank = 0
    for r in rows:
        if r.get("score") is not None:
            rank += 1
        flags = []
        if r["fast_hiring"]:
            flags.append(L["fast"].format(p=r["decay_pct"]))
        if r["closed_share"] is not None:
            flags.append(L["closed"].format(s=round(r["closed_share"] * 100), n=r["closed_n"], d=r["closed_days"]))
        if r["umbrella"]:
            flags.append(L["ref"])
        if r["note"]:
            flags.append(md_text(r["note"]))
        name = f"**{md_text(r['name'])}**" + (f"<br>{'; '.join(flags)}" if flags else "")
        low = "—"
        if r["low_comp_share"] is not None:
            low = f"{round(r['low_comp_share'] * 100)}%"
            if r.get("low_ci"):
                low += f" ({r['low_ci'][0]}–{r['low_ci'][1]}%, n={r['sample_n']})"
                if reliability(r) == "thin":
                    low += f", {L['rel_thin']}"
        slots = fmt(r["open_slots_wk"])
        if r["low_quality_share"] is not None:
            slots += f" ({L['qual'].format(s=round(r['low_quality_share'] * 100), w=r['quality_slots_wk'])})"
        pay = lambda v, k: f"${v} (n={r[k]})" if v is not None else "—"
        if est_text(r, L):
            name_dem = f"≥{r['demand_wk']}<br>{est_text(r, L)}"
        else:
            name_dem = f"≥{r['demand_wk']}"
        if filled_text(r, L):
            low += f"<br>{filled_text(r, L)}"
        cells = [str(rank) if r.get("score") is not None else "", name, name_dem, fmt(r["avg_proposals"]),
                 low, slots, pay(r["hourly_median"], "hourly_n"), pay(r["fixed_median"], "fixed_n")]
        if has_prev:
            d = r.get("delta")
            if d is None:
                cells.append(L["new"])
            else:
                bits = []
                if d["demand_pct"] is not None:
                    bits.append(f"{d['demand_pct']:+d}%")
                if d["low_pp"] is not None:
                    bits.append(f"{d['low_pp']:+d} pp")
                cells.append(", ".join(bits) or "—")
        cells.append(f"**{fmt(r.get('score'))}**")
        out.append("| " + " | ".join(cells) + " |")
    est_note = (" " + L["legend_est"]) if any(est_text(r, L) or filled_text(r, L) for r in rows) else ""
    out.extend(["", f"*{L['legend']}{est_note}*", ""])
    out.extend(extras_md(data, L))
    bullets("actions", L["actions"])
    bullets("caveats", L["caveats"])
    bullets("method", L["method"])
    Path(path).write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def _quartiles(vals):
    if not vals:
        return None
    v = sorted(vals)
    q = lambda f: round(v[min(len(v) - 1, int(f * len(v)))], 1)  # noqa: E731
    return {"n": len(v), "q1": q(0.25), "median": round(statistics.median(v), 1), "q3": q(0.75)}


def facts(data, rows):
    """Numbers for the insights file, pooled over all on-topic jobs (umbrella-only jobs excluded, each job once).

    Every figure an insights card or finding quotes should come from here or from the table, so the text never
    rests on mental arithmetic. Pooled shares mix sub-niches of different size: quote them as "of the jobs read".
    """
    snap = _utc(data["snapshot_date"])
    sub_q = {n.get("title") for n in data["niches"]
             if not (n.get("umbrella") or str(n.get("group", "")).strip().lower() in UMBRELLA_WORDS)}
    seen, on, off = set(), [], 0
    for j in data.get("jobs") or []:
        if not sub_q & set(j.get("queries") or []) or (j.get("h") or id(j)) in seen:
            continue
        seen.add(j.get("h") or id(j))
        if j.get("off"):
            off += 1
        else:
            on.append(j)
    mature = [j for j in on if is_mature(j, snap)]
    open_m = [j for j in mature if j.get("filled") != "hired"]

    def shares(js):
        n = len(js)
        if not n:
            return {"n": 0}
        k = sum(is_low(j["tier"]) for j in js)
        return {"n": n, "under15": k, "under15_pct": round(k / n * 100), "under15_ci90": wilson(k, n),
                "over50_pct": round(sum(tier_value(j["tier"]) >= 50 for j in js) / n * 100),
                "20_50_pct": round(sum(35 <= tier_value(j["tier"]) < 50 for j in js) / n * 100)}
    budgets = [parse_budget(j.get("budget")) for j in on]
    hourly = [b["mid"] for b in budgets if b and b["kind"] == "hourly"]
    fixed = [b["value"] for b in budgets if b and b["kind"] == "fixed"]
    cred = [credible(j) for j in on]
    return {
        "snapshot_date": data["snapshot_date"],
        "jobs_read": len(seen), "off_topic": off, "on_topic": len(on),
        "all_on_topic": shares(on), "mature_open": shares(open_m),
        "hired_still_listed_pct": round(sum(j.get("filled") == "hired" for j in mature) / len(mature) * 100) if mature else None,
        "credible_pct": round(sum(bool(c) for c in cred) / len(cred) * 100) if cred and None not in cred else None,
        "hourly": _quartiles(hourly) and {**_quartiles(hourly), "under10": sum(x < 10 for x in hourly),
                                          "40plus": sum(x >= 40 for x in hourly)},
        "fixed": _quartiles(fixed) and {**_quartiles(fixed), "le100": sum(x <= 100 for x in fixed),
                                        "ge1000": sum(x >= 1000 for x in fixed)},
        "rows": [{"name": r["name"], "jobs_wk": r["demand_wk"], "under15": r["low_comp_share"], "ci90": r.get("low_ci"),
                  "over50": r["share_50plus"], "hourly_median": r["hourly_median"], "fixed_median": r["fixed_median"],
                  "n": r["sample_n"], "fast_hiring": r["fast_hiring"]} for r in rows],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--insights")
    ap.add_argument("--previous", help="earlier snapshot JSON to compare against")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--out", default="report")
    ap.add_argument("--facts", action="store_true",
                    help="also print pooled numbers (JSON) to quote in the insights file")
    a = ap.parse_args()

    data = expand_jobs(json.loads(Path(a.snapshot).read_text(encoding="utf-8")))
    prev = expand_jobs(json.loads(Path(a.previous).read_text(encoding="utf-8"))) if a.previous else None
    rows = analyze(data, prev)
    if prev:
        attach_previous(rows, analyze(prev))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = "upwork_niche_demand_" + data["snapshot_date"][:10]
    write_csv(rows, out / f"{stem}.csv")
    ins = json.loads(Path(a.insights).read_text(encoding="utf-8")) if a.insights else {}
    render_html(rows, data, ins, a.lang, out / f"{stem}.html", bool(a.previous))
    render_md(rows, data, ins, a.lang, out / f"{stem}.md", bool(a.previous))

    print(f"{'score':>5} {'jobs/wk':>8} {'avgP':>6} {'<15':>5} {'90% CI':>9} {'50+':>5} {'win/wk':>7} {'$/h':>6} {'fixed':>6}  name")
    for r in rows:
        ci = f"{r['low_ci'][0]}-{r['low_ci'][1]}" if r.get("low_ci") else "-"
        flag = " [fast hiring]" if r["fast_hiring"] else ""
        if r["closed_share"] is not None:
            flag += f" [closed {round(r['closed_share'] * 100)}% in {r['closed_days']}d]"
        print(f"{fmt(r.get('score')):>5} {r['demand_wk']:>8} {fmt(r['avg_proposals']):>6} "
              f"{fmt(r['low_comp_share']):>5} {ci:>9} {fmt(r['share_50plus']):>5} {fmt(r['open_slots_wk']):>7} "
              f"{fmt(r['hourly_median']):>6} {fmt(r['fixed_median']):>6}  {r['name']} (n={r['sample_n']}){flag}")
    if not any(r.get("score") is not None for r in rows):
        print(f"\nNote: fewer than {MIN_SCORED} sub-niches with samples, so no composite score. "
              "Compare jobs/week, share <15 (with its interval) and pay directly.")
    if a.facts:
        print("\nFACTS " + json.dumps(facts(data, rows), ensure_ascii=False, indent=1))
    print(f"\nWrote {out / (stem + '.html')}, {out / (stem + '.md')} and {out / (stem + '.csv')}")


if __name__ == "__main__":
    main()
