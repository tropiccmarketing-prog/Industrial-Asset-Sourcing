# V2 optimization record — 2026-12-17

## Evidence-first outcomes

- The starting cohort remains **34 unique event leads**, all closure-related. 28 have official-source labels. No inventory or completed referral is confirmed.
- **14 documented contact routes** cover **11 businesses (32.4%)**, improving from only 3 published professional emails (8.8%). This is *route coverage*, not necessarily email eligibility.
- **6 businesses (17.6%)** have a Tier A/B published email route; 3 A-type named relevant professional routes, 3 B-type general/facility inboxes. Two A contacts are not eligible for outreach: one older permit requires role recency recheck, and one receiver's sale was completed. Other 8 C-tier phone/form routes are not email-ready.
- **4 leads** currently pass local provisional event/equipment/buyer/contact stage; all require time-of-send mailbox, suppression, recency and liquidation checks. No live messages sent. **23 other initial records remain raw prospects** under the independent-event-verification gate, even where the original source was government-labeled; the original 28 government-source labels are not themselves proof of current asset availability.
- A Wisconsin receiver lead was **excluded** because a December 2026 acquisition/sale resolved the core closure event; do not present its prior receiver as a new open-off-market finder lead.
- Two manufacturer-sourced non-WARN equipment installation announcements retained as **unverified signals** (not equipment-for-sale claims).

## Code changes

- `core.py`: independent event, equipment and buyer gates; standalone opportunity scoring; hold high-quality status and confirmed equipment through weak re-ingestion; review exclusions and closure freshness; incremental migration of the original SQLite database.
- `contacts.py`: multi-route A/B/C/D tiering, traceable original source, role currency and channel verification, regulatory permit candidate parser, generated per-company research plan, and contact metrics.
- `outreach.py`: direct-vs-routing templates; selected-contact-name accuracy; reserved/uncertain statuses for Gmail response ambiguity; still OFF until multiple authorization conditions are met.
- `sources.py` and `config/nonwarn_queries.json`: original news and state WARN adapters plus targeted queries for machine replacements, new CNC installations, plant relocations and production-line modernization; source headlines remain unverified.
- `sheets.py`: stable-ID append-only planner, no A1 replacement, no existing row mutation, simulated interrupted-run recovery, preflight snapshot check, conflict audit. LIVE operational Sheet is primary; SQLite secondary.
- `cli.py`: `contact-report`, `enrich-plan`, `research-nonwarn`, `inspect-permit`, and `sync-sheet --apply` (opt-in). Never sends by default.
- `tests/`: 44 offline tests passing on 2026-12-17. These tests do not prove live cloud deployment or live Gmail/Sheets API auth.

## Sheet and automation

We updated **only new tabs** in the existing Google Sheet ID `1LeM5_fgZbG1uTr2Ipmsuqu3KZAc4hiYZ7ltLyHM-wrY`: Contact Routes, Alternate Action Queue, Lead Review Queue, Research Signals, V2 Enrichment Status. Existing Lead Pipeline, Outreach Email Log, Equipment, Referral, Suppression, Dashboard, and Research Run data were left in place, no duplicate Sheet created. Readback verified all five tabs.

The previously configured one-time ChatGPT outreach at **07:00 America/Chicago on December 18, 2026** was updated IN PLACE to inspect the V2 tabs, exclude previously acquired assets, use A/B-appropriate templates, and require live anti-duplicate/suppression/source review. Only `jackson@tropiccommerce.com`, with approved mailing footer. The existing 06:00/13:00 research task continues. No competing campaign or live email was initiated during development.

## Known limitations / recommended next milestone

1. Make more of the 23 uncovered companies reachable (at least 70% route coverage and 40% approved mail-route long-term targets; neither met).
2. Recheck current role and asset ownership, especially older closures and relocated machinery. A named plant manager is not evidence of a machine sale.
3. Add more state regulatory/air-permit and trade-publication adapters with documented rate limits; each record must retain dated evidence.
4. Prove end-to-end cloud persistence and authorized Python Google OAuth only after deliberate operational approval; avoid duplicate writers with ChatGPT automations.
5. Verify potential finder compensation terms in writing before giving asset-owner information to anyone; no income is booked until actually received.
