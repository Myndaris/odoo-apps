from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_rest_active = fields.Boolean("Limit the mailings each person receives", default=True)
    myndaris_rest_max = fields.Integer("Most mailings per person", default=1)
    myndaris_rest_days = fields.Integer("Days of the mailing limit", default=7)
    myndaris_rest_later = fields.Boolean("Send mailings later to those who rest")
    myndaris_rest_all_companies = fields.Boolean("Count the mailings of all companies", default=True)

    @api.constrains('myndaris_rest_max', 'myndaris_rest_days')
    def _check_myndaris_rest_limit(self):
        for company in self:
            self._myndaris_rest_validate(company.myndaris_rest_max, company.myndaris_rest_days)

    @api.model
    def _myndaris_rest_validate(self, maximum, days):
        if not 1 <= maximum <= 100:
            raise ValidationError(_("Rest period: the number of emails must be between 1 and 100."))
        if not 1 <= days <= 365:
            raise ValidationError(_("Rest period: the number of days must be between 1 and 365."))
