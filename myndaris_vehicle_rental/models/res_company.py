from odoo import api, fields, models
from odoo.exceptions import ValidationError

# Royal Decree 933/2021, article 5.3: the data of the register is kept for three years from the end of
# the service. https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
MIN_REGISTER_YEARS = 3


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_rental_turnaround = fields.Integer(
        string="Minutes between Rentals", default=60,
        help="Time to clean and check a vehicle before the next customer.")
    myndaris_rental_grace = fields.Integer(
        string="Grace Minutes", default=59,
        help="Delay that is not charged when the vehicle comes back. It also decides when another day "
             "starts to count.")
    myndaris_rental_terms = fields.Html(
        string="Rental Conditions", translate=True,
        help="Printed on the contract. Leave it empty to print the standard conditions.")
    myndaris_rental_spain = fields.Boolean(
        string="Spanish Rental Register", compute='_compute_myndaris_rental_spain', store=True,
        readonly=False)
    myndaris_rental_warning_hours = fields.Integer(string="Hours of Notice", default=6)
    myndaris_rental_retention_years = fields.Integer(
        string="Years to Keep Personal Data", default=MIN_REGISTER_YEARS)

    @api.depends('country_id')
    def _compute_myndaris_rental_spain(self):
        for company in self:
            company.myndaris_rental_spain = (
                company.myndaris_rental_spain or company.country_id.code == 'ES')

    @api.constrains(
        'myndaris_rental_turnaround', 'myndaris_rental_grace', 'myndaris_rental_warning_hours',
        'myndaris_rental_retention_years', 'myndaris_rental_spain')
    def _check_myndaris_rental_settings(self):
        for company in self:
            if min(company.myndaris_rental_turnaround, company.myndaris_rental_grace) < 0:
                raise ValidationError(self.env._("The minutes cannot be negative."))
            if not 0 <= company.myndaris_rental_warning_hours <= 24:
                raise ValidationError(self.env._("The hours of notice must be between 0 and 24."))
            if company.myndaris_rental_retention_years < 1:
                raise ValidationError(self.env._("Keep the personal data for at least one year."))
            if company.myndaris_rental_spain \
                    and company.myndaris_rental_retention_years < MIN_REGISTER_YEARS:
                raise ValidationError(self.env._(
                    "The Spanish register must be kept for three years (Royal Decree 933/2021, "
                    "article 5.3)."))
