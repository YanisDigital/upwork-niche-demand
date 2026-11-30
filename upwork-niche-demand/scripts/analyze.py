"""Rank Upwork sub-niches by demand, competition and pay from a snapshot JSON.

Usage:
    python analyze.py data/niches_YYYY-MM-DD.json [--insights data/insights_YYYY-MM-DD.json]
                      [--previous data/niches_OLDER.json] [--lang en|ru|uk] [--out report]

Writes <out>/upwork_niche_demand_<date>.csv and .html and prints the ranked table.
Standard library only. See references/snapshot-schema.md for input formats.
"""
import argparse
import csv
import html
import json
import math
import re
import statistics
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

# Midpoints of Upwork proposal tiers (Basic plan shows only the tier).
TIER_MID = {"<5": 2.5, "5-10": 7.5, "10-15": 12.5, "15-20": 17.5, "20-50": 35.0, "50+": 60.0}
LOW_LIMIT = 15  # fewer than 15 proposals = a realistic chance to be noticed
WEIGHTS = {"demand": 0.45, "low": 0.35, "pay": 0.20}
MIN_SCORED = 5  # fewer ranked rows than this -> no composite score
# A row is an umbrella if its group is one of these words (en/ru/uk) or it sets "umbrella": true.
UMBRELLA_WORDS = {"umbrella", "зонтик", "зонтичная", "парасолька", "парасолькова"}

LABELS = {
    "en": {
        "title": "Upwork niche demand", "snapshot": "Snapshot",
        "findings": "Key findings", "ranking": "Sub-niche ranking", "actions": "What to do",
        "caveats": "Data limitations", "method": "Method",
        "col_niche": "Sub-niche", "col_demand": "Jobs/week", "col_avgp": "Avg proposals",
        "col_low": "Share <15 prop.", "col_slots": "Windows/week", "col_rate": "Median $/h",
        "col_fixed": "Median fixed", "col_score": "Score", "col_delta": "vs previous",
        "legend": ("Windows/week = jobs per week with fewer than 15 proposals, where a new profile has a real chance. "
                   "Score = 45% demand (log) + 35% low-competition share + 20% hourly rate. Under the share: 90% Wilson "
                   "interval and sample size; overlapping intervals mean the difference is not proven. "
                   "Pay medians show how many values they rest on (n). Umbrella rows and rows without a proposal sample are shown for scale and not ranked."),
        "title_q": "title", "new": "new", "ref": "reference row, overlaps the sub-niches, not ranked",
    },
    "ru": {
        "title": "Спрос на Upwork по нишам", "snapshot": "Снимок",
        "findings": "Главные выводы", "ranking": "Рейтинг ниш", "actions": "Что делать",
        "caveats": "Ограничения данных", "method": "Методика",
        "col_niche": "Ниша", "col_demand": "Вакансий/нед", "col_avgp": "Ср. откликов",
        "col_low": "Доля <15 откл.", "col_slots": "«Окна»/нед", "col_rate": "Медиана $/ч",
        "col_fixed": "Медиана fixed", "col_score": "Балл", "col_delta": "к прошлому срезу",
        "legend": ("«Окна»/нед — вакансий в неделю с меньше чем 15 откликами: там у нового профиля реальный шанс. "
                   "Балл = 45% спрос (лог) + 35% доля слабой конкуренции + 20% ставка. Под долей — 90% интервал "
                   "Уилсона и размер выборки: если интервалы перекрываются, разница не доказана. "
                   "Под медианами ставок указано число значений (n). Зонтичные строки и строки без выборки откликов показаны для масштаба и не ранжируются."),
        "title_q": "title", "new": "новая", "ref": "справочная строка: пересекается с поднишами, не ранжируется",
    },
    "uk": {
        "title": "Попит на Upwork за нішами", "snapshot": "Знімок",
        "findings": "Головні висновки", "ranking": "Рейтинг ніш", "actions": "Що робити",
        "caveats": "Обмеження даних", "method": "Методика",
        "col_niche": "Ніша", "col_demand": "Вакансій/тижд", "col_avgp": "Сер. відгуків",
        "col_low": "Частка <15 відг.", "col_slots": "«Вікна»/тижд", "col_rate": "Медіана $/год",
        "col_fixed": "Медіана fixed", "col_score": "Бал", "col_delta": "до минулого зрізу",
        "legend": ("«Вікна»/тижд — вакансій на тиждень, де менше 15 відгуків: там новий профіль має реальний шанс. "
                   "Бал = 45% попит (лог) + 35% частка слабкої конкуренції + 20% ставка. Під часткою — 90% інтервал "
                   "Вілсона й розмір вибірки: якщо інтервали перетинаються, різницю не доведено. "
                   "Під медіанами ставок указано кількість значень (n). Парасолькові рядки та рядки без вибірки відгуків показано для масштабу, вони не ранжуються."),
        "title_q": "title", "new": "нова", "ref": "довідковий рядок: перетинається з піднішами, не ранжується",
    },
}


