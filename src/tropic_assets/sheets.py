"""Conflict-aware, ID-based native Google Sheets reconciliation.

The EXISTING Google Sheet is authoritative for outreach, manual notes, opt-outs,
assets, replies, and transactions. This worker only appends missing stable IDs.
Never replace existing rows at A1, ever. Default is DRY RUN.

Google Sheets has no compare-and-swap cell update. Before applying, this code
re-reads every target tab and aborts on any observed concurrent change. There
remains a narrow race between preflight and Sheets API write; use a single
writer/operational lock when deploying unattended.
"""
from __future__ import annotations
import hashlib
import json
import os
from typing import Any
from .core import Store, utcnow
from .contacts import list_contacts

TABS={
  "Dashboard": ["Measure","Value"],
  "Lead Pipeline": ["Unique Lead ID","Date discovered","Company name","Facility location","State","Industry","Trigger event","Event announcement date","Expected event date","Source URL","Source credibility","Event summary","Potential equipment","Equipment availability status","Contact name","Contact title","Contact email","Contact verification status","Contact source URL","Lead score","Monetization confidence","Compatible buyers","Current pipeline stage","Next action","Last updated","Notes"],
  "Outreach Email Log": ["Outreach ID","Lead ID","Company","Recipient","Contact name","Subject line","Email body","Sending account","Date drafted","Date sent","Gmail message ID","Gmail thread ID","Delivery status","Follow-up date","Response status","Date of latest reply","Response summary","Opt-out status"],
  "Equipment Opportunities": ["Equipment opportunity ID","Associated lead ID","Seller","Equipment category","Manufacturer","Model","Year","Quantity","Serial number","Condition","Operational status","Location","Availability","Removal deadline","Asking price","Photos or supporting file links","Ownership confirmed","Off-market status","Compatible buyers","Estimated value range if supported","Valuation evidence","Next action"],
  "Buyer Directory": ["Buyer ID","Name","Program URL","Verified date","Accepted equipment categories","Payout formula","Compensation basis / notes","Registration requirements","Exclusive referral","Lead must be off-market","Requires direct introduction"],
  "Referral Transactions": ["Referral ID","Equipment opportunity ID","Buyer","Program eligibility","Referral terms agreed","Seller authorization","Exclusivity status","Submission date","Registration confirmation","Expected referral compensation","Compensation basis","Buyer offer","Seller response","Transaction status","Closing date","Actual commission","Payment date"],
  "Suppression List": ["Recipient email","Company","Reason","Date added"],
  "Research Run Log": ["Run ID","Start time","End time","Sources","Raw prospects","New unique prospects","Qualified prospects","Duplicates","Missing contacts","Errors","Outreach drafted","Outreach sent","Notes"],
  "Contact Routes": ["Contact ID","Lead ID","Company","Contact tier","Name","Title","Published email","Phone","Contact form","Source URL","Source type","Published date","Verified date","Role currency","Email verification","Channel","Relevance","Asset authority","Review status","Last checked","Notes"],
  "Alternate Action Queue": ["Contact ID","Lead ID","Company","Contact name","Contact title","Phone","Contact form","Source URL","Proposed action","Status","Notes"],
  "Lead Review Queue": ["Lead ID","Company","Outcome","Reviewed at","Evidence URL","Reason","Exclude from outreach"],
  "Research Signals": ["Signal ID","Title","Link","Published","Publisher","Captured at","Event type","Review status"],
  "V2 Enrichment Status": ["Lead ID","Company","State","Event date","Independent event verification","Equipment relevance verified","Buyer route verified","Current enrichment stage","Contact routes","Approved email route","Review outcome","Excluded from outreach","Next action"],
}


