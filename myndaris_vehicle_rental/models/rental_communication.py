from datetime import timedelta

from odoo import api, fields, models

# Royal Decree 933/2021, article 6.3: the data is communicated immediately, and always within 24 hours
# from the booking or its cancellation, and from the start of the service.
# https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
DEADLINE_HOURS = 24
# Do not warn about old rentals that were written down later.
MAX_WARNING_DELAY_DAYS = 3


class RentalCommunication(models.Model):
    _name = 'myndaris.rental.communication'
    _description = "Rental Communication to the Spanish Authority"
    _order = 'due_at desc, id desc'
    _rec_name = 'kind'

    booking_id = fields.Many2one(
        comodel_name='myndaris.rental.booking', string="Rental", required=True, readonly=True,
        index=True, ondelete='cascade')
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    partner_id = fields.Many2one(related='booking_id.partner_id', string="Customer")
    vehicle_id = fields.Many2one(related='booking_id.vehicle_id', string="Vehicle")
    register_missing = fields.Text(related='booking_id.register_missing', string="Missing Data")
    kind = fields.Selection(
        selection=[
            ('booking', "Booking"),
            ('start', "Start of the rental"),
            ('cancellation', "Cancellation"),
        ],
        string="What", required=True, readonly=True)
    event_at = fields.Datetime(string="Date", required=True, readonly=True)
    due_at = fields.Datetime(string="Deadline", compute='_compute_due_at', store=True, index=True)
    done_at = fields.Datetime(string="Communicated on", readonly=True, index=True)
    done_uid = fields.Many2one(
        comodel_name='res.users', string="Marked by", readonly=True, ondelete='set null')
    reference = fields.Char(
        string="Reference", help="Number that the authority gave to the communication, if any.")
    state = fields.Selection(
        selection=[
            ('pending', "To communicate"),
            ('urgent', "Deadline close"),
            ('late', "Overdue"),
            ('done', "Communicated"),
        ],
        string="Status", compute='_compute_state')
    warned_at = fields.Datetime(string="Warned on", readonly=True)
    activity_id = fields.Many2one(comodel_name='mail.activity', readonly=True, ondelete='set null')

    @api.depends('event_at')
    def _compute_due_at(self):
        for line in self:
            line.due_at = line.event_at and line.event_at + timedelta(hours=DEADLINE_HOURS)

    @api.depends('due_at', 'done_at')
    def _compute_state(self):
        now = fields.Datetime.now()
        for line in self:
            notice = timedelta(hours=line.company_id.sudo().myndaris_rental_warning_hours)
            if line.done_at:
                line.state = 'done'
            elif line.due_at and line.due_at < now:
                line.state = 'late'
            else:
                line.state = 'urgent' if line.due_at and line.due_at < now + notice else 'pending'

    def action_mark_done(self):
        """Note that someone has made the communication. The module itself sends nothing."""
        pending = self.filtered(lambda line: not line.done_at)
        pending.write({'done_at': fields.Datetime.now(), 'done_uid': self.env.uid})
        # sudo: the activity may belong to another user.
        pending.sudo().activity_id.unlink()

    def action_undo(self):
        self.write({'done_at': False, 'done_uid': False})

    def action_open_booking(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.rental.booking',
            'res_id': self.booking_id.id,
            'view_mode': 'form',
        }

    def action_export(self):
        """Open the export with the selected lines."""
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_vehicle_rental.rental_register_export_action')
        action['context'] = {'default_booking_ids': self.booking_id.ids}
        return action

    def unlink(self):
        # sudo: the activity may belong to another user.
        self.sudo().activity_id.unlink()
        return super().unlink()

    @api.model
    def _cron_warn_deadlines(self):
        now = fields.Datetime.now()
        lines = self.search([
            ('done_at', '=', False),
            ('warned_at', '=', False),
            ('due_at', '<=', now + timedelta(hours=DEADLINE_HOURS)),
            ('due_at', '>', now - timedelta(days=MAX_WARNING_DELAY_DAYS)),
        ])
        for line in lines.filtered(lambda line: line.state in ('urgent', 'late')):
            line._warn()

    def _warn(self):
        """Create an activity for the person in charge, who also receives the usual email of Odoo."""
        self.ensure_one()
        self.warned_at = fields.Datetime.now()
        user = self._get_responsible()
        if not user:
            return
        booking = self.booking_id.with_context(lang=user.lang or self.env.lang, tz=user.tz)
        _ = booking.env._
        kind = dict(self._fields['kind']._description_selection(booking.env))[self.kind]
        self.activity_id = booking.activity_schedule(
            'mail.mail_activity_data_todo',
            date_deadline=booking._to_local(self.due_at).date(),
            summary=_("%(kind)s: communicate before %(deadline)s", kind=kind,
                      deadline=booking._format_moment(self.due_at)),
            note=_(
                "The 24 hours of Royal Decree 933/2021 are about to end. Send the data to the authority "
                "yourself and then mark it as communicated in the register."),
            user_id=user.id,
        )

    def _get_responsible(self):
        """Return who attends the rental, or else someone else who can see the register."""
        self.ensure_one()
        group = 'myndaris_vehicle_rental.group_identity'
        user = self.booking_id.user_id
        if user and user.active and user.has_group(group):
            return user
        return self.env.ref(group).sudo().all_user_ids.filtered(
            lambda user: user.active and not user.share and self.company_id in user.company_ids
        ).sorted('id')[:1]
