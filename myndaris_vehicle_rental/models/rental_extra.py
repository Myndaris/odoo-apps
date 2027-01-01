from odoo import api, fields, models
from odoo.exceptions import ValidationError


class RentalExtra(models.Model):
    _name = 'myndaris.rental.extra'
    _description = "Rental Extra"
    _order = 'sequence, id'

    def _default_product_id(self):
        return self.env.ref('myndaris_vehicle_rental.product_extra', raise_if_not_found=False)

    name = fields.Char(string="Extra", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", index=True,
        help="Leave it empty to share the extra between all the companies.")
    currency_id = fields.Many2one(comodel_name='res.currency', compute='_compute_currency_id')
    price = fields.Monetary(string="Price")
    charge_by = fields.Selection(
        selection=[('day', "Per day"), ('rental', "Per rental")], string="Charged", required=True,
        default='day')
    max_days = fields.Integer(
        string="Days Charged at Most", aggregator=None,
        help="For example, with 10 a child seat is never charged for more than 10 days. With 0, there "
             "is no limit.")
    product_id = fields.Many2one(
        comodel_name='product.product', string="Product for the Invoice", required=True,
        default=_default_product_id, ondelete='restrict',
        help="Its taxes and its income account are used on the invoices.")

    @api.depends('company_id')
    @api.depends_context('company')
    def _compute_currency_id(self):
        for extra in self:
            extra.currency_id = (extra.company_id or self.env.company).currency_id

    @api.constrains('price', 'max_days')
    def _check_not_negative(self):
        for extra in self:
            if min(extra.price, extra.max_days) < 0:
                raise ValidationError(self.env._("The price and the days cannot be negative."))

    def _get_charged_days(self, days):
        """Return how many times the price is charged for a rental of some days."""
        self.ensure_one()
        if self.charge_by == 'rental':
            return 1
        return min(days, self.max_days) if self.max_days else days
