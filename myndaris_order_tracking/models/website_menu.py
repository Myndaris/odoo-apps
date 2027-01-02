from odoo import models

from .website import TRACKING_URL


class WebsiteMenu(models.Model):
    _inherit = 'website.menu'

    def _compute_visible(self):
        """ Hide the link when the tracking page of the website is switched off. """
        super()._compute_visible()
        for menu in self:
            if menu.url == TRACKING_URL and menu.website_id and not menu.website_id.myndaris_tracking_enabled:
                menu.is_visible = False
