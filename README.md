# Tropic Commerce — Industrial Asset Sourcing Engine

**Status (December 17, 2026): working local dry-run MVP; no live email or deployed code scheduler.**

Evidence-first nationwide industrial research, buyer matching, persistent lead tracking, outreach drafting, Gmail safety gates, optional Google Sheets synchronization, and a real initial public-source research seed. This system facilitates introductions; Tropic Commerce does **not** buy, transport, or own equipment.

## What is live vs. what still needs setup

| Component | Status |
|---|---|
| SQLite persistent database, event deduplication, evidence and score history | Implemented and regression-tested |
| Published buyer/referral rules | 9 programs curated from official pages, revalidate deal-by-deal |
| Real initial research | 34 initial event signals held in a private local research archive/connected Google Sheet, not included in this public code repository |
| Google News RSS (diverse nationwide search topics) | Working adapter and mocked-feed test; external live fetching requires network |
| Pennsylvania + Wisconsin government WARN | Working structured parsers / industrial filtering; external live fetching requires network |
| Lead scoring and buyer-category compatibility | Implemented, estimates only; actual program eligibility is never automatic |
| Draft generation and suppression | Implemented and tested; no mail sent |
| Gmail send and reply polling | Implemented API boundary; requires independent OAuth credentials for **jackson@tropiccommerce.com**; disabled |
| Google Sheets sync | Implemented; requires an exact existing native Sheet ID and appropriate API credentials |
| Host/scheduled code execution | Not deployed; manually runnable GitHub workflow only; **existing ChatGPT automation already covers 6am/1pm CT research** |

## Quick start (Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cp .env.example .env

tropic-assets init
# Optional: import a separately obtained private seed CSV into your local copy
# tropic-assets import-csv /path/to/verified_event_seed.csv
tropic-assets report
tropic-assets export --dir exports
```

Core software uses only Python's standard library; `pip install -e '.[google]'` adds optional Google API dependencies. You can also run without installing during development: `PYTHONPATH=src python -m tropic_assets.cli report`.

The private research seed and SQLite database are not committed to public GitHub. Each `import-csv` pass uses a stable `company + facility + event type + event year` key. The same lead may collect independent evidence URLs but cannot multiply duplicate leads. Do **not** import AI-generated company guesses: source URL, real company, and actual event context are mandatory. Automated RSS ingestion stops at **unverified raw signals** until someone examines the original source and equipment category.

## Research and usage

```bash
# Network access needed; each command has bounded requests and error reporting
# News headlines are unverified until promoted after independent review
tropic-assets research-rss

# Pull official Pennsylvania WARN entries for curated manufacturing/warehouse names
tropic-assets research-pa
tropic-assets research-wi

tropic-assets report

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

This writes eight tabs in place without creating duplicates: Dashboard, Lead Pipeline, Outreach Email Log, Equipment Opportunities, Buyer Directory, Referral Transactions, Suppression List, Research Run Log. Rows are entered as raw text to prevent spreadsheet formula injection. Deleting source records from Sheets does not modify the database. A ChatGPT automation working directly in the Sheet is a **different** runner; don't assume it has synchronized a disconnected local SQLite installation.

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

Coverage includes stable ID deduplication, repeated seed imports, unknown equipment gating, government-only event signals, optout suppression, reply classification, unrelated office layoffs, public auctions not treated as off-market, buyer exclusivity, and no-live-email switches. The user-facing initial research is not proof of actual commission eligibility.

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

**Limitations:** Not a zero-touch production crawler; nationwide source coverage is incomplete; source updates and program terms require re-verification; zero contacts have been verified to have equipment disposal authority; no incoming reply has been observed; no referral fees agreed; no email sent; no purchase or revenue recorded. All financial outcomes are contingent.
