import base64
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.image import image_data_uri, image_process

DEFAULT_COLOR = '#0B6E63'
# Twice the size of the logo on the page, so that it is sharp on phones.
LOGO_SIZE = (380, 76)


def _contrast_with_white(color):
    """Return the contrast ratio between white and a color such as #1A5FB4 (WCAG 2.2, 1.4.3)."""
    channels = []
    for position in (1, 3, 5):
        channel = int(color[position:position + 2], 16) / 255
        channels.append(channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4)
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return 1.05 / (luminance + 0.05)


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_qr_emergency = fields.Boolean(string="Emergency Notice on the QR Pages", default=True)
    myndaris_qr_emergency_text = fields.Char(string="Text of the QR Emergency Notice", translate=True)
    myndaris_qr_emergency_default = fields.Char(
        string="Usual QR Emergency Notice", compute='_compute_myndaris_qr_emergency_default')
    myndaris_qr_contact = fields.Boolean(string="Ask for Contact Details on the QR Pages", default=True)
    myndaris_qr_privacy_url = fields.Char(string="Privacy Policy Linked from the QR Pages")
    myndaris_qr_retention_days = fields.Integer(string="Days to Keep the Data of the QR Reports", default=90)
    myndaris_qr_network_day = fields.Integer(
        string="QR Reports Accepted from One Connection in a Day", required=True, default=300)
    myndaris_qr_credit = fields.Boolean(string='Show a small "Powered by Myndaris" link under the QR report pages')

    @api.depends('country_id')
    @api.depends_context('lang')
    def _compute_myndaris_qr_emergency_default(self):
        # 112 is the emergency number of the whole European Union: Directive (EU) 2018/1972, article 109.
        europe = self.env.ref('base.europe', raise_if_not_found=False)
        countries = europe.sudo().country_ids if europe else self.env['res.country']
        for company in self:
            company.myndaris_qr_emergency_default = (
                self.env._("In case of danger, call 112.") if company.country_id in countries
                else self.env._("In case of danger, call the emergency services."))

    @api.constrains('myndaris_qr_retention_days')
    def _check_myndaris_qr_retention_days(self):
        if any(company.myndaris_qr_retention_days < 0 for company in self):
            raise ValidationError(self.env._("The number of days to keep the data of the QR reports cannot be negative."))

    @api.constrains('myndaris_qr_network_day')
    def _check_myndaris_qr_network_day(self):
        if any(company.myndaris_qr_network_day < 1 for company in self):
            raise ValidationError(self.env._("Accept at least one QR report a day from each connection."))

    @api.constrains('myndaris_qr_privacy_url')
    def _check_myndaris_qr_privacy_url(self):
        for company in self:
            address = company.myndaris_qr_privacy_url
            if address and not re.match(r'(https?://|/(?![/\\]))[^\s]*$', address):
                raise ValidationError(self.env._(
                    "Write the address of your privacy policy like this: https://www.example.com/privacy or /privacy"))

    def _get_myndaris_qr_color(self):
        """Color of the documents of the company, if white text can be read on it."""
        color = self.primary_color or ''
        if re.fullmatch(r'#[0-9a-fA-F]{6}', color) and _contrast_with_white(color) >= 4.5:
            return color
        return DEFAULT_COLOR

    def _get_myndaris_qr_logo(self):
        """Logo for the public pages, inside the page itself. The public address of the logo is only 180 pixels wide."""
        self.ensure_one()
        if not self.logo or self.uses_default_logo:
            return False
        return image_data_uri(base64.b64encode(image_process(base64.b64decode(self.logo), size=LOGO_SIZE)))