# --- Output safety -------------------------------------------------------------------------
# Insights text is written by Claude after reading job posts, which are untrusted third-party
# content. Allow only simple formatting markup in the report so nothing copied from a post can
# run script when the HTML is opened.
ALLOWED_TAGS = {"b", "strong", "i", "em", "code", "br", "p", "ul", "ol", "li", "h2", "h3",
                "div", "span", "small", "table", "thead", "tbody", "tr", "th", "td"}
VOID_TAGS = {"br"}
SAFE_STYLE = re.compile(r"^[\w\s:;%.#,()-]*$")


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0  # depth inside <script>/<style>, whose content is dropped

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
            return
        if self.skip or tag not in ALLOWED_TAGS:
            return
        kept = []
        for k, v in attrs:
            if v is None:
                continue
            low = v.lower()
            if k == "class" or (k == "style" and SAFE_STYLE.match(v) and "url" not in low and "expression" not in low):
                kept.append(f' {k}="{html.escape(v, quote=True)}"')
        self.out.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))


def safe_html(s):
    """Keep simple formatting tags (class/style attributes only); escape or drop everything else."""
    p = _Sanitizer()
    p.feed(str(s))
    p.close()
    return "".join(p.out)


def csv_safe(v):
    """Stop spreadsheet formula injection: text cells starting with = + - @ are prefixed with '."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def tier_value(t):
    """Tier string or exact count string -> estimated proposals."""
    t = str(t).strip()
    if t in TIER_MID:
        return TIER_MID[t]
    return float(t)  # exact count from Freelancer Plus


def is_low(t):
    return tier_value(t) < LOW_LIMIT


def weekly_velocity(points, snapshot):
    """points: [[offset, created_iso], ...]; offset N = N jobs are newer than that one."""
    rates = []
    for offset, iso in points:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        days = (snapshot - dt).total_seconds() / 86400
        if days > 0.5:
            rates.append(offset / days * 7)
    return statistics.mean(rates) if rates else 0.0


def wilson(k, n, z=1.645):
    """90% Wilson interval for k/n, in percent."""
    if n == 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (round(max(0.0, c - h) * 100), round(min(1.0, c + h) * 100))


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


def analyze(data):
    snap = datetime.fromisoformat(data["snapshot_date"].replace("Z", "+00:00"))
    rows = []
    for n in data["niches"]:
        if n.get("velocity_override") is not None:
            demand = float(n["velocity_override"])
        else:
            demand = weekly_velocity(n.get("velocity", []), snap) * n.get("relevance", 1.0)
        tiers = n.get("tiers", [])
        k = sum(is_low(t) for t in tiers)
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
        a = norm([r["low_comp_share"] for r in scored])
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


CSV_KEYS = ["name", "group", "title", "demand_wk", "avg_proposals", "low_comp_share", "low_ci",
            "share_50plus", "open_slots_wk", "hourly_median", "hourly_n", "fixed_median", "fixed_n",
            "score", "sample_n", "note"]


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


def esc(s):
    return html.escape(str(s))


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
        ci_html = f'<div class="sub">{ci[0]}–{ci[1]}% · n={r["sample_n"]}</div>' if ci else ""
        sub = f'{esc(r["group"])} · {L["title_q"]}: «{esc(r["title"])}»'
        if r["umbrella"]:
            sub += f' · {L["ref"]}'
        if r["note"]:
            sub += f' · {esc(r["note"])}'
        def pay(v, k, prefix="$"):
            n_ = r[k]
            return (f'{fmt(v, prefix)}<div class="sub">n={n_}</div>' if v is not None else "—")
        delta_td = ""
        if has_prev:
            d = r.get("delta")
            if d is None:
                delta_td = f'<td class="num"><span class="sub">{L["new"]}</span></td>'
            else:
                parts = []
                if d["demand_pct"] is not None:
                    parts.append(f'{d["demand_pct"]:+d}%')
                if d["low_pp"] is not None:
                    parts.append(f'<span class="sub">{d["low_pp"]:+d} pp</span>')
                delta_td = f'<td class="num">{"<br>".join(parts) or "—"}</td>'
        trs.append(
            f'<tr><td class="num">{rank if score is not None else ""}</td>'
            f'<td><div class="nm">{esc(r["name"])}</div><div class="sub">{sub}</div></td>'
            f'<td class="num"><div class="bar"><span style="width:{bar}%"></span></div>{r["demand_wk"]}</td>'
            f'<td class="num">{fmt(r["avg_proposals"])}</td>'
            f'<td class="num"><span class="pill {cls}">{fmt(None if low is None else round(low * 100), suffix="%")}</span>{ci_html}</td>'
            f'<td class="num">{fmt(r["open_slots_wk"])}</td>'
            f'<td class="num">{pay(r["hourly_median"], "hourly_n")}</td>'
            f'<td class="num">{pay(r["fixed_median"], "fixed_n")}</td>'
            f'{delta_td}<td class="num"><b>{fmt(score)}</b></td></tr>'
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
.tbl{{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}}
table{{border-collapse:collapse;width:100%;min-width:900px}}th,td{{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{font-size:12px;color:var(--mute);font-weight:600;background:var(--card)}}td.num,th.num{{text-align:right;white-space:nowrap}}
.nm{{font-weight:600}}.sub{{font-size:12px;color:var(--mute);max-width:420px}}
.bar{{display:inline-block;width:70px;height:6px;background:var(--line);border-radius:3px;margin-right:8px;vertical-align:middle}}.bar span{{display:block;height:100%;background:var(--acc);border-radius:3px}}
.pill{{padding:2px 8px;border-radius:10px}}.pill.good{{background:var(--accs)}}.pill.mid{{background:var(--mid)}}.pill.bad{{background:var(--bad)}}
ul{{padding-left:20px}}li{{margin:6px 0}}code{{background:var(--line);padding:1px 5px;border-radius:4px;font-size:13px}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}@media(max-width:760px){{.two{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>{title}</h1>
<div class="meta">{L['snapshot']} {esc(data['snapshot_date'][:10])} · {esc(data.get('source', ''))}</div>
{f'<div class="cards">{cards}</div>' if cards else ''}
{section('findings', L['findings'])}
<h2>{L['ranking']}</h2>
<div class="tbl"><table><thead><tr><th class="num">#</th><th>{L['col_niche']}</th><th class="num">{L['col_demand']}</th><th class="num">{L['col_avgp']}</th><th class="num">{L['col_low']}</th><th class="num">{L['col_slots']}</th><th class="num">{L['col_rate']}</th><th class="num">{L['col_fixed']}</th>{delta_th}<th class="num">{L['col_score']}</th></tr></thead>
<tbody>{''.join(trs)}</tbody></table></div>
<p class="meta">{L['legend']}</p>
{safe_html(ins.get('changes_html', ''))}
{f'<div class="two">{side}</div>' if side else ''}
{section('method', L['method'])}
</div></body></html>"""
    Path(path).write_text(doc, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--insights")
    ap.add_argument("--previous", help="earlier snapshot JSON to compare against")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--out", default="report")
    a = ap.parse_args()

    data = json.loads(Path(a.snapshot).read_text(encoding="utf-8"))
    rows = analyze(data)
    if a.previous:
        attach_previous(rows, analyze(json.loads(Path(a.previous).read_text(encoding="utf-8"))))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = "upwork_niche_demand_" + data["snapshot_date"][:10]
    write_csv(rows, out / f"{stem}.csv")
    ins = json.loads(Path(a.insights).read_text(encoding="utf-8")) if a.insights else {}
    render_html(rows, data, ins, a.lang, out / f"{stem}.html", bool(a.previous))

    print(f"{'score':>5} {'jobs/wk':>8} {'avgP':>6} {'<15':>5} {'90% CI':>9} {'50+':>5} {'win/wk':>7} {'$/h':>6} {'fixed':>6}  name")
    for r in rows:
        ci = f"{r['low_ci'][0]}-{r['low_ci'][1]}" if r.get("low_ci") else "-"
        print(f"{fmt(r.get('score')):>5} {r['demand_wk']:>8} {fmt(r['avg_proposals']):>6} "
              f"{fmt(r['low_comp_share']):>5} {ci:>9} {fmt(r['share_50plus']):>5} {fmt(r['open_slots_wk']):>7} "
              f"{fmt(r['hourly_median']):>6} {fmt(r['fixed_median']):>6}  {r['name']} (n={r['sample_n']})")
    if not any(r.get("score") is not None for r in rows):
        print(f"\nNote: fewer than {MIN_SCORED} sub-niches with samples, so no composite score. "
              "Compare jobs/week, share <15 (with its interval) and pay directly.")
    print(f"\nWrote {out / (stem + '.html')} and {out / (stem + '.csv')}")


if __name__ == "__main__":
    main()
