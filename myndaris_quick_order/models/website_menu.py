from odoo import models

from .website import QUICK_ORDER_URL


class WebsiteMenu(models.Model):
    _inherit = 'website.menu'

    def _compute_visible(self):
        """ Hide the link to the quick order page from those who cannot use it. """
        super()._compute_visible()
        for menu in self:
            if menu.url == QUICK_ORDER_URL and menu.website_id:
                menu.is_visible = (
                    menu.is_visible and menu.website_id.myndaris_quick_order_menu
                    and menu.website_id._get_myndaris_quick_order_access() == 'allowed')
