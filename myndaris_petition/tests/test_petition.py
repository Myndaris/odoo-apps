from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import PetitionMixin


@tagged('post_install', '-at_install')
class TestPetition(PetitionMixin, TransactionCase):

    def test_counts(self):
        self._send_form("pending@example.com")
        self.assertEqual((self.petition.total_count, self.petition.progress), (0, 0), "Without confirmation, it does not count")
        self._sign("one@example.com")
        self._sign("two@example.com")
        self.petition.offline_count = 3
        self.assertEqual(self.petition.signature_count, 2)
        self.assertEqual((self.petition.total_count, self.petition.progress), (5, 50))
        self.petition.goal = 4
        self.assertEqual(self.petition.progress, 100)
        self.petition.goal = 0
        self.assertEqual(self.petition.progress, 0)

    def test_last_day(self):
        today = self.petition._get_today()
        self.petition.date_close = today
        self.assertEqual(self.petition._get_public_state(), 'open', "The last day is included")
        self.assertEqual(self.petition._get_days_left(), 0)
        with self.assertRaises(ValidationError):
            self.petition.date_close = today - timedelta(days=1)

    def test_closes_by_itself(self):
        yesterday = self.petition._get_today() - timedelta(days=1)
        self.petition.date_close = yesterday + timedelta(days=5)
        self.env['myndaris.petition']._cron_daily()
        self.assertEqual(self.petition.state, 'open')
        # The day passes.
        self.env.cr.execute("UPDATE myndaris_petition SET date_close = %s WHERE id = %s", (yesterday, self.petition.id))
        self.petition.invalidate_recordset()
        self.assertEqual(self.petition._get_public_state(), 'closed', "Before the scheduled action runs")
        self.env['myndaris.petition']._cron_daily()
        self.assertEqual(self.petition.state, 'closed')
        self.assertEqual(self.petition.closed_on, yesterday)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.petition.state = 'open'
        self.petition.write({'state': 'open', 'date_close': False})
        self.assertFalse(self.petition.closed_on)

    def test_personal_data_is_deleted(self):
        signature = self._sign("one@example.com", city="Valencia", comment="Shade!", is_public=True, wants_news=True)
        self.petition.offline_count = 2
        self.petition.state = 'victory'
        today = self.petition._get_today()
        self.assertEqual(self.petition.closed_on, today)
        self.petition.closed_on = today - relativedelta(months=12) + timedelta(days=1)
        self.env['myndaris.petition']._cron_daily()
        self.assertEqual(signature.email, "one@example.com")
        self.petition.closed_on = today - relativedelta(months=12)
        self.env['myndaris.petition']._cron_daily()
        for name in ('name', 'email', 'email_key', 'city', 'comment', 'is_public', 'wants_news'):
            self.assertFalse(signature[name], name)
        self.assertEqual(signature.display_name, "Anonymous signature")
        self.assertEqual(self.petition.total_count, 3, "The number of signatures does not change")

    def test_personal_data_is_kept_without_months(self):
        signature = self._sign("one@example.com")
        self.petition.write({'state': 'closed', 'retention_months': 0})
        self.petition.closed_on = '2020-01-01'
        self.env['myndaris.petition']._cron_daily()
        self.assertTrue(signature.email)

    def test_delete_personal_data_now(self):
        signature, pending = self._sign("one@example.com"), self._send_form("two@example.com")
        mails = self._get_mails(signature | pending)
        self.assertEqual(len(mails), 2)
        with self.assertRaises(UserError):
            self.petition.action_delete_personal_data()
        self.petition.state = 'closed'
        designer = new_test_user(self.env, login='petition_designer', groups='base.group_user,website.group_website_designer')
        with self.assertRaises(AccessError):
            self.petition.with_user(designer).action_delete_personal_data()
        self.petition.action_delete_personal_data()
        self.assertFalse(pending.exists())
        self.assertTrue(signature.is_anonymous)
        self.assertFalse(mails.exists(), "They had the address and the secret link")

    def test_reopen(self):
        self._sign("one@example.com")
        self.petition.state = 'closed'
        self.petition.state = 'open'
        self.petition.state = 'closed'
        self.petition.action_delete_personal_data()
        designer = new_test_user(self.env, login='petition_designer', groups='base.group_user,website.group_website_designer')
        with self.assertRaisesRegex(ValidationError, "Duplicate the petition"), self.env.cr.savepoint():
            self.petition.with_user(designer).state = 'open'
        self.petition.state = 'victory'
        self.assertEqual(self.petition.copy().state, 'open')

    def test_unconfirmed_signatures_are_deleted(self):
        old, recent = self._send_form("old@example.com"), self._send_form("recent@example.com")
        confirmed = self._sign("confirmed@example.com")
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_petition_signature SET create_date = %s WHERE id IN %s",
            (fields.Datetime.now() - timedelta(days=8), (old.id, confirmed.id)))
        self.env['myndaris.petition']._cron_daily()
        self.assertEqual((old | recent | confirmed).exists(), recent | confirmed)

    def test_delete_petition(self):
        signature = self._sign("one@example.com")
        mails = self._get_mails(signature)
        self.petition.unlink()
        self.assertFalse(signature.exists() or mails.exists())

    def test_copy(self):
        self._sign("one@example.com")
        self.petition.write({'state': 'victory', 'offline_count': 5})
        copy = self.petition.copy()
        self.assertEqual(copy.name, "Trees for the Main Square (copy)")
        self.assertEqual((copy.state, copy.total_count, copy.is_published), ('open', 0, False))

    def test_access_rights(self):
        signature = self._sign("one@example.com")
        self.env['myndaris.petition'].create({'name': "Draft"})
        designer = new_test_user(self.env, login='petition_designer', groups='base.group_user,website.group_website_designer')
        manager = new_test_user(
            self.env, login='petition_manager', groups='base.group_user,myndaris_petition.group_petition_manager')
        public = self.env.ref('base.public_user')
        for user in (designer, public):
            with self.assertRaises(AccessError):
                signature.with_user(user).read(['name'])
        self.assertEqual(self.petition.with_user(designer).total_count, 1, "The number is not a secret")
        self.petition.with_user(designer).goal = 20
        self.assertEqual(signature.with_user(manager).name, "Jane Doe Smith")
        with self.assertRaises(AccessError):
            self.Signature.with_user(manager).create({'petition_id': self.petition.id, 'name': "Invented"})
        self.assertEqual(self.env['myndaris.petition'].with_user(public).search([]), self.petition)
        with self.assertRaises(AccessError):
            self.petition.with_user(public).goal = 1

    def test_companies(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        website = self.env['website'].create({'name': "Other Website", 'company_id': company.id})
        published, draft = self.env['myndaris.petition'].create([
            {'name': name, 'website_id': website.id, 'is_published': is_published}
            for name, is_published in (("Published", True), ("Draft", False))])
        signature = self._sign("one@example.com", published)
        manager = new_test_user(
            self.env, login='petition_manager',
            groups='base.group_user,website.group_website_designer,myndaris_petition.group_petition_manager')
        self.assertTrue(published.with_user(manager).has_access('read'), "It is on a public page")
        self.assertFalse(published.with_user(manager).has_access('write'))
        self.assertFalse(draft.with_user(manager).has_access('read'))
        self.assertFalse(signature.with_user(manager).has_access('read'))
        manager.company_ids += company
        others = published.with_user(manager).with_context(allowed_company_ids=company.ids)
        self.assertTrue(others.has_access('write'))
        self.assertTrue(signature.with_env(others.env).has_access('read'))

    def test_settings(self):
        for url in ('/privacy', 'https://www.example.com/privacy', False):
            self.website.myndaris_petition_privacy_url = url
        for url in ('javascript:alert(1)', '//example.com', 'privacy'):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.website.myndaris_petition_privacy_url = url
        with self.assertRaises(ValidationError):
            self.website.myndaris_petition_hour_limit = 0


@tagged('post_install', '-at_install')
class TestPetitionNews(PetitionMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news = cls.env['myndaris.petition.news'].create({
            'petition_id': cls.petition.id, 'name': "We have met the mayor", 'body': "<p>She will plant ten trees.</p>"})

    def test_send(self):
        with self.assertRaises(UserError):
            self.news.action_send()
        reader = self._sign("reader@example.com", wants_news=True)
        others = self._sign("quiet@example.com") | self._send_form("pending@example.com", wants_news=True)
        self._get_mails(reader | others).unlink()
        self.news.is_published = False
        with self.assertRaises(UserError):
            self.news.action_send()
        self.news.is_published = True
        self.news.action_send()
        self.assertEqual(self.news.mail_state, 'sending')
        self._send_news()
        self.assertEqual((self.news.mail_state, self.news.mail_count), ('sent', 1))
        self.assertFalse(self._get_mails(others))
        mail = self._get_mails(reader)
        self.assertEqual((mail.email_to, mail.subject), ("reader@example.com", "We have met the mayor"))
        self.assertIn("She will plant ten trees.", mail.body_html)
        self.assertIn(f"/petitions/signature/{reader.id}?token=", mail.body_html)
        with self.assertRaises(UserError):
            self.news.action_send()
        self._send_news()
        self.assertEqual(len(self._get_mails(reader)), 1, "Nobody receives it twice")

    def test_send_goes_on_where_it_stopped(self):
        first = self._sign("first@example.com", wants_news=True)
        second = self._sign("second@example.com", wants_news=True)
        self._get_mails(first | second).unlink()
        self.news.action_send()
        self.news.last_signature_id = first.id
        self._send_news()
        self.assertFalse(self._get_mails(first))
        self.assertTrue(self._get_mails(second))

    def test_only_managers_send(self):
        self._sign("reader@example.com", wants_news=True)
        designer = new_test_user(self.env, login='petition_designer', groups='base.group_user,website.group_website_designer')
        with self.assertRaises(AccessError):
            self.news.with_user(designer).action_send()
