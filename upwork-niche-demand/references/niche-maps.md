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

## Example: AI and LLM services (tested 2026-12-10)

Almost every job now mentions AI, so the map has to separate jobs where **AI is the subject of the work** (build, set up, improve or teach an LLM system) from jobs where AI is only **the freelancer's tool** (a video editor "who works in Claude", a web developer "using Claude Code"). Mark the second kind `off: true`; read the description, not just the title. Rough jobs/week below are after removing off-topic jobs; "off" is the share of read jobs marked off-topic.

| Sub-niche | Title query | Jobs/week | Off | Noise |
|---|---|---|---|---|
| AI automation | `ai automation` | ≈140 | 10% | mostly CRM / n8n / GoHighLevel with an AI step |
| AI agents | `ai agent` | ≈80 | 35% | sales and cold-calling roles "for an AI startup", testers |
| AI engineer / developer | `ai engineer` | ≈60 | 35% | long-term product roles; some ML / computer vision |
| AI integration | `ai integration` | ≈30 | 5% | clean |
| Claude | `claude` | ≈25–30 core | 65% | editors, designers, web devs who must use Claude or Claude Code |
| Voice AI | `voice ai` | ≈25 | 60% | voice recording for model training, cold callers |
| RAG | `rag` | ≈20 | 10% | usually part of a larger product |
| AI chatbots | `ai chatbot` | ≈13 | 5% | template posts from new accounts with no history |
| OpenAI / GPT | `openai` | ≈10 | 0% | clean |
| MCP servers | `mcp` | ≈10 | 20% | research interviews, directory submissions |
| ChatGPT | `chatgpt` | ≈8 | 40% | GEO/AEO (AI-search SEO) is a third of it |
| LangChain | `langchain` | ≈3 | 0% | small fixes, $10–50 |
| Prompt engineering | `prompt engineer` | ≈2 | 40% | half is image / video prompts |
| Fine-tuning | `fine tuning` | <1 | 50% | "fine-tune my website / ads / book" |
| AI training (adjacent) | `ai trainer` | ≈18 | 80% | account-rental "US-only partner" posts; legal part is domain experts and speech data |
| LLM (umbrella) | `llm` | ≈37 | 10% | reference row only |

Lesson: a tool name in the title (Claude, ChatGPT, Figma, Canva…) is a hiring filter far more often than the subject. Expect 40–65% off-topic for tool-name queries and budget an extra page.

## Starter maps for other niches (untested; probe and adjust)

- **SEO**: `seo`, `technical seo`, `link building`, `local seo`, `shopify seo`, `seo content`, `keyword research`, `schema`, `wordpress seo`, `geo`/`aeo` (AI search), adjacent: `content writer`.
- **Paid ads**: `meta ads` + `facebook ads` (one sub-niche, two probes), `google ads`, `tiktok ads`, `ppc`, `linkedin ads`, `ad creative`, `media buyer`, `amazon ppc`, adjacent: `ugc`.
- **Automation / AI**: `n8n`, `make.com`, `zapier`, `ai agent`, `chatbot`, `gohighlevel`, `airtable`, `api integration`, `voice ai`, adjacent: `python`.
