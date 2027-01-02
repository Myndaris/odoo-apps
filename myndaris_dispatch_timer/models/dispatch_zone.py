from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DispatchZone(models.Model):
    _name = 'myndaris.dispatch.zone'
    _description = "Transit Days of a Destination"
    _order = 'sequence, id'

    timetable_id = fields.Many2one(
        comodel_name='myndaris.dispatch.timetable', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Destination", required=True)
    country_ids = fields.Many2many(comodel_name='res.country', string="Countries")
    country_group_ids = fields.Many2many(
        comodel_name='res.country.group',
        string="Country Groups",
        help="The country of your company is left out, because it has the general transit days. If it"
             " needs these ones, add it to the countries.")
    state_ids = fields.Many2many(
        comodel_name='res.country.state',
        string="States or Provinces",
        help="For places of a country that take longer, such as islands. They are only known when the"
             " customer has an address.")
    transit_min = fields.Integer(string="Min. Days", default=2)
    transit_max = fields.Integer(string="Max. Days", default=4)

    _sql_constraints = [
        ('transit_range', 'CHECK(transit_min >= 0 AND transit_max >= transit_min)',
         "The maximum number of transit days cannot be lower than the minimum."),
    ]

    @api.constrains('name', 'country_ids', 'country_group_ids', 'state_ids')
    def _check_destination(self):
        for zone in self:
            if not (zone.country_ids or zone.country_group_ids or zone.state_ids):
                raise ValidationError(self.env._(
                    "Choose the countries, the country groups or the states of the destination \"%s\".",
                    zone.name))

    def _includes(self, country, state):
        self.ensure_one()
        group_countries = self.country_group_ids.country_ids - self.timetable_id.company_id.country_id
        return bool(
            country and country in (self.country_ids | group_countries)
            or state and state in self.state_ids)
