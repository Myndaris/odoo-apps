from odoo import api, fields, models
from odoo.exceptions import ValidationError


class RentalSeason(models.Model):
    _name = 'myndaris.rental.season'
    _description = "Rental Season"
    _order = 'date_from, id'

    name = fields.Char(string="Season", required=True, translate=True)
    active = fields.Boolean(default=True)
    date_from = fields.Date(string="From", required=True)
    date_to = fields.Date(string="To", required=True)
    every_year = fields.Boolean(
        string="Every Year", default=True, help="Use the same days and months each year.")
    percentage = fields.Float(
        string="Price Change (%)", digits=(16, 2),
        help="20 makes these days 20% more expensive and -10 makes them 10% cheaper. If two seasons "
             "share a day, both percentages are added.")
    rate_ids = fields.Many2many(
        comodel_name='myndaris.rental.rate', relation='myndaris_rental_season_rate_rel',
        column1='season_id', column2='rate_id', string="Rates",
        help="Leave it empty to use the season with all the rates.")
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", index=True,
        help="Leave it empty to share the season between all the companies.")

    @api.constrains('date_from', 'date_to', 'percentage')
    def _check_season(self):
        for season in self:
            if season.date_to < season.date_from:
                raise ValidationError(self.env._(
                    "The season \"%s\" ends before it starts. If it crosses the new year, write the "
                    "following year in the last day.", season.name))
            if season.percentage < -100:
                raise ValidationError(self.env._("A price cannot go down by more than 100%."))

    def _includes(self, day):
        self.ensure_one()
        if not self.every_year or (self.date_to - self.date_from).days >= 365:
            return self.date_from <= day <= self.date_to
        start, end, key = (
            (date.month, date.day) for date in (self.date_from, self.date_to, day))
        return start <= key <= end if start <= end else key >= start or key <= end
