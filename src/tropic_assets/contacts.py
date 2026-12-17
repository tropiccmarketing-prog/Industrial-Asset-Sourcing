"""Evidence-first contact enrichment and routing tiers.

No guessed addresses and NO automatic outreach.  The discovery adapters produce
CANDIDATES; official-document validation is required before email eligibility.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from .core import valid_email, is_http_url, utcnow

TIER_RANK = {'A': 4, 'B': 3, 'C': 2, 'D': 1}
CONTACT_COLUMNS = (
    'id','lead_id','tier','full_name','title','email','phone','contact_form',
    'source_url','source_type','published_on','verified_at','role_status',
    'email_verification','channel','relevance','asset_authority','status',
    'last_checked','notes'
)
CONTACT_SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
  id TEXT PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES leads(id),
  tier TEXT NOT NULL CHECK(tier IN ('A','B','C','D')),
  full_name TEXT DEFAULT '', title TEXT DEFAULT '', email TEXT DEFAULT '',
  phone TEXT DEFAULT '', contact_form TEXT DEFAULT '', source_url TEXT NOT NULL,
  source_type TEXT DEFAULT '', published_on TEXT DEFAULT '',
  verified_at TEXT DEFAULT '', role_status TEXT DEFAULT 'unconfirmed',
  email_verification TEXT DEFAULT 'unverified', channel TEXT NOT NULL,
  relevance TEXT DEFAULT '', asset_authority INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'research_needed', last_checked TEXT,
  notes TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS contacts_dedup ON contacts(lead_id, id);
CREATE INDEX IF NOT EXISTS contacts_by_lead ON contacts(lead_id,tier);
CREATE TABLE IF NOT EXISTS sync_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, action TEXT NOT NULL,
  tab TEXT, record_id TEXT, detail TEXT NOT NULL
);
"""

# Reject channels that exist exclusively for purposes unrelated to machinery.
UNRELATED = re.compile(r'\b(human resources|recruit|careers|job openings|press|media|privacy|\bhr\b|payroll|legal counsel|attorney|general counsel)\b',re.I)
RELEVANT = re.compile(r'\b(plant manager|operations|facility manager|asset (recovery|disposition)|procurement|purchasing|engineering(?: manager)?|maintenance|owner|president|receiver|division manager|general manager)\b',re.I)


def classify_contact(*, title: str = '', channel: str = '', email: str = '', phone: str = '', contact_form: str = '',
                     official_source: bool = False, asset_authority: bool = False) -> str:
    """Tier describes a routing *possibility*, not confirmed current employment."""
    if not official_source:
        return 'D'
    if title and UNRELATED.search(title) and not asset_authority:
        return 'D'
    if valid_email(email):
        if title and (RELEVANT.search(title) or asset_authority):
            return 'A'
        if channel in {'company_inbox','facility_inbox','operations_inbox'}:
            return 'B'
        return 'D'
    if phone or (contact_form and is_http_url(contact_form)) or (title and RELEVANT.search(title)):
        return 'C'
    return 'D'


def _identity(x: dict[str, Any]) -> str:
    parts = [x.get('lead_id',''),x.get('email','').casefold(),x.get('full_name','').casefold(),
             x.get('phone',''),x.get('contact_form','')]
    return 'CT-' + hashlib.sha256('|'.join(parts).encode()).hexdigest()[:20].upper()


