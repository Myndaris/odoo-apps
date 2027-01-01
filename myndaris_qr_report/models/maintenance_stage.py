from odoo import fields, models


class MaintenanceStage(models.Model):
    _inherit = 'maintenance.stage'

    myndaris_qr_result = fields.Selection(
        selection=[('solved', "Solved"), ('closed', "Closed without repair")],
        string="QR Reports End As", required=True, default='solved',
        help="What the people who reported a problem with a QR code see when the request is finished in this stage. "
             "With Closed without repair they get no email, and the request does not count in the time until solved.")
