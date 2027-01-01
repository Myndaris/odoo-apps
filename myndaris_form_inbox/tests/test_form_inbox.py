import base64
import io
from datetime import timedelta
from unittest.mock import patch

import openpyxl

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import PATH, FormInboxMixin


@tagged('-at_install', 'post_install')
class TestFormInbox(FormInboxMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prepare()
        cls.user = new_test_user(
            cls.env, login='inbox_user', groups='myndaris_form_inbox.group_user,base.group_allow_export')
        cls.manager = new_test_user(cls.env, login='inbox_manager', groups='myndaris_form_inbox.group_manager')

    def test_readable_message(self):
        message = self._submit(Extras="Candles,Delivery", **{'I accept the privacy policy': "Yes"})
        self.assertRecordValues(message, [{
            'name': "Anna Miller",
            'email': "anna@example.com",
            'state': 'new',
            'excerpt': "A cake for 80 people, please.",
            'page_path': PATH,
            'consent': 'given',
            'consent_text': "I accept the privacy policy",
            'delivery_failed': False,
        }])
        self.assertTrue(message.reference.startswith('MSG-'))
        self.assertEqual(message.form_id.name, "Ask for a quote")
        self.assertEqual(
            [(answer['label'], answer['value']) for answer in message.answers],
            [("Your Name", "Anna Miller"), ("Your Email", "Anna@Example.com"), ("Service", "Wedding cake"),
             ("Your Message", "A cake for 80 people, please."), ("Extras", "Candles, Delivery"),
             ("I accept the privacy policy", "Yes")])
        self.assertIn("Your Message: A cake for 80 people, please.", message.content)
        self.assertNotIn('hello@example.com', message.content, "The hidden fields of the form are not answers")

    def test_answers_are_escaped(self):
        message = self._submit(**{'Your Message': "<script>alert(1)</script>"})
        self.assertNotIn('<script>', message.answers_html)
        self.assertIn('&lt;script&gt;', message.answers_html)

    def test_consent_not_ticked(self):
        self.assertEqual(self._submit().consent, 'missing')
        self._submit().form_id.consent_name = False
        self.assertEqual(self._submit().consent, 'none')

    def test_secrets_are_not_kept(self):
        message = self._submit(**{'Password': "hunter2", 'Card number': "4111 1111 1111 1111", 'CVV': "123"})
        for secret in ("hunter2", "4111", "123"):
            self.assertNotIn(secret, message.content)

    def test_excluded_and_private_forms(self):
        """Subscriptions are never messages, and a form can be left out."""
        Form = self.env['myndaris.form.inbox.form']
        self.env['ir.model']._get('res.partner').website_form_access = True
        self.assertNotIn('res.partner', Form._get_allowed_models())
        self.assertFalse(self._submit(model='res.partner'))
        self.assertFalse(self._submit(model='res.users'), "A model without forms")
        message = self._submit()
        message.form_id.keep_messages = False
        self.assertFalse(self._submit())
        with patch('odoo.addons.myndaris_form_inbox.models.form_inbox_form.PRIVATE_MODELS', ('mail.mail',)):
            form = Form._create_form(self.website, self.page, '/other', 'mail.mail', [])
        self.assertFalse(form.keep_messages)

    def test_false_pages_do_not_create_forms(self):
        """The browser of the visitor tells the page: only the pages with the form count."""
        Form = self.env['myndaris.form.inbox.form']
        messages = self.Message
        for page_url in ('https://www.example.com/a', 'https://www.example.com/b', 'https://evil.example.org' + PATH, '', 'x'):
            messages |= self._submit(page_url=page_url)
        self.assertEqual(len(messages), 5)
        self.assertEqual(len(messages.form_id), 1)
        self.assertFalse(messages.form_id.page_path)
        self.assertFalse(messages[-1].page_url)
        self.assertFalse(Form.search([('page_path', 'in', ('/a', '/b'))]))

    def test_find_forms(self):
        Form = self.env['myndaris.form.inbox.form']
        domain = [('page_path', '=', PATH), ('website_id', '=', self.website.id)]
        self.assertFalse(Form.search(domain))
        Form.with_user(self.manager).action_find_forms()
        form = Form.search(domain)
        self.assertRecordValues(form, [{
            'name': "Ask for a quote", 'model_name': 'mail.mail', 'keep_messages': True,
            'consent_name': "I accept the privacy policy",
        }])
        self.assertFalse(Form._find_forms(self.website), "The forms are only added once")
        self.assertEqual(self._submit().form_id, form)
        self.assertEqual(form.message_count, 1)
        form.message_ids.state = 'spam'
        self.assertEqual(form.message_count, 0, "The button opens the messages without the spam")

    def test_only_managers_look_for_forms(self):
        Form = self.env['myndaris.form.inbox.form']
        customer = new_test_user(self.env, login='customer', groups='base.group_portal')
        for user in (customer, self.user):
            with self.assertRaises(AccessError):
                Form.with_user(user).action_find_forms()

    def test_dates_of_the_record(self):
        """The fields of the record travel in the format and the time zone of the server."""
        Message = self.Message.with_context(tz='Europe/Madrid')
        value, is_plain = Message._read_value({'type': 'datetime'}, '2027-06-20 08:00:00', set(), '')
        self.assertIn('10:00', value)
        self.assertNotIn('2027-06-20', value)
        self.assertTrue(is_plain)
        self.assertEqual(Message._read_value({'type': 'date'}, '2027-06-20', set(), ''), ("06/20/2027", True))
        for field_type in ('date', 'datetime'):
            self.assertEqual(Message._read_value({'type': field_type}, "call me", set(), ''), ("call me", False))

    def test_language_in_path(self):
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += spanish
        Form = self.env['myndaris.form.inbox.form']
        host = 'www.example.com'
        path, lang = Form._split_page_url(self.website, f'https://{host}/{spanish.url_code}{PATH}?a=1', host)
        self.assertEqual((path, lang), (PATH, spanish))
        path, lang = Form._split_page_url(self.website, f'https://{host}{PATH}/', host)
        self.assertEqual((path, lang), (PATH, self.website.default_lang_id))
        self.assertEqual(Form._split_page_url(self.website, f'https://{host}/{spanish.url_code}', host)[0], '/')

    def test_spam_senders(self):
        first, second = self._submit(), self._submit(**{'Your Message': "Buy now"})
        other = self._submit(email_from="other@example.com")
        first.with_user(self.user).action_mark_spam()
        self.assertEqual((first.state, second.state, other.state), ('spam', 'spam', 'new'))
        self.assertEqual(self._submit().state, 'spam', "The next messages of a spammer are spam")
        first.with_user(self.user).action_not_spam()
        self.assertEqual(second.state, 'new')
        self.assertEqual(self._submit().state, 'new')

    def test_answer_closes_the_message(self):
        message = self._submit(phone="+34 600 000 000")
        partners = self.env['res.partner'].search([('email_normalized', '=', message.email)])
        self.assertFalse(partners, "Receiving a message does not create a contact")
        answer = self.env['myndaris.form.inbox.answer'].with_user(self.user).create({
            'message_id': message.id, 'body': "<p>Of course!</p>"})
        self.assertEqual(answer.subject, "Re: Ask for a quote")
        answer.action_send()
        self.assertRecordValues(message, [{'state': 'answered', 'user_id': self.user.id}])
        self.assertRecordValues(message.partner_id, [{'name': "Anna Miller", 'email': "anna@example.com"}])
        sent = message.message_ids[:1]
        for text in ("Of course!", "A cake for 80 people, please."):
            self.assertIn(text, ''.join(message.message_ids.mapped('body')))
        self.assertTrue(sent)

        message.message_post(
            body="One more thing", message_type='email', author_id=message.partner_id.id,
            email_from=message.email, subtype_xmlid='mail.mt_comment')
        self.assertEqual(message.state, 'new', "The visitor has written again")

    def test_subject_of_the_answer(self):
        """The name of the group of other forms is only for the team."""
        message = self._submit(page_url='')
        self.assertIn("Other forms", message.form_id.name)
        Answer = self.env['myndaris.form.inbox.answer'].with_user(self.user)
        self.assertEqual(Answer.create({'message_id': message.id}).subject, f"Re: Your message {message.reference}")
        message = self._submit(subject="Price of a cake")
        self.assertEqual(Answer.create({'message_id': message.id}).subject, "Re: Price of a cake")

    def test_files_of_the_answer(self):
        """The team can open the files that one of them sends, and they are not files of the visitor."""
        message = self._submit()
        price = self.env['ir.attachment'].with_user(self.user).create({
            'name': "price.txt", 'raw': b"80", 'res_model': 'myndaris.form.inbox.answer', 'res_id': 0})
        with self.assertRaises(AccessError):
            price.with_user(self.manager).read(['name'])
        answer = self.env['myndaris.form.inbox.answer'].with_user(self.user).create({
            'message_id': message.id, 'body': "<p>Here it is</p>", 'attachment_ids': [Command.link(price.id)]})
        answer.action_send()
        self.assertEqual(price.with_user(self.manager).read(['name'])[0]['name'], "price.txt")
        self.assertFalse(message.attachment_ids)

    def test_notes_do_not_close_the_message(self):
        message = self._submit()
        message.with_user(self.user).message_post(
            body="Call her", message_type='comment', subtype_xmlid='mail.mt_note')
        self.assertEqual(message.state, 'new')
        with self.assertRaises(UserError):
            self.env['myndaris.form.inbox.answer'].with_user(self.user).create({
                'message_id': message.id, 'body': "<p><br></p>"}).action_send()

    def test_notify_team(self):
        reader = new_test_user(self.env, login='no_inbox', groups='myndaris_form_inbox.group_user')
        company = self.env['res.company'].create({'name': "Other company"})
        foreigner = new_test_user(
            self.env, login='other_company', groups='myndaris_form_inbox.group_user',
            company_id=company.id, company_ids=[Command.set(company.ids)])
        self.website.form_inbox_notify_user_ids = self.user + reader + foreigner
        reader.group_ids = self.env.ref('base.group_user')
        form = self._submit().form_id
        form.user_id = self.manager
        message = self._submit()
        self.assertEqual(message.user_id, self.manager)
        notices = self._get_notices(message)
        self.assertEqual(
            notices.notified_partner_ids, (self.user + self.manager).partner_id,
            "Users without access to the message are not told what visitors write")
        self.assertIn("anna@example.com", notices[0].body)
        self.assertIn("the visitor will not receive it", notices[0].body)

    def test_notify_answer_of_the_visitor(self):
        """The chosen users do not follow the message, but they know that the visitor has written again."""
        message = self._submit()
        self.website.form_inbox_notify_user_ids = self.user + self.manager
        self.assertFalse(self._get_notices(message))
        message.message_subscribe(self.manager.partner_id.ids)
        values = {
            'message_type': 'email', 'author_id': False, 'email_from': message.email, 'subtype_xmlid': 'mail.mt_comment'}
        message.message_post(body="One more thing", **values)
        self.assertEqual(message.state, 'new')
        notice = self._get_notices(message)
        self.assertEqual(notice.notified_partner_ids, self.user.partner_id, "Odoo already notifies the followers")
        self.assertIn("One more thing", notice.body)
        self.assertIn("has written again", notice.subject)
        message.state = 'spam'
        message.message_post(body="Buy now", **values)
        self.assertEqual(message.state, 'spam')
        self.assertEqual(self._get_notices(message), notice)

    def test_access(self):
        message = self._submit()
        outsider = new_test_user(self.env, login='outsider', groups='base.group_user')
        with self.assertRaises(AccessError):
            message.with_user(outsider).read(['content'])
        with self.assertRaises(AccessError):
            message.with_user(self.env.ref('base.public_user')).read(['content'])
        message.with_user(self.user).read(['content', 'answers_html', 'delete_date', 'auto_reply_error'])
        with self.assertRaises(AccessError):
            message.with_user(self.user).unlink()
        with self.assertRaises(AccessError):
            message.form_id.with_user(self.user).keep_messages = False
        with self.assertRaises(AccessError):
            message.with_user(self.user).read(['sender_key'])
        message.with_user(self.manager).unlink()

    def test_other_companies(self):
        message = self._submit()
        company = self.env['res.company'].create({'name': "Other company"})
        user = new_test_user(
            self.env, login='other_company', groups='myndaris_form_inbox.group_user',
            company_id=company.id, company_ids=[Command.set(company.ids)])
        self.assertFalse(self.Message.with_user(user).search([('id', '=', message.id)]))
        with self.assertRaises(AccessError):
            message.with_user(user).read(['content'])
        with self.assertRaises(AccessError):
            message.form_id.with_user(user).read(['name'])

    def test_export(self):
        first = self._submit(**{'Your Message': "=1+1"})
        second = self._submit(Service="Workshop", Guests="12")
        with self.assertRaises(AccessError):
            first.with_user(self.manager).action_export()
        action = (first + second).with_user(self.user).action_export()
        export = self.env['myndaris.form.inbox.export'].search([], limit=1, order='id desc')
        self.assertIn(f'/{export.id}/file/', action['url'])
        sheet = openpyxl.load_workbook(io.BytesIO(base64.b64decode(export.file))).active
        header, *rows = sheet.iter_rows()
        columns = {cell.value: index for index, cell in enumerate(header)}
        self.assertEqual(len(rows), 2)
        cell = rows[0][columns["Your Message"]]
        self.assertEqual((cell.value, cell.data_type), ("=1+1", 's'), "It must not become a formula")
        self.assertEqual(rows[1][columns["Service"]].value, "Workshop")
        self.assertEqual(rows[1][columns["Guests"]].value, "12")

    def test_cleaning(self):
        old, kept, recent, spam = (self._submit(email_from=f"visitor{number}@example.com") for number in range(4))
        kept.keep = True
        spam.state = 'spam'
        self.website.form_inbox_keep_days = 90
        self.assertEqual(recent.delete_date, fields.Date.to_date(recent.create_date) + timedelta(days=90))
        self.assertFalse(kept.delete_date)
        self.env.flush_all()
        now = fields.Datetime.now()
        for message, days in ((old, 91), (kept, 91), (recent, 60), (spam, 31)):
            self.env.cr.execute(
                "UPDATE myndaris_form_inbox_message SET create_date = %s WHERE id = %s",
                (now - timedelta(days=days), message.id))
        self.env.invalidate_all()
        self.Message._gc_messages()
        self.assertEqual((old + kept + recent + spam).exists(), kept + recent)
        self.assertFalse((kept + recent).mapped('sender_key')[0])
        self.website.form_inbox_keep_days = 0
        self.assertFalse(recent.delete_date)