def add_contact(store, contact: dict[str, Any]) -> tuple[str, bool]:
    """Accept manually verified evidence with recorded provenance, never guess emails.

    Mark 'published_official' ONLY when the exact URL was inspected and contains
    the email; an old permit does not certify the employee is still employed.
    """
    x = {str(k):(v.strip() if isinstance(v,str) else v) for k,v in contact.items()}
    if not store.db.execute('SELECT 1 FROM leads WHERE id=?',(x.get('lead_id'),)).fetchone():
        raise ValueError('contact must belong to a known lead')
    if not is_http_url(x.get('source_url','')):
        raise ValueError('contact needs a real source URL')
    if x.get('email') and not valid_email(x['email']):
        raise ValueError('invalid email; never synthesize guessed addresses')
    if x.get('email_verification') == 'published_official' and x.get('source_type') not in {'official_company','government_record','verified_industry_directory'}:
        raise ValueError('official-published requires an official document or verified directory')
    if x.get('channel') == 'email' and not valid_email(x.get('email','')):
        raise ValueError('email channel requires actual published email')
    if x.get('tier') not in TIER_RANK:
        raise ValueError('missing contact tier')
    if x['tier'] == 'A' and not (x.get('title') and (RELEVANT.search(x['title']) or x.get('asset_authority'))):
        raise ValueError('Tier A requires an established relevant professional role')
    if x['tier'] == 'B' and x.get('channel') != 'email':
        raise ValueError('Tier B requires a published official business email')
    x.setdefault('status','needs_current_role_check')
    x.setdefault('role_status','unconfirmed')
    x.setdefault('email_verification','unverified')
    x['id'] = _identity(x)
    x['last_checked'] = utcnow()
    exists = store.db.execute('SELECT * FROM contacts WHERE id=?',(x['id'],)).fetchone()
    # No loose overwrite of an older manually vetted record by a weaker crawl.
    if exists:
        old=dict(exists)
        if old['status']=='approved' and x.get('status')!='approved':
            x['status']='approved'
        if old['role_status']=='current_confirmed' and x.get('role_status')!='current_confirmed':
            x['role_status']='current_confirmed'
        for key in ('verified_at','notes','email_verification'):
            if not x.get(key): x[key]=old[key]
    for key in CONTACT_COLUMNS:
        x.setdefault(key,'' if key not in {'asset_authority'} else 0)
    x['asset_authority']=int(bool(x['asset_authority']))
    keys=list(CONTACT_COLUMNS)
    store.db.execute('INSERT INTO contacts ('+','.join(keys)+') VALUES ('+','.join('?' for _ in keys)+') '
                     'ON CONFLICT(id) DO UPDATE SET '+','.join(f'{key}=excluded.{key}' for key in keys if key not in ('id','lead_id')),
                     [x.get(k) for k in keys])
    store.db.commit()
    store.refresh_stage(x['lead_id'])
    return x['id'], not bool(exists)


def list_contacts(store,lead_id: str | None = None) -> list[dict[str,Any]]:
    if lead_id:
        rs=store.db.execute('SELECT * FROM contacts WHERE lead_id=?',(lead_id,)).fetchall()
    else:
        rs=store.db.execute('SELECT * FROM contacts').fetchall()
    return [dict(r) for r in sorted(rs,key=lambda y:(-TIER_RANK[y['tier']],y['id']))]


def contact_email_ready(contact: dict[str,Any], event_verified: bool, category_verified: bool, buyer_verified: bool) -> tuple[bool,list[str]]:
    fails=[]
    if not event_verified: fails.append('event_unverified')
    if not category_verified: fails.append('equipment_relevance_unverified')
    if not buyer_verified: fails.append('buyer_route_missing')
    if contact.get('tier') not in ('A','B'): fails.append('not_email_tier')
    if contact.get('channel')!='email' or not valid_email(contact.get('email','')): fails.append('no_verified_email')
    if contact.get('email_verification')!='published_official': fails.append('source_email_unverified')
    if contact.get('status') not in ('approved','role_current_confirmed'): fails.append('contact_needs_review')
    if contact.get('tier')=='A' and contact.get('role_status')!='current_confirmed': fails.append('role_currency_unconfirmed')
    if contact.get('tier')=='B' and contact.get('relevance') not in ('general_business','facility','operations'):
        fails.append('unsuitable_routing_inbox')
    return not fails,fails


def choose_contact(store, lead_id: str, *, eligible_only: bool = True) -> dict[str,Any] | None:
    row=store.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone()
    if not row: return None
    lead=dict(row)
    for c in list_contacts(store,lead_id):
        ok, _ = contact_email_ready(c,bool(lead.get('event_verified')),bool(lead.get('equipment_relevance_verified')),
                                    bool(lead.get('buyer_route_verified')))
        if (not eligible_only or ok) and (not ok or not store.is_suppressed(c.get('email',''),lead['company'])):
            if eligible_only and store.has_outreach(lead_id): continue
            return c
    return None


class _PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(); self.text=[]
    def handle_data(self,text): self.text.append(text)


