from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import formatLang


class RentalRate(models.Model):
    _name = 'myndaris.rental.rate'
    _description = "Rental Rate"
    _order = 'sequence, id'

    def _default_product_id(self):
        return self.env.ref('myndaris_vehicle_rental.product_rental', raise_if_not_found=False)

    name = fields.Char(string="Rate", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", index=True,
        help="Leave it empty to share the rate between all the companies.")
    currency_id = fields.Many2one(comodel_name='res.currency', compute='_compute_currency_id')
    price_day = fields.Monetary(string="Price per Day", required=True)
    price_week = fields.Monetary(
        string="Price per Week", help="For each 7 days. With 0, the weeks are charged by days.")
    km_day = fields.Integer(
        string="Kilometres per Day", default=250, aggregator=None,
        help="Kilometres (or miles) included for each day. With 0, they are unlimited.")
    price_km = fields.Monetary(string="Price per Extra Kilometre")
    price_fuel = fields.Monetary(
        string="Price per 1/8 of Fuel",
        help="Charged for each eighth of the tank, or of the battery, that is missing on return.")
    price_late_hour = fields.Monetary(
        string="Price per Hour Late",
        help="Charged for each hour of delay after the grace minutes. A day of delay never costs more "
             "than the price per day.")
    deposit = fields.Monetary(string="Deposit")
    min_age = fields.Integer(
        string="Minimum Age", default=21, aggregator=None,
        help="You see a warning if a driver is younger. With 0, it is not checked.")
    min_licence_years = fields.Integer(
        string="Minimum Years of Licence", default=1, aggregator=None,
        help="You see a warning if a driver has had the licence for less time. With 0, it is not "
             "checked.")
    product_id = fields.Many2one(
        comodel_name='product.product', string="Product for the Invoice", required=True,
        default=_default_product_id, ondelete='restrict',
        help="Its taxes and its income account are used on the invoices.")
    vehicle_ids = fields.One2many(
        comodel_name='fleet.vehicle', inverse_name='myndaris_rental_rate_id', string="Vehicles")
    vehicle_count = fields.Integer(string="Number of Vehicles", compute='_compute_vehicle_count')

    @api.depends('company_id')
    @api.depends_context('company')
    def _compute_currency_id(self):
        for rate in self:
            rate.currency_id = (rate.company_id or self.env.company).currency_id

    @api.depends('vehicle_ids')
    def _compute_vehicle_count(self):
        for rate in self:
            rate.vehicle_count = len(rate.vehicle_ids)

    @api.constrains(
        'price_day', 'price_week', 'km_day', 'price_km', 'price_fuel', 'price_late_hour', 'deposit',
        'min_age', 'min_licence_years')
    def _check_not_negative(self):
        for rate in self:
            if min(rate.price_day, rate.price_week, rate.km_day, rate.price_km, rate.price_fuel,
                   rate.price_late_hour, rate.deposit, rate.min_age, rate.min_licence_years) < 0:
                raise ValidationError(self.env._("The values of a rate cannot be negative."))

    def action_view_vehicles(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_vehicle_rental.rental_vehicle_action')
        action.update({
            'domain': [('myndaris_rental_rate_id', '=', self.id)],
            'context': {
                'default_myndaris_rental_ok': True, 'default_myndaris_rental_rate_id': self.id},
        })
        return action

    def _get_price(self, days, first_day, company):
        """Return the price of some days and how it has been calculated.

        :param int days: number of days that are charged
        :param date first_day: day of the pick-up, to find the season of each day
        :param company: company of the rental, which has its own seasons and currency
        :rtype: tuple(float, str)
        """
        self.ensure_one()
        _ = self.env._
        currency = company.currency_id

        def money(amount):
            return formatLang(self.env, amount, currency_obj=currency)

        weeks, rest = divmod(days, 7) if self.price_week else (0, days)
        if self.price_week and rest * self.price_day >= self.price_week:
            weeks, rest = weeks + 1, 0
        price = weeks * self.price_week + rest * self.price_day
        parts = []
        if weeks:
            parts.append(_("%(number)s week(s) x %(price)s", number=weeks, price=money(self.price_week)))
        if rest:
            parts.append(_("%(number)s day(s) x %(price)s", number=rest, price=money(self.price_day)))
        explanation = [" + ".join(parts)]

        total_percentage = 0.0
        for season in self._get_seasons(company):
            season_days = sum(season._includes(first_day + timedelta(days=day)) for day in range(days))
            if season_days:
                total_percentage += season_days * season.percentage
                explanation.append(_(
                    "%(season)s: %(percentage)s%% on %(number)s day(s)", season=season.name,
                    percentage=f"{season.percentage:+g}", number=season_days))
        price = max(price * (1 + total_percentage / days / 100), 0.0)
        return currency.round(price), ". ".join(explanation)

    def _get_seasons(self, company):
        self.ensure_one()
        return self.env['myndaris.rental.season'].search([
            ('percentage', '!=', 0),
            ('company_id', 'in', (company.id, False)),
            '|', ('rate_ids', '=', False), ('rate_ids', 'in', self.ids),
        ])
