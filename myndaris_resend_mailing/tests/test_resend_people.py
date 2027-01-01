from odoo.tests import tagged

from .common import ResendCommon


@tagged('post_install', '-at_install')
class TestResendPeople(ResendCommon):

    def test_modes(self):
        self._trace(self.mailing, self.anna).set_opened()
        self._click(self.mailing, self.ben)
        self.assertEqual(self._people(), self.carla + self.dario + self.emma)
        self.assertEqual(self._people(mode='opened_not_clicked'), self.anna)
        self.assertEqual(self._people(mode='not_clicked'), self.contacts - self.ben)

    def test_who_answered_or_did_not_receive_it_is_left_out(self):
        self._trace(self.mailing, self.anna).set_replied()
        self._trace(self.mailing, self.ben).set_bounced()
        self._trace(self.mailing, self.carla).set_canceled()
        self._trace(self.mailing, self.dario).set_failed(failure_type='mail_smtp')
        for mode in ('not_opened', 'not_clicked'):
            with self.subTest(mode=mode):
                self.assertEqual(self._people(mode=mode), self.emma)
        self.assertFalse(self._people(mode='opened_not_clicked'))

    def test_blacklist_and_unsubscribed(self):
        self.env['mail.blacklist']._add("ANNA@example.com")
        self.ben.subscription_ids.opt_out = True
        self.assertEqual(self._people(), self.carla + self.dario + self.emma)
        summary = self.mailing._myndaris_resend_summary('not_opened')
        self.assertEqual((summary['received'], summary['refused'], summary['selected']), (5, 2, 3))

    def test_unsubscribed_from_one_of_two_lists(self):
        self.mailing.contact_list_ids += self.other_list
        self.ben.list_ids += self.other_list
        self.ben.subscription_ids.filtered(lambda sub: sub.list_id == self.newsletter).opt_out = True
        self.assertIn(self.ben, self._people())

    def test_no_longer_in_the_list(self):
        self.anna.subscription_ids.unlink()
        self.dario.unlink()
        summary = self.mailing._myndaris_resend_summary('not_opened')
        self.assertEqual((summary['received'], summary['changed'], summary['selected']), (5, 2, 3))

    def test_new_contacts_are_not_recipients(self):
        new = self.env['mailing.contact'].create({
            'name': "New", 'email': "new@example.com", 'list_ids': [(4, self.newsletter.id)]})
        self.assertNotIn(new, self._people())

    def test_an_address_in_several_records(self):
        """Whoever opens the email of one of their records has opened the mailing."""
        twin = self.env['mailing.contact'].create({
            'name': "Anna again", 'email': '"Anna" <Anna@Example.com>', 'list_ids': [(4, self.newsletter.id)]})
        mailing = self._create_sent(self.contacts + twin)
        self._trace(mailing, twin).email = '"Anna" <Anna@Example.com>'
        self._trace(mailing, self.anna).set_opened()
        self.assertEqual(self._people(mailing), self.contacts - self.anna)

    def test_address_changed_between_both_mailings(self):
        self.anna.email = "anna.new@example.com"
        resend = self._resend()
        self.assertIn("anna.new@example.com", self._sent_to(resend))
        self.assertFalse(self._people())
        self.assertEqual(self.mailing._myndaris_resend_summary('not_opened')['limit'], 5)
        resend.mailing_trace_ids.set_opened()
        self.env.invalidate_all()
        self.assertEqual(self.mailing._myndaris_resend_summary('not_opened')['opened'], 5)
        self.assertIn("100.0", self.mailing.myndaris_resend_results)

    def test_other_recipient_model(self):
        """The filter of the mailing still applies, whatever the kind of recipient is."""
        partners = self.env['res.partner'].create([
            {'name': name, 'email': f'{name.lower()}@example.net', 'ref': 'resend'} for name in ("Olga", "Pau", "Rita")])
        mailing = self._create_sent(
            partners, mailing_model_id=self.env['ir.model']._get_id('res.partner'),
            mailing_domain="[('ref', '=', 'resend')]")
        # a contact with the same id as a partner is another person
        self.env['mailing.trace'].create({
            'mass_mailing_id': mailing.id, 'model': 'mailing.contact', 'res_id': partners[2].id,
            'email': partners[2].email, 'trace_status': 'open'})
        self._trace(mailing, partners[0]).set_opened()
        partners[1].ref = False
        self.assertEqual(self._people(mailing), partners[2])
        resend = self._resend(mailing)
        self.assertEqual(self._sent_to(resend), {"rita@example.net"})

    def test_checked_again_when_it_is_sent(self):
        action = self._create_wizard(wait_days=7).action_send()
        resend = self.env['mailing.mailing'].browse(action['res_id'])
        self.assertEqual(resend.state, 'in_queue')
        self.assertEqual(resend.myndaris_resend_recipients, 5)
        self._trace(self.mailing, self.anna).set_opened()
        self.env['mail.blacklist']._add("ben@example.com")
        resend.schedule_date = False
        self._run_queue()
        self.assertEqual(resend.state, 'done')
        self.assertEqual(self._sent_to(resend), {"carla@example.com", "dario@example.com", "emma@example.com"})
        self.assertEqual(len(resend.mailing_trace_ids), 3)

    def test_limit_per_person(self):
        self._trace(self.mailing, self.anna).set_opened()
        first = self._resend()
        self.assertEqual(len(first.mailing_trace_ids), 4)
        self.assertFalse(self._people())
        self.assertEqual(self.mailing._myndaris_resend_summary('not_opened')['limit'], 4)
        # whoever has not received a resend yet can receive one of another kind
        self.assertEqual(self._people(mode='opened_not_clicked'), self.anna)
        # with a higher limit, whoever opened the resend does not receive another one
        self.env['ir.config_parameter'].sudo().set_param('myndaris_resend_mailing.max_resends', 2)
        self._trace(first, self.ben).set_opened()
        self.assertEqual(self._people(), self.carla + self.dario + self.emma)
        second = self._resend(first, wait_days=0)
        self.assertEqual(second.myndaris_resend_source_id, self.mailing)
        self.assertEqual(len(second.mailing_trace_ids), 3)
        self.assertFalse(self._people())

    def test_results_together(self):
        """Each person counts once, whatever they have opened."""
        self.assertFalse(self.mailing.myndaris_resend_results)
        self._trace(self.mailing, self.anna).set_opened()
        resend = self._resend()
        self._click(resend, self.ben)
        self._trace(self.mailing, self.ben).set_opened()
        self._trace(resend, self.carla).set_opened()
        self.env.invalidate_all()
        for mailing in self.mailing + resend:
            results = " ".join(str(mailing.myndaris_resend_results).split())
            # opened: Anna and Ben the first one, Carla only the resend; clicked: Ben, in the resend
            for text in ("60.0%", "20.0%", "width: 40.0%", "width: 20.0%"):
                self.assertIn(text, results)
            self.assertEqual(mailing.myndaris_resend_total, 1)
            self.assertEqual(mailing.myndaris_resend_family_ids, self.mailing + resend)

    def test_first_mailing_deleted(self):
        """Without the first mailing nobody is selected: never the whole list."""
        resend = self._create_wizard()._create_resend()
        self.mailing.unlink()
        self.assertFalse(resend.myndaris_resend_source_id)
        self.assertFalse(resend._get_recipients())
        self.assertEqual(resend.myndaris_resend_recipients, 0)

    def test_duplicate_and_turn_into_a_normal_mailing(self):
        self._trace(self.mailing, self.anna).set_opened()
        resend = self._create_wizard()._create_resend()
        duplicate = resend.copy()
        self.assertEqual(set(duplicate._get_recipients()), set((self.contacts - self.anna).ids))
        duplicate.action_myndaris_resend_detach()
        self.assertEqual(set(duplicate._get_recipients()), set(self.contacts.ids))

    def test_uninstall(self):
        """The resends that are waiting keep their recipients without the module."""
        self._trace(self.mailing, self.anna).set_opened()
        self.ben.subscription_ids.opt_out = True
        action = self._create_wizard(wait_days=7).action_send()
        resend = self.env['mailing.mailing'].browse(action['res_id'])
        resend._myndaris_resend_fix_recipients()
        self.assertEqual(resend.state, 'draft')
        self.assertEqual(resend.mailing_model_id.model, 'mailing.contact')
        self.assertEqual(
            self.env['mailing.contact'].search(resend._parse_mailing_domain()), self.carla + self.dario + self.emma)

    def test_large_list(self):
        """The number of queries does not depend on the size of the list."""
        self.env.flush_all()
        self.env.cr.execute(
            """
            INSERT INTO mailing_contact (name, email, email_normalized)
                 SELECT 'Person ' || n, 'p' || n || '@example.org', 'p' || n || '@example.org'
                   FROM generate_series(1, 20000) n;
            INSERT INTO mailing_subscription (contact_id, list_id, opt_out)
                 SELECT id, %(list)s, id %% 10 = 0 FROM mailing_contact WHERE email LIKE '%%@example.org';
            INSERT INTO mailing_trace (mass_mailing_id, model, res_id, email, trace_type, trace_status, sent_datetime)
                 SELECT %(mailing)s, 'mailing.contact', id, email, 'mail',
                        CASE WHEN id %% 4 = 1 THEN 'open' ELSE 'sent' END, now() AT TIME ZONE 'UTC'
                   FROM mailing_contact WHERE email LIKE '%%@example.org';
            """, {'list': self.newsletter.id, 'mailing': self.mailing.id})
        self.env.invalidate_all()
        self.mailing.myndaris_resend_family_ids  # the cache of the mailing itself is not measured
        with self.assertQueryCount(12):
            summary = self.mailing._myndaris_resend_summary('not_opened')
        self.assertEqual(summary['received'], 20005)
        self.assertEqual(summary['opened'], 5000)
        self.assertEqual(summary['refused'], 2000)
        self.assertEqual(summary['selected'], 13005)
