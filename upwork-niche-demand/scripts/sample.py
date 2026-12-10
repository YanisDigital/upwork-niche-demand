"""Answer a question about a sample of Upwork jobs: segments, companions, reasons, pay per unit.

Usage:
    python sample.py data/sample_<topic>_YYYY-MM-DD.json [--insights data/sample_insights_<topic>_YYYY-MM-DD.json]
                     [--lang en|ru|uk] [--out report]

The model reads job rows and labels them (e.g. "meta only" / "meta + google", companions, why few
proposals); this script does every count, share, interval and median, so the numbers are the same
whoever runs it. Competition uses mature jobs only (3-14 days old). Writes
<out>/upwork_sample_<slug>_<date>.html, .md and .csv. Standard library only. Format: references/sample-mode.md.
"""
import sys
if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a legacy codepage and choke on Cyrillic notes
    sys.stdout.reconfigure(encoding="utf-8")
import argparse
import csv
import json
import re
import statistics
from pathlib import Path

from analyze import weekly_velocity
from common import (credible, csv_safe, esc, is_low, is_mature, md_text, parse_budget, safe_html, tier_value,
                    utc, wilson)

LABELS = {
    "en": {
        "title": "Upwork job sample", "snapshot": "Snapshot", "findings": "Key findings", "actions": "What to do",
        "caveats": "Data limitations", "method": "Method", "volume": "Volume (title queries)",
        "query": "Title query", "per_week": "Jobs/week (floor)", "relevance": "On topic", "fast": "hires fast",
        "base": "Sample", "jobs": "Jobs", "share": "Share", "ci": "90% interval", "hourly": "Median $/h",
        "iqr": "middle half", "fixed": "Median fixed", "unit": "Per unit", "low": "Under 15 prop.", "p50": "50+ prop.",
        "mature": "mature n", "filled": "Already hired", "cred": "Credible client", "long": "Longer than 6 mo.",
        "value": "Value", "multi_note": "A job can carry several values, so shares do not add up to 100%.",
        "legend": ("Shares are of the sample with a 90% Wilson interval; overlapping intervals mean the difference is not proven. "
                   "Competition (under 15 and 50+ proposals) uses only mature jobs, 3–14 days old, so fresh jobs do not look emptier than they are. "
                   "Pay medians show the number of values; under 5 values they are anecdotes. Per unit = fixed budget ÷ number of deliverables. "
                   "Credible client = verified payment, some spend or reviews, and a non-token budget. Jobs/week is a floor: only open jobs are listed."),
        "all": "All", "total": "Sample size",
    },
    "ru": {
        "title": "Выборка вакансий Upwork", "snapshot": "Снимок", "findings": "Главные выводы", "actions": "Что делать",
        "caveats": "Ограничения данных", "method": "Методика", "volume": "Объём (запросы по заголовку)",
        "query": "Запрос", "per_week": "Вакансий/нед (не меньше)", "relevance": "По теме", "fast": "нанимают быстро",
        "base": "Выборка", "jobs": "Вакансий", "share": "Доля", "ci": "Интервал 90%", "hourly": "Медиана $/ч",
        "iqr": "средняя половина", "fixed": "Медиана fixed", "unit": "За единицу", "low": "До 15 откл.", "p50": "50+ откл.",
        "mature": "зрелых n", "filled": "Уже наняли", "cred": "Надёжный клиент", "long": "Дольше 6 мес.",
        "value": "Значение", "multi_note": "У одной вакансии может быть несколько значений, поэтому доли не складываются в 100%.",
        "legend": ("Доли считаются от выборки, с 90% интервалом Уилсона; если интервалы перекрываются, разница не доказана. "
                   "Конкуренция (до 15 и 50+ откликов) считается только по зрелым вакансиям 3–14 дней, чтобы свежие не выглядели свободнее, чем есть. "
                   "Под медианами оплаты — число значений; меньше 5 значений — это иллюстрация. За единицу = фиксированный бюджет ÷ число единиц работы. "
                   "Надёжный клиент = подтверждённая оплата, траты или отзывы и не символический бюджет. Вакансий/нед — нижняя граница: видны только открытые."),
        "all": "Все", "total": "Размер выборки",
    },
    "uk": {
        "title": "Вибірка вакансій Upwork", "snapshot": "Знімок", "findings": "Головні висновки", "actions": "Що робити",
        "caveats": "Обмеження даних", "method": "Методика", "volume": "Обсяг (запити за назвою)",
        "query": "Запит", "per_week": "Вакансій/тижд (не менше)", "relevance": "За темою", "fast": "наймають швидко",
        "base": "Вибірка", "jobs": "Вакансій", "share": "Частка", "ci": "Інтервал 90%", "hourly": "Медіана $/год",
        "iqr": "середня половина", "fixed": "Медіана fixed", "unit": "За одиницю", "low": "До 15 відг.", "p50": "50+ відг.",
        "mature": "зрілих n", "filled": "Уже найняли", "cred": "Надійний клієнт", "long": "Довше 6 міс.",
        "value": "Значення", "multi_note": "Одна вакансія може мати кілька значень, тому частки не складаються в 100%.",
        "legend": ("Частки рахуються від вибірки, з 90% інтервалом Вілсона; якщо інтервали перетинаються, різницю не доведено. "
                   "Конкуренція (до 15 і 50+ відгуків) рахується лише за зрілими вакансіями 3–14 днів, щоб свіжі не виглядали вільнішими, ніж є. "
                   "Під медіанами оплати — кількість значень; менше 5 значень — це ілюстрація. За одиницю = фіксований бюджет ÷ кількість одиниць роботи. "
                   "Надійний клієнт = підтверджена оплата, витрати або відгуки й не символічний бюджет. Вакансій/тижд — нижня межа: видно лише відкриті."),
        "all": "Усі", "total": "Розмір вибірки",
    },
}