def make_rows(store:Store,buyers:list[dict[str,Any]])->dict[str,list[list[Any]]]:
    result={tab:[hdr] for tab,hdr in TABS.items()}
    metrics=store.metrics()
    result['Dashboard'] += [[k.replace('_',' ').title(),v] for k,v in metrics.items()]
    leads=store.get_leads(); lead_map={x['id']:x for x in leads}
    for x in leads:
        result['Lead Pipeline'].append([
            x['id'],x['discovered_at'],x['company'],x['facility'],x['state'],x['industry'],x['event_type'],x['announced_at'],x['event_at'],x['source_url'],x['source_credibility'],x['event_summary'],x['probable_equipment'],x['equipment_status'],x['contact_name'],x['contact_title'],x['contact_email'],x['contact_status'],x['contact_source'],x['score'],x['monetization_confidence'],', '.join(json.loads(x['matching_buyers'] or '[]')),x['stage'],x['next_action'],x['updated_at'],x['notes']
        ])
    for x in store.db.execute('SELECT * FROM outreach'):
        l=lead_map.get(x['lead_id'],{})
        result['Outreach Email Log'].append([x['id'],x['lead_id'],l.get('company',''),x['recipient'],l.get('contact_name',''),x['subject'],x['body'],x['sending_account'],x['drafted_at'],x['sent_at'],x['gmail_message_id'],x['gmail_thread_id'],x['status'],x['follow_up_at'],x['response_status'],x['latest_reply_at'],x['response_summary'],'Yes' if store.is_suppressed(x['recipient'] or '',l.get('company','')) else 'No'])
    for x in store.db.execute('SELECT * FROM equipment'):
        result['Equipment Opportunities'].append([x['id'],x['lead_id'],lead_map.get(x['lead_id'],{}).get('company',''),x['category'],x['manufacturer'],x['model'],x['year'],x['quantity'],x['serial_number'],x['condition'],x['operational_status'],x['location'],x['available_at'],x['removal_deadline'],x['asking_price'],x['photo_links'],x['ownership_confirmed'],x['offmarket_status'],x['buyer_matches'],x['supported_value_range'],x['valuation_sources'],x['next_action']])
    for b in buyers:
        result['Buyer Directory'].append([b['id'],b['name'],b['program_url'],b['verified_on'],', '.join(b['categories']),b['compensation'],b.get('notes',''),b['registration'],'Yes' if b['exclusive_submission'] else 'No','Yes' if b['offmarket_required'] else 'Not specified','Yes' if b['seller_intro_required'] else 'Not specified'])
    for x in store.db.execute('SELECT * FROM referrals'):
        result['Referral Transactions'].append([x['id'],x['equipment_id'],x['buyer_id'],x['eligibility'],x['written_terms'],x['seller_permission'],x['exclusive_lock'],x['submitted_at'],x['registration_ack'],x['expected_fee'],x['compensation_basis'],x['offer'],x['seller_response'],x['status'],x['closed_at'],x['actual_commission'],x['paid_at']])
    for x in store.db.execute('SELECT * FROM suppression'):
        result['Suppression List'].append([x['address'],x['company'],x['reason'],x['created_at']])
    for x in store.db.execute('SELECT * FROM research_runs'):
        result['Research Run Log'].append([x['id'],x['started_at'],x['finished_at'],x['sources'],x['raw_count'],x['new_count'],x['verified_count'],x['duplicates'],x['missing_contacts'],x['errors'],x['drafts'],x['sent_count'],x['notes']])
    for c in list_contacts(store):
        l=lead_map.get(c['lead_id'],{})
        result['Contact Routes'].append([c['id'],c['lead_id'],l.get('company',''),c['tier'],c['full_name'],c['title'],c['email'],c['phone'],c['contact_form'],c['source_url'],c['source_type'],c['published_on'],c['verified_at'],c['role_status'],c['email_verification'],c['channel'],c['relevance'],c['asset_authority'],c['status'],c['last_checked'],c['notes']])
        if c['tier']=='C':
            action='Call facility / corporate switchboard' if c['phone'] else 'Prepare manual contact form inquiry'
            result['Alternate Action Queue'].append([c['id'],c['lead_id'],l.get('company',''),c['full_name'],c['title'],c['phone'],c['contact_form'],c['source_url'],action,c['status'],c['notes']])
    for x in store.db.execute('SELECT * FROM lead_reviews'):
        result['Lead Review Queue'].append([x['lead_id'],lead_map.get(x['lead_id'],{}).get('company',''),x['outcome'],x['verified_at'],x['evidence_url'],x['reason'],'Yes' if x['excluded_from_outreach'] else 'No'])
    for x in store.db.execute('SELECT * FROM raw_signals'):
        result['Research Signals'].append([x['id'],x['title'],x['link'],x['published'],x['source_name'],x['captured_at'],x['topic'],x['review_status']])
    for l in leads:
        routes=list_contacts(store,l['id'])
        review=store.db.execute('SELECT outcome,excluded_from_outreach FROM lead_reviews WHERE lead_id=?',(l['id'],)).fetchone()
        result['V2 Enrichment Status'].append([l['id'],l['company'],l['state'],l['event_at'],
            'Yes' if l['event_verified'] else 'No','Yes' if l['equipment_relevance_verified'] else 'No',
            'Yes' if l['buyer_route_verified'] else 'No',l['stage'],len(routes),
            'Yes' if l['stage']=='Outreach-ready' else 'No',
            review['outcome'] if review else '', 'Yes' if review and review['excluded_from_outreach'] else 'No',
            l['next_action']])
    return result


