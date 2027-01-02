import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

# More than this in one go would also be too many answers to review.
MAX_SELECTION = 2000


class ResPartner(models.Model):
    _inherit = 'res.partner'

    myndaris_data_checked_on = fields.Date(
        string="Data Last Checked", copy=False, readonly=True,
        help="Last time that the customer, or somebody of your team, said that the contact details "
             "are correct.")
    myndaris_data_update_ids = fields.One2many(
        'myndaris.data.update', 'partner_id', string="Data Checks",
        groups='base.group_partner_manager')
    myndaris_data_status = fields.Char(
        string="Data Check Status", compute='_compute_myndaris_data_status', compute_sudo=True)
    myndaris_order_contact = fields.Boolean(
        string="Contact for Orders",
        help="The data check shows this person as the one who takes care of the orders. It is a mark "
             "for your team: Odoo does not send the orders to this person by itself.")

    @api.depends(
        'commercial_partner_id.myndaris_data_checked_on',
        'commercial_partner_id.myndaris_data_update_ids.state')
    @api.depends_context('lang', 'allowed_company_ids')
    def _compute_myndaris_data_status(self):
        for partner in self:
            main = partner.commercial_partner_id
            states = main.myndaris_data_update_ids.filtered(
                lambda update: update.company_id in self.env.companies).mapped('state')
            if 'review' in states:
                partner.myndaris_data_status = _("To review")
            elif any(state in ('queued', 'sent', 'opened') for state in states):
                partner.myndaris_data_status = _("Waiting")
            elif main.myndaris_data_checked_on:
                partner.myndaris_data_status = format_date(self.env, main.myndaris_data_checked_on)
            else:
                partner.myndaris_data_status = _("Never")

    # === ACTIONS === #

    def action_myndaris_ask_data(self):
        """Prepare the emails for the chosen contacts and show who is going to receive them."""
        if not self:
            raise UserError(_("Choose at least one contact."))
        if len(self) > MAX_SELECTION:
            raise UserError(_(
                "Choose %s contacts at most each time. You will also review the answers better.",
                MAX_SELECTION))
        wizard = self.env['myndaris.data.update.send'].create({})
        wizard._add_contacts(self)
        return {
            'type': 'ir.actions.act_window',
            'name': _("Ask to Check Their Data"),
            'res_model': wizard._name,
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_myndaris_mark_checked(self):
        """Somebody of the team has checked the data by phone or in any other way."""
        main = self.commercial_partner_id
        main.write({'myndaris_data_checked_on': fields.Date.context_today(self)})
        for partner in main:
            partner._message_log(body=_("The contact details were checked by hand."))
        return True

    def action_open_myndaris_data_updates(self):
        self.ensure_one()
        main = self.commercial_partner_id
        if not main.myndaris_data_update_ids:
            return self.action_myndaris_ask_data()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_data_update.action_data_update')
        return {
            **action,
            'domain': [('partner_id', '=', main.id)],
            'context': {},
        }

    def _myndaris_preview_action(self, company):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/data-update/preview/{self.id}?company_id={company.id}',
            'target': 'new',
        }

    # === HELPERS === #

    def _myndaris_has_documents(self):
        """Whether there are invoices or confirmed orders with this customer.

        They are the same rules that Odoo uses in the customer portal. The apps of sales and
        invoicing extend them.
        """
        self.ensure_one()
        # sudo: the answer is the same for users without access to those documents.
        main = self.sudo().commercial_partner_id
        return not main.can_edit_vat() or not main._can_edit_country()

    @api.model
    def _myndaris_complete_address(self, values):
        """Add the city of the list of cities, for the countries that use one."""
        if 'city_id' not in self._fields or 'city' not in values:
            return values
        country = self.env['res.country'].browse(values.get('country_id') or [])
        city = self.env['res.city']
        if country.enforce_cities and values['city']:
            city = city.search([
                ('name', '=ilike', values['city']), ('country_id', '=', country.id)], limit=1)
        return {**values, 'city_id': city.id}

    def _myndaris_is_vat_repeated(self, vat):
        """Whether another customer has this tax number, with or without the letters of the country."""
        self.ensure_one()
        number = re.sub(r'[^A-Z0-9]', '', (vat or '').upper())
        if len(number) <= 2:  # such as "NA", for those who have none
            return False
        code = {'GR': 'EL'}.get(self.country_id.code, self.country_id.code) or ''
        other = number[len(code):] if number.startswith(code) else f'{code}{number}'
        # sudo: the other contact can belong to a company that the user does not see.
        return bool(self.env['res.partner'].sudo().search_count([
            ('vat', 'in', list({vat, number, other})),
            ('commercial_partner_id', '!=', self.commercial_partner_id.id),
        ], limit=1))

    def _myndaris_retire(self):
        """Stop using an address, which the old documents keep."""
        with_portal = self.filtered('user_ids')
        # A contact with a user cannot be archived. As "Other Address" it keeps its own address and
        # Odoo does not propose it for the deliveries or the invoices any more.
        with_portal.type = 'other'
        (self - with_portal).active = False