LONG_DURATIONS = {"6m+", "more_than_6_months", "more than 6 months"}


def _pct(x):
    return None if x is None else round(x * 100)


def metrics(jobs, snap, base_n):
    """Every number one row of a table needs, for a group of job rows."""
    n = len(jobs)
    hourly = [b["mid"] for b in (parse_budget(j.get("budget")) for j in jobs) if b and b["kind"] == "hourly"]
    fixed, units = [], []
    for j in jobs:
        b = parse_budget(j.get("budget"))
        if b and b["kind"] == "fixed" and b["value"] >= 50:  # under $50 is a stub, not a price
            fixed.append(b["value"])
            if j.get("units"):
                units.append(b["value"] / float(j["units"]))
    mature = [j for j in jobs if j.get("tier") and is_mature(j, snap)]
    open_m = [j for j in mature if (j.get("filled") or "") not in ("hired", "offer")]
    low_k = sum(is_low(j["tier"]) for j in open_m)
    cred = [credible(j) for j in jobs]
    cred_known = [c for c in cred if c is not None]
    dur = [j for j in jobs if j.get("duration")]
    act = [j for j in jobs if "filled" in j]
    iqr = None
    if len(hourly) >= 4:
        q = statistics.quantiles(hourly, n=4)
        iqr = (round(q[0], 1), round(q[2], 1))
    return {
        "n": n, "share": n / base_n if base_n else None, "ci": wilson(n, base_n) if base_n else None,
        "hourly": round(statistics.median(hourly), 1) if hourly else None, "hourly_n": len(hourly), "iqr": iqr,
        "fixed": round(statistics.median(fixed)) if fixed else None, "fixed_n": len(fixed),
        "unit": round(statistics.median(units), 1) if units else None, "unit_n": len(units),
        "low": low_k / len(open_m) if open_m else None, "low_ci": wilson(low_k, len(open_m)) if open_m else None,
        "p50": sum(tier_value(j["tier"]) >= 50 for j in mature) / len(mature) if mature else None,
        "mature_n": len(mature),
        "filled": sum((j.get("filled") or "") in ("hired", "offer") for j in act) / len(act) if act else None,
        "cred": sum(cred_known) / len(cred_known) if cred_known else None,
        "long": sum(str(j["duration"]).lower() in LONG_DURATIONS for j in dur) / len(dur) if dur else None,
    }


