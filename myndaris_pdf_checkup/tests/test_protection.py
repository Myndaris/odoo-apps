import io
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.base.models.ir_actions_report import IrActionsReport
from odoo.addons.base_report_wkhtmltox.models.ir_actions_report import IrActionsReport as EngineReport
from odoo.addons.myndaris_pdf_checkup.models.pdf_incident import KEEP_DAYS
from odoo.addons.myndaris_pdf_checkup.tools.pdf_content import MARKER, STYLE_BUNDLE

from .common import PdfCheckupCase, make_pdf


@tagged('post_install', '-at_install')
class TestPdfProtection(PdfCheckupCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_partner = cls.env['res.partner'].create({'name': "Other customer"})
        cls.report = cls.env['ir.actions.report'].create({
            'name': "Card", 'model': 'res.partner', 'report_type': 'qweb-pdf', 'report_name': 'myndaris_pdf_checkup.test_card',
        })

    def print_documents(self, styles):
        """Print a list of (record, comes out with its styles) as Odoo does."""
        documents = {record.id: {'stream': io.BytesIO(make_pdf(styles=right)), 'attachment': None} for record, right in styles}
        with patch.object(IrActionsReport, '_pre_render_qweb_pdf', lambda *args, **kwargs: (documents, 'pdf')):
            self.env['ir.actions.report']._pre_render_qweb_pdf(self.report.report_name, list(documents))

    def create_mail(self, content, record=None, **values):
        return self.env['mail.mail'].create({
            'subject': "Invoice",
            'body_html': "<p>Hello</p>",
            'email_to': "customer@example.com",
            'model': record and record._name,
            'res_id': record and record.id,
            'attachment_ids': [(0, 0, {'name': "Invoice.pdf", 'raw': content, 'mimetype': 'application/pdf'})],
            **values,
        })

    def send_to_engine(self):
        """Return what the PDF engine receives."""
        received = []

        def run(report_self, engine_name, bodies, *args, **kwargs):
            received.extend(bodies)
            return b''

        with patch.object(EngineReport, '_run_pdf_engine_without_processing', run):
            self.env['ir.actions.report']._run_pdf_engine_without_processing('wkhtmltopdf', [f'<html><body>{STYLE_BUNDLE}</body></html>'], landscape=False)
        return received[0]

    def test_off_by_default(self):
        self.assertEqual(self.Incident._get_protection(), 'off')
        self.assertNotIn(MARKER, self.send_to_engine())
        self.print_documents([(self.partner, False)])
        mail = self.create_mail(make_pdf(styles=False), self.partner)
        mail.send()
        self.assertNotEqual(mail.state, 'exception')
        self.assertFalse(self.Incident.search([]))

    def test_documents_without_design_are_written_down(self):
        self.Incident._set_protection('warn')
        self.assertIn(MARKER, self.send_to_engine())
        self.print_documents([(self.partner, False), (self.other_partner, True)])
        incident = self.Incident.search([])
        self.assertEqual((incident.name, incident.res_id, incident.report_id), ("Customer", self.partner.id, self.report))
        self.print_documents([(self.partner, False)])
        self.assertEqual(self.Incident.search([]), incident)
        self.assertEqual(incident.times, 2)
        self.assertEqual(incident.with_user(self.admin).action_open_document()['res_id'], self.partner.id)

    def test_file_that_odoo_could_not_split(self):
        self.Incident._set_protection('warn')
        documents = {False: {'stream': io.BytesIO(make_pdf(styles=False)), 'attachment': None}}
        partners = self.partner + self.other_partner
        with patch.object(IrActionsReport, '_pre_render_qweb_pdf', lambda *args, **kwargs: (documents, 'pdf')):
            self.env['ir.actions.report']._pre_render_qweb_pdf(self.report.report_name, partners.ids)
            self.env['ir.actions.report']._pre_render_qweb_pdf(self.report.report_name)
        self.assertEqual(sorted(self.Incident.search([]).mapped('res_id')), sorted(partners.ids))

    def test_documents_that_are_no_longer_there(self):
        """They must not stop the other emails that go out at the same time."""
        self.Incident._set_protection('stop')
        incident = self.Incident._log('res.partner', self.other_partner.ids).with_user(self.admin)
        mails = (
            self.create_mail(make_pdf(styles=False), self.other_partner)
            + self.create_mail(make_pdf(styles=False), self.partner)
            + self.create_mail(make_pdf(), self.partner)
        )
        mails[1].mail_message_id.model = 'app.not.installed'
        self.other_partner.unlink()
        mails.exists().send()
        self.assertNotEqual(mails[2].state, 'exception')
        self.assertFalse(self.Incident.search([('res_model', '=', 'app.not.installed')]))
        with self.assertRaises(UserError):
            incident.action_open_document()
        incident.sudo().res_model = 'app.not.installed'
        with self.assertRaises(UserError):
            incident.action_open_document()

    def test_the_person_who_prints_is_warned(self):
        self.Incident._set_protection('warn')
        incidents = self.Incident._log('res.partner', self.partner.ids)
        sent = []
        with patch.object(self.registry['res.users'], '_bus_send', lambda user, kind, message, **kwargs: sent.append((user, message))):
            incidents.with_user(self.employee)._notify_user()
        self.assertEqual(sent[0][0], self.employee)
        self.assertIn("Customer", sent[0][1]['title'])

    def test_email_is_stopped(self):
        self.Incident._set_protection('stop')
        faulty = self.create_mail(make_pdf(styles=False), self.partner)
        right = self.create_mail(make_pdf(), self.other_partner)
        cancelled = self.create_mail(make_pdf(styles=False), self.partner, state='cancel')
        (faulty + right + cancelled).send()
        self.assertEqual(faulty.state, 'exception')
        self.assertIn("Invoice.pdf", faulty.failure_reason)
        self.assertIn("Delete the Files without Design", faulty.failure_reason)
        self.assertNotEqual(right.state, 'exception')
        self.assertEqual(cancelled.state, 'cancel')
        incident = self.Incident.search([])
        self.assertEqual((incident.res_id, incident.email_state), (self.partner.id, 'stopped'))

    def test_sender_sees_the_failure(self):
        self.Incident._set_protection('stop')
        message = self.partner.message_post(
            body="Your invoice", message_type='comment', subtype_xmlid='mail.mt_comment', partner_ids=self.partner.ids,
            attachments=[("Invoice.pdf", make_pdf(styles=False))], mail_auto_delete=False, force_send=False)
        mail = self.env['mail.mail'].search([('mail_message_id', '=', message.id)])
        mail.send()
        self.assertEqual(mail.state, 'exception')
        notification = message.notification_ids.filtered(lambda notification: notification.res_partner_id == self.partner)
        self.assertEqual(notification.notification_status, 'exception')

    def test_email_only_written_down(self):
        self.Incident._set_protection('warn')
        mail = self.create_mail(make_pdf(styles=False), self.partner)
        mail.send()
        self.assertNotEqual(mail.state, 'exception')
        self.assertEqual(self.Incident.search([]).email_state, 'sent')

    def test_delete_only_the_files_without_design(self):
        Attachment = self.env['ir.attachment']
        values = {'res_model': 'res.partner', 'res_id': self.partner.id, 'mimetype': 'application/pdf'}
        faulty = Attachment.create({**values, 'name': "faulty.pdf", 'raw': make_pdf(styles=False)})
        right = Attachment.create({**values, 'name': "right.pdf", 'raw': make_pdf()})
        # Odoo keeps the PDF of each invoice in a field of the invoice
        in_field = Attachment.create({**values, 'name': "invoice.pdf", 'raw': make_pdf(styles=False), 'res_field': 'myndaris_file'})
        incident = self.Incident._log('res.partner', self.partner.ids).with_user(self.admin)
        incident.action_delete_files()
        self.assertFalse(faulty.exists() or in_field.exists())
        self.assertTrue(right.exists())

    def test_list_is_cleaned(self):
        incidents = self.Incident._log('res.partner', (self.partner + self.other_partner).ids)
        incidents[0].last_date = fields.Datetime.now() - timedelta(days=KEEP_DAYS + 1)
        self.Incident._gc_incidents()
        self.assertEqual(incidents.exists(), incidents[1])
