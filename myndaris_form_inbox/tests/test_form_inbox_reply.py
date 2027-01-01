from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .common import FormInboxMixin


@tagged('-at_install', 'post_install')
class TestFormInboxReply(FormInboxMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prepare()
        cls.website.form_inbox_auto_reply = True

    def test_off_by_default(self):
        website = self.env['website'].create({'name': "Second website"})
        self.assertFalse(website.form_inbox_auto_reply)
        self.website.form_inbox_auto_reply = False
        message = self._submit()
        self.assertEqual(message.auto_reply, 'none')
        self.assertFalse(message.auto_reply_mail_id)

    def test_general_reply(self):
        message = self._submit()
        mail = message.auto_reply_mail_id
        self.assertEqual(message.auto_reply, 'sent')
        self.assertEqual(mail.email_to, "anna@example.com")
        self.assertEqual(mail.subject, f"We have received your message ({message.reference})")
        self.assertIn(self.website.company_id.name, mail.body_html)
        self.assertNotIn('{', mail.body)
        self.assertIn('Auto-Submitted', mail.headers)
        self.assertEqual(message.state, 'new', "Somebody still has to answer")
        for typed in ("Anna Miller", "A cake for 80 people"):
            self.assertNotIn(typed, mail.body_html + mail.subject, "Nothing that a stranger types can be sent")
        self.assertIn(mail.mail_message_id, message.message_ids, "The team sees what was sent")

    def test_copy_without_typed_texts(self):
        self.reply.include_copy = True
        mail = self._submit(
            Extras="Candles,Delivery", Date="05/20/2027", Guests="80", Web="https://evil.example.org",
            **{'Service ': "Call +34 600 000 000"},
        ).auto_reply_mail_id
        for value in ("Wedding cake", "Candles, Delivery", "05/20/2027", "80"):
            self.assertIn(value, mail.body_html)
        for typed in ("Anna Miller", "A cake for", "evil", "+34 600"):
            self.assertNotIn(typed, mail.body_html)
        invented = "You have won a prize. Claim it at https://evil.example.org"
        mail = self._submit(email_from="third@example.com", address='203.0.113.7', **{invented: "1"}).auto_reply_mail_id
        self.assertIn("Wedding cake", mail.body_html)
        self.assertNotIn("prize", mail.body_html, "The question is not in the form of the page")
        false_option = self._submit(email_from="other@example.com", Service="You have won a prize")
        self.assertNotIn("prize", false_option.auto_reply_mail_id.body_html, "It is not an option of the form")

    def test_full_copy_for_known_customers(self):
        self.reply.include_copy = True
        customer = new_test_user(self.env, login='anna@example.com', groups='base.group_portal')
        self.website.auth_signup_uninvited = 'b2b'
        mail = self._submit(user=customer).auto_reply_mail_id
        self.assertIn("A cake for 80 people", mail.body_html)
        stranger = self._submit(user=customer, email_from="victim@example.com").auto_reply_mail_id
        self.assertNotIn("A cake for 80 people", stranger.body_html, "It is not the address of the account")

    def test_names_of_other_records_are_internal(self):
        """The visitor can write the number of any record, but only the team sees its name."""
        self.reply.include_copy = True
        secret = self.env['res.partner'].create({'name': "Secret customer"})
        customer = new_test_user(self.env, login='anna@example.com', groups='base.group_portal')
        self.website.auth_signup_uninvited = 'b2b'
        field = {'type': 'many2one', 'relation': 'res.partner', 'string': "Partner"}
        with patch.object(type(self.env['ir.model']), '_get_form_writable_fields', lambda *args: {'partner': field}):
            message = self._submit(user=customer, partner=str(secret.id))
        self.assertIn("Partner: Secret customer", message.content)
        self.assertIn("A cake for 80 people", message.auto_reply_mail_id.body_html)
        self.assertNotIn("Secret customer", message.auto_reply_mail_id.body_html)
        quote = self.env['ir.qweb']._render(
            'myndaris_form_inbox.message_quote', {'message': message}, minimal_qcontext=True)
        self.assertNotIn("Secret customer", quote)
        self.assertEqual(
            self.Message._read_value(field, str(secret.id), {str(secret.id)}, ''), ("Secret customer", True),
            "The options of the form are not secret")

    def test_free_accounts_are_not_trusted(self):
        """Where anybody can sign up, an account does not prove who owns the address."""
        self.reply.include_copy = True
        customer = new_test_user(self.env, login='anna@example.com', groups='base.group_portal')
        self.website.auth_signup_uninvited = 'b2c'
        scope = 'odoo.addons.website.models.res_users.ResUsers._get_signup_invitation_scope'
        with patch(scope, return_value='b2c'):
            mail = self._submit(user=customer).auto_reply_mail_id
        self.assertNotIn("A cake for 80 people", mail.body_html)

    def test_reply_of_the_form(self):
        own = self.reply.copy({'subject': "Your quote for {form}", 'body': "<p>Two days, {reference}.</p>"})
        form = self._submit(email_from="first@example.com").form_id
        form.write({'reply_mode': 'own', 'reply_id': own.id})
        message = self._submit()
        self.assertEqual(message.auto_reply_mail_id.subject, "Your quote for Ask for a quote")
        self.assertIn(f"Two days, {message.reference}.", message.auto_reply_mail_id.body)
        with self.assertRaises(UserError):
            own.unlink()
        form.reply_mode = 'none'
        self.assertEqual(self._submit(email_from="third@example.com").auto_reply, 'none')
        other = self._submit(email_from="other@example.com", page_url='')
        other.form_id.write({'reply_mode': 'own', 'reply_id': own.id})
        other = self._submit(email_from="another@example.com", page_url='')
        self.assertEqual(other.auto_reply_mail_id.subject, f"Your quote for {self.website.name}")
        form.name = "<b>Form</b>"
        form.reply_mode = 'own'
        own.body = "<p>{form}</p>"
        mail = self._submit(email_from="fourth@example.com").auto_reply_mail_id
        self.assertIn("&lt;b&gt;Form", mail.body)

    def test_language_of_the_visitor(self):
        lang = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += lang
        self.reply.with_context(lang='es_ES').subject = "Hemos recibido su mensaje"
        message = self._submit(page_url=f'https://www.example.com/{lang.url_code}/myndaris-quote')
        self.assertEqual(message.lang, 'es_ES')
        self.assertEqual(message.auto_reply_mail_id.subject, "Hemos recibido su mensaje")

    def test_one_reply_per_address_and_form(self):
        self.assertEqual(self._submit().auto_reply, 'sent')
        second = self._submit(address='203.0.113.6')
        self.assertEqual(second.auto_reply, 'limit')
        self.assertTrue(second.answers, "The message always arrives")

    def test_limit_per_address(self):
        """Many forms cannot be used to fill the mailbox of somebody."""
        results = []
        for number in range(4):
            message = self._submit(address=f'203.0.113.{number}')
            results.append(message.auto_reply)
            message.form_id = False  # As if it came from another form.
        self.assertEqual(results, ['sent', 'sent', 'sent', 'limit'])

    def test_limit_per_connection(self):
        results = [self._submit(email_from=f"visitor{number}@example.com").auto_reply for number in range(11)]
        self.assertEqual(results, ['sent'] * 10 + ['limit'])
        self.assertEqual(self._submit(email_from="b@example.com", address='203.0.113.9').auto_reply, 'sent')

    def test_limit_per_website(self):
        self.website.form_inbox_hour_limit = 2
        results = [
            self._submit(email_from=f"v{number}@example.com", address=f'203.0.113.{number}').auto_reply
            for number in range(3)]
        self.assertEqual(results, ['sent', 'sent', 'limit'])
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_form_inbox_message SET create_date = %s", (fields.Datetime.now() - timedelta(hours=2),))
        self.env.invalidate_all()
        self.assertEqual(self._submit(email_from="later@example.com").auto_reply, 'sent')
        with self.assertRaises(ValidationError):
            self.website.form_inbox_hour_limit = 0

    @mute_logger('odoo.sql_db')
    def test_simultaneous_messages(self):
        """Two messages at the same moment do not see each other: the database stops the second one."""
        first = self._submit()
        second = self._submit(email_from="other@example.com")
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE myndaris_form_inbox_message SET email = 'x', auto_reply_key = %s WHERE id = %s",
            (f'{fields.Datetime.now().date()} 0 new@example.com', second.id))
        self.env.invalidate_all()
        self.assertEqual(self._submit(email_from="new@example.com").auto_reply, 'limit')
        self.assertEqual(first.auto_reply, 'sent')

    def test_no_reply(self):
        self.assertEqual(self._submit(email_from="not an address").auto_reply, 'no_email')
        self.assertEqual(self._submit(email_from="a@example.com, b@example.com").auto_reply, 'no_email')
        self._submit().action_mark_spam()
        self.assertEqual(self._submit().auto_reply, 'spam')

    def test_failed_reply(self):
        message = self._submit()
        self.assertFalse(message.auto_reply_error)
        message.auto_reply_mail_id.write({'state': 'exception', 'failure_reason': "No server"})
        self.assertEqual(message.auto_reply_error, "No server")

    def test_send_test(self):
        manager = new_test_user(
            self.env, login='manager', email='manager@example.com', groups='myndaris_form_inbox.group_manager')
        self.reply.include_copy = True
        with patch('odoo.addons.mail.models.mail_mail.MailMail.send', autospec=True) as send:
            self.reply.with_user(manager).action_send_test()
        mail = send.call_args.args[0]
        self.assertEqual(mail.email_to, "manager@example.com")
        self.assertIn("MSG-00000", mail.subject)
        with self.assertRaises(ValidationError):
            self.reply.body = "<p><br></p>"
