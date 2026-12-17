"""Evidence-first storage and qualification. No hidden network or email side effects."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


STAGES = [
    "Raw prospect", "Verified business event", "Relevant industrial asset potential",
    "Verified contact", "Outreach-ready", "Contacted", "Response received",
    "Equipment availability confirmed", "Buyer matched", "Referral fee agreed",
    "Referral registered", "Transaction completed", "Commission received",
]
POTENTIAL_ONLY = "Not confirmed — event signal only"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (v or "").casefold())


def lead_key(lead: dict[str, Any]) -> str:
    """Facility-specific key; year prevents two unrelated closure cycles conflating."""
    year = (lead.get("announced_at") or lead.get("event_at") or "unknown")[:4]
    raw = "|".join([norm(lead.get("company", "")), norm(lead.get("facility", "")),
                    norm(lead.get("event_type", "")), year])
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def is_http_url(url: str) -> bool:
    u = urlparse(url or "")
    return u.scheme in ("http", "https") and bool(u.netloc) and not u.username


def valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}", value or ""))


def buyer_directory(path: str | Path) -> list[dict[str, Any]]:
    records = json.loads(Path(path).read_text(encoding="utf-8"))
    return [r for r in records if r.get("confirmed_program") and is_http_url(r["program_url"])]


def match_buyers(lead: dict[str, Any], buyers: list[dict[str, Any]]) -> tuple[list[str], str, str]:
    category = lead.get("equipment_category") or "industrial_other"
    exact = [b["name"] for b in buyers if category in b.get("categories", [])]
    if len(exact) >= 2:
        return exact, "HIGH", "buyer category overlap; deal eligibility still unverified"
    if exact:
        return exact, "MEDIUM", "one explicit referral-category match"
    if lead.get("event_type", "").lower() in {"closure", "consolidation", "relocation"}:
        conditional = [b["name"] for b in buyers if "complete_facility" in b.get("categories", [])]
        return conditional, "MEDIUM" if conditional else "LOW", "conditional whole-facility liquidation only; confirm assets and buyer interest"
    return [], "LOW", "no established category-specific cash-out route"


def calculate_score(lead: dict[str, Any], monetization: str) -> tuple[int, dict[str, int]]:
    """Conservative reproducible 0-100 heuristic; not a factual asset valuation."""
    evt = lead.get("event_type", "").lower()
    event_verified = (lead.get("source_credibility") or "").lower() in {"official", "corporate", "credible_media"}
    detail = {
        "event": (24 if evt == "closure" else 18 if evt in {"relocation", "consolidation"} else 15 if evt == "upgrade" else 4) if event_verified else 0,
        "category": 16 if lead.get("equipment_category") in {"cnc", "metal_fabrication", "plastics", "electronics"} else 10 if lead.get("equipment_category") in {"packaging", "warehouse", "printing"} else 6,
        "monetization": 18 if monetization == "HIGH" else 10 if monetization == "MEDIUM" else 0,
        "recency": 0,
        "contact": 0,
        "offmarket": 3 if (lead.get("equipment_status") or POTENTIAL_ONLY) == POTENTIAL_ONLY else 1,
    }
    timeline = lead.get("event_at", "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", timeline):
        try:
            age = (date.fromisoformat(timeline) - date.today()).days
            detail["recency"] = 15 if -7 <= age <= 120 else 10 if -45 <= age <= 180 else 5 if -90 <= age < -45 else 1
        except ValueError:
            pass
    status = (lead.get("contact_status") or "").lower()
    if status == "verified_decision_maker":
        detail["contact"] = 15
    elif status == "verified_published":
        detail["contact"] = 8
    elif status == "verified_general":
        detail["contact"] = 6
    return min(100, sum(detail.values())), detail


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS leads (
 id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL UNIQUE, discovered_at TEXT NOT NULL,
 company TEXT NOT NULL, facility TEXT NOT NULL, city TEXT, state TEXT, industry TEXT,
 event_type TEXT, announced_at TEXT, event_at TEXT, source_url TEXT NOT NULL,
 source_credibility TEXT, event_summary TEXT, equipment_category TEXT,
 probable_equipment TEXT, equipment_status TEXT NOT NULL,
 contact_name TEXT, contact_title TEXT, contact_email TEXT, contact_source TEXT,
 contact_status TEXT, score INTEGER, score_detail TEXT,
 monetization_confidence TEXT, matching_buyers TEXT, buyer_match_note TEXT,
 stage TEXT, next_action TEXT, last_verified_at TEXT, updated_at TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS evidence (
 lead_id TEXT NOT NULL REFERENCES leads(id), source_url TEXT NOT NULL,
 observed_at TEXT NOT NULL, excerpt TEXT, PRIMARY KEY(lead_id,source_url)
);
CREATE TABLE IF NOT EXISTS outreach (
 id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id), recipient TEXT,
 subject TEXT, body TEXT, sending_account TEXT, drafted_at TEXT,
 sent_at TEXT, gmail_message_id TEXT UNIQUE, gmail_thread_id TEXT,
 status TEXT NOT NULL, response_status TEXT, latest_reply_at TEXT, response_summary TEXT,
 follow_up_at TEXT
);
CREATE TABLE IF NOT EXISTS suppression (
 id INTEGER PRIMARY KEY AUTOINCREMENT, address TEXT, company TEXT, reason TEXT NOT NULL,
 created_at TEXT NOT NULL, UNIQUE(address,company,reason)
);
CREATE TABLE IF NOT EXISTS equipment (
 id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id), category TEXT,
 manufacturer TEXT, model TEXT, year TEXT, quantity TEXT, serial_number TEXT, condition TEXT,
 operational_status TEXT, location TEXT, available_at TEXT, removal_deadline TEXT,
 asking_price TEXT, photo_links TEXT, ownership_confirmed INTEGER DEFAULT 0,
 offmarket_status TEXT, buyer_matches TEXT, supported_value_range TEXT,
 valuation_sources TEXT, next_action TEXT
);
CREATE TABLE IF NOT EXISTS referrals (
 id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL REFERENCES equipment(id), buyer_id TEXT,
 eligibility TEXT, written_terms INTEGER DEFAULT 0, seller_permission INTEGER DEFAULT 0,
 exclusive_lock INTEGER DEFAULT 0, submitted_at TEXT, registration_ack TEXT,
 compensation_basis TEXT, expected_fee TEXT, offer TEXT, seller_response TEXT,
 status TEXT, closed_at TEXT, actual_commission REAL, paid_at TEXT
);
CREATE TABLE IF NOT EXISTS research_runs (
 id TEXT PRIMARY KEY, started_at TEXT, finished_at TEXT, sources TEXT, raw_count INTEGER DEFAULT 0,
 new_count INTEGER DEFAULT 0, verified_count INTEGER DEFAULT 0, duplicates INTEGER DEFAULT 0,
 missing_contacts INTEGER DEFAULT 0, errors TEXT, drafts INTEGER DEFAULT 0,
 sent_count INTEGER DEFAULT 0, notes TEXT
);
CREATE TABLE IF NOT EXISTS raw_signals (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, link TEXT NOT NULL,
 published TEXT, source_name TEXT, captured_at TEXT NOT NULL,
 review_status TEXT NOT NULL DEFAULT 'needs-manual-verification',
 UNIQUE(link)
);
CREATE INDEX IF NOT EXISTS leads_company_idx ON leads(company,state);
CREATE INDEX IF NOT EXISTS outreach_lead_idx ON outreach(lead_id);
"""


