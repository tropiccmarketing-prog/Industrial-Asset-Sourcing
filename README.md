# Tropic Commerce — Industrial Asset Sourcing Engine

**Status (December 17, 2026): V2 contact-enrichment prototype, verified 40-test offline suite, native operational Google Sheet updated; live code scheduler and standalone Gmail API still NOT deployed.**

Evidence-first nationwide industrial research, buyer matching, persistent lead tracking, outreach drafting, Gmail safety gates, optional Google Sheets synchronization, and a real initial public-source research seed. This system facilitates introductions; Tropic Commerce does **not** buy, transport, or own equipment.

## What is live vs. what still needs setup

| Component | Status |
|---|---|
| SQLite persistent database, independent event/equipment/buyer gates and deduplication | Implemented and regression-tested (40 offline tests) |
| Published buyer/referral rules | 9 programs curated from official pages, revalidate deal-by-deal |
| Real initial research | 34 public-source facility event signals; neither equipment for sale nor outreach contacts confirmed |
| Google News RSS (diverse nationwide search topics) | Working adapter and mocked-feed test; external live fetching requires network |
| Pennsylvania + Wisconsin government WARN | Working structured parsers / industrial filtering; external live fetching requires network |
| Lead scoring and buyer-category compatibility | Implemented, estimates only; actual program eligibility is never automatic |
| Draft generation and suppression | Implemented and tested; no mail sent |
| Gmail send and reply polling | Implemented API boundary; requires independent OAuth credentials for **jackson@tropiccommerce.com**; disabled |
| Google Sheets sync | V2 append-only stable-ID planning with dry-run and conflict logging; existing sheet is authoritative; standalone API credentials still needed |
| Host/scheduled code execution | Not deployed; manually runnable GitHub workflow only; **existing ChatGPT automation already covers 6am/1pm CT research** |

## V2 contact-enrichment improvements

V2 keeps the original codebase and adds a distinct contact module (`contacts.py`), independent mandatory qualification gates, company-level routing tiers, and a regulatory-permit PDF text extractor. A public document email is a **candidate** until its source, professional relevance and current role have been verified.

- **Tier A:** current role-relevant individual (e.g., plant or engineering manager), published business email; may qualify for a personal equipment inquiry.
- **Tier B:** appropriate official company/facility inbox; eligible only for a short routing inquiry.
- **Tier C:** official phone/contact form; queued for manual work, never email-ready.
- **Tier D:** outdated/unverified/inferred/irrelevant HR/legal/suppressed contact; ineligible.

A contact never turns an unverified event into an outreach-ready lead. Independent flags require verified event, plausible equipment type, verified compatible buyer category, qualified live email route, freshness, no sold/excluded asset, suppression checks, and no prior send.

**Current real dry-run:** 34 pre-existing leads; 11 (32.4%) have a relevant contact route; 6 (17.6%) have verified published A/B email routes; three direct named professional routes, three company/facility routing inboxes and eight alternate phone/form routes. Four have *provisionally* satisfied local eligibility logic; all require live send-time checks. The Maynard Steel receivership lead is excluded because the foundry was acquired in December 2026. Two non-WARN manufacturer installation signals are stored as unverified research.

The existing native tracker at https://docs.google.com/spreadsheets/d/1LeM5_fgZbG1uTr2Ipmsuqu3KZAc4hiYZ7ltLyHM-wrY/edit has five added sidecar tabs: Contact Routes, Alternate Action Queue, Lead Review Queue, Research Signals, and V2 Enrichment Status. Original lead rows, outreach log, suppression records and transactions were **not** rewritten. Older Dashboard/Lead Pipeline readiness figures may lag newer V2 Enrichment Status; consult the latter for the current research snapshot and revalidate before sending.

See [V2 Changes & Safeguards](docs/V2_CHANGELOG.md) and [Contact Research Playbook](docs/CONTACT_RESEARCH.md).

## Quick start (Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cp .env.example .env

