from odoo import api, fields, models
from odoo.exceptions import UserError

# Drawings of the public page: paths of 24 x 24 pixels.
ICON_PATHS = {
    'wrench': "M4 20l8-8M12 12a5 5 0 0 1 6.5-7L15 8.5l.5 2 2 .5L21 7.5A5 5 0 0 1 14 14",
    'power': "M12 3v8M7.2 6.2a7.5 7.5 0 1 0 9.6 0",
    'broken': "M4 5h16v14H4zM13 5l-3 5 4 3-3 6",
    'water': "M12 3.5c3.7 4.3 5.7 7.2 5.7 10.2a5.7 5.7 0 0 1-11.4 0c0-3 2-5.9 5.7-10.2z",
    'dirty': "M12 3v8M8 11h8l1.5 9h-11zM10.5 15.5V20M13.5 15.5V20",
    'noise': "M4 10v4h3l5 4V6l-5 4zM15.5 9.5a3.6 3.6 0 0 1 0 5M18 7a7.4 7.4 0 0 1 0 10",
    'light': "M9.5 17.5h5M10.5 20.5h3M9.5 17.5c0-2.2-3.3-3.6-3.3-7.7a5.8 5.8 0 0 1 11.6 0c0 4.1-3.3 5.5-3.3 7.7",
    'temperature': "M10 13.8V5.5a2 2 0 0 1 4 0v8.3a4 4 0 1 1-4 0zM12 9v8",
    'door': "M6 20.5v-17h12v17M3.5 20.5h17M14.8 11.5v1.5",
    'supplies': "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8",
    'money': "M5 7c0-1.7 3-3 7-3s7 1.3 7 3-3 3-7 3-7-1.3-7-3zM5 7v5c0 1.7 3 3 7 3s7-1.3 7-3V7M5 12v5c0 1.7 3 3 7 3s7-1.3 7-3v-5",
    'screen': "M3.5 5h17v11h-17zM8.5 20h7M12 16v4",
    'wheel': "M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6zM12 3.5V9M12 15v5.5M3.5 12H9M15 12h5.5",
    'danger': "M12 4l9 16H3zM12 10v4.5M12 17.2v.1",
}


class MyndarisQrKind(models.Model):
    _name = 'myndaris.qr.kind'
    _description = "Kind of Place"
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True, copy=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    option_ids = fields.One2many(
        comodel_name='myndaris.qr.option', inverse_name='kind_id', string="Quick Options", copy=True,
        help="Buttons that people see after scanning the code. The last one, for anything else, is always added.")
    point_count = fields.Integer(string="Places", compute='_compute_point_count')

    def _compute_point_count(self):
        counts = dict(self.env['myndaris.qr.point']._read_group(
            [('kind_id', 'in', self.ids)], ['kind_id'], ['__count']))
        for kind in self:
            kind.point_count = counts.get(kind, 0)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_points(self):
        # sudo: there may be places of companies that the user does not see.
        if self.env['myndaris.qr.point'].sudo().with_context(active_test=False).search_count(
                [('kind_id', 'in', self.ids)], limit=1):
            raise UserError(self.env._("Some places use this kind. Archive it instead, or choose another kind for them."))


class MyndarisQrOption(models.Model):
    _name = 'myndaris.qr.option'
    _description = "Quick Option"
    _order = 'sequence, id'

    kind_id = fields.Many2one(
        comodel_name='myndaris.qr.kind', string="Kind of Place", required=True, ondelete='cascade', index=True)
    name = fields.Char(
        string="Problem", required=True, translate=True, copy=True,
        help="Short text of the button, for example: Does not work")
    sequence = fields.Integer(default=10)
    icon = fields.Selection(
        selection=[
            ('wrench', "Tool"),
            ('power', "Power"),
            ('broken', "Crack"),
            ('water', "Water drop"),
            ('dirty', "Broom"),
            ('noise', "Loudspeaker"),
            ('light', "Light bulb"),
            ('temperature', "Thermometer"),
            ('door', "Door"),
            ('supplies', "Box"),
            ('money', "Coins"),
            ('screen', "Screen"),
            ('wheel', "Wheel"),
            ('danger', "Warning sign"),
        ],
        string="Drawing", required=True, default='wrench')
    priority = fields.Selection(
        selection=[('0', "Very Low"), ('1', "Low"), ('2', "Normal"), ('3', "High")],
        string="Priority", required=True, default='1',
        help="Priority of the maintenance request that is created with this option.")
