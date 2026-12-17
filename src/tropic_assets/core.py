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
    """OPPORTUNITY value is separate from CONTACT usability, not inflated by emails.

    Components are evidence-weighted 0-100 heuristics, not asset valuations.
    """
    evt = str(lead.get("event_type") or "").lower()
    verified = bool(lead.get("event_verified"))
    detail = {
        "event_credibility": (25 if evt in {"closure","relocation","consolidation","upgrade","modernization","replacement"} else 0) if verified else 0,
        "equipment_relevance": (24 if lead.get("equipment_category") in {"cnc","metal_fabrication","plastics","electronics"} else 17) if lead.get("equipment_relevance_verified") else 0,
        "monetization_compatibility": (20 if monetization == "HIGH" else 12 if monetization == "MEDIUM" else 0) if lead.get("buyer_route_verified") else 0,
        "freshness": 0,
        "offmarket_potential": 0,
    }
    timeline = str(lead.get("event_at") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", timeline):
        try:
            days = (date.fromisoformat(timeline)-date.today()).days
            detail["freshness"] = 20 if 0<=days<=120 else 15 if -14<=days<0 else 10 if -60<=days<0 else 6 if 120<days<=180 else 0
        except ValueError: pass
    status=str(lead.get("equipment_status") or POTENTIAL_ONLY).casefold()
    if not any(z in status for z in ("already auctioned","already sold","liquidated","transferred","publicly listed")):
        # This indicates a *research angle*, not proof of exclusive/off-market assets.
        detail["offmarket_potential"] = 8 if verified else 2
    score=min(100,sum(detail.values()))
    contact_status = lead.get('contact_status') or ''
    detail['contact_quality_independent'] = {
        'verified_decision_maker':85,'verified_general':70,'verified_published':30,
    }.get(contact_status,0)
    return score,detail


def truthy(value: Any) -> bool:
    return value is True or value == 1 or str(value).strip().casefold() in {"true","yes","1"}


def current_eligible(lead: dict[str, Any]) -> bool:
    """Old closures require affirmative evidence that unsold assets remain."""
    text=str(lead.get('equipment_status') or '').casefold()
    if any(z in text for z in ('already auctioned','already sold','liquidated','equipment transferred','publicly listed for auction')):
        return False
    when=lead.get('event_at') or ''
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}',when):
        try:
            days=(date.fromisoformat(when)-date.today()).days
            if days < -90 and not any(z in text for z in ('unsold confirmed','available confirmed')):
                return False
        except ValueError: return False
    return True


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
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path)
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)
        self.migrate_v2()

    def migrate_v2(self) -> None:
        from .contacts import CONTACT_SCHEMA
        columns={x['name'] for x in self.db.execute('PRAGMA table_info(leads)')}
        extras={
            'event_verified':'INTEGER NOT NULL DEFAULT 0',
            'equipment_relevance_verified':'INTEGER NOT NULL DEFAULT 0',
            'buyer_route_verified':'INTEGER NOT NULL DEFAULT 0',
            "contact_tier": "TEXT NOT NULL DEFAULT 'D'",
            'contact_quality':'INTEGER NOT NULL DEFAULT 0',
            "offmarket_review_status": "TEXT NOT NULL DEFAULT 'pending'",
        }
        for name,spec in extras.items():
            if name not in columns:
                self.db.execute(f'ALTER TABLE leads ADD COLUMN {name} {spec}')
        self.db.executescript(CONTACT_SCHEMA)
        self.db.execute('''CREATE TABLE IF NOT EXISTS lead_reviews(
          lead_id TEXT PRIMARY KEY REFERENCES leads(id), outcome TEXT NOT NULL,
          verified_at TEXT NOT NULL, evidence_url TEXT NOT NULL,
          reason TEXT NOT NULL, excluded_from_outreach INTEGER NOT NULL DEFAULT 0
        )''')
        signal_columns={x['name'] for x in self.db.execute('PRAGMA table_info(raw_signals)')}
        if 'topic' not in signal_columns:
            self.db.execute("ALTER TABLE raw_signals ADD COLUMN topic TEXT DEFAULT 'unspecified'")
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def _lead_stage(self, lead: dict[str,Any], buyers: list[dict[str,Any]]) -> str:
        from .contacts import list_contacts, contact_email_ready, RELEVANT
        lid=lead['id']; existing=lead.get('stage') or ''
        stage='Raw prospect'
        evt=truthy(lead.get('event_verified'))
        asset=truthy(lead.get('equipment_relevance_verified'))
        money=truthy(lead.get('buyer_route_verified'))
        if evt: stage='Verified business event'
        if evt and asset and money: stage='Relevant industrial asset potential'
        has_known_contact=False
        ready=False
        for c in list_contacts(self,lid):
            if c['tier'] in {'A','B'} and c.get('email_verification')=='published_official' and valid_email(c.get('email','')):
                has_known_contact=True
            ok,_=contact_email_ready(c,evt,asset,money)
            review=self.db.execute("SELECT excluded_from_outreach FROM lead_reviews WHERE lead_id=?",(lid,)).fetchone()
            if ok and current_eligible(lead) and not (review and review[0]) and not self.is_suppressed(c['email'],lead['company']):
                ready=True
        # Historic WARN/HR emails are provenance only. Only reviewed Tier A/B contacts
        # may advance a prospect beyond equipment-potential research.
        if evt and has_known_contact: stage='Verified contact'
        if evt and asset and money and ready and not self.has_outreach(lid): stage='Outreach-ready'
        if self.has_outreach(lid): stage='Contacted'
        # A recomputation must never demote a real transaction, reply or equipment confirmation.
        if existing in STAGES and STAGES.index(existing)>=STAGES.index('Contacted') and STAGES.index(existing)>STAGES.index(stage):
            stage=existing
        return stage

    def refresh_stage(self, lead_id: str, buyers: list[dict[str,Any]] | None = None) -> str:
        row=self.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone()
        if not row: raise ValueError('Unknown lead')
        lead=dict(row)
        stage=self._lead_stage(lead,buyers or [])
        contacts=[]
        from .contacts import list_contacts
        contacts=list_contacts(self,lead_id)
        tier=contacts[0]['tier'] if contacts else 'D'
        quality={'A':90,'B':70,'C':35,'D':0}.get(tier,0)
        self.db.execute('UPDATE leads SET stage=?,contact_tier=?,contact_quality=?,updated_at=? WHERE id=?',
                        (stage,tier,quality,utcnow(),lead_id))
        self.db.commit()
        return stage

    def verify_event(self, lead_id: str, *, event:bool, equipment_relevance:bool,
                     buyer_route:bool, reviewed_source: str, reviewer_note: str = '') -> str:
        if not is_http_url(reviewed_source):
            raise ValueError('must cite an actual reviewed evidence URL')
        row=self.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone()
        if not row: raise ValueError('unknown lead')
        self.db.execute('UPDATE leads SET event_verified=?,equipment_relevance_verified=?,buyer_route_verified=?,last_verified_at=? WHERE id=?',
                        (int(event),int(equipment_relevance),int(buyer_route),utcnow(),lead_id))
        self.db.execute('INSERT OR IGNORE INTO evidence(lead_id,source_url,observed_at,excerpt) VALUES(?,?,?,?)',
                        (lead_id,reviewed_source,utcnow(),reviewer_note))
        self.db.commit()
        l=dict(self.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone())
        _, confidence, _=match_buyers(l,buyer_directory(Path(__file__).resolve().parents[2] / 'data' / 'buyers.json'))
        score,parts=calculate_score(l,confidence)
        self.db.execute('UPDATE leads SET score=?,score_detail=? WHERE id=?',(score,json.dumps(parts),lead_id))
        self.db.commit()
        return self.refresh_stage(lead_id)

    def upsert(self, input_lead: dict[str, Any], buyers: list[dict[str, Any]]) -> tuple[str, bool]:
        x={str(k):v.strip() if isinstance(v,str) else v for k,v in input_lead.items()}
        if not x.get('company') or not x.get('facility') or not is_http_url(x.get('source_url','')):
            raise ValueError('Lead requires real company, distinct facility and source URL')
        key=lead_key(x); lid='TC-'+key.upper()
        row=self.db.execute('SELECT * FROM leads WHERE dedup_key=?',(key,)).fetchone()
        new=row is None
        if row:
            lid=row['id']; old=dict(row)
            # Weak rediscovery can only ADD evidence, never erase stronger prior information.
            # Confirmed status / equipment must not be demoted by a newly ingested headline.
            if old.get('equipment_status') not in ('', None, POTENTIAL_ONLY):
                x['equipment_status'] = old['equipment_status']
            for k in ('source_credibility','event_summary','industry','equipment_category','probable_equipment',
                      'contact_name','contact_title','contact_email','contact_source','contact_status','notes',
                      'announced_at','event_at','source_url','equipment_status'):
                if not x.get(k) or (k=='equipment_status' and x.get(k)==POTENTIAL_ONLY and old.get(k)!=POTENTIAL_ONLY):
                    x[k]=old.get(k,'')
            if old.get('source_credibility')=='official' and x.get('source_credibility')!='official':
                x['source_credibility']='official';x['source_url']=old['source_url']
            # Never replace a manually maintained note with a freshly scraped snippet.
            if old.get('notes'):
                x['notes']=old['notes']
            # Stronger previously confirmed professional contact provenance wins over re-scraped guesses.
            old_contact_status=old.get('contact_status') or ''
            if old_contact_status in {'verified_decision_maker','verified_general'} and x.get('contact_status') not in {'verified_decision_maker','verified_general'}:
                for ck in ('contact_name','contact_title','contact_email','contact_source','contact_status'):
                    x[ck]=old.get(ck) or ''
            # Contact updates never imply that the underlying event was independently verified.
            for k in ('event_verified','equipment_relevance_verified','buyer_route_verified'):
                x[k]=truthy(x.get(k)) or truthy(old.get(k))
        x['event_verified']=truthy(x.get('event_verified'))
        x['equipment_relevance_verified']=truthy(x.get('equipment_relevance_verified'))
        x['buyer_route_verified']=truthy(x.get('buyer_route_verified'))
        x['equipment_status']=x.get('equipment_status') or POTENTIAL_ONLY
        compatible,confidence,match_note=match_buyers(x,buyers)
        if not compatible:
            x['buyer_route_verified']=False
        score,detail=calculate_score(x,confidence)
        values=dict(
            id=lid,dedup_key=key,discovered_at=(row['discovered_at'] if row else utcnow()),
            company=x['company'],facility=x['facility'],city=x.get('city',''),state=x.get('state',''),
            industry=x.get('industry',''),event_type=x.get('event_type',''),announced_at=x.get('announced_at',''),
            event_at=x.get('event_at',''),source_url=x['source_url'],
            source_credibility=x.get('source_credibility',''),event_summary=x.get('event_summary',''),
            equipment_category=x.get('equipment_category',''),probable_equipment=x.get('probable_equipment',''),
            equipment_status=x['equipment_status'],contact_name=x.get('contact_name',''),
            contact_title=x.get('contact_title',''),contact_email=x.get('contact_email',''),
            contact_source=x.get('contact_source',''),contact_status=x.get('contact_status',''),
            score=score,score_detail=json.dumps(detail,sort_keys=True),monetization_confidence=confidence,
            matching_buyers=json.dumps(compatible),buyer_match_note=match_note,
            stage=(row['stage'] if row else 'Raw prospect'),next_action=(row['next_action'] if row else 'Review event and find verified contact route'),
            last_verified_at=(row['last_verified_at'] if row else ''),updated_at=utcnow(),notes=x.get('notes',''),
            event_verified=int(x['event_verified']),
            equipment_relevance_verified=int(x['equipment_relevance_verified']),
            buyer_route_verified=int(x['buyer_route_verified']),
            contact_tier=(row['contact_tier'] if row else 'D'),
            contact_quality=(row['contact_quality'] if row else 0),
            offmarket_review_status=(row['offmarket_review_status'] if row else 'pending'),
        )
        fields=list(values)
        self.db.execute(f"INSERT INTO leads ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)}) "
                        + 'ON CONFLICT(id) DO UPDATE SET '
                        + ','.join(f'{k}=excluded.{k}' for k in fields if k not in {'id','dedup_key','discovered_at'}),
                        list(values.values()))
        self.db.execute('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?)',
                        (lid,x['source_url'],utcnow(),x.get('event_summary','')))
        self.db.commit()
        self.refresh_stage(lid,buyers)
        return lid,new

    def record_review(self, lead_id:str, outcome:str, reason:str, evidence_url:str, exclude:bool=False)->None:
        if not self.db.execute('SELECT 1 FROM leads WHERE id=?',(lead_id,)).fetchone():
            raise ValueError('Unknown lead')
        if not is_http_url(evidence_url):raise ValueError('Review requires supporting source URL')
        self.db.execute('INSERT INTO lead_reviews(lead_id,outcome,verified_at,evidence_url,reason,excluded_from_outreach) '
                        'VALUES(?,?,?,?,?,?) ON CONFLICT(lead_id) DO UPDATE SET outcome=excluded.outcome,verified_at=excluded.verified_at,evidence_url=excluded.evidence_url,reason=excluded.reason,excluded_from_outreach=excluded.excluded_from_outreach',
                        (lead_id,outcome,utcnow(),evidence_url,reason,int(exclude)))
        self.db.commit()
        self.refresh_stage(lead_id)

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
        tables = ["leads", "raw_signals", "contacts", "lead_reviews", "outreach", "equipment", "referrals", "suppression", "research_runs", "sync_audit"]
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
