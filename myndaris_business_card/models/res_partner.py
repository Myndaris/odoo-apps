from odoo import api, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.ondelete(at_uninstall=False)
    def _unlink_switch_off_business_cards(self):
        self.env['myndaris.business.card']._switch_off_cards_of('partner_id', self)
