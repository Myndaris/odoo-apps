from odoo import models


class WebsiteMenu(models.Model):
    _inherit = 'website.menu'

    def _compute_visible(self):
        """ The visitors do not see the link to the testimonials while that page has nothing for them. """
        super()._compute_visible()
        if self.env.user._is_internal():
            return
        for menu in self:
            website = menu.website_id
            if (website and menu.is_visible and menu.url == '/testimonials'
                    and not website.myndaris_testimonial_open_form and not website._get_myndaris_testimonials(limit=1)):
                menu.is_visible = False