def _str(v:Any)->str:
    return '' if v is None else str(v)


def digest_rows(rows:list[list[Any]])->str:
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()


def plan_reconciliation(tab:str,remote:list[list[Any]],local:list[list[Any]],*,remote_other:dict[str,list[list[Any]]]|None=None)->dict[str,Any]:
    """Pure dry-run planner; never update a cell belonging to a known ID.

    For emails and referrals, detect sent/registered ID collisions across tabs.
    """
    if tab=='Dashboard': return {'append':[],'conflicts':[],'existing':len(remote)-1 if remote else 0,'ignored_dashboard':True}
    if not local or local[0]!=TABS[tab]: raise ValueError(f'{tab}: unexpected local headers')
    if remote and remote[0]!=local[0]: raise ValueError(f'{tab}: existing header mismatch; no edits allowed')
    if not remote: remote=[local[0]]
    def stable_key(row):
        if tab=='Suppression List':
            email=_str(row[0] if len(row)>0 else '').strip().casefold()
            company=_str(row[1] if len(row)>1 else '').strip().casefold()
            return email if email else ('company:'+company if company else '')
        return _str(row[0] if row else '').strip().casefold()
    index={};conflicts=[]
    for i,row in enumerate(remote[1:],start=2):
        key=stable_key(row)
        if not key: continue
        if key in index: raise ValueError(f'{tab}: duplicate remote stable ID {key}')
        index[key]=(i,row)
    remote_other=remote_other or {}
    # If a lead already has a successful sent row in Sheet, never append local draft/new attempt.
    sent_leads=set()
    gmail_ids=set()
    for row in remote_other.get('Outreach Email Log',[]):
        if len(row)<13: continue
        status=_str(row[12]).casefold()
        if status in ('sent','delivered','reply','send-reserved','send-uncertain'):
            sent_leads.add(_str(row[1]).casefold())
            if row[10]: gmail_ids.add(_str(row[10]).casefold())
    append=[]
    for row in local[1:]:
        key=stable_key(row)
        if not key: continue
        if key in index:
            if [_str(x) for x in index[key][1]] != [_str(x) for x in row]:
                conflicts.append({'id':key,'reason':'sheet_authority_row_differs','row':index[key][0]})
            continue
        if tab=='Outreach Email Log' and len(row)>12:
            if _str(row[1]).casefold() in sent_leads:
                conflicts.append({'id':key,'reason':'existing_sheet_successful_send_for_lead'})
                continue
            if len(row)>10 and row[10] and _str(row[10]).casefold() in gmail_ids:
                conflicts.append({'id':key,'reason':'duplicate_gmail_message_id'})
                continue
        append.append(row)
        index[key]=(len(remote)+len(append),row)
    return {'append':append,'conflicts':conflicts,'existing':len(remote)-1,'ignored_dashboard':False}


def plan_all(remote:dict[str,list[list[Any]]],local:dict[str,list[list[Any]]])->dict[str,Any]:
    result={}
    for tab,rows in local.items():
        result[tab]=plan_reconciliation(tab,remote.get(tab,[]),rows,remote_other=remote)
    return result


