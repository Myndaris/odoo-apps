import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_amount

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
# The text keeps a contrast ratio above 4.5:1 and the bar above 3:1 (WCAG AA).
DEFAULT_BACKGROUND_COLOR = '#EAF2FB'
DEFAULT_TEXT_COLOR = '#1F2933'
DEFAULT_BAR_COLOR = '#1A5FB4'
MARKERS_RE = re.compile(r'\{amount\}|\{method\}')


def get_contrast_ratio(color_1, color_2):
    """Return the contrast ratio between two #RRGGBB colors, as defined by WCAG 2."""
    def get_luminance(color):
        channels = (int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
        red, green, blue = (
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        )
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    darkest, lightest = sorted((get_luminance(color_1), get_luminance(color_2)))
    return (lightest + 0.05) / (darkest + 0.05)


class Website(models.Model):
    _inherit = 'website'

    myndaris_fsb_enabled = fields.Boolean(string="Free Shipping Bar", default=True)
    myndaris_fsb_without_address = fields.Boolean(
        string="Show It Before the Address Is Known", default=True)
    myndaris_fsb_text_missing = fields.Char(
        string="Text While an Amount Is Left", translate=True)
    myndaris_fsb_text_reached = fields.Char(
        string="Text When Shipping Is Free", translate=True)
    myndaris_fsb_background_color = fields.Char(
        string="Background Color", default=DEFAULT_BACKGROUND_COLOR)
    myndaris_fsb_text_color = fields.Char(string="Text Color", default=DEFAULT_TEXT_COLOR)
    myndaris_fsb_bar_color = fields.Char(string="Bar Color", default=DEFAULT_BAR_COLOR)

    @api.constrains('myndaris_fsb_text_missing')
    def _check_myndaris_fsb_text_missing(self):
        # The translation dialog can change any language, not only the one of the user.
        languages = self.env['res.lang'].get_installed()
        field = self._fields['myndaris_fsb_text_missing']
        for website in self:
            # Read the database: the cached data of the websites is not up to date until the end of
            # the write (Odoo 20).
            texts = field._get_stored_translations(website) or {}
            for lang_code, lang_name in languages:
                text = texts.get(lang_code) or texts.get('en_US')
                if text and '{amount}' not in text:
                    raise ValidationError(self.env._(
                        "The text that is shown while an amount is left must contain {amount}, "
                        "which is replaced with that amount. Language to correct: %(language)s.",
                        language=lang_name))

    @api.constrains(
        'myndaris_fsb_background_color', 'myndaris_fsb_text_color', 'myndaris_fsb_bar_color')
    def _check_myndaris_fsb_colors(self):
        for website in self:
            for color in (
                website.myndaris_fsb_background_color,
                website.myndaris_fsb_text_color,
                website.myndaris_fsb_bar_color,
            ):
                if color and not COLOR_RE.fullmatch(color):
                    raise ValidationError(self.env._(
                        "Colors must have the format #RRGGBB, for example #1A5FB4."))

    def _myndaris_fsb_get_style(self):
        self.ensure_one()
        return {
            'style': 'background-color: %s; color: %s;' % (
                self.myndaris_fsb_background_color or DEFAULT_BACKGROUND_COLOR,
                self.myndaris_fsb_text_color or DEFAULT_TEXT_COLOR),
            'bar_color': self.myndaris_fsb_bar_color or DEFAULT_BAR_COLOR,
        }

    def _myndaris_fsb_get_text(self, progress, currency, method_name, name_method=False):
        """Return the plain text for the customer, in the language of the environment.

        :param bool name_method: whether the default texts have to name the delivery method,
            because there are others that may not be free
        """
        self.ensure_one()
        if progress['reached']:
            text = self.myndaris_fsb_text_reached or (
                self.env._("Your order gets free shipping with {method}.") if name_method
                else self.env._("Your order gets free shipping."))
        else:
            text = self.myndaris_fsb_text_missing
            if not text or '{amount}' not in text:
                text = (
                    self.env._("Add {amount} more to get free shipping with {method}.")
                    if name_method else self.env._("Add {amount} more to get free shipping."))
        values = {
            '{amount}': format_amount(self.env, progress['missing'], currency),
            '{method}': method_name or '',
        }
        # Both markers are replaced in a single pass, so a name cannot bring in another marker.
        return MARKERS_RE.sub(lambda match: values[match[0]], text)

    def _myndaris_fsb_get_estimated_country(self):
        """Return the likely country of a visitor without an address (it may be empty)."""
        self.ensure_one()
        country = self.env['res.country']
        if country_code := self._get_geoip_country_code():
            country = country.search([('code', '=', country_code)], limit=1)
        return country or self.company_id.country_id

    def _myndaris_fsb_has_threshold(self):
        """Whether a published delivery method of the website becomes free from an amount.

        Fixed price methods that cost 0 do not count: they are always free, so the bar ignores them.
        """
        self.ensure_one()
        # sudo: the company of the website may not be one of the active companies of the user.
        DeliveryCarrier = self.env['delivery.carrier'].sudo()
        return bool(DeliveryCarrier.search_count([
            ('is_published', '=', True),
            ('website_id', 'in', [False, self.id]),
            *DeliveryCarrier._check_company_domain(self.sudo().company_id),
            *DeliveryCarrier._myndaris_fsb_threshold_domain(),
            '|', ('delivery_type', '!=', 'fixed'), ('fixed_price', '!=', 0),
        ], limit=1))
