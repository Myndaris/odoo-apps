from odoo import models
from odoo.http import request


class Website(models.Model):
    _inherit = 'website'

    def _myndaris_dt_get_timetable(self):
        """Return the timetable that is shown in this website, or an empty one.

        sudo: visitors cannot read the timetables, only the messages made with them.
        """
        timetables = self.env['myndaris.dispatch.timetable'].sudo()
        # Orders created by hand have no website.
        if not self:
            return timetables
        vacation = self._myndaris_dt_get_vacation()
        if vacation and vacation['active'] and vacation['mode'] == 'closed':
            return timetables
        timetable = timetables._get_for_website(self)
        return timetable if timetable.published else timetables

    def _myndaris_dt_get_vacation(self):
        """Return the holiday of the module `myndaris_shop_vacation`, if it is installed."""
        return self._myndaris_get_vacation() if hasattr(self, '_myndaris_get_vacation') else {}

    def _myndaris_dt_get_cart(self):
        return self.sale_get_order() if request else self.env['sale.order']

    def _myndaris_dt_get_destination(self, order):
        """Return where the order goes: the delivery address of the order, the address of the visitor
        or, if there is no address yet, the country of the connection.

        :return: the country and the state, which can be empty
        """
        self.ensure_one()
        public_partner = self.sudo().user_id.partner_id
        for partner in (order.sudo().partner_shipping_id, self.env.user.sudo().partner_id):
            if partner.country_id and partner != public_partner:
                return partner.country_id, partner.state_id
        country = self.env['res.country'].sudo()
        if code := self._get_geoip_country_code():
            country = country.search([('code', '=', code)], limit=1)
        return country, self.env['res.country.state']
