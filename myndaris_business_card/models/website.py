from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..tools.colors import COLOR_RE
from .business_card import DEFAULT_DESIGN, DESIGNS


class Website(models.Model):
    _inherit = 'website'

    myndaris_card_design = fields.Selection(
        DESIGNS, string="Design of the Business Cards", required=True, default=DEFAULT_DESIGN)
    myndaris_card_own_colors = fields.Boolean(
        string="Choose the Colors of the Business Cards",
        help="Off: the cards use the main color of the documents of the company.")
    myndaris_card_color = fields.Char(string="Main Color of the Business Cards")
    myndaris_card_color_accent = fields.Char(string="Button Color of the Business Cards")
    myndaris_card_self_edit = fields.Boolean(
        string="People Can Edit Their Own Business Card",
        help="Only the photo, phones, email, presentation and links. Whoever manages the cards decides the rest.")
    myndaris_card_off_message = fields.Text(string="Message of the Switched Off Business Cards", translate=True)
    myndaris_card_erase_months = fields.Integer(
        string="Months to Keep the Details of Switched Off Business Cards", default=12)
    myndaris_card_credit = fields.Boolean(
        string="Show a small \"Powered by Myndaris\" link under the business cards",
        help="Optional. It is off by default.")

    @api.constrains('myndaris_card_color', 'myndaris_card_color_accent')
    def _check_myndaris_card_colors(self):
        for website in self:
            if any(color and not COLOR_RE.fullmatch(color)
                   for color in (website.myndaris_card_color, website.myndaris_card_color_accent)):
                raise ValidationError(_("Colors must have the format #RRGGBB, for example #1F4E79."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_business_cards(self):
        """ The database would delete the cards without asking, and it would leave their photos behind. """
        # sudo: there may be cards of companies that the user cannot see now.
        cards = self.env['myndaris.business.card'].sudo().search([('website_id', 'in', self.ids)])
        if cards:
            raise UserError(_(
                "There are business cards on the website %s. Move them to another website or delete them first.",
                ', '.join(cards.website_id.mapped('name'))))
