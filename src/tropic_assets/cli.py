"""CLI: `pip install -e .` then `tropic-assets --help`."""
from __future__ import annotations
import argparse
import json
import hashlib
import os
import sys
from pathlib import Path
from .core import Store, buyer_directory, utcnow
from .outreach import build_draft, send_one, poll_replies
from .sources import ingest_rss_signals, monitor_pennsylvania_warn, monitor_wisconsin_warn
from .sheets import sync_native_sheet
from .contacts import enrichment_worklist, contact_metrics, extract_contact_candidates, extract_pdf_contact_candidates

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUYERS = ROOT / "data" / "buyers.json"
DEFAULT_QUERIES = ROOT / "config" / "rss_queries.json"
DEFAULT_NONWARN=ROOT / "config" / "nonwarn_queries.json"


def cli_db(args):
    return Store(args.db or os.getenv("TROPIC_DB_PATH", "private/tropic_assets.sqlite3"))


def main(argv=None):
    p = argparse.ArgumentParser(description="Tropic Commerce evidence-first industrial sourcing. Sending OFF by default.")
    p.add_argument("--db", help="SQLite path (default TROPIC_DB_PATH or private/tropic_assets.sqlite3)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Create persistent SQLite tables")
    imp = sub.add_parser("import-csv", help="Deduplicate and qualify vetted company event records")
    imp.add_argument("file")
    sub.add_parser("research-rss", help="Capture RSS HEADLINES as unverified raw signals, never send")
    sub.add_parser("research-nonwarn", help="Capture NON-WARN modernization, relocation and machine replacement signals")
    sub.add_parser("enrich-plan", help="List per-company contact-research queries without sending or making guessed contacts")
    sub.add_parser("contact-report", help="Report contact tiers and verified routing coverage")
    pdf=sub.add_parser("inspect-permit",help="Extract UNVERIFIED email candidates from a public permit PDF; does not send")
    pdf.add_argument("pdf_path", help="Already downloaded public PDF path")
    pdf.add_argument("--source-url",required=True,help="Official public PDF URL used for manual verification")
    sub.add_parser("research-pa", help="Monitor official Pennsylvania WARN public page")
    sub.add_parser("research-wi", help="Monitor Wisconsin DWD official industrial facility closure table")
    sub.add_parser("report", help="Print verified-funnel metrics and leading prospects")
    exp = sub.add_parser("export", help="Export tracker CSVs locally")
    exp.add_argument("--dir", default="exports")
    dr = sub.add_parser("draft", help="Prepare ONE email draft; never transmit")
    dr.add_argument("lead_id")
    supp = sub.add_parser("suppress", help="Record an opt-out, bounce or prohibited company")
    supp.add_argument("--email", default="")
    supp.add_argument("--company", default="")
    supp.add_argument("--reason", required=True)
    sh = sub.add_parser("sync-sheet", help="Write to known native tracker (requires Google credentials)")
    sh.add_argument("--id", default="")
    sh.add_argument("--apply", action="store_true", help="Explicit opt-in append-only reconciliation; default dry-run")
    send = sub.add_parser("send-one", help="LIVE SEND: gated by 2 switches, verified account/address, and --confirm-live")
    send.add_argument("lead_id")
    send.add_argument("--confirm-live", action="store_true")
    sub.add_parser("poll-replies", help="Match reply threads from already sent engine emails")
    args = p.parse_args(argv)
    buyers = buyer_directory(DEFAULT_BUYERS)
    store = cli_db(args)
    run_start = utcnow()
    try:
        if args.command == "init":
            data = {"created":str(store.path),"email_sending_enabled":False,"verified_buyer_programs":len(buyers)}
        elif args.command == "import-csv":
            data = store.import_csv(args.file,buyers)
        elif args.command == "research-rss":
            data = ingest_rss_signals(store,DEFAULT_QUERIES)
        elif args.command == "research-nonwarn":
            data = ingest_rss_signals(store,DEFAULT_NONWARN)
        elif args.command == "enrich-plan":
            data = {"companies":enrichment_worklist(store)}
        elif args.command == "contact-report":
            data = contact_metrics(store)
        elif args.command == "inspect-permit":
            data = {"candidates_unverified":extract_pdf_contact_candidates(Path(args.pdf_path).read_bytes(),args.source_url)}
        elif args.command == "research-pa":
            data = monitor_pennsylvania_warn(store,buyers)
        elif args.command == "research-wi":
            data = monitor_wisconsin_warn(store,buyers)
        elif args.command == "report":
            data = {"metrics":store.metrics(),"top_leads":[{k:r[k] for k in ("id","company","state","event_at","equipment_category","score","stage","source_url")} for r in store.get_leads()[:15]]}
        elif args.command == "export":
            data = {"files":store.export_csv(args.dir,buyers)}
        elif args.command == "draft":
            data = build_draft(store,args.lead_id)
        elif args.command == "suppress":
            store.suppress(args.email,args.company,args.reason)
            data = {"suppressed":True,"address":args.email,"company":args.company}
        elif args.command == "sync-sheet":
            data = sync_native_sheet(store,buyers,args.id,apply=args.apply)
        elif args.command == "send-one":
            data = send_one(store,args.lead_id,args.confirm_live)
        elif args.command == "poll-replies":
            data = poll_replies(store)
        else:
            p.error("Unknown command")
        if args.command in {"import-csv", "research-rss", "research-pa", "research-wi", "research-nonwarn"}:
            import secrets
            rid = "RUN-" + secrets.token_hex(8).upper()
            err = data.get("errors", [])
            store.db.execute(
                "INSERT INTO research_runs(id,started_at,finished_at,sources,raw_count,new_count,"
                "verified_count,duplicates,missing_contacts,errors,drafts,sent_count,notes)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid,run_start,utcnow(),
                 str(args.file) if args.command=="import-csv" else args.command,
                 data.get("rows",data.get("articles",data.get("raw_entries",data.get("table_rows",0)))),
                 data.get("new",data.get("new_signals",0)),
                 data.get("new",0) if args.command=="import-csv" else 0,
                 data.get("duplicate",0),
                 0,json.dumps(err),0,0,"No outreach sent; source review required"),
            )
            store.db.commit()
            data["research_run_id"] = rid
        print(json.dumps(data,indent=2,default=str))
    finally:
        store.close()

if __name__ == "__main__":
    main()
