"""Drafting, strict no-send defaults, reply processing. Never silently email anyone."""
from __future__ import annotations
import base64
import hashlib
import os
import re
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone
from typing import Any
from .core import Store, POTENTIAL_ONLY, utcnow, valid_email
from .contacts import choose_contact, list_contacts

AUTHORIZED_SENDER = "jackson@tropiccommerce.com"

def draft_for_lead(lead: dict[str, Any], contact: dict[str, Any] | None = None) -> tuple[str, str]:
    """Short, truthful equipment-availability inquiry, never a buyer impersonation.

    The opening message does not disclose the referral business model unnecessarily,
    but never claims we are the direct purchaser or have made a binding offer.
    """
    company = lead["company"]
    location = (lead.get("city") or lead.get("state") or "your").strip()
    evt = (lead.get("event_type") or "").lower()

    if evt in ("closure", "plant_closure", "production_line_closure"):
        context = f"I saw the announcement about your {location} facility."
        question = "Do you expect to sell any older machinery or equipment as part of the transition?"
    elif evt in ("relocation", "production_relocation"):
        context = f"I saw the update about your {location} facility."
        question = "Are there any machines you plan to sell rather than relocate?"
    elif evt in ("upgrade", "modernization", "equipment_replacement", "machinery_installation"):
        context = f"I saw the update about equipment changes at {company}."
        question = "Is any of the older machinery available for sale?"
    else:
        context = f"I'm reaching out regarding equipment at your {location} facility."
        question = "Do you have any surplus machinery or equipment that might be available for sale?"

    subject = f"Equipment availability — {company}"
    if contact and contact.get("tier") == "B":
        body = (
            f"Hi,\n\n{context} {question}\n\n"
            "If someone else handles machinery sales at that facility, could you point me "
            "in the right direction?\n\n"
            "Thanks,\nJackson\nTropic Commerce"
        )
        return subject, body

    first_name = ((contact.get("full_name") if contact else "") or lead.get("contact_name") or "").strip().split(" ")[0]
    greeting = f"Hi {first_name}," if first_name else "Hi,"
    body = (
        f"{greeting}\n\n{context} {question} "
        "I'm interested in details if anything is available.\n\n"
        "Thanks,\nJackson\nTropic Commerce"
    )
    return subject, body


def build_draft(store: Store, lead_id: str) -> dict[str, Any]:
    row=store.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone()
    if not row: raise ValueError('Unknown lead ID')
    lead=dict(row)
    qualified=choose_contact(store,lead_id,eligible_only=True)
    candidates=list_contacts(store,lead_id)
    chosen=qualified or (candidates[0] if candidates else None)
    recipient=(chosen.get('email','') if chosen else lead.get('contact_email','')).strip()
    if recipient and store.is_suppressed(recipient,lead['company']):
        raise ValueError('Suppression list prohibits outreach to this lead')
    subject,body=draft_for_lead(lead,chosen)
    oid='MSG-'+hashlib.sha256((lead_id+'|'+recipient).encode()).hexdigest()[:18]
    status='draft-ready' if qualified and lead['stage']=='Outreach-ready' else 'provisional-draft-not-sendable'
    # A draft must not replace a real sent Gmail ID, status, recipient, or reply.
    store.db.execute('INSERT INTO outreach(id,lead_id,recipient,subject,body,sending_account,drafted_at,status) '
                     'VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
                     'subject=CASE WHEN outreach.status IN (\'sent\',\'delivered\',\'reply\',\'send-reserved\',\'send-uncertain\') THEN outreach.subject ELSE excluded.subject END,'
                     'body=CASE WHEN outreach.status IN (\'sent\',\'delivered\',\'reply\',\'send-reserved\',\'send-uncertain\') THEN outreach.body ELSE excluded.body END,'
                     'status=CASE WHEN outreach.status IN (\'sent\',\'delivered\',\'reply\',\'send-reserved\',\'send-uncertain\') THEN outreach.status ELSE excluded.status END',
                     (oid,lead_id,recipient,subject,body,AUTHORIZED_SENDER,utcnow(),status))
    store.db.commit()
    return {'draft_id':oid,'status':status,'recipient':recipient,'subject':subject,'body':body,
            'contact_tier':chosen['tier'] if chosen else None}


