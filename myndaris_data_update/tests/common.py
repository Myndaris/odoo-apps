from odoo import Command
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import mute_logger

from odoo.addons.mail.tests.common import MockEmail


class DataUpdateCommon(TransactionCase, MockEmail):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.write({'email': 'office@harbour.example.com', 'phone': '+34 600 000 000'})
        cls.user = new_test_user(
            cls.env, login='data_manager', password='data_manager', name="Hannah Cole",
            email='hannah@harbour.example.com',
            groups='base.group_user,base.group_partner_manager')
        cls.spain = cls.env.ref('base.es')
        cls.customer = cls.env['res.partner'].create({
            'name': "Northwind Bakery",
            'is_company': True,
            'email': 'hello@northwind.example.com',
            'phone': '+34 600 000 001',
            'website': 'https://www.northwind.example.com',
            'vat': 'ESA12345674',
            'street': "12 Mill Street",
            'zip': '28001',
            'city': "Madrid",
            'state_id': cls.env.ref('base.state_es_m').id,
            'country_id': cls.spain.id,
            'comment': "SECRET NOTE",
            'ref': 'SECRET-REF',
        })
        address = {
            name: cls.customer[name] for name in ('street', 'zip', 'city')
        } | {'state_id': cls.customer.state_id.id, 'country_id': cls.spain.id}
        cls.customer.child_ids = [
            Command.create({
                **address, 'type': 'invoice', 'name': "Olivia Bennett",
                'email': 'olivia@northwind.example.com'}),
            Command.create({
                **address, 'type': 'delivery', 'name': "North warehouse",
                'street': "3 Dock Road", 'phone': '+34 600 000 002'}),
        ]
        cls.invoice_contact = cls.customer.child_ids.filtered(lambda child: child.type == 'invoice')
        cls.delivery = cls.customer.child_ids.filtered(lambda child: child.type == 'delivery')

    def _open_wizard(self, partners):
        action = partners.with_user(self.user).action_myndaris_ask_data()
        return self.env[action['res_model']].with_user(self.user).browse(action['res_id'])

    def _ask(self, partners=None):
        """Ask the contacts as the user would do it, and return their data checks."""
        partners = partners or self.customer
        self._open_wizard(partners).action_send()
        return self.env['myndaris.data.update'].search(
            [('partner_id', 'in', partners.commercial_partner_id.ids), ('state', '=', 'queued')])

    def _send(self, updates):
        """Process the emails that are waiting in the queue."""
        with self.mock_mail_gateway(mail_unlink_sent=True):
            updates.mail_id.send()

    def _fail(self, updates):
        """Process the emails that are waiting in the queue while the mail server does not work."""
        with self.mock_mail_gateway(), mute_logger('odoo.addons.mail.models.mail_mail'):
            self.send_email_mocked.side_effect = OSError("Connection refused")
            updates.mail_id.send()

    def _get_post(self, update, **changes):
        """What the browser sends when the customer changes only some fields."""
        return {**update._get_form_values(), 'answered_by': "Olivia Bennett", **changes}

    def _answer(self, update, **changes):
        """Answer as the customer and return the changes."""
        return self._send_answer(update, self._get_post(update, **changes))

    def _send_answer(self, update, post, seen=None):
        lines, errors, _values = update._read_answer(post, seen)
        self.assertFalse(errors)
        update._register_answer("Olivia Bennett", lines)
        return update.change_ids.with_user(self.user)
