from odoo import api, fields, models
from odoo.exceptions import UserError

# Drawings of the steps (24 x 24), made only with lines.
STEP_ICONS = {
    'receipt': "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
    'check': "M5 12.5l5 5 9-11",
    'box': "M3 7.5l9-4.5 9 4.5v9L12 21l-9-4.5zM3 7.5l9 4.5 9-4.5M12 12v9",
    'truck': "M2 6h12v10H2zM14 10h4l4 3v3h-8M4 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0M16 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    'store': "M4 11v10h16V11M4 3h16l1 5a3 3 0 0 1-6 0a3 3 0 0 1-6 0a3 3 0 0 1-6 0zM10 21v-6h4v6",
    'home': "M3 11l9-8 9 8M5 9.5V21h14V9.5M10 21v-6h4v6",
    'tools': "M14.7 6.3a4 4 0 0 0-5.4 5.2L3 17.8 6.2 21l6.3-6.3a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
    'clock': "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 7v5l3 2",
    'gift': "M4 11h16v10H4zM2.5 7h19v4h-19zM12 7v14M12 7C10 3 5 4 7 7M12 7c2-4 7-3 5 0",
    'star': "M12 3l2.7 5.8 6.3.7-4.7 4.3 1.3 6.2-5.6-3.1L6.4 20l1.3-6.2L3 9.5l6.3-.7z",
}


class MyndarisTrackingStep(models.Model):
    _name = 'myndaris.tracking.step'
    _description = "Order Tracking Step"
    _order = 'sequence, id'

    name = fields.Char(string="Name for the Customer", required=True, translate=True)
    message = fields.Text(
        string="Text for the Customer", translate=True,
        help="Shown under the name while the order is in this step.")
    sequence = fields.Integer(default=45)
    active = fields.Boolean(default=True)
    stage = fields.Selection(
        [
            ('received', "The order has been placed"),
            ('confirmed', "The order is confirmed"),
            ('preparing', "The warehouse is preparing it"),
            ('shipped', "The products have left"),
            ('ready', "The products are waiting in the shop"),
            ('delivered', "The customer has everything"),
            ('manual', "Only when your team marks it"),
        ], string="Reached When", required=True, default='manual',
        help="Odoo marks the step by itself when it knows it. Your team can always mark any step by hand in the order.")
    applies_to = fields.Selection(
        [
            ('all', "All orders"),
            ('goods', "Orders with products"),
            ('shipping', "Orders that are shipped"),
            ('pickup', "Orders collected in the shop"),
            ('service', "Orders with only services"),
        ], string="Used In", required=True, default='all')
    icon = fields.Selection(
        [
            ('receipt', "Receipt"),
            ('check', "Check mark"),
            ('box', "Box"),
            ('truck', "Truck"),
            ('store', "Shop"),
            ('home', "House"),
            ('tools', "Tools"),
            ('clock', "Clock"),
            ('gift', "Gift"),
            ('star', "Star"),
        ], string="Drawing", required=True, default='clock')
    show_before = fields.Boolean(
        string="Always Shown",
        help="Shown from the beginning as a step still to come. Otherwise, it only appears in the orders that have "
             "reached it: useful for work that not all the orders need, such as an engraving. If only your team marks "
             "the step and the order goes ahead without it, it disappears from the line of that order.")
    website_id = fields.Many2one(
        'website', string="Website", ondelete='cascade', help="Empty: used in all websites.")

    @api.depends('name', 'applies_to', 'website_id')
    @api.depends_context('lang', 'myndaris_tracking_where')
    def _compute_display_name(self):
        """ To update several orders, each step says where it is used: there can be several with the same name. """
        super()._compute_display_name()
        if self.env.context.get('myndaris_tracking_where'):
            labels = dict(self._fields['applies_to']._description_selection(self.env))
            for step in self:
                places = [labels.get(step.applies_to), step.website_id.name]
                step.display_name = f"{step.name} ({', '.join(place for place in places if place)})"

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        # sudo: the step can be marked in orders that this user cannot see.
        if self.env['myndaris.tracking.event'].sudo().search_count([('step_id', 'in', self.ids)], limit=1):
            raise UserError(self.env._(
                "Some orders have already been through this step. Archive it instead of deleting it: "
                "it will only stay in those orders."))
