# Building a sub-niche map

A good map has 10–20 rows: one umbrella query, platform/tool queries, service queries, and one adjacent market for scale. Prefer words clients put in job **titles**: tool names and role nouns ("designer", "copywriter", "specialist" are not needed; the service word is).

Rules of thumb from testing:
- Two-word queries are ANDed. Use them to disambiguate ("email deliverability", not "deliverability").
- Stemming matches "copywriter"/"copywriting" only sometimes; when in doubt probe both and keep the bigger one.
- Generic words ("retention", "lifecycle", "automation") pull 30–50% off-topic jobs. Keep them, but set `relevance` from the sample.
- A tool with fewer open jobs than your probe offset is tiny. Count what's there and use `velocity_override`.
- **Renamed platforms need both names.** Clients still write the old name, and the new one is often the bigger query: on 2026-12-02 `meta ads` gave ≈290 jobs/week and `facebook ads` ≈75. A sub-niche measured on one of them was understated about 5×. Probe both (`meta ads` + `facebook ads`, `x ads` + `twitter ads`), report the larger as the volume and say the two overlap.

## Example: email marketing (tested 2026-11-30)

| Sub-niche | title query | Jobs/week | Noise notes |
|---|---|---|---|
| Umbrella | `email marketing` | ≈48 | overlaps everything; never sum with the rest |
| Klaviyo | `klaviyo` | ≈40 | clean |
| GoHighLevel (adjacent CRM) | `gohighlevel` | ≈56 | ~15% VA / customer-success roles |
| Cold email / outbound | `cold email` | ≈33 | also matches cold-caller jobs |
| Email design | `email design` | ≈23 | clean |
| Email automation | `email automation` | ≈15 | ~30% AI-agent / CRM noise |
| HubSpot | `hubspot` | ≈15 | many CRM-admin / VA roles |
| Email deliverability | `email deliverability` | ≈14 | `deliverability` alone pulls SMS/call testing gigs |
| Newsletter | `newsletter` | ≈9 | mixed with social-media content roles |
| Marketing automation | `marketing automation` | ≈8 | ~50% AI-agent / tracking noise |
| Retention / lifecycle | `retention`, `lifecycle` | ≈8 | ~50% off-topic (YouTube retention, PLM, IAM) |
| Email copywriting | `email copywriter` | ≈6 | clean |
| SMS marketing | `SMS marketing` | ≈6 | clean |
| Mailchimp | `mailchimp` | ≈5 | small tasks |
| Email templates / HTML | `email template` | ≈5 | occasional ERP "template" noise |
| ActiveCampaign | `activecampaign` | ≈2 | tiny (9 open jobs in total) |
| Lead generation (adjacent) | `lead generation` | ≈86 | mostly appointment setting / data |

Result summary of that run (for calibration): cold email/outbound had the best competition (42% of mature jobs <15 proposals, none with 50+). Klaviyo and GoHighLevel had the most volume but the heaviest competition (Klaviyo 35% of jobs at 50+). Jobs requiring German or French had <5–10 proposals even after a week.

## Starter maps for other niches (untested; probe and adjust)

- **SEO**: `seo`, `technical seo`, `link building`, `local seo`, `shopify seo`, `seo content`, `keyword research`, `schema`, `wordpress seo`, `geo`/`aeo` (AI search), adjacent: `content writer`.
- **Paid ads**: `meta ads` + `facebook ads` (one sub-niche, two probes), `google ads`, `tiktok ads`, `ppc`, `linkedin ads`, `ad creative`, `media buyer`, `amazon ppc`, adjacent: `ugc`.
- **Automation / AI**: `n8n`, `make.com`, `zapier`, `ai agent`, `chatbot`, `gohighlevel`, `airtable`, `api integration`, `voice ai`, adjacent: `python`.
