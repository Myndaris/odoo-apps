from datetime import timedelta

from odoo import fields
from odoo.addons.mass_mailing.tests.common import MassMailCommon


class MailingRestCommon(MassMailCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = 'UTC'
        cls.env.company.write({
            'myndaris_rest_active': True,
            'myndaris_rest_max': 1,
            'myndaris_rest_days': 7,
            'myndaris_rest_later': False,
            'myndaris_rest_all_companies': True,
        })
        cls.newsletter = cls.env['mailing.list'].create({'name': "Newsletter"})
        cls.anna, cls.ben, cls.carla, cls.dario = cls.contacts = cls.env['mailing.contact'].create([
            {'name': name, 'email': f'{name.lower()}@example.com', 'list_ids': [(4, cls.newsletter.id)]}
            for name in ("Anna", "Ben", "Carla", "Dario")
        ])

    @classmethod
    def _create_mailing(cls, **values):
        return cls.env['mailing.mailing'].create({
            'subject': "News",
            'body_html': "<p>Hello</p>",
            'body_arch': "<p>Hello</p>",
            'mailing_model_id': cls.env['ir.model']._get_id('mailing.list'),
            'contact_list_ids': [(6, 0, cls.newsletter.ids)],
            **values,
        })

    @classmethod
    def _create_partner_mailing(cls, partners, **values):
        return cls._create_mailing(
            mailing_model_id=cls.env['ir.model']._get_id('res.partner'),
            mailing_domain=repr([('id', 'in', partners.ids)]), **values)

    @classmethod
    def _create_past(cls, recipients, days, mailing=None, **values):
        """Statistics of a mailing that was sent some days ago."""
        mailing = mailing or cls._create_mailing(subject=f"Sent {days} days ago", state='done')
        cls.env['mailing.trace'].create([{
            'mass_mailing_id': mailing.id,
            'model': recipient._name,
            'res_id': recipient.id,
            'email': recipient.email_normalized,
            'trace_status': 'sent',
            'sent_datetime': fields.Datetime.now() - timedelta(days=days),
            **values,
        } for recipient in recipients])
        return mailing

    def _send(self, mailing):
        with self.mock_mail_gateway():
            mailing.action_send_mail()
        mailing.invalidate_recordset()
        return mailing

    def _sent_to(self, mailing):
        return set(mailing.mailing_trace_ids.filtered(lambda trace: trace.trace_status == 'sent').mapped('email'))

    def _left_out(self, mailing):
        return set(mailing.mailing_trace_ids.filtered(
            lambda trace: trace.trace_status == 'cancel' and trace.failure_type == 'myndaris_rest').mapped('email'))