def google_gmail_service(scopes: list[str]):
    try:
        import google.auth
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("Install optional google requirements: pip install -e '.[google]'") from exc
    creds, _ = google.auth.default(scopes=scopes)
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def send_one(store: Store, lead_id: str, explicit_confirmation: bool = False) -> dict[str, Any]:
    """One locally authorized send; no automated campaign is enabled in this repository.

    Reserve first, then send once; a missing network acknowledgment stays UNCERTAIN
    and requires human Gmail reconciliation, never an automatic retry.
    """
    if not explicit_confirmation: raise PermissionError('Live send requires --confirm-live')
    if os.getenv('TROPIC_ALLOW_SEND','').casefold()!='true' or os.getenv('GMAIL_SENDING_ENABLED','').casefold()!='true':
        raise PermissionError('Live sending disabled: both independent switches required')
    if os.getenv('GMAIL_SENDER')!=AUTHORIZED_SENDER:
        raise PermissionError('Only jackson@tropiccommerce.com is authorized')
    address=os.getenv('TROPIC_VERIFIED_POSTAL_ADDRESS','').strip()
    if not address or len(address.split())<6 or not re.search(r'\b\d{5}(?:-\d{4})?\b',address):
        raise PermissionError('Confirmed full postal address required')
    lead_row=store.db.execute('SELECT * FROM leads WHERE id=?',(lead_id,)).fetchone()
    if not lead_row or lead_row['stage']!='Outreach-ready':
        raise PermissionError('Lead did not independently pass business-event and equipment gates')
    lead=dict(lead_row)
    contact=choose_contact(store,lead_id,eligible_only=True)
    if not contact or not valid_email(contact['email']):
        raise PermissionError('No eligible verified direct or routing contact')
    recipient=contact['email']
    if store.is_suppressed(recipient,lead['company']):raise PermissionError('Recipient suppressed')
    if store.has_outreach(lead_id):raise PermissionError('Already contacted or send state uncertain')
    service=google_gmail_service(['https://www.googleapis.com/auth/gmail.send','https://www.googleapis.com/auth/gmail.readonly'])
    profile=service.users().getProfile(userId='me').execute()
    if profile.get('emailAddress','').lower()!=AUTHORIZED_SENDER:
        raise PermissionError('Google OAuth sender identity mismatch')
    subject,body=draft_for_lead(lead,contact)
    full_body=body+'\n\nTropic Commerce LLC | '+address+"\nTo stop future emails, reply 'remove'."
    oid='MSG-'+hashlib.sha256((lead_id+'|'+recipient).encode()).hexdigest()[:18]
    # Gmail API is not an idempotent send endpoint. Reserve in durable SQLite
    # before requesting a send. Any error beyond this point must be reconciled.
    with store.db:
        if store.db.execute("SELECT 1 FROM outreach WHERE lead_id=? AND status IN ('sent','delivered','reply','send-reserved','send-uncertain')",(lead_id,)).fetchone():
            raise PermissionError('Send already reserved, completed, or uncertain')
        store.db.execute('INSERT INTO outreach(id,lead_id,recipient,subject,body,sending_account,drafted_at,status) '
                         "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET status='send-reserved',body=excluded.body,subject=excluded.subject",
                         (oid,lead_id,recipient,subject,full_body,AUTHORIZED_SENDER,utcnow(),'send-reserved'))
    msg=EmailMessage();msg['From']=AUTHORIZED_SENDER;msg['To']=recipient;msg['Subject']=subject
    msg.set_content(full_body)
    encoded=base64.urlsafe_b64encode(msg.as_bytes()).decode()
    try:
        result=service.users().messages().send(userId='me',body={'raw':encoded}).execute()
        gid=result['id'];tid=result.get('threadId','')
    except Exception:
        with store.db:
            store.db.execute('UPDATE outreach SET status=\'send-uncertain\' WHERE id=?',(oid,))
        raise RuntimeError('Gmail send outcome uncertain; inspect real Sent mailbox BEFORE any retry') from None
    with store.db:
        store.db.execute("UPDATE outreach SET status='sent',sent_at=?,gmail_message_id=?,gmail_thread_id=? WHERE id=?",
                         (utcnow(),gid,tid,oid))
        store.db.execute("UPDATE leads SET stage='Contacted',updated_at=? WHERE id=?",(utcnow(),lead_id))
    return {'gmail_message_id':gid,'gmail_thread_id':tid,'lead_id':lead_id,'recipient':recipient}


def classify_reply(body: str) -> str:
    txt = " ".join(body.casefold().split())
    if re.search(r"\b(unsubscribe|remove me|stop emailing|do not contact|take me off)\b", txt):
        return "Opt-out request"
    if re.search(r"\b(undeliverable|delivery status notification|mail delivery failed)\b", txt):
        return "Delivery failure"
    if re.search(r"\b(out of office|automatic reply|on vacation)\b", txt):
        return "Out-of-office"
    if re.search(r"\b(no equipment|nothing to sell|not selling|no machinery)\b", txt):
        return "No equipment available"
    if re.search(r"\b(we have|we are selling|machines available|equipment available)\b", txt):
        return "Potential equipment — human verification required"
    return "Response received — human review required"


def poll_replies(store: Store) -> dict[str, int]:
    """Only Gmail threads previously sent by this engine; does not reply or negotiate."""
    service = google_gmail_service(["https://www.googleapis.com/auth/gmail.readonly"])
    profile = service.users().getProfile(userId="me").execute()
    if profile.get("emailAddress", "").lower() != AUTHORIZED_SENDER:
        raise PermissionError("Reply monitor is restricted to authorized business inbox")
    outcome = {"threads_checked":0, "new_responses":0, "optouts":0}
    rows = store.db.execute("SELECT * FROM outreach WHERE gmail_thread_id IS NOT NULL AND gmail_thread_id<>''").fetchall()
    for row in rows:
        outcome["threads_checked"] += 1
        thread = service.users().threads().get(userId="me", id=row["gmail_thread_id"], format="full").execute()
        replies = []
        for msg in thread.get("messages", []):
            headers = {h.get("name","").lower():h.get("value","") for h in msg.get("payload",{}).get("headers",[])}
            if AUTHORIZED_SENDER in headers.get("from","").casefold():
                continue
            reply_from = headers.get("from","")
            if not reply_from:
                continue
            snippet = msg.get("snippet", "")
            replies.append((msg.get("internalDate",""), snippet, reply_from))
        if not replies:
            continue
        latest = sorted(replies)[-1]
        status = classify_reply(latest[1])
        if row["response_status"] == status and row["response_summary"] == latest[1][:400]:
            continue
        outcome["new_responses"] += 1
        if status == "Opt-out request":
            store.suppress(row["recipient"], "", "Direct opt-out reply")
            outcome["optouts"] += 1
        store.db.execute("UPDATE outreach SET response_status=?,response_summary=?,latest_reply_at=?,status='reply' WHERE id=?",
                         (status,latest[1][:400],utcnow(),row["id"]))
        store.db.execute("UPDATE leads SET stage='Response received',updated_at=? WHERE id=?",(utcnow(),row["lead_id"]))
    store.db.commit()
    return outcome
