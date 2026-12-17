# Contact acquisition and source verification playbook

## Signal → contact → asset

1. Confirm the original facility event from a dated official/credible source. Record facility separately (avoid mistaking corporate headquarters for closing plant).
2. Search official government air/wastewater/operating permits, EPA facility compliance records, state inspections and court receiverships. Look for permit holder, responsible official, plant manager or liquidation receiver. Extract exact emails **only as candidates**.
3. Crosscheck with current corporate locations/contact pages, industrial association directories, published company operations staff and professional profiles. A 2025 permit is not proof a 2026 role remains current.
4. Contact tiers: A (current relevant named professional with source email); B (official appropriate routing inbox); C (telephone/contact form only); D (outdated, unrelated HR/legal, guessed email, opt-out).
5. Verify equipment niche is plausibly relevant AND compatible with an official buyer referral program; closings, expansions and upgrades do not prove saleable machinery exists.
6. Before outreach, check public auction notices, existing receivers, buyer involvement, completed asset sales, internal machinery moves, and duplicate Gmail messages. If sold/auctioned, do not claim an off-market finder lead.
7. Tier A drafts can ask whether the relevant team expects equipment available; Tier B drafts ask for routing to the right person. Tier C requires manual human-approved call/form action, not outbound automated mail.
8. If seller responds affirmatively, gather serial/model/year/condition/photos/ownership/availability, seek seller permission, and secure buyer referral registration/written terms **before** disclosing seller identity. Respect any exclusivity.

## Command examples

```bash
# Generate company-specific search queries for all uncovered leads
PYTHONPATH=src python -m tropic_assets.cli enrich-plan

# Inspect a public state environmental permit PDF already downloaded locally
pip install -e '.[pdf]'
PYTHONPATH=src python -m tropic_assets.cli inspect-permit /tmp/state-air-permit.pdf \
 --source-url https://state.example.gov/permits/state-air-permit.pdf

# Use the source to manually verify employment, role and current official email.
# The PDF extractor creates no Tier A/B records and does not send mail.

# Measure coverage; never conflate routing rate with verified asset availability
PYTHONPATH=src python -m tropic_assets.cli contact-report
```

## V2 real-world lesson

Maynard Steel's October 2026 receiver notice was highly relevant to initial sourcing, but local Dec 2026 reporting established a completed acquisition. The event is a valuable *historical classification test*, not an eligible unclaimed live lead. Keep it excluded unless evidence of separate unsold surplus appears.
