"""Join several snapshots of the same niche into a time series: demand, competition and pay per sub-niche.

Usage:
    python trend.py data/niches_A.json data/niches_B.json [data/niches_C.json ...]
                    [--insights data/trend_insights_<topic>.json] [--lang en|ru|uk] [--out report] [--topic name]

Sub-niches are matched by their title query (case-insensitive), so keep the same queries between runs.
A demand change is called real only above the probe noise (25% and 3 jobs/week); a change in the share under 15 proposals
only when the 90% intervals of the first and last snapshot do not overlap. Writes
<out>/upwork_trend_<topic>_<first>_<last>.html, .md and .csv. Standard library only.
"""
import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a legacy codepage and choke on Cyrillic notes
    sys.stdout.reconfigure(encoding="utf-8")
import argparse
import csv
import json
import re
from pathlib import Path

from analyze import analyze
from common import csv_safe, esc, md_text, safe_html

NOISE = 0.25  # probe-to-probe noise in jobs/week; smaller changes are not trends
MIN_ABS = 3.0  # and a change of fewer than 3 jobs/week is noise in small niches whatever the percentage

LABELS = {
    "en": {
        "title": "Upwork demand over time", "snapshots": "Snapshots", "findings": "Key findings", "actions": "What to do",
        "caveats": "Data limitations", "method": "Method", "niche": "Sub-niche", "trend": "Jobs/week",
        "change": "First → last", "low": "Share <15 proposals", "rate": "Median $/h", "real_up": "growth", "real_down": "decline",
        "flat": "within noise", "proven": "change proven", "unproven": "intervals overlap", "missing": "—",
        "ref": "reference row", "series": "Demand by snapshot", "comp": "Competition by snapshot",
        "legend": ("Jobs/week is a floor from offset probes; probes of one snapshot agree within about ±10–20%, so a change under 25% "
                   "(or under 3 jobs a week) is shown as noise. A change in the share under 15 proposals counts only when the 90% intervals of the first and "
                   "last snapshot do not overlap. Snapshots taken on different weekdays or around holidays are not directly comparable. "
                   "Rows are matched by their title query."),
    },
    "ru": {
        "title": "Спрос на Upwork во времени", "snapshots": "Срезы", "findings": "Главные выводы", "actions": "Что делать",
        "caveats": "Ограничения данных", "method": "Методика", "niche": "Ниша", "trend": "Вакансий/нед",
        "change": "Первый → последний", "low": "Доля <15 откл.", "rate": "Медиана $/ч", "real_up": "рост", "real_down": "спад",
        "flat": "в пределах шума", "proven": "изменение доказано", "unproven": "интервалы перекрываются", "missing": "—",
        "ref": "справочная строка", "series": "Спрос по срезам", "comp": "Конкуренция по срезам",
        "legend": ("Вакансий/нед — нижняя граница по пробам смещения; пробы одного среза расходятся примерно на ±10–20%, поэтому "
                   "изменение меньше 25% (или меньше 3 вакансий в неделю) показано как шум. Изменение доли <15 откликов засчитывается, только если 90% интервалы "
                   "первого и последнего среза не перекрываются. Срезы в разные дни недели или около праздников напрямую не сравнимы. "
                   "Строки сопоставлены по запросу title."),
    },
    "uk": {
        "title": "Попит на Upwork у часі", "snapshots": "Зрізи", "findings": "Головні висновки", "actions": "Що робити",
        "caveats": "Обмеження даних", "method": "Методика", "niche": "Ніша", "trend": "Вакансій/тижд",
        "change": "Перший → останній", "low": "Частка <15 відг.", "rate": "Медіана $/год", "real_up": "зростання", "real_down": "спад",
        "flat": "у межах шуму", "proven": "зміну доведено", "unproven": "інтервали перетинаються", "missing": "—",
        "ref": "довідковий рядок", "series": "Попит за зрізами", "comp": "Конкуренція за зрізами",
        "legend": ("Вакансій/тижд — нижня межа за пробами зміщення; проби одного зрізу розходяться приблизно на ±10–20%, тому "
                   "зміна менше 25% (або менше 3 вакансій на тиждень) показана як шум. Зміну частки <15 відгуків зараховано, лише якщо 90% інтервали першого "
                   "й останнього зрізу не перетинаються. Зрізи в різні дні тижня чи біля свят напряму не порівнянні. "
                   "Рядки зіставлено за запитом title."),
    },
}


