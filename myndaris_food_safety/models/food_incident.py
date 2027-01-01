from odoo import api, fields, models
from odoo.exceptions import UserError

INCIDENT_TYPE = 'myndaris_food_safety.mail_activity_type_incident'


class FoodIncident(models.Model):
    _name = 'myndaris.food.incident'
    _description = "Food Safety Incident"
    _inherit = ['myndaris.food.record.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'state desc, date desc, id desc'

    _food_correctable = (
        'date', 'staff_id', 'is_void', 'note', 'name', 'description', 'corrective_action', 'responsible_id')
    _food_automatic = ('user_id', 'done_by', 'company_id', 'state', 'closed_by_id', 'closed_date')

    name = fields.Char("What happened", required=True)
    description = fields.Text("Details")
    corrective_action = fields.Text(
        "Corrective action", help="What was done with the food, with the equipment, and to prevent it from happening again.")
    reading_id = fields.Many2one(
        'myndaris.food.reading', "Temperature", index='btree_not_null', ondelete='set null', readonly=True)
    reception_id = fields.Many2one(
        'myndaris.food.reception', "Goods reception", index='btree_not_null', ondelete='set null', readonly=True)
    responsible_id = fields.Many2one(
        'res.users', "Person in charge", domain=[('share', '=', False)], tracking=True,
        compute='_compute_responsible_id', store=True, readonly=False, precompute=True)
    state = fields.Selection([
        ('open', "Open"),
        ('closed', "Closed"),
    ], "Status", required=True, default='open', readonly=True, copy=False, tracking=True, index=True)
    closed_by_id = fields.Many2one('res.users', "Checked by", ondelete='restrict', readonly=True, copy=False)
    closed_date = fields.Datetime("Closed on", readonly=True, copy=False)

    @api.depends('site_id')
    def _compute_responsible_id(self):
        for incident in self:
            incident.responsible_id = incident.responsible_id or incident.site_id.responsible_id

    @api.model_create_multi
    def create(self, vals_list):
        incidents = super().create(vals_list)
        incidents._update_check_activity()
        return incidents

    def write(self, vals):
        if any(not name.startswith(('message_', 'activity_')) for name in vals) and 'closed' in self.mapped('state'):
            raise UserError(self.env._("A closed incident cannot be changed. Reopen it first."))
        changed = self.filtered(lambda incident: 'is_void' in vals and incident.is_void != bool(vals['is_void']))
        if changed:
            changed._check_can_void(vals['is_void'])
        result = super().write(vals)
        if changed or 'responsible_id' in vals:
            self._update_check_activity()
        return result

    def _food_needs_reason(self, names):
        # An open incident is filled in little by little. The previous values are kept all the same.
        return 'is_void' in names

    def _check_can_void(self, is_void):
        """An incident cannot be put aside while the record that opened it is still out of range."""
        self._check_food_manager()
        for incident in self:
            reading, reception = incident.reading_id, incident.reception_id
            if is_void and (
                (reading and not reading.is_void and reading.is_out_of_range)
                or (reception and not reception.is_void and reception.has_problem)
            ):
                raise UserError(self.env._(
                    "This incident comes from a record that still shows a problem. Correct that record first, or "
                    "write the corrective action and close the incident."))

    def _update_check_activity(self):
        """The person in charge has one activity while the incident is open, and nobody has it afterwards."""
        activity_type = self.env.ref(INCIDENT_TYPE, raise_if_not_found=False)
        for incident in self.sudo():  # sudo: the activities may belong to other people
            user = incident.responsible_id
            is_pending = incident.state == 'open' and not incident.is_void and incident.site_id._has_food_access(user)
            activities = incident.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type)
            current = activities.filtered(lambda activity: is_pending and activity.user_id == user)
            (activities - current).unlink()
            if is_pending and not current:
                incident = incident.with_context(lang=user.lang)
                incident.activity_schedule(
                    INCIDENT_TYPE, summary=incident.env._("Check the incident and close it"), user_id=user.id)

    def action_close(self):
        self._check_food_manager()
        for incident in self:
            if not incident.is_void and not (incident.corrective_action or '').strip():
                raise UserError(self.env._("Write the corrective action before closing the incident."))
        self._food_write({
            'state': 'closed', 'closed_by_id': self.env.uid, 'closed_date': fields.Datetime.now()})
        # sudo: the activity may belong to another person
        self.sudo().activity_feedback([INCIDENT_TYPE])

    def action_reopen(self):
        self._check_food_manager()
        self._food_write({'state': 'open', 'closed_by_id': False, 'closed_date': False})
        self._update_check_activity()

    def _check_food_manager(self):
        if not self.env.user.has_group('myndaris_food_safety.group_food_manager'):
            raise UserError(self.env._(
                "Only a manager of Food Safety can close or reopen incidents, or mark them as registered by mistake."))
