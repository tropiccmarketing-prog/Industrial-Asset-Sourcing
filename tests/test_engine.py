"""Fast standard-library regression tests; no external network or real email."""
import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tropic_assets.core import Store, POTENTIAL_ONLY, buyer_directory, match_buyers
from tropic_assets.outreach import build_draft, classify_reply, send_one, draft_for_lead
from tropic_assets.sources import ingest_rss_signals

ROOT = Path(__file__).resolve().parents[1]
BUYERS = buyer_directory(ROOT / 'data/buyers.json')


def event(**kwargs):
    result = dict(company='Example CNC Inc.', facility='101 Main St, Lubbock TX',city='Lubbock',state='TX',
                  event_type='closure',announced_at='2026-12-14',event_at='2027-03-05',
                  source_url='https://example.org/warn/legit',source_credibility='official',
                  event_summary='Official facility closure notice.', equipment_category='cnc',
                  probable_equipment='CNC possible only',equipment_status=POTENTIAL_ONLY,
                  contact_name='Alex Example',contact_title='Plant Manager',contact_email='alex@example.org',contact_status='verified_decision_maker',
                  event_verified=True,equipment_relevance_verified=True,buyer_route_verified=True)
    result.update(kwargs)
    return result

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'db.sqlite3')

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_buyer_directory_verified(self):
        self.assertGreaterEqual(len(BUYERS),8)
        self.assertTrue(any(b['name']=='King Surplus' for b in BUYERS))
        self.assertTrue(any(b['id']=='miedema' and b['exclusive_submission'] for b in BUYERS))

    def test_duplicate_event_keeps_single_record_and_evidence(self):
        id1, created = self.store.upsert(event(), BUYERS)
        id2, created2 = self.store.upsert(event(source_url='https://example.org/another-report'), BUYERS)
        self.assertTrue(created)
        self.assertFalse(created2)
        self.assertEqual(id1, id2)
        self.assertEqual(self.store.metrics()['all_leads'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM evidence').fetchone()[0],2)

    def test_office_layoff_does_not_qualify(self):
        row=event(event_type='office_layoff',equipment_category='none',probable_equipment='',contact_status='')
        lid,_=self.store.upsert(row,BUYERS)
        r=self.store.db.execute('SELECT * FROM leads WHERE id=?',(lid,)).fetchone()
        self.assertEqual(r['stage'],'Verified business event')
        self.assertEqual(r['monetization_confidence'],'LOW')

    def test_verified_contact_is_not_sufficient_for_offmarket_evidence(self):
        lid,_=self.store.upsert(event(contact_status='verified_published'),BUYERS)
        row=self.store.db.execute('SELECT stage,equipment_status FROM leads WHERE id=?',(lid,)).fetchone()
        self.assertEqual(row['stage'],'Relevant industrial asset potential')
        self.assertEqual(row['equipment_status'],POTENTIAL_ONLY)
        draft=build_draft(self.store,lid)
        self.assertEqual(draft['status'],'provisional-draft-not-sendable')

    def test_outreach_is_never_sent_without_user_authorization(self):
        lid,_=self.store.upsert(event(),BUYERS)
        with self.assertRaises(PermissionError):
            send_one(self.store,lid,False)
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(PermissionError):
                send_one(self.store,lid,True)
        self.assertEqual(self.store.metrics()['emails_sent'],0)

    def test_optout_prevents_drafting_and_new_outreach(self):
        lid,_=self.store.upsert(event(),BUYERS)
        self.store.suppress('alex@example.org','', 'opt out')
        with self.assertRaises(ValueError):
            build_draft(self.store,lid)
        self.store.upsert(event(), BUYERS)
        r=self.store.db.execute('SELECT stage FROM leads WHERE id=?',(lid,)).fetchone()
        self.assertNotEqual(r['stage'],'Outreach-ready')

    def test_previously_contacted_record_cannot_be_requalified(self):
        lid,_=self.store.upsert(event(),BUYERS)
        self.store.db.execute('INSERT INTO outreach(id,lead_id,status) VALUES(?,?,?)',('email1',lid,'sent'))
        self.store.db.commit()
        self.store.upsert(event(),BUYERS)
        self.assertTrue(self.store.has_outreach(lid))
        self.assertEqual(self.store.db.execute('SELECT stage FROM leads WHERE id=?',(lid,)).fetchone()[0],'Contacted')

    def test_exclusive_referral_is_held_to_one_buyer(self):
        lid,_=self.store.upsert(event(),BUYERS)
        self.store.db.execute('INSERT INTO equipment(id,lead_id,category,offmarket_status) VALUES(?,?,?,?)',('EQ1',lid,'cnc','unverified'))
        self.store.db.commit()
        self.store.record_referral('EQ1','miedema',True)
        with self.assertRaisesRegex(ValueError,'exclusivity'):
            self.store.record_referral('EQ1','king_surplus',False)

    def test_public_auction_is_not_assumed_offmarket(self):
        lid,_=self.store.upsert(event(equipment_status='Publicly listed for auction; not off-market'),BUYERS)
        row=self.store.db.execute('SELECT equipment_status FROM leads WHERE id=?',(lid,)).fetchone()
        self.assertIn('not off-market',row['equipment_status'])
        # Buyer matching is informational; it does not claim an eligible off-market referral.
        exact,confidence,_=match_buyers(dict(event(equipment_category='cnc')),BUYERS)
        self.assertTrue(exact)
        self.assertEqual(confidence,'HIGH')

    def test_raw_rss_stays_unverified(self):
        feed='<?xml version="1.0"?><rss><channel><item><title>Factory closure</title><link>https://example.org/event</link><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        queries=Path(self.tmp.name)/'rss.json'
        queries.write_text('{"queries": ["manufacturing closures"]}')
        with patch('tropic_assets.sources.fetch_text',return_value=feed):
            out=ingest_rss_signals(self.store,queries)
            out_again=ingest_rss_signals(self.store,queries)
        self.assertEqual(out['new_signals'],1)
        self.assertEqual(out_again['new_signals'],0)
        self.assertEqual(self.store.metrics()['all_leads'],0)

    def test_seed_import_is_idempotent(self):
        path=ROOT/'data'/'verified_event_seed_2026-12-17.csv'
        if not path.exists():
            self.skipTest('Private research seed is intentionally absent from public GitHub repo')
        first=self.store.import_csv(path,BUYERS)
        second=self.store.import_csv(path,BUYERS)
        self.assertEqual(first['errors'],0)
        self.assertGreaterEqual(first['new'],30)
        self.assertEqual(second['new'],0)
        self.assertEqual(second['duplicate'],first['new'])
        self.assertEqual(self.store.metrics()['outreach_ready'],0)
        self.assertEqual(self.store.metrics()['emails_sent'],0)


    def test_direct_outreach_says_interest_not_broker_business_model(self):
        subject, body = draft_for_lead(event(), {'tier': 'A', 'full_name': 'Alex Example'})
        self.assertIn('Alex', body)
        self.assertIn("I'm interested in details", body)
        self.assertIn('equipment', body.lower())
        self.assertNotIn('industrial equipment buyers', body)
        self.assertNotIn('connect equipment owners', body)
        self.assertNotIn('I will buy', body)
        self.assertNotIn('Business inquiry.', body)
        self.assertTrue(subject.startswith('Equipment availability'))

    def test_routing_inquiry_asks_right_contact_without_broker_pitch(self):
        subject, body = draft_for_lead(event(), {'tier': 'B'})
        self.assertIn('machinery sales', body)
        self.assertIn('could you point me', body)
        self.assertNotIn('I work with industrial equipment buyers', body)
        self.assertNotIn('personally purchase', body)

    def test_reply_classifier(self):
        self.assertEqual(classify_reply('Please remove me from your list'),'Opt-out request')
        self.assertEqual(classify_reply('We have three machines available'),'Potential equipment — human verification required')
        self.assertEqual(classify_reply('No equipment will be sold'),'No equipment available')

if __name__=='__main__':
    unittest.main()

class OfficialSourceAdapterTests(unittest.TestCase):
    def test_wisconsin_filters_nonindustrial_and_dedups(self):
        from tropic_assets.sources import monitor_wisconsin_warn
        html='<table><tr><th>Company</th><th>City</th><th>Affected</th><th>Received</th><th>Type</th><th>Start</th><th>NAICS</th><th>County</th><th>WDA</th></tr>'
        for name,typ,industry in [('Machine Plant','CL','Steel Foundries (except Investment)'),('Office Bank','CL','Commercial Banking'),('Machine Layoff','WR','Steel Foundries (except Investment)')]:
            html+='<tr>'+''.join('<td>'+str(x)+'</td>' for x in (name,'Milwaukee','40','12/1/2026',typ,'2/5/2027',industry,'Milwaukee','Milwaukee'))+'</tr>'
        html+='</table>'
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(Path(tmp)/'a.sqlite')
            with patch('tropic_assets.sources.fetch_text',return_value=html):
                a=monitor_wisconsin_warn(s,BUYERS)
                b=monitor_wisconsin_warn(s,BUYERS)
            self.assertEqual(a['new'],1)
            self.assertEqual(b['new'],0)
            self.assertEqual(s.metrics()['all_leads'],1)
            self.assertEqual(s.get_leads()[0]['company'],'Machine Plant')
            s.close()
