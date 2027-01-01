import math

from odoo import fields, models
from odoo.tools.misc import format_amount, formatLang


class Website(models.Model):
    _inherit = 'website'

    myndaris_pt_enabled = fields.Boolean(string="Show Quantity Prices", default=True)
    myndaris_pt_layout = fields.Selection(
        selection=[
            ('table', "Table"),
            ('cards', "Cards"),
            ('line', "One line of text"),
        ],
        string="Layout of the Quantity Prices", default='table', required=True)
    myndaris_pt_position = fields.Selection(
        selection=[
            ('price', "Below the price"),
            ('before_cart', "Above the Add to Cart button"),
            ('after_cart', "Below the Add to Cart button"),
        ],
        string="Position of the Quantity Prices", default='before_cart', required=True)
    myndaris_pt_show_price = fields.Boolean(string="Price per Unit by Quantity", default=True)
    myndaris_pt_show_saving = fields.Boolean(string="Saving by Quantity", default=True)
    myndaris_pt_show_total = fields.Boolean(string="Total of Each Quantity")
    myndaris_pt_title = fields.Char(string="Title of the Quantity Prices", translate=True)
    myndaris_pt_show_message = fields.Boolean(string="Next Quantity Price Message", default=True)
    myndaris_pt_in_cart = fields.Boolean(string="Next Quantity Price in the Cart")
    myndaris_pt_message = fields.Char(string="Text of the Next Quantity Price", translate=True)
    myndaris_pt_in_shop = fields.Boolean(string="Lowest Quantity Price in the Shop")
    myndaris_pt_from_text = fields.Char(
        string="Text of the Lowest Quantity Price", translate=True)

    def _myndaris_pt_get_message_text(self):
        """Return the text that invites to buy more, with its {quantity} and {price} marks."""
        self.ensure_one()
        return self.myndaris_pt_message or self.env._("Add {quantity} more and pay {price} each.")

    def _myndaris_pt_get_message(self, tiers, quantity):
        """Return how many more units are needed for the next price, or an empty text.

        :param list tiers: result of `product.template._myndaris_pt_get_tiers`
        """
        self.ensure_one()
        next_tier = next((tier for tier in tiers[1:] if tier['min'] > quantity), None)
        if not next_tier:
            return ''
        # A seller can write a quantity with decimals in the cart of a customer.
        missing = math.ceil(next_tier['min'] - quantity)
        return self._myndaris_pt_fill_text(
            self._myndaris_pt_get_message_text(), next_tier['price'], missing)

    def _myndaris_pt_get_from_text(self, price, quantity):
        """Return the text of the shop page with the lowest price of a product."""
        self.ensure_one()
        text = self.myndaris_pt_from_text or self.env._("From {price} ({quantity}+)")
        return self._myndaris_pt_fill_text(text, price, quantity)

    def _myndaris_pt_fill_text(self, text, price, quantity):
        return text.replace(
            '{quantity}', formatLang(self.env, quantity, digits=0)
        ).replace('{price}', format_amount(self.env, price, self.currency_id))