def series(snapshots):
    """[(date, rows)] sorted by date -> (dates, {key: {"name", "umbrella", "points": [row or None per date]}})."""
    snapshots = sorted(snapshots, key=lambda s: s[0])
    dates = [d for d, _ in snapshots]
    out = {}
    for i, (_, rows) in enumerate(snapshots):
        for r in rows:
            key = (r.get("title") or r["name"]).strip().lower()
            s = out.setdefault(key, {"name": r["name"], "umbrella": r["umbrella"], "points": [None] * len(dates)})
            s["points"][i] = r
            s["name"] = r["name"]  # latest name wins
    return dates, out


def change(points):
    """Demand and competition change between the first and last snapshot that have the row."""
    have = [p for p in points if p is not None]
    if len(have) < 2:
        return None
    a, b = have[0], have[-1]
    pct = (b["demand_wk"] / a["demand_wk"] - 1) if a["demand_wk"] else None
    big = abs(b["demand_wk"] - a["demand_wk"]) >= MIN_ABS
    trend = None if pct is None else ("up" if pct > NOISE and big else "down" if pct < -NOISE and big else "flat")
    low = None
    if a.get("low_ci") and b.get("low_ci"):
        proven = a["low_ci"][1] < b["low_ci"][0] or b["low_ci"][1] < a["low_ci"][0]
        low = {"pp": round((b["low_comp_share"] - a["low_comp_share"]) * 100), "proven": proven}
    return {"pct": None if pct is None else round(pct * 100), "trend": trend, "low": low}


SPARK_RANGE = 0.6  # every sparkline shares one scale: ±60% around the row's first value (clamped)


def spark(points, W=120, H=30):
    """Tiny one-series line of jobs/week relative to the row's first value, on a scale shared by all rows,
    so a 1% move looks flat and a 50% move looks steep. The dashed line is the first value."""
    vals = [p["demand_wk"] if p else None for p in points]
    known = [v for v in vals if v is not None]
    if len(known) < 2 or not known[0]:
        return ""
    step = (W - 8) / max(1, len(vals) - 1)
    mid, half = H / 2, H / 2 - 4

    def y(v):
        r = max(-SPARK_RANGE, min(SPARK_RANGE, v / known[0] - 1))
        return mid - r / SPARK_RANGE * half
    pts = [(4 + i * step, y(v)) for i, v in enumerate(vals) if v is not None]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{yy:.1f}" for i, (x, yy) in enumerate(pts))
    dots = "".join(f'<circle cx="{x:.1f}" cy="{yy:.1f}" r="2.5"/>' for x, yy in pts)
    return (f'<svg class="spark" viewBox="0 0 {W} {H}" width="{W}" height="{H}" aria-hidden="true">'
            f'<line x1="2" x2="{W - 2}" y1="{mid}" y2="{mid}"/><path d="{path}"/>{dots}</svg>')


def change_text(c, L):
    if not c:
        return L["missing"], ""
    dem = L["missing"] if c["pct"] is None else f'{c["pct"]:+d}% · {L["real_" + c["trend"]] if c["trend"] != "flat" else L["flat"]}'
    low = ""
    if c["low"]:
        low = f'{c["low"]["pp"]:+d} pp · {L["proven"] if c["low"]["proven"] else L["unproven"]}'
    return dem, low


def cell_low(p):
    if not p or p["low_comp_share"] is None:
        return "—"
    s = f'{round(p["low_comp_share"] * 100)}%'
    return s + (f' ({p["low_ci"][0]}–{p["low_ci"][1]}, n={p["sample_n"]})' if p.get("low_ci") else "")


