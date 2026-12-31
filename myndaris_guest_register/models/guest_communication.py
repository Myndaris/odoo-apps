from datetime import timedelta

from odoo import _, api, fields, models
from odoo.tools import format_datetime

from odoo.addons.myndaris_guest_register.models.guest_property import DEADLINE_HOURS

# Do not warn about old stays that were written down later.
MAX_WARNING_DELAY_DAYS = 3


class GuestCommunication(models.Model):
    _name = 'myndaris.guest.communication'
    _description = "Communication to the Authority"
    _order = 'due_at, id'
    _rec_name = 'kind'

    stay_id = fields.Many2one(
        comodel_name='myndaris.guest.stay', string="Stay", required=True, readonly=True, index=True,
        ondelete='cascade')
    property_id = fields.Many2one(related='stay_id.property_id', store=True, index=True)
    company_id = fields.Many2one(related='stay_id.company_id', store=True, index=True)
    kind = fields.Selection(
        selection=[
            ('booking', "Booking"),
            ('arrival', "Arrival"),
            ('cancellation', "Cancellation"),
        ],
        string="What",
        required=True,
        readonly=True,
    )
    due_at = fields.Datetime(string="Deadline", compute='_compute_due_at', store=True, index=True)
    done_at = fields.Datetime(string="Communicated On", readonly=True)
    reference = fields.Char(
        string="Reference", readonly=True, help="Number that the authority gave to the communication.")
    done_uid = fields.Many2one(
        comodel_name='res.users', string="Marked By", readonly=True, ondelete='set null')
    state = fields.Selection(
        selection=[
            ('upcoming', "Not yet"),
            ('todo', "To communicate"),
            ('late', "Overdue"),
            ('done', "Communicated"),
        ],
        string="Status",
        compute='_compute_state',
    )
    warned_at = fields.Datetime(string="Warned On", readonly=True)
    activity_id = fields.Many2one(comodel_name='mail.activity', ondelete='set null', readonly=True)

    # === COMPUTE METHODS === #

    @api.depends('kind', 'stay_id.booked_at', 'stay_id.checkin', 'stay_id.cancelled_at')
    def _compute_due_at(self):
        for line in self:
            line.due_at = line.stay_id._get_deadline(line.kind)

    @api.depends('due_at', 'done_at')
    def _compute_state(self):
        now = fields.Datetime.now()
        for line in self:
            if line.done_at:
                line.state = 'done'
            elif not line.due_at or line.due_at > now + timedelta(hours=DEADLINE_HOURS):
                line.state = 'upcoming'
            else:
                line.state = 'late' if line.due_at < now else 'todo'

    # === CRUD METHODS === #

    def unlink(self):
        self._reset_warning()
        return super().unlink()

    # === ACTION METHODS === #

    def action_mark_done(self):
        """Open the window that asks for the date and the reference."""
        return {
            'type': 'ir.actions.act_window',
            'name': _("Mark as Communicated"),
            'res_model': 'myndaris.guest.communicate',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_communication_ids': self.filtered(lambda line: not line.done_at).ids},
        }

    def action_undo(self):
        self.write({'done_at': False, 'reference': False, 'done_uid': False})
        for line in self:
            line.stay_id._message_log(body=_("%s: no longer marked as communicated.", line._get_kind_label()))

    def action_open_stay(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.guest.stay',
            'res_id': self.stay_id.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    # === BUSINESS METHODS === #

    def _get_kind_label(self):
        self.ensure_one()
        return dict(self._fields['kind']._description_selection(self.env))[self.kind]

    def _mark_done(self, moment, reference):
        """Note that the communications have been made. The module itself sends nothing."""
        self.write({'done_at': moment, 'reference': reference, 'done_uid': self.env.uid})
        self._reset_warning()
        for line in self:
            line.stay_id._message_log(body=_(
                "%(kind)s: marked as communicated on %(date)s. Reference: %(reference)s",
                kind=line._get_kind_label(),
                date=line.stay_id._get_timestamp_text(moment),
                reference=reference or "-",
            ))

    def _reset_warning(self):
        """Remove the warnings that are no longer useful."""
        # sudo: the activity may belong to another user.
        lines_sudo = self.sudo()
        lines_sudo.activity_id.unlink()
        lines_sudo.write({'warned_at': False})

    def _warn(self):
        """Create an activity for the responsible, who also receives the usual email of Odoo."""
        self.ensure_one()
        self.warned_at = fields.Datetime.now()
        stay = self.stay_id
        user = self.property_id._get_responsible()
        if not user:
            return
        stay = stay.with_context(lang=user.lang or self.env.lang)
        line = self.with_env(stay.env)
        deadline = format_datetime(stay.env, self.due_at, tz=self.property_id.tz, dt_format='short')
        self.activity_id = stay.activity_schedule(
            'mail.mail_activity_data_todo',
            date_deadline=self.property_id._to_local(self.due_at).date(),
            summary=stay.env._(
                "%(kind)s: communicate before %(deadline)s", kind=line._get_kind_label(), deadline=deadline),
            note=stay.env._(
                "The 24-hour deadline of Royal Decree 933/2021 is about to end. Send the data to the "
                "authority yourself and then mark it here as communicated."),
            user_id=user.id,
        )

    # === SCHEDULED ACTIONS === #

    @api.model
    def _cron_warn_deadlines(self):
        now = fields.Datetime.now()
        lines = self.search([
            ('done_at', '=', False),
            ('warned_at', '=', False),
            ('due_at', '<=', now + timedelta(hours=DEADLINE_HOURS)),
            ('due_at', '>', now - timedelta(days=MAX_WARNING_DELAY_DAYS)),
        ])
        for line in lines:
            if line.due_at <= now + timedelta(hours=line.property_id.warning_hours):
                line._warn()
