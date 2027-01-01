from odoo import api, fields, models


class RentalLocation(models.Model):
    _name = 'myndaris.rental.location'
    _description = "Rental Location"
    _order = 'sequence, id'

    name = fields.Char(string="Location", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    street = fields.Char(string="Address")
    zip = fields.Char(string="Postal Code")
    city = fields.Char(string="Town")
    country_id = fields.Many2one(
        comodel_name='res.country', string="Country", default=lambda self: self.env.company.country_id)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", index=True,
        help="Leave it empty to share the location between all the companies.")

    @api.model
    def _get_default(self, company):
        return self.search([('company_id', 'in', (company.id, False))], limit=1)

    def _get_address_text(self, company):
        """Return the name with the address. A location without one is at the address of the company."""
        self.ensure_one()
        source = self if self.street or self.city else company.sudo()
        town = " ".join(filter(None, (source.zip, source.city)))
        return ", ".join(filter(None, (self.name, source.street, town)))