tropic-assets init
tropic-assets import-csv data/verified_event_seed_2026-12-17.csv
tropic-assets report
tropic-assets contact-report
tropic-assets enrich-plan
tropic-assets export --dir exports
```

Core software uses only Python's standard library; `pip install -e '.[google]'` adds optional Google API dependencies. You can also run without installing during development: `PYTHONPATH=src python -m tropic_assets.cli report`.

Each `import-csv` pass uses a stable `company + facility + event type + event year` key. The same lead may collect independent evidence URLs but cannot multiply duplicate leads. Do **not** import AI-generated company guesses: source URL, real company, and actual event context are mandatory. Automated RSS ingestion stops at **unverified raw signals** until someone examines the original source and equipment category.

## Research and usage

```bash
# Network access needed; each command has bounded requests and error reporting
# News headlines are unverified until promoted after independent review
tropic-assets research-rss
tropic-assets research-nonwarn   # machinery replacements, upgrades, relocations — raw signals only

# Pull official Pennsylvania WARN entries for curated manufacturing/warehouse names
tropic-assets research-pa
tropic-assets research-wi

tropic-assets report

# Public regulatory permit, already downloaded, parsed as D-TIER UNVERIFIED candidates
# pip install -e ".[pdf]"
# tropic-assets inspect-permit /path/to/public-permit.pdf --source-url https://state.gov/permit.pdf

# Prepare nontransmitted personalized draft for an existing lead
tropic-assets draft TC-<LEAD_ID>

# Record opt-out/bounce; mandatory before further contact
tropic-assets suppress --email contact@company.com --reason 'Opted out'
```

Records sourced from published government WARN pages are **event signals only**. Equipment categories and machine examples are reasonable operational inferences and are marked accordingly. A verified closure is **not** proof that any asset is for sale, who owns it, or that a finder payment is due.

The nationwide RSS search and two official state WARN adapters are a foundation. To reach 50–100 unique relevant companies per day, add more official state WARN datasets, trade news, state permits, municipal planning, corporate releases, and an evidence-verification agent. The current system does **not** claim to meet that volume automatically.

## Referrals — protect the fee

1. Confirm equipment ownership, asset photos/specs, actual sale authority, listing status and seller consent.
2. Match only equipment accepted by an official verified finder program. A category match is informational, **not registration or eligibility**.
3. Contact buyer to agree fee basis and written registration procedure **before** identifying the seller. Determine exclusivity. **Miedema prohibits redisclosure of submitted leads** under its published conditions.
4. Record registration acknowledgment and buyer response; do not assume successful commission until paid. The `record_referral` local method creates a `planned-not-submitted` record only, and enforces buyer exclusivity.

The program list in `data/buyers.json` identifies current programs with source URLs, specific percentages/bases, registration requirements, and restrictions. It is not legal advice or a referral agreement. Programs can change. No broker representation, contractual signatures, binding offers, or seller information disclosure are automated.

## Google Sheet

The native Google Sheet **Industrial Asset Sourcing — Lead & Outreach Tracker** is the operating view. The **SQLite database is the authority** for local engine state. Set `GOOGLE_SHEET_ID` to its real verified ID and authorize Google Sheets API access for that document, then:

```bash
tropic-assets sync-sheet --id <EXISTING_SHEET_ID>
```

V2 **never overwrites existing rows**. The live Google Sheet is authoritative for outreach, suppression, manual notes, replies, equipment and transactions; the standalone SQLite copy is a research cache. `sync-sheet --id ID` performs DRY RUN of stable-ID reconciliation by default; `sync-sheet --id ID --apply` appends only unseen rows, aborting on duplicate IDs or detected concurrent edits. Never run two automated writers at once. V2 adds five contact/enrichment/research tabs. Existing historical Dashboard and Lead Pipeline rows are preserved even when older V1 stage values disagree; investigate conflicts rather than silently overwriting.

The authorized ChatGPT outbound task is already scheduled for Dec 18, 2026 at 7am Central and reads the new tabs. Do NOT run the standalone Gmail sender while that task is responsible for outreach. Rows are written as raw text to avoid formula injection. Do not mistake a disconnected local SQLite copy for automatic live synchronization.

## Gmail security: DO NOT activate until explicitly approved

**Initial state: sender OFF.** The Gmail connection within ChatGPT is not a reusable local Python credential. For local API calls, complete a separate official Google OAuth setup under the actual business mailbox, with appropriate Gmail permissions, and verify `getProfile` resolves to **jackson@tropiccommerce.com**. A generic `gcloud`/service-account identity alone is insufficient for personal mailbox access.

`send-one` requires all these gates: `--confirm-live`, `TROPIC_ALLOW_SEND=true`, `GMAIL_SENDING_ENABLED=true`, `GMAIL_SENDER=jackson@tropiccommerce.com`, a legally suitable verified complete postal address in `TROPIC_VERIFIED_POSTAL_ADDRESS`, a verified decision-maker email, and no suppression or previous send. Default `.env` has both flags set to false. Never enable both without the owner's new explicit approval.

```bash
# This is expected to FAIL in safe initial setup:
tropic-assets send-one TC-... --confirm-live