class Store:
    def __init__(self, filename: str | Path):
        self.path = Path(filename)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def upsert(self, input_lead: dict[str, Any], buyers: list[dict[str, Any]]) -> tuple[str, bool]:
        x = {str(k): (v.strip() if isinstance(v, str) else v) for k, v in input_lead.items()}
        if not x.get("company") or not x.get("facility") or not is_http_url(x.get("source_url", "")):
            raise ValueError("Lead requires real company, distinct facility and valid source URL")
        key = lead_key(x)
        lid = "TC-" + key.upper()
        row = self.db.execute("SELECT * FROM leads WHERE dedup_key=?", (key,)).fetchone()
        new = row is None
        if row:
            lid = row["id"]
            old = dict(row)
            # Incomplete RSS updates never erase richer, verified curated evidence.
            for name in ("source_credibility", "event_summary", "industry", "equipment_category",
                         "probable_equipment", "contact_name", "contact_title", "contact_email",
                         "contact_source", "contact_status", "notes", "announced_at", "event_at"):
                if not x.get(name):
                    x[name] = old.get(name, "")
            if old.get("source_credibility") == "official" and x.get("source_credibility") != "official":
                x["source_credibility"] = "official"
        x["equipment_status"] = x.get("equipment_status") or POTENTIAL_ONLY
        compatible, confidence, match_note = match_buyers(x, buyers)
        score, score_detail = calculate_score(x, confidence)
        stage = "Verified business event" if x.get("source_credibility") in {"official", "corporate", "credible_media"} else "Raw prospect"
        if stage != "Raw prospect" and confidence != "LOW":
            stage = "Relevant industrial asset potential"
        email_ok = valid_email(x.get("contact_email", ""))
        verified_contact = x.get("contact_status") in {"verified_decision_maker", "verified_published", "verified_general"}
        if verified_contact and email_ok:
            stage = "Verified contact"
        gates = (
            stage != "Raw prospect" and confidence != "LOW" and verified_contact and email_ok
            and x.get("contact_status") == "verified_decision_maker"
            and not self.is_suppressed(x.get("contact_email", ""), x["company"])
            and not self.has_outreach(lid)
            and "publicly listed" not in x["equipment_status"].casefold()
            and "already auctioned" not in x["equipment_status"].casefold()
        )
        if gates:
            stage = "Outreach-ready"
        elif self.has_outreach(lid):
            stage = "Contacted"
        # Preserve *real* downstream progress but allow an opt-out or lost contact
        # to revoke Outreach-ready immediately. Never retain a stale eligibility flag.
        if row and old["stage"] in STAGES and STAGES.index(old["stage"]) >= STAGES.index("Contacted") and STAGES.index(old["stage"]) > STAGES.index(stage):
            stage = old["stage"]
        next_action = (
            "Verify equipment and identify disposal decision-maker; do not assume assets available"
            if not gates else "Review personalized draft; sending remains off"
        )
        values = dict(
            id=lid, dedup_key=key, discovered_at=(row["discovered_at"] if row else utcnow()),
            company=x["company"], facility=x["facility"], city=x.get("city", ""),
            state=x.get("state", ""), industry=x.get("industry", ""), event_type=x.get("event_type", ""),
            announced_at=x.get("announced_at", ""), event_at=x.get("event_at", ""),
            source_url=x["source_url"], source_credibility=x.get("source_credibility", ""),
            event_summary=x.get("event_summary", ""), equipment_category=x.get("equipment_category", ""),
            probable_equipment=x.get("probable_equipment", ""), equipment_status=x["equipment_status"],
            contact_name=x.get("contact_name", ""), contact_title=x.get("contact_title", ""),
            contact_email=x.get("contact_email", ""), contact_source=x.get("contact_source", ""),
            contact_status=x.get("contact_status", ""), score=score,
            score_detail=json.dumps(score_detail, sort_keys=True),
            monetization_confidence=confidence, matching_buyers=json.dumps(compatible),
            buyer_match_note=match_note, stage=stage, next_action=next_action,
            last_verified_at=utcnow(), updated_at=utcnow(), notes=x.get("notes", ""),
        )
        fields = list(values)
        self.db.execute(
            f"INSERT INTO leads ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)}) "
            + "ON CONFLICT(id) DO UPDATE SET "
            + ",".join(f"{k}=excluded.{k}" for k in fields if k not in {"id", "dedup_key", "discovered_at"}),
            list(values.values()),
        )
        self.db.execute(
            "INSERT OR IGNORE INTO evidence VALUES(?,?,?,?)",
            (lid, x["source_url"], utcnow(), x.get("event_summary", "")),
        )
        self.db.commit()
        return lid, new

    def import_csv(self, filename: str | Path, buyers: list[dict[str, Any]]) -> dict[str, int]:
        counts = {"rows": 0, "new": 0, "duplicate": 0, "errors": 0}
        with open(filename, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                counts["rows"] += 1
                try:
                    _, added = self.upsert(row, buyers)
                    counts["new" if added else "duplicate"] += 1
                except (ValueError, sqlite3.Error):
                    counts["errors"] += 1
        return counts

    def is_suppressed(self, address: str, company: str) -> bool:
        row = self.db.execute(
            "SELECT 1 FROM suppression WHERE (address<>'' AND lower(address)=lower(?)) "
            "OR (company<>'' AND lower(company)=lower(?)) LIMIT 1", (address, company),
        ).fetchone()
        return row is not None

    def suppress(self, address: str, company: str, reason: str) -> None:
        if not address and not company:
            raise ValueError("Must provide at least one address or company")
        self.db.execute(
            "INSERT OR IGNORE INTO suppression(address,company,reason,created_at) VALUES(?,?,?,?)",
            (address or "", company or "", reason, utcnow()),
        )
        self.db.commit()

    def has_outreach(self, lead_id: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM outreach WHERE lead_id=? AND status IN ('sent','delivered','reply') LIMIT 1",
            (lead_id,),
        ).fetchone() is not None

    def get_leads(self) -> list[dict[str, Any]]:
        return [dict(x) for x in self.db.execute("SELECT * FROM leads ORDER BY score DESC, company")]

    def record_referral(self, equipment_id: str, buyer_id: str, exclusive: bool) -> None:
        prior = self.db.execute("SELECT buyer_id,exclusive_lock FROM referrals WHERE equipment_id=?", (equipment_id,)).fetchall()
        if prior and (exclusive or any(p["exclusive_lock"] for p in prior)):
            raise ValueError("Buyer exclusivity lock: do not disclose this equipment to a second buyer")
        rid = "REF-" + hashlib.sha256((equipment_id + "|" + buyer_id).encode()).hexdigest()[:16]
        self.db.execute(
            "INSERT INTO referrals(id,equipment_id,buyer_id,exclusive_lock,status) VALUES(?,?,?,?,?)",
            (rid, equipment_id, buyer_id, int(exclusive), "planned-not-submitted"),
        )
        self.db.commit()

    def export_csv(self, folder: str | Path, buyers: list[dict[str, Any]]) -> list[str]:
        dest = Path(folder)
        dest.mkdir(parents=True, exist_ok=True)
        tables = ["leads", "raw_signals", "outreach", "equipment", "referrals", "suppression", "research_runs"]
        exported = []
        for table in tables:
            cur = self.db.execute(f"SELECT * FROM {table}")
            cols = [v[0] for v in cur.description]
            target = dest / (table + ".csv")
            with target.open("w", newline="", encoding="utf-8") as fp:
                writer = csv.writer(fp)
                writer.writerow(cols)
                writer.writerows(cur.fetchall())
            exported.append(str(target))
        buyer_target = dest / "buyers.csv"
        with buyer_target.open("w", newline="", encoding="utf-8") as fp:
            writer = csv.writer(fp)
            cols = ["id", "name", "program_url", "verified_on", "categories", "compensation", "registration", "exclusive_submission", "notes"]
            writer.writerow(cols)
            for b in buyers:
                writer.writerow([json.dumps(b.get(k)) if isinstance(b.get(k), list) else b.get(k, "") for k in cols])
        exported.append(str(buyer_target))
        return exported

    def metrics(self) -> dict[str, int]:
        db = self.db
        scalar = lambda sql: db.execute(sql).fetchone()[0]
        return {
            "all_leads": scalar("SELECT count(*) FROM leads"),
            "official_event_records": scalar("SELECT count(*) FROM leads WHERE source_credibility='official'"),
            "outreach_ready": scalar("SELECT count(*) FROM leads WHERE stage='Outreach-ready'"),
            "emails_sent": scalar("SELECT count(*) FROM outreach WHERE status IN ('sent','delivered','reply')"),
            "confirmed_equipment": scalar("SELECT count(*) FROM equipment WHERE ownership_confirmed=1"),
            "commission_received": scalar("SELECT coalesce(sum(actual_commission),0) FROM referrals WHERE paid_at IS NOT NULL"),
        }
