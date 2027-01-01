from odoo import fields, models


class MyndarisQrWrongFile(models.TransientModel):
    """Sendings refused because of a file that is not a photo, to limit them. Odoo deletes them by itself."""
    _name = 'myndaris.qr.wrong.file'
    _description = "QR Report with a Wrong File"

    visitor_hash = fields.Char(string="Phone Mark", index=True)
    network_hash = fields.Char(string="Connection Mark", index=True)
