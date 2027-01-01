from datetime import timedelta

from odoo import fields
from odoo.addons.mass_mailing.tests.common import MassMailCommon


class ResendCommon(MassMailCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'myndaris_rest_active' in cls.env.company._fields:
            # with the module Mailing Rest Period, the mailings of these tests would stop each other; its tests cover both
            cls.env['res.company'].search([]).myndaris_rest_active = False
        cls.env.user.tz = 'UTC'
        cls.newsletter, cls.other_list = cls.env['mailing.list'].create([{'name': "Newsletter"}, {'name': "Offers"}])
        cls.anna, cls.ben, cls.carla, cls.dario, cls.emma = cls.contacts = cls.env['mailing.contact'].create([
            {'name': name, 'email': f'{name.lower()}@example.com', 'list_ids': [(4, cls.newsletter.id)]}
            for name in ("Anna", "Ben", "Carla", "Dario", "Emma")
        ])
        cls.mailing = cls._create_sent(cls.contacts, days=5)

    @classmethod
    def _create_mailing(cls, **values):
        return cls.env['mailing.mailing'].create({
            'subject': "News",
            'preview': "What is new this month",
            'email_from': "shop@example.com",
            'body_html': '<p>Hello</p>',
            'body_arch': '<p>Hello</p>',
            'mailing_model_id': cls.env['ir.model']._get_id('mailing.list'),
            'contact_list_ids': [(6, 0, cls.newsletter.ids)],
            **values,
        })

    @classmethod
    def _create_sent(cls, recipients, days=5, **values):
        """A mailing that was sent some days ago, received by everyone and opened by nobody."""
        sent_date = fields.Datetime.now() - timedelta(days=days)
        mailing = cls._create_mailing(state='done', sent_date=sent_date, **values)
        cls.env['mailing.trace'].create([{
            'mass_mailing_id': mailing.id,
            'model': recipient._name,
            'res_id': recipient.id,
            'email': recipient.email_normalized,
            'trace_status': 'sent',
            'sent_datetime': sent_date,
        } for recipient in recipients])
        return mailing

    @classmethod
    def _create_wizard(cls, mailing=None, **values):
        mailing = mailing or cls.mailing
        return cls.env['myndaris.mailing.resend'].create({'mailing_id': mailing.id, 'subject': "Did you see it?", **values})

    def _resend(self, mailing=None, **values):
        """Resend with the button and let the queue of Odoo send it."""
        action = self._create_wizard(mailing, **values).action_send()
        resend = self.env['mailing.mailing'].browse(action['res_id'])
        self._run_queue()
        return resend

    def _run_queue(self):
        with self.mock_mail_gateway():
            self.env.ref('mass_mailing.ir_cron_mass_mailing_queue').method_direct_trigger()
        self.env.invalidate_all()

    def _trace(self, mailing, recipient):
        return mailing.mailing_trace_ids.filtered(lambda trace: trace.res_id == recipient.id)

    def _click(self, mailing, recipient):
        trace = self._trace(mailing, recipient)
        trace.set_opened()
        trace.set_clicked()

    def _people(self, mailing=None, mode='not_opened'):
        mailing = (mailing or self.mailing).with_context(myndaris_resend_mode=mode)
        return self.env[mailing.mailing_model_real].search(mailing._get_recipients_domain())

    def _sent_to(self, mailing):
        return set(mailing.mailing_trace_ids.filtered(lambda trace: trace.trace_status == 'sent').mapped('email'))
