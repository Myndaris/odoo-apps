from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _post_dispatch(cls, response):
        record = (getattr(response, 'qcontext', None) or {}).get('main_object')
        if record is not None and getattr(request, 'website', None):
            request.website._add_myndaris_glossary_links(response, record)
        super()._post_dispatch(response)
