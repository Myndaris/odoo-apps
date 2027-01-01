from odoo import Command, api, fields, models
from odoo.exceptions import UserError

MAX_PLACES = 500


class MyndarisQrPointWizard(models.TransientModel):
    _name = 'myndaris.qr.point.wizard'
    _description = "Create QR Report Points"
    _check_company_auto = True

    source = fields.Selection(
        selection=[('equipment', "From my equipment"), ('places', "From a list of places")],
        string="Create Them", required=True, default='equipment')
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, default=lambda self: self.env.company)
    kind_id = fields.Many2one(
        comodel_name='myndaris.qr.kind', string="Kind of Place", required=True,
        default=lambda self: self.env['myndaris.qr.kind'].search([], limit=1),
        help="It decides the quick options that people can choose. You can change it later in each place.")
    equipment_ids = fields.Many2many(
        comodel_name='maintenance.equipment', string="Equipment", check_company=True)
    repeated_count = fields.Integer(compute='_compute_repeated_count')
    places = fields.Text(string="Names")
    maintenance_team_id = fields.Many2one(
        comodel_name='maintenance.team', string="Maintenance Team", check_company=True,
        help="Equipment that already has a team keeps its own.")
    asks_team = fields.Boolean(compute='_compute_asks_team')

    @api.depends('equipment_ids')
    def _compute_repeated_count(self):
        for wizard in self:
            wizard.repeated_count = len(wizard.equipment_ids.filtered('myndaris_qr_point_ids'))

    @api.depends('source', 'equipment_ids.maintenance_team_id')
    def _compute_asks_team(self):
        for wizard in self:
            wizard.asks_team = wizard.source == 'places' or any(
                not equipment.maintenance_team_id for equipment in wizard.equipment_ids)

    def action_create_points(self):
        self.ensure_one()
        team = {'maintenance_team_id': self.maintenance_team_id.id} if self.maintenance_team_id else {}
        if self.source == 'equipment':
            vals_list = [{
                'name': equipment.name,
                'equipment_id': equipment.id,
                'company_id': (equipment.company_id or self.company_id).id,
                **({} if equipment.maintenance_team_id else team),
            } for equipment in self.equipment_ids if not equipment.myndaris_qr_point_ids]
            if not vals_list:
                raise UserError(self.env._("Choose at least one piece of equipment without a QR code."))
        else:
            names = list(dict.fromkeys(filter(None, map(str.strip, (self.places or '').splitlines()))))
            if not names:
                raise UserError(self.env._("Write at least one name."))
            if len(names) > MAX_PLACES:
                raise UserError(self.env._("Create at most %s places at a time.", MAX_PLACES))
            vals_list = [{'name': name, 'company_id': self.company_id.id, **team} for name in names]
        self._check_teams(vals_list)
        points = self.env['myndaris.qr.point'].create(
            [{**vals, 'kind_id': self.kind_id.id} for vals in vals_list])
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_qr_report.action_report_point')
        if len(points) == 1:
            action.update(res_id=points.id, views=[(False, 'form')])
        else:
            action.update(domain=[('id', 'in', points.ids)], views=[(False, 'list'), (False, 'form')], context={})
        return action

    def _check_teams(self, vals_list):
        """Every place needs a team. Odoo only creates one for the first company."""
        Point = self.env['myndaris.qr.point']
        for vals in vals_list:
            point = Point.new(vals)
            if not point.maintenance_team_id:
                raise UserError(self.env._(
                    "The company %s has no maintenance team. Create one in Maintenance > Configuration > Maintenance "
                    "Teams and try again.", point.company_id.name))

    @api.model
    def default_get(self, fields_list):
        """Opened from the equipment: start with the selected ones."""
        values = super().default_get(fields_list)
        if self.env.context.get('active_model') == 'maintenance.equipment' and 'equipment_ids' in fields_list:
            values.update(source='equipment', equipment_ids=[Command.set(self.env.context.get('active_ids', []))])
        return values
