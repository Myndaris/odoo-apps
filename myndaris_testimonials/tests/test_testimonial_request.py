from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, tagged

from .common import TestimonialMixin


@tagged('post_install', '-at_install')
class TestTestimonialRequest(TestimonialMixin, TransactionCase):

    def test_ask(self):
        window = self._open_window(tag_ids=[(6, 0, self.tag.ids)], is_customer_confirmed=True)
        self.assertEqual((window.partner_ids, window.recipient_count, window.reminder_days), (self.partner, 1, 7))
        self.assertIn("Jane Doe", window.unproved, "There is no order that proves that she is a customer")
        window.message = "Hello from the garden."
        window.action_send()
        ask = self.Request.search([])
        self.assertEqual((ask.email, ask.state, ask.customer_proof), ('jane@example.com', 'sent', 'employee'))
        self.assertEqual(ask.reminder_date, fields.Date.context_today(self.user) + timedelta(days=7))
        mail = self._get_mails(ask)
        self.assertEqual(mail.email_to, 'jane@example.com')
        self.assertIn(self.company.name, mail.subject)
        self.assertIn("Hello from the garden.", mail.body_html)
        self.assertIn(f'/testimonials/request/{ask.id}?token={ask._get_token()}', mail.body_html)
        self.assertIn('decline=1', mail.body_html)

    def test_employees_do_not_see_the_link(self):
        ask = self._ask()
        self.env.ref('myndaris_testimonials.mail_template_testimonial_ask').email_cc = 'spy@example.com'
        ask._send_mail('myndaris_testimonials.mail_template_testimonial_ask')
        mails = self._get_mails(ask)
        self.assertEqual(set(mails.mapped('email_cc')), {False})
        self.assertIn(ask._get_token(), mails[-1].body_html)
        for user in (self.user, self.manager):
            for name in ('ask', 'reminder', 'withdrawn'):
                preview = self.env['mail.template.preview'].with_user(user).create({
                    'mail_template_id': self.env.ref(f'myndaris_testimonials.mail_template_testimonial_{name}').id,
                    'resource_ref': f'{ask._name},{ask.id}'})
                self.assertIn(f'/testimonials/request/{ask.id}', preview.body_html)
                self.assertNotIn(ask._get_token(), preview.body_html)
            messages = self.env['mail.message'].with_user(user).search([('model', '=', ask._name)])
            self.assertNotIn(ask._get_token(), str(messages.mapped('body')))
            self.assertNotIn(ask._get_token(), ask.with_user(user)._get_private_link())

    def test_company_without_website(self):
        company = self.env['res.company'].create({'name': "Without Website"})
        self.user.company_ids += company
        window = self._open_window(company_id=company.id)
        self.assertTrue(window.is_website_missing)
        with self.assertRaises(UserError):
            window.action_send()
        self.assertFalse(self._open_window().is_website_missing)

    def test_window_from_the_menu(self):
        window = Form(self.env['myndaris.testimonial.ask'].with_user(self.user))
        self.assertTrue(window.subject)
        window.partner_ids = self.partner
        window.save().action_send()
        self.assertFalse(self.Request.search([]).customer_proof, "Nobody has confirmed it")

    def test_who_is_not_asked(self):
        ask = self._ask()
        others = self.env['res.partner'].create([
            {'name': "No Email"},
            {'name': "Opted Out", 'email': 'out@example.com', 'myndaris_testimonial_optout': True},
            {'name': "Jane Again", 'email': 'jane@example.com'},
            {'name': "John Doe", 'email': 'john@example.com'},
        ])
        window = self._open_window(self.partner + others)
        self.assertEqual(window.recipient_count, 1)
        self.assertEqual(len(window.skipped.split('\n')), 4)
        self.assertEqual(self._ask(others).email, 'john@example.com')
        with self.assertRaises(UserError):
            self._ask()
        self.env.cr.execute(
            "UPDATE myndaris_testimonial_request SET create_date = create_date - interval '91 days' WHERE id = %s",
            [ask.id])
        ask.invalidate_recordset()
        self.assertTrue(self._ask())

    def test_language_of_each_person(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.website.with_context(lang='en_US').myndaris_testimonial_message = "How was it?"
        self.website.with_context(lang='es_ES').myndaris_testimonial_message = "¿Qué tal fue?"
        other = self.env['res.partner'].create({'name': "Ana", 'email': 'ana@example.com', 'lang': 'es_ES'})
        requests = self._ask(self.partner + other)
        self.assertEqual(
            {request.email: request.message for request in requests},
            {'jane@example.com': "How was it?", 'ana@example.com': "¿Qué tal fue?"})

    def test_verified(self):
        ask = self._ask()
        testimonial = self.Testimonial._create_from_person(self._get_form(), self.website, ask)
        self.assertFalse(testimonial.is_verified, "Nobody has checked that she is a customer")
        other = self.env['res.partner'].create({'name': "John Doe", 'email': 'john@example.com'})
        ask = self._ask(other, is_customer_confirmed=True, tag_ids=[(6, 0, self.tag.ids)])
        testimonial = self.Testimonial._create_from_person(self._get_form(), self.website, ask)
        self.assertTrue(testimonial.is_verified)
        self.assertEqual((testimonial.tag_ids, testimonial.partner_id, ask.state), (self.tag, other, 'answered'))
        self.assertFalse(self._create_testimonial().is_verified, "The open form never gives the label")
        with self.assertRaises(UserError, msg="Its person needs the link to change it"):
            ask.with_user(self.manager).unlink()

    def test_only_one_reminder(self):
        ask = self._ask()
        self.Request._send_reminders()
        self.assertEqual(len(self._get_mails(ask)), 1, "It is not the day yet")
        ask.reminder_date = fields.Date.today()
        self.Request._send_reminders()
        mails = self._get_mails(ask)
        self.assertEqual(len(mails), 2)
        self.assertIn(ask._get_token(), mails[1].body_html)
        self.assertTrue(ask.reminded_on)
        self.Request._send_reminders()
        self.assertEqual(len(self._get_mails(ask)), 2)

    def test_no_reminder(self):
        others = self.env['res.partner'].create([
            {'name': name, 'email': f'{name}@example.com'} for name in ('answered', 'declined', 'stopped')])
        requests = self._ask(others)
        requests.reminder_date = fields.Date.today()
        by_email = {request.partner_id.name: request for request in requests}
        self.Testimonial._create_from_person(self._get_form(), self.website, by_email['answered'])
        by_email['declined']._decline()
        by_email['stopped'].with_user(self.user).action_stop_reminder()
        self.Request._send_reminders()
        self.assertEqual(len(self._get_mails(requests)), 3)
        self.assertTrue(by_email['declined'].partner_id.myndaris_testimonial_optout)

    def test_mail_error(self):
        ask = self._ask()
        self.assertFalse(ask.mail_error)
        mail = self._get_mails(ask)
        mail.write({'state': 'exception', 'failure_reason': "Mailbox full"})
        ask = ask.with_user(self.user)
        ask.invalidate_recordset(['mail_error'])
        self.assertEqual(ask.mail_error, "Mailbox full")
        ask.action_send_again()
        self.assertEqual(mail.state, 'outgoing')

    def test_delete_old(self):
        ask = self._ask()
        answered = self._ask(self.env['res.partner'].create({'name': "John", 'email': 'john@example.com'}))
        self.Testimonial._create_from_person(self._get_form(), self.website, answered)
        self.env.cr.execute(
            "UPDATE myndaris_testimonial_request SET create_date = create_date - interval '400 days'")
        self.env.invalidate_all()
        self.Testimonial._cron_daily()
        self.assertFalse(ask.exists())
        self.assertTrue(answered.exists())

    def test_access(self):
        with self.assertRaises(AccessError):
            self._open_window(user=self.employee)
        with self.assertRaises(AccessError):
            self.Request.with_user(self.manager).create({'email': 'a@example.com', 'company_id': self.company.id})
        ask = self._ask()
        with self.assertRaises(AccessError):
            ask.with_user(self.manager).customer_proof = 'document'
        with self.assertRaises(AccessError):
            ask.with_user(self.employee).read(['email'])

    def test_menu_actions(self):
        name = "Ask for a testimonial"
        Actions = self.env['ir.actions.actions']
        for user, is_shown in ((self.user, True), (self.employee, False)):
            bindings = Actions.with_user(user).get_bindings('res.partner')
            self.assertEqual(name in [action['name'] for action in bindings.get('action', ())], is_shown)
        self.assertNotIn(name, [
            action['name'] for action in Actions.with_user(self.user).get_bindings('res.country').get('action', ())])
