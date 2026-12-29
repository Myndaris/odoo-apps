from odoo import api, models


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @api.model
    def _is_allowed_cookie(self, cookie_type):
        if cookie_type == 'optional' and self.env.user:
            website = self.env.website or self.env['website'].browse(self.env.context.get('host_id'))
            if website.cookie_consent_enabled:
                # Odoo only uses this type for the campaign that brought the visitor (utm).
                return 'marketing' in website._cookie_consent_get_choice()
        return super()._is_allowed_cookie(cookie_type)
