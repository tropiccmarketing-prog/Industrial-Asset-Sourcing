"""Optional native Google Sheets sync. Existing spreadsheet ID is required; no duplicates."""
from __future__ import annotations
import json
import os
from typing import Any
from .core import Store

TABS = {
  "Dashboard": ["Measure", "Value"],
  "Lead Pipeline": ["Unique Lead ID","Date discovered","Company name","Facility location","State","Industry","Trigger event","Event announcement date","Expected event date","Source URL","Source credibility","Event summary","Potential equipment","Equipment availability status","Contact name","Contact title","Contact email","Contact verification status","Contact source URL","Lead score","Monetization confidence","Compatible buyers","Current pipeline stage","Next action","Last updated","Notes"],
  "Outreach Email Log": ["Outreach ID","Lead ID","Company","Recipient","Contact name","Subject line","Email body","Sending account","Date drafted","Date sent","Gmail message ID","Gmail thread ID","Delivery status","Follow-up date","Response status","Date of latest reply","Response summary","Opt-out status"],
  "Equipment Opportunities": ["Equipment opportunity ID","Associated lead ID","Seller","Equipment category","Manufacturer","Model","Year","Quantity","Serial number","Condition","Operational status","Location","Availability","Removal deadline","Asking price","Photos or supporting file links","Ownership confirmed","Off-market status","Compatible buyers","Estimated value range if supported","Valuation evidence","Next action"],
  "Buyer Directory": ["Buyer ID","Name","Program URL","Verified date","Accepted equipment categories","Payout formula","Compensation basis / notes","Registration requirements","Exclusive referral","Lead must be off-market","Requires direct introduction"],
  "Referral Transactions": ["Referral ID","Equipment opportunity ID","Buyer","Program eligibility","Referral terms agreed","Seller authorization","Exclusivity status","Submission date","Registration confirmation","Expected referral compensation","Compensation basis","Buyer offer","Seller response","Transaction status","Closing date","Actual commission","Payment date"],
  "Suppression List": ["Recipient email","Company","Reason","Date added"],
  "Research Run Log": ["Run ID","Start time","End time","Sources","Raw prospects","New unique prospects","Qualified prospects","Duplicates","Missing contacts","Errors","Outreach drafted","Outreach sent","Notes"],
}


def make_rows(store: Store, buyers: list[dict[str,Any]]) -> dict[str,list[list[Any]]]:
    result = {tab:[hdr] for tab,hdr in TABS.items()}
    metrics = store.metrics()
    result["Dashboard"] += [[k.replace("_"," ").title(),v] for k,v in metrics.items()]
    for x in store.get_leads():
        result["Lead Pipeline"].append([
            x["id"],x["discovered_at"],x["company"],x["facility"],x["state"],x["industry"],x["event_type"],x["announced_at"],x["event_at"],x["source_url"],x["source_credibility"],x["event_summary"],x["probable_equipment"],x["equipment_status"],x["contact_name"],x["contact_title"],x["contact_email"],x["contact_status"],x["contact_source"],x["score"],x["monetization_confidence"],", ".join(json.loads(x["matching_buyers"] or "[]")),x["stage"],x["next_action"],x["updated_at"],x["notes"]
        ])
    lead_map = {x["id"]:x for x in store.get_leads()}
    for x in store.db.execute("SELECT * FROM outreach"):
        l = lead_map.get(x["lead_id"],{})
        result["Outreach Email Log"].append([x["id"],x["lead_id"],l.get("company",""),x["recipient"],l.get("contact_name",""),x["subject"],x["body"],x["sending_account"],x["drafted_at"],x["sent_at"],x["gmail_message_id"],x["gmail_thread_id"],x["status"],x["follow_up_at"],x["response_status"],x["latest_reply_at"],x["response_summary"],"Yes" if store.is_suppressed(x["recipient"], l.get("company","")) else "No"])
    for x in store.db.execute("SELECT * FROM equipment"):
        result["Equipment Opportunities"].append([x["id"],x["lead_id"],lead_map.get(x["lead_id"],{}).get("company",""),x["category"],x["manufacturer"],x["model"],x["year"],x["quantity"],x["serial_number"],x["condition"],x["operational_status"],x["location"],x["available_at"],x["removal_deadline"],x["asking_price"],x["photo_links"],x["ownership_confirmed"],x["offmarket_status"],x["buyer_matches"],x["supported_value_range"],x["valuation_sources"],x["next_action"]])
    for b in buyers:
        result["Buyer Directory"].append([b["id"],b["name"],b["program_url"],b["verified_on"],", ".join(b["categories"]),b["compensation"],b.get("notes",""),b["registration"],"Yes" if b["exclusive_submission"] else "No","Yes" if b["offmarket_required"] else "Not specified","Yes" if b["seller_intro_required"] else "Not specified"] )
    for x in store.db.execute("SELECT * FROM referrals"):
        result["Referral Transactions"].append([x["id"],x["equipment_id"],x["buyer_id"],x["eligibility"],x["written_terms"],x["seller_permission"],x["exclusive_lock"],x["submitted_at"],x["registration_ack"],x["expected_fee"],x["compensation_basis"],x["offer"],x["seller_response"],x["status"],x["closed_at"],x["actual_commission"],x["paid_at"]])
    for x in store.db.execute("SELECT * FROM suppression"):
        result["Suppression List"].append([x["address"],x["company"],x["reason"],x["created_at"]])
    for x in store.db.execute("SELECT * FROM research_runs"):
        result["Research Run Log"].append([x["id"],x["started_at"],x["finished_at"],x["sources"],x["raw_count"],x["new_count"],x["verified_count"],x["duplicates"],x["missing_contacts"],x["errors"],x["drafts"],x["sent_count"],x["notes"]])
    return result


def sync_native_sheet(store: Store, buyers: list[dict[str,Any]], sheet_id: str | None = None) -> dict[str,Any]:
    sid = sheet_id or os.getenv("GOOGLE_SHEET_ID", "")
    if not sid:
        raise RuntimeError("GOOGLE_SHEET_ID is required: reuse the existing tracker, never create another each run")
    try:
        import google.auth
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Install pip install -e '.[google]' and configure application credentials") from exc
    credentials,_ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
    api = build("sheets","v4",credentials=credentials,cache_discovery=False)
    meta = api.spreadsheets().get(spreadsheetId=sid,fields="spreadsheetId,properties(title),sheets(properties(title))").execute()
    if meta.get("properties",{}).get("title") != "Industrial Asset Sourcing — Lead & Outreach Tracker":
        raise RuntimeError("Unexpected target spreadsheet title: refusing to overwrite")
    existing = {s["properties"]["title"] for s in meta.get("sheets",[])}
    missing = set(TABS) - existing
    if missing:
        raise RuntimeError(f"Tracker missing expected tabs: {sorted(missing)}; repair before sync")
    rows = make_rows(store,buyers)
    # Safe modest-sized batches; RAW prevents formula injection from untrusted lead content.
    updates = [{"range":f"'{name}'!A1", "values":values} for name,values in rows.items()]
    result = api.spreadsheets().values().batchUpdate(spreadsheetId=sid,body={"valueInputOption":"RAW","data":updates}).execute()
    return {"spreadsheet_id":sid,"ranges_updated":result.get("totalUpdatedRanges"),"cells_updated":result.get("totalUpdatedCells")}