def build(data):
    snap = utc(data["snapshot_date"])
    jobs = [j for j in data.get("jobs", []) if j.get("in_base", True) and not j.get("off")]
    base_n = len(jobs)
    tables = []
    for t in data.get("tables", []):
        key, multi = t["key"], bool(t.get("multi"))
        groups = {}
        for j in jobs:
            v = (j.get("labels") or {}).get(key)
            vals = v if isinstance(v, list) else ([v] if v not in (None, "") else [])
            if not vals and t.get("empty"):
                vals = [t["empty"]]  # e.g. "nothing else" for a companions table
            for x in (vals if multi else vals[:1]):
                groups.setdefault(str(x), []).append(j)
        order = t.get("order") or sorted(groups, key=lambda g: -len(groups[g]))
        rows = [(g, metrics(groups[g], snap, base_n)) for g in order if g in groups]
        tables.append({"key": key, "title": t.get("title", key), "multi": multi, "note": t.get("note", ""),
                       "rows": rows, "total": metrics(jobs, snap, base_n)})
    vol = []
    for q in data.get("queries", []):
        if q.get("velocity_override") is not None:
            wk, fast = float(q["velocity_override"]), False
        else:
            wk, _, fast = weekly_velocity(q.get("velocity", []), snap)
        rel = q.get("relevance", 1.0)
        vol.append({"title": q["title"], "wk": round(wk * rel, 1), "rel": rel, "fast": fast, "note": q.get("note", "")})
    return {"base_n": base_n, "tables": tables, "volume": vol, "total": metrics(jobs, snap, base_n)}


def cells(m, L):
    """Ordered (column label, text) pairs for one metrics row; shared by HTML, Markdown and CSV."""
    def pay(v, k, prefix="$"):
        return "—" if v is None else f"{prefix}{v} (n={m[k]})"
    share = "—" if m["share"] is None else f"{_pct(m['share'])}%"
    ci = "—" if not m["ci"] else f"{m['ci'][0]}–{m['ci'][1]}%"
    hourly = pay(m["hourly"], "hourly_n") + (f"; {L['iqr']} ${m['iqr'][0]}–{m['iqr'][1]}" if m["iqr"] else "")
    low = "—" if m["low"] is None else f"{_pct(m['low'])}% ({m['low_ci'][0]}–{m['low_ci'][1]}%, {L['mature']}={m['mature_n']})"
    return [(L["jobs"], str(m["n"])), (L["share"], share), (L["ci"], ci), (L["hourly"], hourly),
            (L["fixed"], pay(m["fixed"], "fixed_n")), (L["unit"], pay(m["unit"], "unit_n")),
            (L["low"], low), (L["p50"], "—" if m["p50"] is None else f"{_pct(m['p50'])}%"),
            (L["filled"], "—" if m["filled"] is None else f"{_pct(m['filled'])}%"),
            (L["cred"], "—" if m["cred"] is None else f"{_pct(m['cred'])}%"),
            (L["long"], "—" if m["long"] is None else f"{_pct(m['long'])}%")]


