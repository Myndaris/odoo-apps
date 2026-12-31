from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    myndaris_workshop_odometer_unit = fields.Selection(
        selection=[('km', "km"), ('mi', "mi")], string="Odometer Unit", required=True, default='km')
    myndaris_workshop_validity_days = fields.Integer(
        string="Validity of the Estimates (Working Days)", default=15)
    myndaris_workshop_signature = fields.Image(
        string="Signature or Stamp of the Workshop", max_width=1024, max_height=1024)
    myndaris_workshop_terms = fields.Html(string="Conditions of the Receipt", translate=True)
    myndaris_workshop_warranty_months = fields.Integer(string="Warranty (Months)", default=3)
    myndaris_workshop_warranty_distance = fields.Integer(string="Warranty (Distance)", default=2000)
    myndaris_workshop_warranty_industrial_days = fields.Integer(
        string="Warranty of Industrial Vehicles (Days)", default=15)
    myndaris_workshop_ready_mail = fields.Boolean(
        string="Email when the Vehicle is Ready", default=True)
    myndaris_workshop_reminders = fields.Boolean(
        string="Inspection and Service Reminders", default=True)
    myndaris_workshop_reminder_days = fields.Integer(string="Days before the Date", default=30)
    myndaris_workshop_photo_months = fields.Integer(
        string="Months to Keep Photos and Signatures", default=0)

    @api.constrains(
        'myndaris_workshop_validity_days', 'myndaris_workshop_warranty_months',
        'myndaris_workshop_warranty_distance', 'myndaris_workshop_warranty_industrial_days',
        'myndaris_workshop_reminder_days', 'myndaris_workshop_photo_months')
    def _check_myndaris_workshop_numbers(self):
        for company in self:
            if company.myndaris_workshop_validity_days < 1:
                raise ValidationError(self.env._("The estimates must be valid for at least one day."))
            if min(
                company.myndaris_workshop_warranty_months,
                company.myndaris_workshop_warranty_distance,
                company.myndaris_workshop_warranty_industrial_days,
                company.myndaris_workshop_reminder_days,
                company.myndaris_workshop_photo_months,
            ) < 0:
                raise ValidationError(self.env._("The numbers of the workshop settings cannot be negative."))
