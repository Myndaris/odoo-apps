from datetime import timedelta
from unittest.mock import patch

from lxml import html

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_club_members.controllers import main

from .common import ClubCommon

CREDIT = '<a class="text-reset" href="https://myndaris.com/" target="_blank" rel="nofollow noopener">Powered by Myndaris</a>'


@tagged('post_install', '-at_install')
class TestClubPublic(ClubCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1, order='sequence, id')
        cls.website.write({
            'sequence': -1, 'company_id': cls.company.id, 'myndaris_club_join': True,
            'myndaris_club_user_id': cls.club_user.id})
        cls.today = fields.Date.today()

    def setUp(self):
        super().setUp()
        main._recent_applications.clear()

    def _post(self, **values):
        page = html.fromstring(self.url_open('/club-membership').content)
        data = {
            'csrf_token': page.xpath("//form[@action='/club-membership']/input[@name='csrf_token']/@value")[0],
            'type_id': self.adult.id,
            'name': "Olivia Test",
            'birthdate': '1990-05-01',
            'email': 'olivia@example.com',
            'consent': '1',
            **values,
        }
        return self.url_open('/club-membership', data=data)

    def _get_applications(self):
        return self.env['myndaris.club.application'].search([('name', 'ilike', "Test")])

    # === JOIN FORM === #

    @mute_logger('odoo.http')
    def test_page_only_if_enabled(self):
        self.assertIn("Test Adult", self.url_open('/club-membership').text)
        self.youth.is_public = False
        self.assertNotIn("Test Youth", self.url_open('/club-membership').text)
        self.website.myndaris_club_join = False
        self.assertEqual(self.url_open('/club-membership').status_code, 404)

    def test_credit_is_optional(self):
        self.assertNotIn("Myndaris</a>", self.url_open('/club-membership').text)
        self.website.myndaris_club_credit = True
        self.assertEqual(self.url_open('/club-membership').text.count(CREDIT), 1)

    def test_application_and_approval(self):
        self.assertIn("We have received your application", self._post().text)
        application = self._get_applications()
        self.assertEqual(
            (application.name, application.type_id, application.state, application.company_id),
            ("Olivia Test", self.adult, 'new', self.company))
        self.assertTrue(application.consent_date)
        self.assertEqual(application.activity_ids.user_id, self.club_user)
        self.assertFalse(self.env['res.partner'].search([('email', '=', 'olivia@example.com')]), "Nobody approved it yet")
        # The same form twice is only one application
        self._post(name="olivia test")
        self.assertEqual(len(self._get_applications()), 1)
        self.assertIn('value="olivia@example.com"', self.url_open('/club-membership?family=1').text)

        application.with_user(self.club_user).action_approve()
        member = application.member_id
        self.assertEqual((application.state, member.state), ('approved', 'pending'))
        self.assertEqual((member.email, member.type_id), ('olivia@example.com', self.adult))
        self.assertEqual(member.fee_ids.joining_amount, 10)
        mail = self.env['mail.mail'].search([('model', '=', 'myndaris.club.member'), ('res_id', '=', member.id)])
        self.assertEqual(mail.recipient_ids, member.partner_id)
        self.assertIn(member.sudo().card_token, mail.body_html)
        # And the first fee, with what they have to pay
        mail = self.env['mail.mail'].search([('model', '=', 'myndaris.club.fee'), ('res_id', '=', member.fee_ids.id)])
        self.assertEqual(mail.recipient_ids, member.partner_id)
        self.assertIn("70.00", mail.body_html)

    def test_approval_creates_the_invoice(self):
        self.company.myndaris_club_approval_fee = 'invoice'
        self._post()
        application = self._get_applications()
        application.with_user(self.club_user).action_approve()
        fee = application.member_id.fee_ids
        self.assertEqual((fee.state, fee.invoice_id.amount_untaxed), ('open', 70))
        mail = self.env['mail.mail'].search([('model', '=', 'myndaris.club.fee'), ('res_id', '=', fee.id)])
        self.assertIn(fee.invoice_id.access_token, mail.body_html)

    def test_approval_only_writes_the_fee(self):
        self.company.myndaris_club_approval_fee = 'write'
        self._post()
        application = self._get_applications()
        application.action_approve()
        fee = application.member_id.fee_ids
        self.assertEqual(fee.state, 'to_invoice')
        self.assertFalse(self.env['mail.mail'].search([('model', '=', 'myndaris.club.fee'), ('res_id', '=', fee.id)]))

    def test_application_of_a_portal_user(self):
        new_test_user(self.env, login='club_portal', groups='base.group_portal')
        self.authenticate('club_portal', 'club_portal')
        self.assertIn("We have received your application", self._post().text)
        self.assertEqual(self._get_applications().activity_ids.user_id, self.club_user)

    def test_price_with_taxes(self):
        self._add_tax()
        self.adult.fee = 100
        text = self.url_open('/club-membership').text
        self.assertIn("121.00", text)
        self.assertIn("12.10", text)
        self.assertNotIn("100.00", text)

    def test_applications_of_other_visitors_are_secret(self):
        """Sending the data of somebody else does not show what they wrote."""
        self._post(phone='+34 611 222 333')
        self.authenticate(None, None)
        self._post()
        self.assertEqual(len(self._get_applications()), 2)
        self.assertNotIn('611 222 333', self.url_open('/club-membership?family=1').text)

    def test_existing_contact(self):
        partner = self.env['res.partner'].create({'name': "Olivia Test", 'email': 'Olivia@example.com'})
        self._post()
        application = self._get_applications()
        self.assertEqual(application.similar_partner_ids, partner)
        application.partner_id = partner
        application.action_approve()
        self.assertEqual(application.member_id.partner_id, partner)

    def test_minor_needs_a_guardian(self):
        birthdate = str(self.today - timedelta(days=365 * 10))
        response = self._post(type_id=self.youth.id, birthdate=birthdate, email='')
        self.assertIn('id="club_guardian_name_error"', response.text)
        self.assertFalse(self._get_applications())
        guardian = {'guardian_name': "Mum Test", 'guardian_email': 'mum@example.com', 'guardian_phone': '+34 600 000 000'}
        self._post(type_id=self.youth.id, birthdate=birthdate, email='', **guardian)
        application = self._get_applications()
        self.assertTrue(application.is_minor)
        application.action_approve()
        member = application.member_id
        self.assertEqual((member.guardian_id.name, member.payer_id), ("Mum Test", member.guardian_id))
        self.assertEqual(member._get_mail_partner(), member.guardian_id)

    def test_family(self):
        guardian = {'guardian_name': "Mum Test", 'guardian_email': 'mum@example.com', 'guardian_phone': '+34 600 000 000'}
        birthdate = str(self.today - timedelta(days=365 * 10))
        child = {'type_id': self.family.id, 'birthdate': birthdate, 'email': '', **guardian}
        self._post(name="Leo Test", **child)
        self.assertIn("mum@example.com", self.url_open('/club-membership?family=1').text)
        self._post(name="Mia Test", family='1', **child)
        applications = self._get_applications()
        self.assertEqual(len(applications), 2)
        applications.action_approve()
        members = applications.member_id
        self.assertEqual(len(members.family_id), 1)
        self.assertEqual(len(members.guardian_id), 1, "Both children share the contact of their guardian")
        self.assertEqual(len(members.fee_ids), 1, "One fee for the family")

    def test_parent_and_child_in_one_family(self):
        """The parent who joins and the guardian of the child are only one contact, whoever is first."""
        child = {
            'type_id': self.youth.id, 'birthdate': str(self.today - timedelta(days=365 * 10)), 'email': '',
            'guardian_name': "Olivia Test", 'guardian_email': 'olivia@example.com', 'guardian_phone': '+34 600 000 000'}
        for parent_first in (True, False):
            with self.subTest(parent_first=parent_first):
                forms = [{}, {'name': "Leo Test", **child}]
                for number, values in enumerate(forms if parent_first else reversed(forms)):
                    self._post(**values, **({'family': '1'} if number else {}))
                applications = self._get_applications()
                self.assertEqual(len(applications), 2)
                applications.action_approve()
                members = applications.member_id
                contact = self.env['res.partner'].search([('email', '=', 'olivia@example.com')])
                self.assertEqual(len(contact), 1)
                self.assertEqual(members.partner_id & contact, contact)
                self.assertEqual(members.guardian_id, contact)
                applications.unlink()
                members.fee_ids.unlink()
                members.unlink()
                contact.unlink()

    def test_existing_guardian(self):
        partner = self.env['res.partner'].create({'name': "Mum T.", 'email': 'mum@example.com'})
        self._post(
            type_id=self.youth.id, birthdate=str(self.today - timedelta(days=365 * 10)), email='',
            guardian_name="Mum Test", guardian_email='mum@example.com', guardian_phone='+34 600 000 000')
        application = self._get_applications()
        self.assertEqual(application.similar_guardian_ids, partner)
        application.guardian_partner_id = partner
        self.assertFalse(application.similar_guardian_ids)
        application.action_approve()
        self.assertEqual(application.member_id.guardian_id, partner)

    def test_wrong_data(self):
        for values in (
            {'type_id': self.youth.id},
            {'type_id': '999999'},
            {'birthdate': '1990-99-99'},
            {'birthdate': str(self.today + timedelta(days=3))},
            {'email': 'olivia'},
            {'phone': '12'},
            {'name': ' '},
            {'consent': ''},
        ):
            with self.subTest(values=values):
                self.assertIn('alert-danger', self._post(**values).text)
        self.assertFalse(self._get_applications())

    def test_robots_and_limit(self):
        self.assertIn("We have received your application", self._post(club_website='https://example.com').text)
        self.assertFalse(self._get_applications())
        with patch.object(main, 'MAX_PER_VISITOR_HOUR', 2):
            for letter in "AB":
                self._post(name=f"Olivia Test {letter}")
            self.assertEqual(len(self._get_applications()), 2)
            self.assertIn("too many applications", self._post(name="Olivia Test Last").text)
            self.assertEqual(len(self._get_applications()), 2)

    def test_processed_applications_are_deleted(self):
        self._post()
        application = self._get_applications()
        application.action_reject()
        self.Member._cron_delete_old_data()
        self.assertTrue(application.exists())
        application.processed_date = self.today - timedelta(days=31)
        self.Member._cron_delete_old_data()
        self.assertFalse(application.exists())
        # Nobody has answered this one
        self._post()
        application = self._get_applications()
        self.Member._cron_delete_old_data()
        self.assertTrue(application.exists())
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_club_application SET create_date = create_date - interval '13 months' WHERE id = %s",
            [application.id])
        self.env.invalidate_all()
        self.Member._cron_delete_old_data()
        self.assertFalse(application.exists())

    def test_privacy_notice_says_the_truth(self):
        text = self.url_open('/club-membership').text
        self.assertIn("until the club deletes it", text)
        self.company.myndaris_club_retention_months = 12
        text = self.url_open('/club-membership').text
        self.assertNotIn("until the club deletes it", text)
        self.assertIn("months more", text)

    # === CARDS === #

    def _get_urls(self, member):
        member = member.sudo()
        return f'/club-membership/card/{member.card_token}', f'/club-membership/check/{member.check_token}'

    @mute_logger('odoo.http')
    def test_card_and_check(self):
        member = self._create_member("Olivia Secret", join_date=self.today)
        self._renew(member, until=self.today, mode='paid')
        card, check = self._get_urls(member)
        response = self.url_open(card)
        self.assertIn("Olivia Secret", response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        response = self.url_open(check)
        self.assertIn("Valid today", response.text)
        self.assertIn(member.number, response.text)
        self.assertIn("O. S.", response.text)
        for secret in ("Olivia", "Secret", "Test Adult", 'olivia@example.com', member.sudo().card_token):
            self.assertNotIn(secret, response.text)
        # A new card replaces the previous one
        member.with_user(self.club_user).action_new_card()
        self.env.flush_all()
        self.assertEqual(self.url_open(check).status_code, 404)
        self.assertEqual(self.url_open(card).status_code, 404)

    def test_unpaid_member_is_not_valid(self):
        member = self._create_member("Olivia Secret", join_date=self.today)
        _card, check = self._get_urls(member)
        text = self.url_open(check).text
        self.assertIn("Not valid today", text)
        self.assertNotIn("No Current Fee", text)
        self.authenticate('club_user', 'club_user')
        text = self.url_open(check).text
        self.assertIn("Olivia Secret", text)
        self.assertIn("No Current Fee", text)

    @mute_logger('odoo.http')
    def test_former_member_has_no_card(self):
        member = self._create_member("Olivia Secret", join_date=self.today, left_date=self.today)
        for url in self._get_urls(member):
            response = self.url_open(url)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("Olivia", response.text)
        self.assertEqual(self.url_open('/club-membership/check/no').status_code, 404)

    def test_printed_cards(self):
        members = self._create_member("Olivia Secret") | self._create_member("Noah Secret")
        content = self.env['ir.actions.report']._render_qweb_html(
            'myndaris_club_members.action_report_club_card', members.ids)[0].decode()
        codes = html.fromstring(content).xpath("//img[@alt='QR code'][starts-with(@src, 'data:image/png;base64,')]")
        self.assertEqual(len(codes), 2)
        self.assertIn("Olivia Secret", content)

    def test_printed_card_in_the_language_of_the_member(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.adult.with_context(lang='es_ES').name = "Adulto"
        member = self._create_member("Olivia Secret")
        member.partner_id.lang = 'es_ES'
        content = self.env['ir.actions.report']._render_qweb_html(
            'myndaris_club_members.action_report_club_card', member.ids)[0].decode()
        self.assertIn(">Adulto<", content)

    def test_website_menu(self):
        settings = self.env['res.config.settings'].create({'website_id': self.website.id})
        settings.action_add_myndaris_club_menu()
        settings.action_add_myndaris_club_menu()
        self.assertEqual(self.env['website.menu'].search_count(
            [('url', '=', '/club-membership'), ('website_id', '=', self.website.id)]), 1)

    def test_person_in_charge_is_proposed(self):
        self.website.myndaris_club_user_id = False
        settings = self.env['res.config.settings'].with_user(self.club_manager).sudo().new({
            'website_id': self.website.id, 'myndaris_club_join': True})
        settings._onchange_myndaris_club_join()
        self.assertEqual(settings.myndaris_club_user_id, self.club_manager)

    def test_new_applications_in_the_overview(self):
        self._post()
        self.assertEqual(self.adult.application_count, 1)
        action = self.adult.with_user(self.club_user).action_open_applications()
        self.assertEqual(action['domain'], [('type_id', '=', self.adult.id)])
