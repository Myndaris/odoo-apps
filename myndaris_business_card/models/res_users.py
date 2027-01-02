from odoo import api, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.ondelete(at_uninstall=False)
    def _unlink_switch_off_business_cards(self):
        self.env['myndaris.business.card']._switch_off_cards_of('user_id', self)