CSS = """:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e3de;--acc:#2f6f4f;--accs:#d9ebe1;--bad:#f4d6d2}
@media (prefers-color-scheme:dark){:root{--bg:#151614;--card:#1e201d;--ink:#ecebe6;--mute:#9b9a94;--line:#33352f;--acc:#7cc29b;--accs:#23402f;--bad:#4a2a26}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 16px 60px}h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:34px 0 10px}
.meta{color:var(--mute);font-size:13px}.sub{font-size:12px;color:var(--mute)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.card .k{font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}.card .v{font-size:20px;font-weight:650;margin:4px 0}
.tbl{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
table{border-collapse:collapse;width:100%;font-size:13.5px}th,td{padding:8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
tbody tr:last-child td{border-bottom:0}th{font-size:11.5px;line-height:1.3;color:var(--mute);font-weight:600;vertical-align:bottom}
td.num,th.num{text-align:right}.nm{font-weight:600;overflow-wrap:anywhere}
.spark path{fill:none;stroke:var(--acc);stroke-width:2}.spark line{stroke:var(--line);stroke-dasharray:3 3}.spark circle{fill:var(--acc)}
.tag{padding:1px 7px;border-radius:9px;font-size:12px}.tag.up{background:var(--accs)}.tag.down{background:var(--bad)}
@media(max-width:820px){.tbl{border:0;background:none}table,tbody,tr,td{display:block;width:100%}thead{display:none}
 tr{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:6px 12px;margin-bottom:10px}td{border:0;padding:4px 0}
 td[data-label]{display:flex;justify-content:space-between;gap:12px}td[data-label]::before{content:attr(data-label);color:var(--mute);font-size:12.5px;flex:0 0 40%}}
ul{padding-left:20px}li{margin:6px 0}"""


def ordered(ser):
    """Ranked rows first by latest demand, umbrella rows last."""
    def last(s):
        return next((p["demand_wk"] for p in reversed(s["points"]) if p), 0)
    return sorted(ser.items(), key=lambda kv: (kv[1]["umbrella"], -last(kv[1])))


def render_html(dates, ser, ins, L, lang, path, topic):
    def td(label, inner, cls="num"):
        return f'<td class="{cls}" data-label="{esc(label)}">{inner}</td>'
    head_d = "".join(f'<th class="num">{esc(d)}</th>' for d in dates)
    rows_d, rows_c = [], []
    for _, s in ordered(ser):
        c = change(s["points"])
        dem, low = change_text(c, L)
        tag = f'<span class="tag {c["trend"]}">{esc(dem)}</span>' if c and c["trend"] in ("up", "down") else esc(dem)
        name = f'<td class="nm">{esc(s["name"])}' + (f'<div class="sub">{L["ref"]}</div>' if s["umbrella"] else "") + "</td>"
        rows_d.append("<tr>" + name + "".join(td(d, "—" if p is None else f'≥{p["demand_wk"]}') for d, p in zip(dates, s["points"]))
                      + td(L["trend"], spark(s["points"])) + td(L["change"], tag) + "</tr>")
        if not s["umbrella"]:
            rows_c.append("<tr>" + name + "".join(td(d, esc(cell_low(p))) for d, p in zip(dates, s["points"]))
                          + td(L["change"], esc(low) or "—") + "</tr>")

    def section(key):
        items = ins.get(key) or []
        return f'<h2>{L[key]}</h2><ul>{"".join(f"<li>{safe_html(x)}</li>" for x in items)}</ul>' if items else ""
    cards = "".join(f'<div class="card"><div class="k">{safe_html(c.get("k", ""))}</div><div class="v">{safe_html(c.get("v", ""))}</div>'
                    f'<div class="meta">{safe_html(c.get("meta", ""))}</div></div>' for c in ins.get("cards", []))
    title = safe_html(ins.get("title") or (L["title"] + (f": {topic}" if topic else "")))
    doc = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{esc(L["title"])}</title><style>{CSS}</style></head><body><div class="wrap"><h1>{title}</h1>'
           f'<div class="meta">{L["snapshots"]}: {esc(", ".join(dates))}</div>'
           + (f'<div class="cards">{cards}</div>' if cards else "") + section("findings")
           + f'<h2>{L["series"]}</h2><div class="tbl"><table><thead><tr><th>{L["niche"]}</th>{head_d}<th>{L["trend"]}</th>'
           f'<th class="num">{L["change"]}</th></tr></thead><tbody>{"".join(rows_d)}</tbody></table></div>'
           + f'<h2>{L["comp"]}</h2><div class="tbl"><table><thead><tr><th>{L["niche"]}</th>{head_d}'
           f'<th class="num">{L["change"]}</th></tr></thead><tbody>{"".join(rows_c)}</tbody></table></div>'
           + f'<p class="meta">{L["legend"]}</p>' + section("actions") + section("caveats") + section("method")
           + "</div></body></html>")
    Path(path).write_text(doc, encoding="utf-8")


