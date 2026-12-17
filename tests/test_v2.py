"""V2 regression tests: verified gates, contact routing, stable-ID sync, send safety."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from test_engine import BUYERS, event
from tropic_assets.core import Store, POTENTIAL_ONLY
from tropic_assets.contacts import (add_contact, classify_contact, contact_email_ready,
                                   choose_contact, contact_metrics, extract_contact_candidates,
                                   enrichment_queries)
from tropic_assets.outreach import build_draft, send_one
from tropic_assets.sheets import TABS, make_rows, plan_reconciliation, plan_all


def new_contact(lid, *, tier='A', **kw):
    d=dict(lead_id=lid,tier=tier,full_name='Riley Smith',title='Plant Manager',
           email='riley@example.com',source_url='https://example.com/official',
           source_type='official_company',email_verification='published_official',
           channel='email',role_status='current_confirmed',relevance='facility',
           status='approved')
    d.update(kw)
    return d


class ContactQualificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Store(Path(self.tmp.name)/'v2.sqlite3')

    def tearDown(self):
        self.db.close(); self.tmp.cleanup()

    def test_verified_event_and_plant_manager_email_is_eligible(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')
        self.assertEqual(choose_contact(self.db,lid)['tier'],'A')

    def test_contact_does_not_override_unverified_event(self):
        lid,_=self.db.upsert(event(event_verified=False),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertIsNone(choose_contact(self.db,lid))
        self.assertEqual(self.db.get_leads()[0]['stage'],'Raw prospect')

    def test_contact_does_not_override_missing_equipment_evidence(self):
        lid,_=self.db.upsert(event(equipment_relevance_verified=False),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertIsNone(choose_contact(self.db,lid))

    def test_contact_does_not_override_missing_monetization(self):
        lid,_=self.db.upsert(event(buyer_route_verified=False),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertNotEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')

    def test_published_general_inbox_is_tier_b_routing_only(self):
        lid,_=self.db.upsert(event(contact_name='',contact_email='',contact_status=''),BUYERS)
        add_contact(self.db,new_contact(lid,tier='B',full_name='',title='',email='info@example.com',
                                        relevance='general_business',role_status='not_applicable'))
        chosen=choose_contact(self.db,lid)
        self.assertIsNotNone(chosen)
        d=build_draft(self.db,lid)
        self.assertEqual(d['status'],'draft-ready')
        self.assertIn('direct me to the person',d['body'])
        self.assertEqual(d['recipient'],'info@example.com')

    def test_unrelated_hr_contact_is_excluded(self):
        lid,_=self.db.upsert(event(),BUYERS)
        c=new_contact(lid,tier='D',title='Senior HR Manager',status='approved')
        add_contact(self.db,c)
        self.assertIsNone(choose_contact(self.db,lid))
        self.assertEqual(classify_contact(title='Human Resources Manager',email='hr@example.com',official_source=True,channel='email'),'D')

    def test_phone_only_and_form_only_stay_out_of_email_queue(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid,tier='C',email='',channel='phone',phone='512-555-0180',status='manual_call_needed'))
        add_contact(self.db,new_contact(lid,tier='C',email='',channel='form',phone='',contact_form='https://example.com/form',status='manual_form_needed'))
        self.assertIsNone(choose_contact(self.db,lid))
        self.assertEqual(contact_metrics(self.db)['tier_c_other_routes'],2)

    def test_inferred_email_cannot_be_sent(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid,email_verification='inferred'))
        self.assertIsNone(choose_contact(self.db,lid))
        self.assertEqual(self.db.get_leads()[0]['stage'],'Relevant industrial asset potential')

    def test_duplicate_contact_id_is_upserted_once(self):
        lid,_=self.db.upsert(event(),BUYERS)
        first,new=add_contact(self.db,new_contact(lid))
        second,created=add_contact(self.db,new_contact(lid,notes='additional evidence'))
        self.assertEqual(first,second)
        self.assertTrue(new); self.assertFalse(created)
        self.assertEqual(contact_metrics(self.db)['tier_a_professionals'],1)

    def test_optout_and_prior_send_prevent_ready(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.db.suppress('riley@example.com','', 'Opted out')
        self.db.refresh_stage(lid)
        self.assertIsNone(choose_contact(self.db,lid))
        self.assertNotEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')
        self.db.db.execute('INSERT INTO outreach(id,lead_id,recipient,status) VALUES(?,?,?,?)',('sent1',lid,'riley@example.com','sent'))
        self.db.db.commit();self.db.refresh_stage(lid)
        self.assertEqual(self.db.get_leads()[0]['stage'],'Contacted')

    def test_already_acquired_receiver_is_excluded(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid,full_name='Casey Receiver',title='Court-appointed receiver',asset_authority=True))
        self.db.record_review(lid,'Already acquired','Court approved sale documented','https://example.org/transaction',exclude=True)
        self.assertNotEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')

    def test_long_completed_closure_not_ready_without_unsold_evidence(self):
        old=(date.today()-timedelta(days=180)).isoformat()
        lid,_=self.db.upsert(event(event_at=old),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertNotEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')

    def test_modernization_event_can_qualify_with_real_contact(self):
        lid,_=self.db.upsert(event(event_type='modernization',probable_equipment='older machining center possibly replaced'),BUYERS)
        add_contact(self.db,new_contact(lid))
        self.assertEqual(self.db.get_leads()[0]['stage'],'Outreach-ready')
        self.assertIn('Industrial equipment inquiry',build_draft(self.db,lid)['subject'])

    def test_rediscovery_preserves_asset_status_and_confirmed_work(self):
        lid,_=self.db.upsert(event(equipment_status='Available confirmed — one CNC mill, owner approval needed'),BUYERS)
        self.db.db.execute('INSERT INTO equipment(id,lead_id,category,ownership_confirmed) VALUES(?,?,?,?)',('EQ1',lid,'cnc',1))
        self.db.db.commit()
        self.db.upsert(event(source_url='https://example.net/reposted',equipment_status=POTENTIAL_ONLY,
                             event_verified=False,equipment_relevance_verified=False,buyer_route_verified=False),BUYERS)
        row=self.db.get_leads()[0]
        self.assertIn('Available confirmed',row['equipment_status'])
        self.assertEqual(int(row['event_verified']),1)
        self.assertEqual(self.db.db.execute('SELECT COUNT(*) FROM equipment WHERE ownership_confirmed=1').fetchone()[0],1)

    def test_scraped_email_candidates_never_approved(self):
        candidates=extract_contact_candidates('<p>Operations info@example.com</p>', 'https://example.com/contacts')
        self.assertEqual(len(candidates),1)
        self.assertEqual(candidates[0]['tier'],'D')
        self.assertEqual(candidates[0]['email_verification'],'candidate_unverified')
        self.assertTrue(any('permit' in q for q in enrichment_queries('Plant Co','Austin','TX')))

    def test_no_live_email_without_switches_even_if_contact_ready(self):
        lid,_=self.db.upsert(event(),BUYERS)
        add_contact(self.db,new_contact(lid))
        with patch.dict(os.environ,{'TROPIC_ALLOW_SEND':'false','GMAIL_SENDING_ENABLED':'false'},clear=True):
            with self.assertRaises(PermissionError): send_one(self.db,lid,True)
        self.assertEqual(self.db.metrics()['emails_sent'],0)


class ReconciliationTests(unittest.TestCase):
    def test_same_id_preserves_newer_manual_notes_and_reports_conflict(self):
        headers=TABS['Lead Pipeline']
        local=[headers,['TC-1','y','Example','','','','','','','','','','','','','','','','','','','','','','','stale local']]
        remote=[headers,['TC-1','y','Example','','','','','','','','','','','','','','','','','','','','','','','manual update']]
        plan=plan_reconciliation('Lead Pipeline',remote,local)
        self.assertEqual(plan['append'],[])
        self.assertEqual(plan['conflicts'][0]['reason'],'sheet_authority_row_differs')

    def test_unrelated_rows_append_by_unique_id(self):
        h=TABS['Contact Routes']
        a=[h,['A1','L1']]
        b=[h,['A1','L1'],['A2','L2']]
        plan=plan_reconciliation('Contact Routes',a,b)
        self.assertEqual(len(plan['append']),1)
        self.assertEqual(plan['append'][0][0],'A2')
        rerun=plan_reconciliation('Contact Routes',b,b)
        self.assertEqual(rerun['append'],[])

    def test_existing_gmail_message_id_blocks_replayed_send(self):
        out=TABS['Outreach Email Log']
        original=['MSG1','TC-1','C','a@example.com','','subject','body','jackson@tropiccommerce.com','','','G123','THREAD','sent']
        duplicate=['MSG2','TC-2','D','b@example.com','','subject','body','jackson@tropiccommerce.com','','','G123','THREAD','sent']
        plan=plan_reconciliation('Outreach Email Log',[out,original],[out,duplicate],remote_other={'Outreach Email Log':[out,original]})
        self.assertEqual(plan['append'],[])
        self.assertEqual(plan['conflicts'][0]['reason'],'duplicate_gmail_message_id')

    def test_existing_sent_lead_blocks_new_outreach_id(self):
        out=TABS['Outreach Email Log']
        original=['MSG1','TC-1','C','a@example.com','','s','b','','','','G123','TH','sent']
        duplicate=['MSG2','TC-1','C','a@example.com','','s','b','','','','G124','TH','draft-ready']
        plan=plan_reconciliation('Outreach Email Log',[out,original],[out,duplicate],remote_other={'Outreach Email Log':[out,original]})
        self.assertEqual(plan['conflicts'][0]['reason'],'existing_sheet_successful_send_for_lead')

    def test_suppression_and_referrals_preserved_after_stale_sync(self):
        supp=TABS['Suppression List']; refs=TABS['Referral Transactions']
        remote={'Suppression List':[supp,['someone@example.com','Example','opt out','2026-12-15']],
                'Referral Transactions':[refs,['REF1','EQ1','miedema','','written','yes']]}
        local={'Suppression List':[supp], 'Referral Transactions':[refs]}
        plans=plan_all(remote,local)
        self.assertEqual(plans['Suppression List']['append'],[])
        self.assertEqual(plans['Referral Transactions']['append'],[])
        self.assertEqual(remote['Suppression List'][1][2],'opt out')

    def test_interrupted_append_resumes_without_duplicate(self):
        h=TABS['Research Signals'];local=[h,['S1','Event 1'],['S2','Event 2']]
        partial=[h,['S1','Event 1']]
        resumed=plan_reconciliation('Research Signals',partial,local)
        self.assertEqual([x[0] for x in resumed['append']],['S2'])

    def test_duplicate_remote_id_fails_closed(self):
        h=TABS['Contact Routes']
        with self.assertRaisesRegex(ValueError,'duplicate remote stable ID'):
            plan_reconciliation('Contact Routes',[h,['A1'],['A1']],[h,['A2']])

    def test_wrong_header_fails_closed(self):
        with self.assertRaisesRegex(ValueError,'header mismatch'):
            plan_reconciliation('Lead Pipeline',[['BAD COLUMN'],['TC-1']],[TABS['Lead Pipeline'],['TC-2']])

    def test_dashboard_is_never_overwritten(self):
        p=plan_reconciliation('Dashboard',[['manual','real commission']],[['new','stale']])
        self.assertTrue(p['ignored_dashboard'])
        self.assertEqual(p['append'],[])


if __name__=='__main__': unittest.main()

class AdditionalDocTests(unittest.TestCase):
    def test_permit_text_captures_email_as_unverified_not_sendable(self):
        from tropic_assets.contacts import extract_text_contact_candidates
        text='Permit responsible official: Riley Smith Plant Manager email riley@industrial.example.com 512-555-0182'
        x=extract_text_contact_candidates(text,'https://example.org/permit.pdf')
        self.assertEqual(x[0]['tier'],'D')
        self.assertEqual(x[0]['email_verification'],'candidate_unverified')
        self.assertIn('Riley Smith',x[0]['source_excerpt'])

    def test_direct_draft_uses_selected_contact_not_unrelated_warn_contact(self):
        from tropic_assets.outreach import draft_for_lead
        l=event(contact_name='Harry HR',city='Austin')
        chosen=dict(tier='A',full_name='Riley Smith',title='Plant Manager')
        subject,body=draft_for_lead(l,chosen)
        self.assertIn('Hi Riley,',body)
        self.assertNotIn('Hi Harry,',body)

class AdditionalSafetyTests(unittest.TestCase):
    def test_legacy_warn_hr_address_does_not_advance_verified_contact_tier(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/'db.sqlite')
            s.upsert(event(contact_name='Human Resources Contact',contact_title='Human Resources Director',
                           contact_status='verified_published',contact_email='hr@example.com'),BUYERS)
            self.assertEqual(s.get_leads()[0]['stage'],'Relevant industrial asset potential')
            s.close()

    def test_company_only_suppression_survives_append_only_sync(self):
        h=TABS['Suppression List'];remote=[h,['','Old Company','opt-out','2026-12-12']]
        local=[h,['','Old Company','opt-out','2026-12-12'],['','New Company','no contact','2026-12-14']]
        r=plan_reconciliation('Suppression List',remote,local)
        self.assertEqual(len(r['append']),1)
        self.assertEqual(r['append'][0][1],'New Company')

    def test_uncertain_send_blocks_retry_regardless_of_new_message_id(self):
        h=TABS['Outreach Email Log']
        first=['MSG1','TC-1','','a@example.com','','','','','','','','','send-uncertain']
        second=['MSG2','TC-1','','a@example.com','','','','','','','','','draft-ready']
        r=plan_reconciliation('Outreach Email Log',[h,first],[h,second],remote_other={'Outreach Email Log':[h,first]})
        self.assertEqual(len(r['append']),0)
        self.assertEqual(r['conflicts'][0]['reason'],'existing_sheet_successful_send_for_lead')

    def test_manual_notes_persist_when_source_is_rediscovered(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/'db.sqlite')
            lid,_=s.upsert(event(notes='Human verified notes: call in January'),BUYERS)
            s.upsert(event(notes='Old headline excerpt',source_url='https://example.org/duplicate'),BUYERS)
            self.assertEqual(s.get_leads()[0]['notes'],'Human verified notes: call in January')
            s.close()