CSS = """:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--mute:#6b6b66;--line:#e4e3de;--acc:#2f6f4f}
@media (prefers-color-scheme:dark){:root{--bg:#151614;--card:#1e201d;--ink:#ecebe6;--mute:#9b9a94;--line:#33352f;--acc:#7cc29b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 16px 60px}h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:34px 0 10px}
.meta{color:var(--mute);font-size:13px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.card .k{font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}.card .v{font-size:20px;font-weight:650;margin:4px 0}
.tbl{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
table{border-collapse:collapse;width:100%;font-size:13.5px}th,td{padding:8px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
tbody tr:last-child td{border-bottom:0}th{font-size:11.5px;line-height:1.3;color:var(--mute);font-weight:600;vertical-align:bottom}
td.num,th.num{text-align:right}tr.total td{font-weight:600;background:var(--bg)}.nm{font-weight:600;overflow-wrap:anywhere}
@media(max-width:820px){.tbl{border:0;background:none}table,tbody,tr,td{display:block;width:100%}thead{display:none}
 tr{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:6px 12px;margin-bottom:10px}td{border:0;padding:4px 0}
 td[data-label]{display:flex;justify-content:space-between;gap:12px}td[data-label]::before{content:attr(data-label);color:var(--mute);font-size:12.5px;flex:0 0 46%}}
ul{padding-left:20px}li{margin:6px 0}code{background:var(--line);padding:1px 5px;border-radius:4px;font-size:13px}"""


def render_html(res, data, ins, L, lang, path):
    def table_html(t):
        head = "".join(f'<th class="num">{esc(k)}</th>' for k, _ in cells(t["total"], L))
        body = ""
        for g, m in t["rows"] + [(L["all"], t["total"])]:
            cls = ' class="total"' if g == L["all"] and m is t["total"] else ""
            tds = "".join(f'<td class="num" data-label="{esc(k)}">{esc(v)}</td>' for k, v in cells(m, L))
            body += f'<tr{cls}><td class="nm">{esc(g)}</td>{tds}</tr>'
        note = " ".join(x for x in (safe_html(t["note"]), L["multi_note"] if t["multi"] else "") if x)
        return (f'<h2>{safe_html(t["title"])}</h2><div class="tbl"><table><thead><tr><th>{L["value"]}</th>{head}</tr></thead>'
                f'<tbody>{body}</tbody></table></div>' + (f'<p class="meta">{note}</p>' if note else ""))

    def section(key):
        items = ins.get(key) or []
        return f'<h2>{L[key]}</h2><ul>{"".join(f"<li>{safe_html(x)}</li>" for x in items)}</ul>' if items else ""

    vol = ""
    if res["volume"]:
        trs = "".join(f'<tr><td class="nm">«{esc(v["title"])}»' + (f' · {L["fast"]}' if v["fast"] else "")
                      + (f' · {esc(v["note"])}' if v["note"] else "") + f'</td><td class="num" data-label="{esc(L["per_week"])}">≥{v["wk"]}</td>'
                      f'<td class="num" data-label="{esc(L["relevance"])}">{_pct(v["rel"])}%</td></tr>' for v in res["volume"])
        vol = (f'<h2>{L["volume"]}</h2><div class="tbl" style="max-width:620px"><table><thead><tr><th>{L["query"]}</th>'
               f'<th class="num">{L["per_week"]}</th><th class="num">{L["relevance"]}</th></tr></thead><tbody>{trs}</tbody></table></div>')
    cards = "".join(f'<div class="card"><div class="k">{safe_html(c.get("k", ""))}</div><div class="v">{safe_html(c.get("v", ""))}</div>'
                    f'<div class="meta">{safe_html(c.get("meta", ""))}</div></div>' for c in ins.get("cards", []))
    title = safe_html(ins.get("title") or data.get("title") or L["title"])
    doc = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{esc(L["title"])}</title><style>{CSS}</style></head><body><div class="wrap"><h1>{title}</h1>'
           f'<div class="meta">{L["snapshot"]} {esc(data["snapshot_date"][:10])} · {esc(data.get("source", ""))} · {L["total"]}: {res["base_n"]}</div>'
           + (f'<div class="cards">{cards}</div>' if cards else "") + section("findings") + vol
           + "".join(table_html(t) for t in res["tables"]) + f'<p class="meta">{L["legend"]}</p>'
           + section("actions") + section("caveats") + section("method") + "</div></body></html>")
    Path(path).write_text(doc, encoding="utf-8")