def render_md(dates, ser, ins, L, path, topic):
    out = [f"# {md_text(ins.get('title') or (L['title'] + (f': {topic}' if topic else '')))}", "",
           f"{L['snapshots']}: {', '.join(dates)}", ""]
    for c in ins.get("cards", []):
        out.append(f"- **{md_text(c.get('k', ''))}:** {md_text(c.get('v', ''))} — {md_text(c.get('meta', ''))}")
    if ins.get("cards"):
        out.append("")

    def bullets(key):
        if ins.get(key):
            out.extend([f"## {L[key]}", ""] + [f"- {md_text(x)}" for x in ins[key]] + [""])
    bullets("findings")
    head = [L["niche"]] + dates + [L["change"]]
    out += [f"## {L['series']}", "", "| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
    comp = [f"## {L['comp']}", "", "| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
    for _, s in ordered(ser):
        dem, low = change_text(change(s["points"]), L)
        name = md_text(s["name"]) + (f" ({L['ref']})" if s["umbrella"] else "")
        out.append("| " + " | ".join([name] + ["—" if p is None else f"≥{p['demand_wk']}" for p in s["points"]] + [dem]) + " |")
        if not s["umbrella"]:
            comp.append("| " + " | ".join([name] + [cell_low(p) for p in s["points"]] + [low or "—"]) + " |")
    out += [""] + comp + ["", f"*{L['legend']}*", ""]
    for k in ("actions", "caveats", "method"):
        bullets(k)
    Path(path).write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def write_csv(dates, ser, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["key", "name", "umbrella", "date", "demand_wk", "low_comp_share", "low_ci", "sample_n", "hourly_median"])
        for key, s in ordered(ser):
            for d, p in zip(dates, s["points"]):
                if p is None:
                    continue
                ci = f"{p['low_ci'][0]}-{p['low_ci'][1]}" if p.get("low_ci") else ""
                w.writerow([csv_safe(x) for x in (key, s["name"], s["umbrella"], d, p["demand_wk"],
                                                  "" if p["low_comp_share"] is None else p["low_comp_share"], ci,
                                                  p["sample_n"], "" if p["hourly_median"] is None else p["hourly_median"])])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshots", nargs="+")
    ap.add_argument("--insights")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--out", default="report")
    ap.add_argument("--topic", default="")
    a = ap.parse_args()
    if len(a.snapshots) < 2:
        ap.error("need at least two snapshots")
    snaps = []
    for p in a.snapshots:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        snaps.append((data["snapshot_date"][:10], analyze(data)))
        a.topic = a.topic or data.get("niche", "")
    dates, ser = series(snaps)
    if len(set(dates)) < len(dates):
        ap.error("two snapshots share a date")
    ins = json.loads(Path(a.insights).read_text(encoding="utf-8")) if a.insights else {}
    L = LABELS[a.lang]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", a.topic.lower()).strip("-")[:30] or "niche"
    stem = f"upwork_trend_{slug}_{dates[0]}_{dates[-1]}"
    render_html(dates, ser, ins, L, a.lang, out / f"{stem}.html", a.topic)
    render_md(dates, ser, ins, L, out / f"{stem}.md", a.topic)
    write_csv(dates, ser, out / f"{stem}.csv")
    print("snapshots: " + ", ".join(dates))
    for _, s in ordered(ser):
        dem, low = change_text(change(s["points"]), LABELS["en"])
        vals = " ".join(f"{p['demand_wk']:>6}" if p else "     -" for p in s["points"])
        print(f"  {s['name'][:34]:<34} {vals}   {dem}{'; <15: ' + low if low else ''}")
    print(f"\nWrote {out / (stem + '.html')}, .md and .csv")


if __name__ == "__main__":
    main()