def extract_contact_candidates(content: str, source_url: str) -> list[dict[str,Any]]:
    """Conservative extraction. No scraped candidate is auto-approved or sent to."""
    if not is_http_url(source_url): return []
    parser=_PlainHTML(); parser.feed(content)
    txt=unescape(' '.join(parser.text))
    emails=set(re.findall(r'(?<![\w.])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.])',txt,re.I))
    # No collection of email addresses from social embeds, javascript, tracking code.
    return [{'email':e,'source_url':source_url,'email_verification':'candidate_unverified',
             'channel':'email','tier':'D','status':'research_needed'} for e in sorted(emails)]


def extract_pdf_contact_candidates(pdf_bytes: bytes, source_url: str, max_pages: int = 25) -> list[dict[str, Any]]:
    """Inspect public regulatory PDFs for email candidates (not approved contacts).

    PDF text extraction is optional and never relies on OCR, invented names,
    or guessed email patterns. A person must verify the document, role and
    current employment before recording a professional Tier A contact.
    """
    if not is_http_url(source_url):
        raise ValueError('Official source URL required')
    try:
        from io import BytesIO
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Install optional PDF reader: pip install -e '.[pdf]'") from exc
    reader=PdfReader(BytesIO(pdf_bytes), strict=False)
    text='\n'.join((page.extract_text() or '') for page in list(reader.pages)[:max_pages])
    return extract_text_contact_candidates(text,source_url)


def extract_text_contact_candidates(text: str,source_url: str) -> list[dict[str, Any]]:
    """Candidate-only email extraction from readable permit text and directives."""
    if not is_http_url(source_url): return []
    result=[]
    for match in re.finditer(r'(?<![\w.])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.])',text,re.I):
        email=match.group(0)
        snippet=' '.join(text[max(0,match.start()-175):match.end()+175].split())[:360]
        if email.casefold() not in {x['email'].casefold() for x in result}:
            result.append({'email':email,'source_url':source_url,'email_verification':'candidate_unverified',
                           'channel':'email','tier':'D','status':'research_needed','source_excerpt':snippet})
    return result


def enrichment_queries(company: str, city: str, state: str) -> list[str]:
    prefix=' '.join(x for x in (company,city,state) if x)
    return [
        f'"{company}" "{city}" plant manager environmental operating permit',
        f'"{company}" "{city}" air quality permit responsible official email',
        f'"{company}" industrial wastewater permit facility manager',
        f'"{company}" "{state}" manufacturing association manager',
        f'"{company}" "{city}" procurement operations contact',
        f'"{company}" receiver asset sale court filing',
        f'"{prefix}" official company contact',
    ]


def enrichment_worklist(store,limit:int|None=None)->list[dict[str,Any]]:
    out=[]
    for l in store.get_leads():
        if l['stage'] in ('Commission received','Transaction completed'): continue
        contacts=list_contacts(store,l['id'])
        out.append({'lead_id':l['id'],'company':l['company'],'city':l['city'],'state':l['state'],
                    'existing_routes':len(contacts),'search_queries':enrichment_queries(l['company'],l['city'],l['state'])})
    return sorted(out,key=lambda r:(r['existing_routes']>0,r['company']))[:limit]


def contact_metrics(store)->dict[str,int]:
    all_leads=store.db.execute('SELECT COUNT(*) FROM leads').fetchone()[0]
    coverage=store.db.execute("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE tier IN ('A','B','C')").fetchone()[0]
    emails=store.db.execute("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE tier IN ('A','B') AND channel='email' AND email_verification='published_official'").fetchone()[0]
    direct=store.db.execute("SELECT COUNT(*) FROM contacts WHERE tier='A'").fetchone()[0]
    general=store.db.execute("SELECT COUNT(*) FROM contacts WHERE tier='B'").fetchone()[0]
    alt=store.db.execute("SELECT COUNT(*) FROM contacts WHERE tier='C'").fetchone()[0]
    ready=sum(1 for x in store.get_leads() if x['stage']=='Outreach-ready')
    return {'total_leads':all_leads,'leads_with_routes':coverage,'leads_with_published_emails':emails,
            'tier_a_professionals':direct,'tier_b_routing_emails':general,'tier_c_other_routes':alt,
            'outreach_ready':ready}
