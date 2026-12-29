from datetime import timedelta

from odoo import fields

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class ShopVacationCommon(WebsiteSaleCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website.company_id.partner_id.tz = 'Europe/Madrid'

    @classmethod
    def _set_vacation(cls, mode='closed', start=-2, end=2, **values):
        """Schedule the holiday, with the dates as a number of days from today."""
        today = fields.Date.today()
        cls.website.write({
            'myndaris_vacation_enabled': True,
            'myndaris_vacation_mode': mode,
            'myndaris_vacation_start': today + timedelta(days=start),
            'myndaris_vacation_end': today + timedelta(days=end),
            **values,
        })
