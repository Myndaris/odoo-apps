from odoo import api, fields, models


class MaintenanceRequest(models.Model):
    _inherit = 'maintenance.request'

    myndaris_qr_point_id = fields.Many2one(
        comodel_name='myndaris.qr.point', string="QR Report Point", readonly=True, copy=False,
        index='btree_not_null', ondelete='set null')
    myndaris_qr_report_ids = fields.One2many(
        comodel_name='myndaris.qr.report', inverse_name='request_id', string="Reports by QR Code", readonly=True,
        copy=False)
    myndaris_qr_report_count = fields.Integer(
        string="People Affected", compute='_compute_myndaris_qr_report_count',
        help="People who have reported this problem with the QR code.")
    myndaris_qr_is_unfinished = fields.Boolean(
        string="Waiting for the Done Status", compute='_compute_myndaris_qr_is_unfinished')

    @api.depends('stage_id.fold', 'state', 'myndaris_qr_point_id')
    def _compute_myndaris_qr_is_unfinished(self):
        for request in self:
            request.myndaris_qr_is_unfinished = (
                bool(request.myndaris_qr_point_id) and request.stage_id.fold
                and request.state not in ('done', 'cancelled'))

    @api.depends('myndaris_qr_report_ids')
    def _compute_myndaris_qr_report_count(self):
        for request in self:
            request.myndaris_qr_report_count = len(request.myndaris_qr_report_ids)

    def write(self, vals):
        if not vals.keys() & set(self._get_myndaris_qr_status_fields(stored=True)):
            return super().write(vals)
        # sudo: whoever moves the request does not need access to the personal data of the reports.
        requests = self.sudo().filtered('myndaris_qr_report_ids')
        before = {request: request._get_myndaris_qr_status() for request in requests}
        result = super().write(vals)
        for request, old_status in before.items():
            status = request._get_myndaris_qr_status()
            if status != old_status:
                request.myndaris_qr_report_ids._on_status_changed(status)
        return result

    @api.model
    def _get_myndaris_qr_status_fields(self, stored=False):
        """Fields that decide the status shown to the people who reported the problem."""
        return ['stage_id', 'state'] if stored else ['stage_id.myndaris_qr_result', 'state']

    @api.model
    def _get_myndaris_qr_open_domain(self):
        # The requests in Repaired or Scrap are finished for the team, although nobody has set the Done status:
        # the next report of that place is a new problem.
        return [('state', 'not in', ('done', 'cancelled')), ('stage_id.fold', '=', False)]

    def _get_myndaris_qr_status(self):
        self.ensure_one()
        if self.state == 'cancelled':
            return 'closed'
        if self.state == 'done':
            return self.stage_id.myndaris_qr_result or 'solved'
        # Some stages are only for the teams chosen in them.
        first_stage = self.env['maintenance.stage'].search(
            [('maintenance_team_ids', 'in', [False, self.maintenance_team_id.id])], limit=1)
        return 'received' if self.stage_id == first_stage and self.state == 'normal' else 'in_progress'

    def _notify_myndaris_qr_team(self, is_repeated=False):
        """Tell the team and the technician. They follow the request, so they can open it.

        :param is_repeated: somebody else has added information to a problem that the team already knows
        """
        self.ensure_one()
        partners = (self.maintenance_team_id.member_ids | self.user_ids).filtered('active').partner_id
        self.message_subscribe(partner_ids=partners.ids)
        # The text of the visitor stays out of the message: the copies could not be deleted later.
        if is_repeated:
            body = self.env._(
                "Somebody else has reported this problem in %(place)s and has added information. Open the request to see "
                "it. People who have reported it with the QR code: %(count)s",
                place=self.myndaris_qr_point_id.name, count=len(self.myndaris_qr_report_ids))
        else:
            body = self.env._(
                "New problem reported with the QR code of %(place)s. Open the request to see the details and the photos.",
                place=self.myndaris_qr_point_id.name)
        self.message_post(subject=self.name, body=body, partner_ids=partners.ids)
