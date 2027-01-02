import logging
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_normalize, format_date, formataddr

from .res_company import MIN_REMINDER_DAYS

_logger = logging.getLogger(__name__)

# The customer has the link and has not answered yet.
WAITING_STATES = ('queued', 'sent', 'opened')
# An email that came back is sometimes read all the same: its link still works.
OPEN_STATES = (*WAITING_STATES, 'bounced')
FINISHED_STATES = ('confirmed', 'done', 'bounced', 'expired', 'failed', 'cancelled')

MAX_REMINDERS = 2
# Emails prepared in each run of the scheduled action. Odoo's own queue sends them.
BATCH_SIZE = 100
# When the mail server fails, the email is tried again by itself up to this number of times.
MAX_ATTEMPTS = 10
RETRY_HOURS = 3

TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{43}')
# The templates only write the real link with this object in the context. It cannot come from outside,
# so nobody gets the link of a customer by writing an email with the same template.
WITH_LINK = object()


def get_responsible_domain(records):
    """Only the users who can open the answers and accept the changes."""
    group = records.env.ref('base.group_partner_manager')
    return [('share', '=', False), ('all_group_ids', 'in', group.ids)]


class DataUpdate(models.Model):
    _name = 'myndaris.data.update'
    _description = "Data Check"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _rec_name = 'partner_id'

    partner_id = fields.Many2one(
        'res.partner', string="Contact", required=True, readonly=True, index=True,
        ondelete='cascade')
    recipient_id = fields.Many2one(
        'res.partner', string="Sent To", readonly=True, ondelete='set null')
    email = fields.Char(string="Email", required=True, readonly=True)
    lang = fields.Char(string="Language", readonly=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, readonly=True, index=True)
    user_id = fields.Many2one(
        'res.users', string="Responsible", domain=get_responsible_domain,
        help="Receives an activity when there are changes to review.")
    campaign_id = fields.Many2one(
        'myndaris.data.update.campaign', string="Campaign", readonly=True, index=True,
        ondelete='set null')
    state = fields.Selection(
        [
            ('queued', "To Send"),
            ('sent', "Sent"),
            ('opened', "Opened"),
            ('review', "To Review"),
            ('confirmed', "Confirmed"),
            ('done', "Reviewed"),
            ('bounced', "Wrong Address"),
            ('expired', "Not Answered"),
            ('failed', "Not Sent"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", required=True, readonly=True, default='queued', index=True)
    is_waiting = fields.Boolean(compute='_compute_is_waiting')

    access_token = fields.Char(copy=False, index=True, groups='base.group_system')
    mail_id = fields.Many2one(
        'mail.mail', copy=False, index='btree_not_null', ondelete='set null',
        groups='base.group_system')
    mail_error = fields.Char(string="Sending Problem", readonly=True)
    mail_attempts = fields.Integer(string="Failed Attempts", readonly=True)
    date_sent = fields.Datetime(string="Sent On", readonly=True)
    date_last_mail = fields.Datetime(string="Last Email", readonly=True)
    date_opened = fields.Datetime(string="Opened On", readonly=True)
    date_answered = fields.Datetime(string="Answered On", readonly=True)
    date_expiry = fields.Date(string="Link Valid Until", readonly=True)
    reminder_count = fields.Integer(string="Reminders Sent", readonly=True)

    answered_by = fields.Char(string="Answered By", readonly=True)
    comment = fields.Text(string="Customer's Comment", readonly=True)
    change_ids = fields.One2many(
        'myndaris.data.update.change', 'update_id', string="Changes", readonly=True)
    change_count = fields.Integer(string="Number of Changes", compute='_compute_change_count')
    pending_count = fields.Integer(string="Changes to Review", compute='_compute_change_count')
    can_accept_all = fields.Boolean(compute='_compute_can_accept_all')

    @api.depends('state')
    def _compute_is_waiting(self):
        for update in self:
            update.is_waiting = update.state in WAITING_STATES

    @api.depends('change_ids.state')
    def _compute_change_count(self):
        for update in self:
            update.change_count = len(update.change_ids)
            update.pending_count = len(
                update.change_ids.filtered(lambda change: change.state == 'pending'))

    @api.depends('change_ids.state', 'change_ids.needs_care')
    def _compute_can_accept_all(self):
        for update in self:
            update.can_accept_all = any(
                change.state == 'pending' and not change.needs_care
                for change in update.change_ids)

    def write(self, vals):
        # The history of the contact shows who answered and when as a proof, so only the module
        # writes it.
        if not self.env.su and any(
            name != 'user_id' and not name.startswith(('message_', 'activity_')) for name in vals
        ):
            raise AccessError(_("Only the person in charge of a data check can be changed by hand."))
        return super().write(vals)

    # === LINK === #

    @api.model
    def _new_token(self):
        return secrets.token_urlsafe(32)

    @api.model
    def _find_by_token(self, token):
        """Return the open data check of the link, or nothing if it cannot be used, whatever the
        reason is.

        :return: sudoed data check
        :rtype: myndaris.data.update
        """
        if not TOKEN_RE.fullmatch(token or ''):
            return self.sudo().browse()
        update_sudo = self.sudo().search([('access_token', '=', token)], limit=1)
        return update_sudo if update_sudo._is_open() else update_sudo.browse()

    def _is_open(self):
        return bool(
            self
            and self.sudo().access_token
            and self.state in OPEN_STATES
            and self.date_expiry >= fields.Date.today()
            and self.partner_id.active
            and self.recipient_id.active
        )

    def _get_link(self):
        """Address of the private page, only for the email that the module sends to the customer. The
        messages that the users write with the same template do not have it."""
        self.ensure_one()
        if self.env.context.get('myndaris_data_link') is not WITH_LINK:
            return '#'
        return f"{self.get_base_url()}/data-update/{self.sudo().access_token}"

    def _get_link_host(self):
        """Name of the website that the link opens, so that the email can say it."""
        return urlsplit(self.get_base_url()).hostname or ''

    def _get_expiry_text(self):
        self.ensure_one()
        return format_date(self.env, self.date_expiry, lang_code=self.lang, date_format='long')

    # === EMAILS === #

    def _can_be_mailed(self):
        """The emails only go to the address that is stored in the contact."""
        self.ensure_one()
        return (
            self._is_open()
            and email_normalize(self.recipient_id.email, strict=False) == self.email)

    def _send_mails(self, reminder=False):
        """Put the emails in Odoo's queue, always to the stored address of the contact."""
        template = self.env.ref(
            'myndaris_data_update.mail_template_reminder' if reminder
            else 'myndaris_data_update.mail_template_ask', raise_if_not_found=False)
        if not template:
            raise UserError(_(
                "The email of the data checks has been deleted. Upgrade the module to create it again."))
        # sudo: the users cannot read the links nor the outgoing emails. The button or the wizard
        # has already checked their rights.
        updates_sudo = self.sudo().filtered(lambda update: update._can_be_mailed())
        if not updates_sudo:
            return updates_sudo
        # As a notification, the message is kept when the email is deleted after sending it. Odoo
        # needs it to recognise the emails that come back.
        mails_sudo = template.sudo().with_context(myndaris_data_link=WITH_LINK).send_mail_batch(
            updates_sudo.ids,
            email_values={
                'auto_delete': True,
                'email_cc': False,
                'is_notification': True,
                'recipient_ids': [],
            },
            email_layout_xmlid='myndaris_data_update.mail_layout').with_env(updates_sudo.env)
        now = fields.Datetime.now()
        for mail_sudo in mails_sudo:
            update_sudo = updates_sudo.browse(mail_sudo.res_id)
            mail_sudo.email_to = formataddr(
                (update_sudo.recipient_id.name or '', update_sudo.email))
            # The link is only for the customer: it must not be in a message that the users read.
            message_sudo = mail_sudo.mail_message_id
            message_sudo.body = Markup(
                str(message_sudo.body or '').replace(update_sudo.access_token, '***'))
            update_sudo.write({
                'mail_id': mail_sudo.id,
                'mail_error': False,
                'date_last_mail': now,
                'mail_attempts': 0,
                'reminder_count': update_sudo.reminder_count + (1 if reminder else 0),
            })
        self._trigger_mail_queue()
        return updates_sudo

    def _retry_mails(self):
        """Put back in the queue the emails that the mail server could not send.

        :return: the sudoed data checks whose email goes out again
        :rtype: myndaris.data.update
        """
        # sudo: the users cannot see the outgoing emails.
        failed_sudo = self.sudo().filtered(lambda update: update.mail_id.state == 'exception')
        ready_sudo = failed_sudo.filtered(lambda update: update._can_be_mailed())
        if ready_sudo:
            ready_sudo.mail_id.mark_outgoing()
            ready_sudo.date_last_mail = fields.Datetime.now()
            self._trigger_mail_queue()
        # Nothing goes to an address that is not the stored one any more.
        left_sudo = failed_sudo - ready_sudo
        left_sudo._cancel_mails()
        left_sudo.filtered(lambda update: update.state == 'queued').action_cancel()
        failed_sudo.mail_error = False
        return ready_sudo

    def _cancel_mails(self):
        """Stop the emails that are still in the queue, because their link does not work any more."""
        self.sudo().mail_id.filtered(lambda mail: mail.state in ('outgoing', 'exception')).cancel()

    @api.model
    def _trigger_mail_queue(self):
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    @api.model
    def _on_mail_processed(self, mails, failure_type, failure_reason):
        """Write down what happened with the emails that Odoo has just tried to send."""
        updates_sudo = self.sudo().search([('mail_id', 'in', mails.ids)])
        if not updates_sudo:
            return
        if not failure_type:
            updates_sudo.write({'mail_error': False, 'mail_attempts': 0})
            updates_sudo.filtered(lambda update: not update.date_sent).date_sent = (
                fields.Datetime.now())
            updates_sudo.filtered(lambda update: update.state == 'queued').state = 'sent'
        elif failure_type in ('mail_email_invalid', 'mail_email_missing'):
            updates_sudo._mark_bounced()
        else:
            for update_sudo in updates_sudo:
                update_sudo.write({
                    'mail_error': update_sudo._get_mail_error(failure_type, failure_reason),
                    'mail_attempts': update_sudo.mail_attempts + 1,
                })

    def _get_mail_error(self, failure_type, failure_reason):
        """Explain the problem with Odoo's own words, and add what the mail server said."""
        MailMail = self.env['mail.mail'].with_context(lang=self._get_staff_lang())
        labels = dict(MailMail._fields['failure_type']._description_selection(MailMail.env))
        reason = ' '.join(str(failure_reason or self.mail_id.failure_reason or '').split())
        return ': '.join(filter(None, (labels.get(failure_type) or failure_type, reason)))[:300]

    def _message_receive_bounce(self, email, partner):
        super()._message_receive_bounce(email, partner)
        self.filtered(
            lambda update: update.email == email_normalize(email, strict=False))._mark_bounced()

    def _mark_bounced(self):
        # sudo: the incoming emails can be processed by any user.
        self.sudo().filtered(lambda update: update.state in ('queued', 'sent')).state = 'bounced'

    def _mark_opened(self):
        """The customer has opened the page. To be called in sudo mode."""
        self.ensure_one()
        if self.state != 'opened':
            now = fields.Datetime.now()
            self.write({
                'state': 'opened',
                'date_opened': self.date_opened or now,
                'date_sent': self.date_sent or now,
            })

    # === ANSWER === #

    def _get_staff_lang(self):
        """Language of the people who read the answers."""
        return self.user_id.lang or self.company_id.partner_id.lang or self.env.lang

    def _register_answer(self, answered_by, changes, comment=''):
        """Keep the answer of the customer and close the link. To be called in sudo mode.

        :param str answered_by: name given by the person who answers
        :param list changes: values of the changes, as returned by `_read_answer`
        :param str comment: free text of the customer
        """
        self.ensure_one()
        update = self.with_context(lang=self._get_staff_lang())
        update.write({
            'state': 'review' if changes or comment else 'confirmed',
            'access_token': False,
            'answered_by': answered_by,
            'comment': comment or False,
            'date_answered': fields.Datetime.now(),
            'date_opened': self.date_opened or fields.Datetime.now(),
            'mail_error': False,
        })
        update._cancel_mails()
        if update.state == 'confirmed':
            update.partner_id._message_log(
                body=update.env._(
                    "%(name)s (%(email)s) confirmed that the contact details are correct.",
                    name=answered_by, email=update.email),
                author_id=update.env.ref('base.partner_root').id)
            update._close()
            return
        lines = update.env['myndaris.data.update.change'].create([
            {**change, 'update_id': update.id, 'sequence': sequence}
            for sequence, change in enumerate(changes, 1)
        ])
        lines.filtered(
            lambda line: line._is_automatic() and not line._is_outdated()
        )._decide(True, automatic=True)
        if update.state == 'review':
            update._notify_responsible()

    def _notify_responsible(self):
        """Create the activity. A problem with it must never make the customer lose the answer."""
        user = self.user_id
        if not user.active or self.company_id not in user.company_ids:
            return
        try:
            with self.env.cr.savepoint():
                self.activity_schedule(
                    'mail.mail_activity_data_todo',
                    summary=self.env._("Review the answer of %s", self.partner_id.display_name),
                    user_id=user.id)
        except Exception:
            _logger.exception("Data check %s: the activity could not be created", self.id)

    def _close_if_reviewed(self, automatic=False):
        """Finish the review when nothing is pending. If the rules did all of it, somebody still has
        to read the comment of the customer."""
        self.ensure_one()
        if self.state == 'review' and not self.pending_count and not (automatic and self.comment):
            self.sudo().state = 'done'
            self._close()

    def _close(self):
        """The details of the contact are as good as on the day of the answer."""
        for update in self:
            checked_on = update.date_answered.date()
            if (update.partner_id.myndaris_data_checked_on or checked_on) <= checked_on:
                update.partner_id.myndaris_data_checked_on = checked_on
            update.activity_feedback(['mail.mail_activity_data_todo'])

    def _log_changes(self, changes, automatic=False):
        """Write in the chatter of the contact what has changed, who answered and who approved."""
        self.ensure_one()
        _ = self.env._
        answer = _(
            "Data check answered by %(name)s (%(email)s) on %(date)s.",
            name=self.answered_by, email=self.email,
            date=format_date(self.env, self.date_answered))
        approval = (
            _("Accepted automatically, as the settings say.") if automatic
            else _("Approved by %s.", self.env.user.name))
        rows = Markup().join(
            Markup("<li>%s: %s</li>") % (change.label, change._get_summary()) for change in changes)
        values = {'author_id': self.env.ref('base.partner_root').id} if automatic else {}
        self.partner_id._message_log(
            body=Markup("<p>%s %s</p><ul>%s</ul>") % (answer, approval, rows), **values)

    # === ACTIONS === #

    def action_accept_all(self):
        """Accept what is not delicate. The rest has to be decided one by one."""
        self.ensure_one()
        pending = self.change_ids.filtered(lambda change: change.state == 'pending')
        simple = pending.filtered(lambda change: not change.needs_care)
        simple._decide(True)
        if simple == pending:
            return True
        return self._notify_user(
            _("Accepted: %(accepted)s. To decide one by one, because they need a closer look: "
              "%(left)s", accepted=len(simple), left=len(pending - simple)), 'warning')

    def action_reject_all(self):
        self.ensure_one()
        self.change_ids._decide(False)
        return True

    def action_mark_reviewed(self):
        """For the answers that only have a comment."""
        for update in self:
            update._close_if_reviewed()
        return True

    def action_remind(self):
        """Send the reminder by hand, without bothering anybody too much."""
        self.check_access('write')
        limit = fields.Datetime.now() - timedelta(days=MIN_REMINDER_DAYS)
        reminded = self.filtered(
            lambda update: update.state in ('sent', 'opened')
            and update.reminder_count < MAX_REMINDERS
            and update.date_last_mail and update.date_last_mail <= limit
        )._send_mails(reminder=True)
        if reminded:
            return self._notify_user(_("Reminders on their way: %s", len(reminded)))
        return self._notify_user(
            _("There is nobody to remind. Each contact receives %(maximum)s reminders at most, and "
              "%(days)s days after the previous email.",
              maximum=MAX_REMINDERS, days=MIN_REMINDER_DAYS), 'warning')

    def action_send_again(self):
        """Try again the emails that the mail server could not send."""
        self.check_access('write')
        failed_sudo = self.sudo().filtered(
            lambda update: update.state in WAITING_STATES and update.mail_error)
        failed_sudo.mail_attempts = 0
        again = failed_sudo._retry_mails()
        if again:
            return self._notify_user(_("Emails on their way again: %s", len(again)))
        return self._notify_user(_("There are no emails to send again."), 'warning')

    def action_cancel(self):
        """Cancel the links: from now on they show the same page as an invalid link."""
        self.check_access('write')
        updates_sudo = self.sudo().filtered(lambda update: update.state in OPEN_STATES)
        updates_sudo._cancel_mails()
        updates_sudo.access_token = False
        # The campaigns still have to count the wrong addresses.
        updates_sudo.filtered(lambda update: update.state != 'bounced').state = 'cancelled'
        return True

    def action_ask_again(self):
        return self.partner_id.action_myndaris_ask_data()

    def action_open_partner(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'res.partner',
            'view_mode': 'form',
            'res_id': self.partner_id.id,
        }

    @api.model
    def _notify_user(self, message, level='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': message,
                'type': level,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @api.ondelete(at_uninstall=False)
    def _unlink_except_review(self):
        if any(update.state == 'review' for update in self):
            raise UserError(_("Review the changes of the customer before deleting the data check."))

    # === SCHEDULED ACTION === #

    @api.model
    def _cron_run(self):
        """Send what is waiting, remind, close the expired links and delete the old data checks."""
        self._delete_old()
        self._close_expired()
        self.search([
            ('state', 'in', WAITING_STATES),
            ('mail_id.state', '=', 'exception'),
            ('mail_attempts', '<', MAX_ATTEMPTS),
            ('date_last_mail', '<=', fields.Datetime.now() - timedelta(hours=RETRY_HOURS)),
        ], order='date_last_mail, id', limit=BATCH_SIZE)._retry_mails()
        waiting = self.search(
            [('state', '=', 'queued'), ('date_last_mail', '=', False)], order='id',
            limit=BATCH_SIZE)
        # Nothing goes to an address that is not the stored one any more.
        (waiting - waiting._send_mails()).action_cancel()
        more = self._send_reminders()
        if more or len(waiting) == BATCH_SIZE:
            self.env.ref('myndaris_data_update.ir_cron_data_update')._trigger()

    @api.model
    def _close_expired(self):
        expired = self.search([
            ('state', 'in', WAITING_STATES), ('date_expiry', '<', fields.Date.today())])
        expired._cancel_mails()
        expired.access_token = False
        # Without an email, nobody has failed to answer.
        sent = expired.filtered('date_sent')
        sent.state = 'expired'
        (expired - sent).state = 'failed'

    @api.model
    def _send_reminders(self):
        """:return: whether there are more reminders to send"""
        more = False
        for company in self.env['res.company'].search([('myndaris_reminders', '!=', '0')]):
            limit = fields.Datetime.now() - timedelta(days=company.myndaris_reminder_days)
            updates = self.search([
                ('company_id', '=', company.id),
                ('state', 'in', ('sent', 'opened')),
                ('reminder_count', '<', int(company.myndaris_reminders)),
                ('date_last_mail', '<=', limit),
                ('date_expiry', '>', fields.Date.today()),
            ], order='date_last_mail, id', limit=BATCH_SIZE)
            reminded = updates._send_mails(reminder=True)
            # Those whose stored address is different now are not reminded: do not try them for ever.
            (updates - reminded).reminder_count = MAX_REMINDERS
            more = more or len(updates) == BATCH_SIZE
        return more

    @api.model
    def _delete_old(self):
        for company in self.env['res.company'].search([('myndaris_data_keep_months', '>', 0)]):
            limit = fields.Datetime.now() - relativedelta(months=company.myndaris_data_keep_months)
            old = [('company_id', '=', company.id), ('create_date', '<', limit)]
            self.search([*old, ('state', 'in', FINISHED_STATES)], limit=1000).unlink()
            self.env['myndaris.data.update.campaign'].search(
                [*old, ('update_ids', '=', False)]).unlink()
