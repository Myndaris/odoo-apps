from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _is_allowed_cookie(cls, cookie_type):
        if cookie_type == 'optional' and request.env.user:
            website = request.env['website'].get_current_website()
            if website.cookie_consent_enabled:
                # Odoo only uses this type for the campaign that brought the visitor (utm).
                return 'marketing' in website._cookie_consent_get_choice()
        return super()._is_allowed_cookie(cookie_type)