def render_md(res, data, ins, L, path):
    out = [f"# {md_text(ins.get('title') or data.get('title') or L['title'])}", "",
           f"{L['snapshot']} {data['snapshot_date'][:10]} · {md_text(data.get('source', ''))} · {L['total']}: {res['base_n']}", ""]
    for c in ins.get("cards", []):
        out.append(f"- **{md_text(c.get('k', ''))}:** {md_text(c.get('v', ''))} — {md_text(c.get('meta', ''))}")
    if ins.get("cards"):
        out.append("")

    def bullets(key):
        if ins.get(key):
            out.extend([f"## {L[key]}", ""] + [f"- {md_text(x)}" for x in ins[key]] + [""])

    bullets("findings")
    if res["volume"]:
        out += [f"## {L['volume']}", "", f"| {L['query']} | {L['per_week']} | {L['relevance']} |", "|---|---:|---:|"]
        out += [f"| «{md_text(v['title'])}»" + (f" ({L['fast']})" if v["fast"] else "") + f" | ≥{v['wk']} | {_pct(v['rel'])}% |"
                for v in res["volume"]]
        out.append("")
    for t in res["tables"]:
        head = [L["value"]] + [k for k, _ in cells(t["total"], L)]
        out += [f"## {md_text(t['title'])}", "", "| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
        for g, m in t["rows"]:
            out.append("| " + " | ".join([md_text(g)] + [md_text(v) for _, v in cells(m, L)]) + " |")
        out.append("| **" + L["all"] + "** | " + " | ".join(md_text(v) for _, v in cells(t["total"], L)) + " |")
        note = " ".join(x for x in (md_text(t["note"]), L["multi_note"] if t["multi"] else "") if x)
        out += ["", f"*{note}*", ""] if note else [""]
    out += [f"*{L['legend']}*", ""]
    for k in ("actions", "caveats", "method"):
        bullets(k)
    Path(path).write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def write_csv(res, L, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        keys = ["n", "share", "ci", "hourly", "hourly_n", "iqr", "fixed", "fixed_n", "unit", "unit_n", "low", "low_ci",
                "p50", "mature_n", "filled", "cred", "long"]
        w.writerow(["table", "value"] + keys)
        for t in res["tables"]:
            for g, m in t["rows"] + [("ALL", t["total"])]:
                vals = []
                for k in keys:
                    v = m[k]
                    if isinstance(v, tuple):
                        v = f"{v[0]}-{v[1]}"
                    elif isinstance(v, float) and k in ("share", "low", "p50", "filled", "cred", "long"):
                        v = round(v, 3)
                    vals.append("" if v is None else v)
                w.writerow([csv_safe(x) for x in [t["key"], g] + vals])


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:40] or "sample"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sample")
    ap.add_argument("--insights")
    ap.add_argument("--lang", default="en", choices=sorted(LABELS))
    ap.add_argument("--out", default="report")
    a = ap.parse_args()
    data = json.loads(Path(a.sample).read_text(encoding="utf-8"))
    ins = json.loads(Path(a.insights).read_text(encoding="utf-8")) if a.insights else {}
    L = LABELS[a.lang]
    res = build(data)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"upwork_sample_{slug(data.get('topic') or data.get('title'))}_{data['snapshot_date'][:10]}"
    render_html(res, data, ins, L, a.lang, out / f"{stem}.html")
    render_md(res, data, ins, L, out / f"{stem}.md")
    write_csv(res, L, out / f"{stem}.csv")

    print(f"sample: {res['base_n']} jobs")
    for v in res["volume"]:
        print(f"  volume  {v['title']}: >= {v['wk']}/wk (relevance {v['rel']}){' [fast hiring]' if v['fast'] else ''}")
    for t in res["tables"]:
        print(f"\n[{t['key']}]{' (multi)' if t['multi'] else ''}")
        for g, m in t["rows"] + [("ALL", t["total"])]:
            print(f"  {g[:34]:<34} " + " | ".join(f"{k}: {v}" for k, v in cells(m, LABELS['en'])[:8]))
    print(f"\nWrote {out / (stem + '.html')}, .md and .csv")


if __name__ == "__main__":
    main()
