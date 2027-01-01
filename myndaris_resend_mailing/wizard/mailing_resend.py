from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_datetime, formatLang

from ..models.mailing_mailing import RESEND_MODES


class MyndarisMailingResend(models.TransientModel):
    _name = 'myndaris.mailing.resend'
    _description = "Resend a Mailing"

    mailing_id = fields.Many2one('mailing.mailing', "Mailing", required=True, ondelete='cascade')
    mailing_subject = fields.Char("Previous subject", related='mailing_id.subject')
    mode = fields.Selection(RESEND_MODES, "Send it to", default='not_opened', required=True)
    subject = fields.Char(
        "New subject", compute='_compute_subject', store=True, readonly=False, required=True, precompute=True)
    preview = fields.Char(
        "New preview text", compute='_compute_preview', store=True, readonly=False, precompute=True,
        help="The sentence that most inboxes show next to the subject.")
    email_from = fields.Char(
        "Sender", compute='_compute_email_from', store=True, readonly=False, required=True, precompute=True)
    wait_days = fields.Integer(
        "Minimum wait", default=lambda self: self.env['mailing.mailing']._myndaris_resend_setting('wait_days'),
        help="Days since the mailing was last sent, so that people have time to open it.")
    schedule_type = fields.Selection(
        [('now', "As soon as the wait is over"), ('scheduled', "On a date")], "When", default='now', required=True)
    schedule_date = fields.Datetime("Date")

    sent_date = fields.Datetime("Last sent on", compute='_compute_departure')
    earliest_date = fields.Datetime("End of the wait", compute='_compute_departure')
    departure = fields.Datetime(
        "It will be sent on", compute='_compute_departure', help="Empty if it is sent right away.")
    waiting_id = fields.Many2one('mailing.mailing', "Resend that is waiting", compute='_compute_waiting_id')
    waiting_date = fields.Datetime("Date of the resend that is waiting", related='waiting_id.calendar_date')
    recipients = fields.Integer("Recipients of the new mailing", compute='_compute_summary')
    summary = fields.Html("Who will receive it", compute='_compute_summary', sanitize=False)
    has_links = fields.Boolean("The mailing has links", compute='_compute_has_links')

    @api.constrains('wait_days')
    def _check_wait_days(self):
        if any(wizard.wait_days < 0 for wizard in self):
            raise ValidationError(_("The minimum wait cannot be negative."))

    @api.depends('mailing_id')
    def _compute_subject(self):
        for wizard in self:
            wizard.subject = wizard.mailing_id.subject

    @api.depends('mailing_id')
    def _compute_preview(self):
        for wizard in self:
            wizard.preview = wizard.mailing_id.preview

    @api.depends('mailing_id')
    def _compute_email_from(self):
        for wizard in self:
            wizard.email_from = wizard.mailing_id.email_from

    @api.depends('mailing_id', 'wait_days', 'schedule_type', 'schedule_date')
    def _compute_departure(self):
        now = fields.Datetime.now()
        for wizard in self:
            # a resend that did not reach anybody does not count
            sent = wizard.mailing_id._myndaris_resend_get_family().filtered(
                lambda mailing: mailing.sent_date and (mailing.sent or not mailing.myndaris_resend_mode))
            wizard.sent_date = max(sent.mapped('sent_date'), default=now)
            wizard.earliest_date = wizard.sent_date + timedelta(days=max(wizard.wait_days, 0))
            if wizard.schedule_type == 'scheduled':
                wizard.departure = wizard.schedule_date
            else:
                wizard.departure = wizard.earliest_date > now and wizard.earliest_date

    @api.depends('mailing_id')
    def _compute_waiting_id(self):
        for wizard in self:
            wizard.waiting_id = wizard.mailing_id._myndaris_resend_get_waiting()

    @api.depends('mailing_id', 'mode')
    def _compute_summary(self):
        for wizard in self:
            if not wizard.mailing_id or not wizard.mode:
                wizard.recipients = wizard.summary = False
                continue
            summary = wizard.mailing_id._myndaris_resend_summary(wizard.mode)
            wizard.recipients = summary['selected']
            wizard.summary = self.env['ir.qweb']._render('myndaris_resend_mailing.resend_summary', {
                'summary': summary,
                'number': lambda value: formatLang(self.env, value, digits=0),
            })

    @api.depends('mailing_id')
    def _compute_has_links(self):
        for wizard in self:
            wizard.has_links = bool(wizard.mailing_id.link_trackers_count)

    def action_send(self):
        """Put the resend in the queue, now or for its date."""
        self.ensure_one()
        earliest_date = max(self.earliest_date, fields.Datetime.now())
        if self.schedule_type == 'scheduled' and (not self.schedule_date or self.schedule_date < earliest_date):
            raise UserError(_(
                "Choose a date from %s on, or shorten the minimum wait.", format_datetime(self.env, earliest_date)))
        # those who open it from now on may click or not, so a later resend can find someone even if today there is nobody
        if not self.recipients and not (self.departure and self.mode == 'opened_not_clicked'):
            raise UserError(_("There is nobody to resend the mailing to."))
        resend = self._create_resend()
        resend.action_put_in_queue()
        return self._open_resend(resend)

    def action_prepare(self):
        """Leave the resend as a draft, to change its design or its recipients."""
        self.ensure_one()
        return self._open_resend(self._create_resend())

    def _create_resend(self):
        return self.mailing_id._myndaris_resend_create(
            self.mode, self.subject, preview=self.preview, departure=self.departure, email_from=self.email_from)

    def _open_resend(self, resend):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mailing.mailing',
            'view_mode': 'form',
            'res_id': resend.id,
        }
