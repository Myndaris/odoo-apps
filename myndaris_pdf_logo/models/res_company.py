from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .document_logo import get_background_height, get_logo_css

HEIGHT_RANGE = (5, 100)
WIDTH_RANGE = (10, 190)


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_logo_size = fields.Selection(
        [
            ('small', "Small"),
            ('normal', "Normal"),
            ('large', "Large"),
            ('xlarge', "Extra large"),
            ('custom', "Custom"),
        ],
        string="Logo size", default='normal', required=True,
        help="Size of the logo on the PDF documents. Normal is the usual size of Odoo in the chosen layout.")
    myndaris_logo_height = fields.Integer(
        string="Maximum logo height", default=40, help="In millimeters on paper.")
    myndaris_logo_width = fields.Integer(
        string="Maximum logo width", default=80, help="In millimeters on paper.")
    myndaris_logo_side = fields.Selection(
        [
            ('layout', "As in the layout"),
            ('left', "Left"),
            ('right', "Right"),
        ],
        string="Logo position", default='layout', required=True,
        help="Side of the header where the logo is printed. The company details go to the other side.")

    @api.constrains('myndaris_logo_size', 'myndaris_logo_height', 'myndaris_logo_width')
    def _check_myndaris_logo_measures(self):
        for company in self.filtered(lambda company: company.myndaris_logo_size == 'custom'):
            if not HEIGHT_RANGE[0] <= company.myndaris_logo_height <= HEIGHT_RANGE[1]:
                raise ValidationError(self.env._(
                    "The maximum height of the logo must be between %(min)s and %(max)s mm.",
                    min=HEIGHT_RANGE[0], max=HEIGHT_RANGE[1]))
            if not WIDTH_RANGE[0] <= company.myndaris_logo_width <= WIDTH_RANGE[1]:
                raise ValidationError(self.env._(
                    "The maximum width of the logo must be between %(min)s and %(max)s mm.",
                    min=WIDTH_RANGE[0], max=WIDTH_RANGE[1]))

    @api.model
    def _myndaris_get_logo_css(self):
        """Return the style rules for the logo of every company that does not use Odoo's defaults."""
        companies = self.sudo().with_context(active_test=False).search([
            '|', ('myndaris_logo_size', '!=', 'normal'), ('myndaris_logo_side', '!=', 'layout'),
        ])
        return Markup('\n').join(get_logo_css(company) for company in companies)

    def _myndaris_get_background_height(self, height):
        """Return the height in pixels of the drawing behind the header, that grows with the logo."""
        return get_background_height(self.sudo(), height)