# Live sending is deliberately NOT part of today's setup.
# Read only existing outreach threads with separately authorized Gmail read-only OAuth:
tropic-assets poll-replies
```

Uncertain Gmail API responses must not be blindly retried; review the mailbox for the original message first. Send one at a time, not a volume blast. Respect CAN-SPAM and other applicable laws (valid postal address, accurate identity, functioning opt-out, truthful subject lines) before transmission. No auto-replies to complex negotiations.

## Scheduling and deployment

The already-active **Industrial Asset Leads** ChatGPT task runs at **6:00am and 1:00pm Central** and drafts only. The repository's `.github/workflows/manual-dry-run.yml` is deliberately **manual-only** and can run public RSS/WARN research into a temporary artifact, not persistent storage or email. Your laptop sleeping cannot run a local Python scheduler. A persistent hosted job and authorized secret storage would be needed to deploy code-based ingestion and Sheet sync; choose one authoritative scheduler, do not double-contact prospects.

Typical hourly logic for a future authenticated hosted worker: monitor source indexes, capture new signals, verify source and event details, deduplicate and score, queue draft, update sheet, notify on human-verified equipment. Do not automatically promote RSS headlines to confirmed leads.

## Tests

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

Coverage now includes **40** offline tests: independent event/contact/buyer readiness, A/B/C/D routing, unverified mail exclusion, source candidate extraction, old closures, acquired assets, score preservation, duplicate events, suppression, prior outreach, same-ID stale-sheet conflicts, interrupted sync recovery, Gmail message-ID de-duplication, buyer exclusivity, and sender disabled-by-default safeguards. The user-facing initial research is not proof of actual commission eligibility.

## File layout

```text
config/                 RSS searches and example (not-active) schedule
src/tropic_assets/      core, sources, outreach, sheets, cli
private/                local persistent SQLite (excluded from Git)
data/buyers.json        official finder programs and restrictions
data/*seed*.csv         sourced initial research (private/local archive; excluded from public GitHub)
exports/                regenerated CSV tracker views (excluded from Git)
tests/                  no-network safety regression suite
.github/workflows/      manual safe dry-run workflow
.env.example            no passwords or real OAuth keys
```

**Limitations:** Not a zero-touch production crawler; nationwide official government data adapters remain limited; PDF permits require downloaded publicly readable files and optional `pypdf`; current contact roles/actual asset-disposal authority need further validation. No asset has been confirmed for sale, no buyer referral registered, no email sent, no commission received. The one-time ChatGPT campaign will validate and may send fewer than 10 (including zero) on Dec 18. The Python system still needs independent Google OAuth / cloud deployment, and its sync function has only been proven by offline regression simulation, not authenticated Python production use. Do not publish private contact datasets, the SQLite file or Gmail responses in this public repository.