def _load_service():
    try:
        import google.auth
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Install pip install -e '.[google]' and configure independent OAuth credentials") from exc
    credentials,_=google.auth.default(scopes=['https://www.googleapis.com/auth/spreadsheets'])
    return build('sheets','v4',credentials=credentials,cache_discovery=False)


def sync_native_sheet(store:Store,buyers:list[dict[str,Any]],sheet_id:str|None=None,*,apply:bool=False,service=None)->dict[str,Any]:
    sid=sheet_id or os.getenv('GOOGLE_SHEET_ID','')
    if not sid: raise RuntimeError('Existing GOOGLE_SHEET_ID is required; do not create another tracker')
    api=service if service is not None else _load_service()
    meta=api.spreadsheets().get(spreadsheetId=sid,fields='spreadsheetId,properties(title),sheets(properties(title,sheetId,gridProperties))').execute()
    if meta.get('properties',{}).get('title')!='Industrial Asset Sourcing — Lead & Outreach Tracker':
        raise RuntimeError('Wrong spreadsheet: refusing to touch it')
    titles={s['properties']['title']:s['properties']['sheetId'] for s in meta.get('sheets',[])}
    required=set(TABS)-{'Contact Routes','Alternate Action Queue','Lead Review Queue','Research Signals','V2 Enrichment Status'}
    if not required.issubset(titles): raise RuntimeError('An existing tracker tab is missing: stop')
    local=make_rows(store,buyers)
    def read_all():
        result={}
        for tab in TABS:
            if tab not in titles: continue
            # Bounded A1:Z1000, never read unrelated sheets.
            values=api.spreadsheets().values().get(spreadsheetId=sid,range=f"'{tab}'!A1:Z1000").execute().get('values',[])
            result[tab]=values
        return result
    baseline=read_all()
    for tab in ('Contact Routes','Alternate Action Queue','Lead Review Queue','Research Signals','V2 Enrichment Status'):
        if tab not in titles: baseline[tab]=[]
    plan=plan_all(baseline,local)
    planned=sum(len(p['append']) for p in plan.values())
    conflicts={k:v['conflicts'] for k,v in plan.items() if v['conflicts']}
    result={'spreadsheet_id':sid,'dry_run':not apply,'planned_appends':planned,
            'new_tabs':[x for x in TABS if x not in titles],
            'per_tab_appends':{k:len(v['append']) for k,v in plan.items()},
            'conflicts':conflicts,'updated_existing_rows':0}
    if not apply: return result
    # Compare complete tracked snapshots just before writing; abort on an external change.
    check=read_all()
    if any(digest_rows(check.get(k,[]))!=digest_rows(v) for k,v in baseline.items() if k in titles):
        raise RuntimeError('Tracker changed during preflight; aborting, re-run dry-run')
    new_tabs=result['new_tabs']
    if new_tabs:
        add=[{'addSheet':{'properties':{'title':tab}}} for tab in new_tabs]
        api.spreadsheets().batchUpdate(spreadsheetId=sid,body={'requests':add}).execute()
        # Reconciliation writes headers in new tabs; existing tabs are NEVER reheaded.
    updates=[]
    for tab,entry in plan.items():
        if tab=='Dashboard': continue
        rows=entry['append']
        if tab in new_tabs:
            updates.append({'range':f"'{tab}'!A1",'values':[local[tab][0]]})
        if rows:
            rownum=len(baseline.get(tab,[]))+1 if tab not in new_tabs else 2
            updates.append({'range':f"'{tab}'!A{rownum}",'values':[[(_str(v) if v is not None else '') for v in row] for row in rows]})
    if updates:
        api.spreadsheets().values().batchUpdate(spreadsheetId=sid,body={'valueInputOption':'RAW','data':updates}).execute()
    store.db.execute('INSERT INTO sync_audit(at,action,tab,record_id,detail) VALUES(?,?,?,?,?)',
                     (utcnow(),'append_only_sheet_sync','ALL','',json.dumps({'appends':planned,'conflicts':conflicts})))
    store.db.commit()
    result['dry_run']=False
    result['appended_rows']=planned
    return result
