from odoo import fields, models


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        """Tell the colleagues that the emails to customers are paused."""
        result = super().session_info()
        if self.env.user._is_internal():
            result['myndaris_email_pauses'] = [
                {'company': company.name, 'until': fields.Datetime.to_string(company._myndaris_email_paused_until())}
                for company in self.env.user.company_ids.sudo()
                if company._myndaris_email_paused_until()
            ]
        return result
