from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.mail.models.mail_mail import MailMail

from .common import PATH, FormInboxMixin


@tagged('-at_install', 'post_install')
class TestFormInboxWebsite(FormInboxMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._prepare()
        cls.last_message = cls.Message.search([], limit=1, order='id desc')

    def _send(self, model='mail.mail', files=None, **values):
        params = {name: value for name, value in self._params(**values).items() if name != 'email_to'}
        response = self.url_open(
            f'/website/form/{model}', data=params, files=files, headers={'Referer': self.base_url() + PATH})
        return response.json()

    def _get_messages(self):
        return self.Message.search([('id', '>', self.last_message.id or 0)])

    def test_form_of_the_website(self):
        self.website.form_inbox_auto_reply = True
        result = self._send()
        message = self._get_messages()
        self.assertRecordValues(message, [{
            'name': "Anna Miller", 'page_path': PATH, 'res_model': 'mail.mail', 'res_id': result['id'],
            'auto_reply': 'sent', 'website_id': self.website.id,
        }])
        self.assertTrue(message.sender_key)
        self.assertNotIn('127.0.0.1', message.sender_key)

    def test_rejected_forms_are_not_messages(self):
        self.assertIn('error', self._send(model='res.users'))
        params = self._params(email_to="victim@example.com")
        with mute_logger('odoo.http'):
            self.url_open('/website/form/mail.mail', data=params)
        self.assertFalse(self._get_messages(), "Without the signature of Odoo, the recipient is not valid")

    def test_files(self):
        self._send(files={
            'Photo[0][0]': ('cake.txt', b"A drawing of the cake", 'text/plain'),
            'Photo[0][1]': ('page.html', b"<html><script>alert(1)</script></html>", 'text/html'),
        })
        message = self._get_messages()
        self.assertEqual(message.file_count, 2)
        self.assertEqual(sorted(message.attachment_ids.mapped('name')), ['cake.txt', 'page.html'])
        self.assertEqual(set(message.attachment_ids.mapped('mimetype')), {'text/plain'}, "Pages are not opened as pages")
        drawing = message.attachment_ids.filtered(lambda attachment: attachment.name == 'cake.txt')
        self.assertEqual(bytes(drawing.raw), b"A drawing of the cake")
        self.assertIn("Photo: cake.txt", message.content)
        attachments = message.attachment_ids
        message.unlink()
        self.assertFalse(attachments.exists(), "The files are deleted with the message")

    def test_mail_server_down(self):
        """The message is in the inbox even when the e-mail to the company fails."""
        def fail(mails, *args, **kwargs):
            mails.write({'state': 'exception', 'failure_reason': "Unable to connect to SMTP Server"})

        with patch.object(MailMail, 'send', fail):
            self._send()
        message = self._get_messages()
        self.assertTrue(message.delivery_failed)
        self.assertIn("SMTP", message.delivery_error)

    @mute_logger('odoo.addons.myndaris_form_inbox.controllers.form')
    def test_errors_do_not_reach_the_visitor(self):
        Model = type(self.Message)
        with patch.object(Model, '_store_submission', side_effect=ValueError("Something is wrong")):
            result = self._send()
        self.assertTrue(result['id'])
        self.assertTrue(self.env['mail.mail'].browse(result['id']).exists())
        self.assertFalse(self._get_messages())

    def test_signed_in_customer(self):
        new_test_user(self.env, login='anna@example.com', password='anna@example.com', groups='base.group_portal')
        self.reply.include_copy = True
        self.website.write({'form_inbox_auto_reply': True, 'auth_signup_uninvited': 'b2b'})
        self.authenticate('anna@example.com', 'anna@example.com')
        page = self.url_open('/contactus').text
        token = page.split('csrf_token: "', 1)[1].split('"', 1)[0]
        self._send(csrf_token=token)
        message = self._get_messages()
        self.assertIn("A cake for 80 people", message.auto_reply_mail_id.body_html)
        self.assertNotIn(token, message.content)

    def test_download_only_own_export(self):
        self._send()
        for login in ('first', 'second'):
            new_test_user(
                self.env, login=login, password=login + login,
                groups='myndaris_form_inbox.group_user,base.group_allow_export')
        first = self.env['res.users'].search([('login', '=', 'first')])
        url = self._get_messages().with_user(first).action_export()['url']
        self.authenticate('first', 'firstfirst')
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'PK'))
        self.authenticate('second', 'secondsecond')
        with mute_logger('odoo.http'):
            self.assertNotEqual(self.url_open(url).status_code, 200)
