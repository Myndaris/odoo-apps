import logging
from datetime import timedelta

from psycopg2 import OperationalError

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command, Domain
from odoo.tools import SQL, format_datetime, formatLang

_logger = logging.getLogger(__name__)

RESEND_MODES = [
    ('not_opened', "Those who did not open it"),
    ('opened_not_clicked', "Those who opened it but did not click"),
    ('not_clicked', "Those who did not click, whether they opened it or not"),
]


class MailingMailing(models.Model):
    _inherit = 'mailing.mailing'

    # A resend. Its copies are for the same people: a copy for the whole list would reach those who opened it.
    myndaris_resend_mode = fields.Selection(RESEND_MODES, "Resend only to", readonly=True)
    myndaris_resend_source_id = fields.Many2one(
        'mailing.mailing', "Resend of", readonly=True, index='btree_not_null', ondelete='set null')
    myndaris_resend_ids = fields.One2many('mailing.mailing', 'myndaris_resend_source_id', "Resends")

    # automatic resend
    myndaris_resend_auto = fields.Boolean(
        "Resend it automatically",
        help="When the mailing has been sent, its resend is scheduled. You can see it, change it or cancel it until it "
             "goes out.")
    myndaris_resend_auto_days = fields.Integer(
        "Days until the automatic resend", default=lambda self: self._myndaris_resend_setting('wait_days'))
    myndaris_resend_auto_mode = fields.Selection(
        RESEND_MODES, "Automatic resend only to", default='not_opened', required=True)
    myndaris_resend_auto_subject = fields.Char("Subject of the automatic resend")
    myndaris_resend_auto_preview = fields.Char("Preview text of the automatic resend")
    myndaris_resend_auto_done = fields.Boolean("Automatic resend prepared", readonly=True, copy=False)

    # what the form shows
    myndaris_resend_recipients = fields.Integer(
        "Recipients of the resend", compute='_compute_myndaris_resend_recipients')
    myndaris_resend_family_ids = fields.Many2many(
        'mailing.mailing', string="Mailing and resends", compute='_compute_myndaris_resend_family')
    myndaris_resend_total = fields.Integer("Number of resends", compute='_compute_myndaris_resend_family')
    myndaris_resend_results = fields.Html(
        "Results of the mailing and its resends", compute='_compute_myndaris_resend_results', sanitize=False)

    @api.constrains('myndaris_resend_auto', 'myndaris_resend_auto_days')
    def _check_myndaris_resend_auto_days(self):
        if any(mailing.myndaris_resend_auto and mailing.myndaris_resend_auto_days < 1 for mailing in self):
            raise ValidationError(_("The automatic resend needs at least 1 day, so that people have time to open the mailing."))

    @api.depends('state', 'myndaris_resend_mode', 'myndaris_resend_source_id', 'mailing_model_id', 'mailing_domain',
                 'contact_list_ids')
    def _compute_myndaris_resend_recipients(self):
        for mailing in self:
            is_waiting = mailing.myndaris_resend_mode and mailing.state in ('draft', 'in_queue')
            mailing.myndaris_resend_recipients = is_waiting and mailing._myndaris_resend_count_recipients()

    @api.depends('myndaris_resend_source_id', 'myndaris_resend_ids')
    def _compute_myndaris_resend_family(self):
        for mailing in self:
            family = mailing._myndaris_resend_get_family()
            mailing.myndaris_resend_family_ids = family
            mailing.myndaris_resend_total = max(len(family) - 1, 0)

    @api.depends('state', 'myndaris_resend_source_id', 'myndaris_resend_ids')
    def _compute_myndaris_resend_results(self):
        for mailing in self:
            mailing.myndaris_resend_results = mailing._myndaris_resend_render_results()

    # ------------------------------------------------------------
    # Who receives a resend
    # ------------------------------------------------------------

    @api.model
    def _myndaris_resend_setting(self, name):
        default = {'wait_days': 3, 'max_resends': 1}[name]
        value = self.env['ir.config_parameter'].sudo().get_param(f'myndaris_resend_mailing.{name}', default)
        return max(int(value), 1)

    def _myndaris_resend_get_family(self):
        """The first mailing and all its resends, in order."""
        source = (self.myndaris_resend_source_id or self)._origin
        return source + self.with_context(active_test=False).search(
            [('myndaris_resend_source_id', 'in', source.ids)], order='id')

    def _myndaris_resend_get_waiting(self):
        """Another resend of the same mailing that is in the queue or being sent."""
        return (self._myndaris_resend_get_family() - self._origin).filtered(
            lambda mailing: mailing.myndaris_resend_mode and mailing.state in ('in_queue', 'sending'))[:1]

    def _myndaris_resend_people_sql(self):
        """Query with the people who received the first mailing, one row per address: the records it was sent to and
        what that person has done with any of the mailings. An address can belong to several records, and whoever opens
        the email of one of them has opened the mailing. If the address of a record has changed since then, it is still
        the same person."""
        self.ensure_one()
        family = self._myndaris_resend_get_family()
        self.env['mailing.trace'].flush_model()
        return SQL(
            """
            SELECT history.address,
                   ARRAY_AGG(history.res_id) FILTER (WHERE history.is_first AND history.received) AS res_ids,
                   BOOL_OR(history.opened) AS opened,
                   BOOL_OR(history.opened AND history.is_first) AS first_opened,
                   BOOL_OR(history.clicked) AS clicked,
                   BOOL_OR(history.clicked AND history.is_first) AS first_clicked,
                   BOOL_OR(history.replied) AS replied,
                   BOOL_OR(history.replied AND history.is_first) AS first_replied,
                   BOOL_OR(history.bounced) AS bounced,
                   COUNT(DISTINCT history.mailing_id) FILTER (WHERE history.sent AND NOT history.is_first) AS resends
              FROM (
                    SELECT FIRST_VALUE(COALESCE(
                               NULLIF(LOWER(TRIM(COALESCE(SUBSTRING(trace.email FROM '<([^<>]+)>'), trace.email))), ''),
                               trace.res_id::text)
                           ) OVER (PARTITION BY trace.res_id
                                       ORDER BY trace.mass_mailing_id = %(source_id)s DESC, trace.id) AS address,
                           trace.res_id,
                           trace.mass_mailing_id AS mailing_id,
                           trace.mass_mailing_id = %(source_id)s AS is_first,
                           trace.trace_status IN ('sent', 'open', 'reply') AS received,
                           trace.trace_status NOT IN ('cancel', 'error', 'bounce') AS sent,
                           trace.trace_status IN ('open', 'reply') OR trace.links_click_datetime IS NOT NULL AS opened,
                           trace.links_click_datetime IS NOT NULL AS clicked,
                           trace.trace_status = 'reply' AS replied,
                           trace.trace_status = 'bounce' AS bounced
                      FROM mailing_trace trace
                     WHERE trace.mass_mailing_id IN %(family_ids)s
                       AND trace.model = %(model)s
                       AND trace.trace_type = 'mail'
                       AND trace.is_test_trace IS NOT TRUE
                   ) AS history
          GROUP BY history.address
            HAVING BOOL_OR(history.is_first AND history.received)
            """,
            source_id=family[:1].id or 0, family_ids=tuple(family.ids) or (0,), model=self.mailing_model_real or '')

    def _myndaris_resend_refused_sql(self):
        """Query with the addresses in the blacklist and those that have unsubscribed from the lists of the mailing. As
        in Odoo, whoever is still subscribed to one of the lists has not unsubscribed."""
        self.env['mail.blacklist'].flush_model(['active', 'email'])
        self.env['mailing.contact'].flush_model(['email_normalized'])
        self.env['mailing.subscription'].flush_model(['contact_id', 'list_id', 'opt_out'])
        return SQL(
            """
            SELECT blacklist.email AS address
              FROM mail_blacklist blacklist
             WHERE blacklist.active
             UNION
            SELECT contact.email_normalized
              FROM mailing_subscription subscription
              JOIN mailing_contact contact ON contact.id = subscription.contact_id
             WHERE subscription.list_id IN %s
          GROUP BY contact.email_normalized
            HAVING BOOL_AND(subscription.opt_out IS TRUE)
            """, tuple(self.contact_list_ids.ids) or (0,))

    def _myndaris_resend_status_sql(self, mode):
        """Query with the people who received the first mailing and the reason why each one is left out of a resend, or
        'selected'."""
        reasons = {
            'not_opened': [SQL("WHEN people.opened THEN 'opened'")],
            'opened_not_clicked': [
                SQL("WHEN NOT people.opened THEN 'not_opened'"), SQL("WHEN people.clicked THEN 'clicked'")],
            'not_clicked': [SQL("WHEN people.clicked THEN 'clicked'")],
        }[mode]
        return SQL(
            """
            SELECT people.res_ids,
                   CASE %(reasons)s
                        WHEN people.replied THEN 'replied'
                        WHEN people.bounced OR refused.address IS NOT NULL THEN 'refused'
                        WHEN people.resends >= %(maximum)s THEN 'limit'
                        ELSE 'selected' END AS reason
              FROM (%(people)s) AS people
         LEFT JOIN (%(refused)s) AS refused ON refused.address = people.address
            """,
            reasons=SQL(" ").join(reasons), maximum=self._myndaris_resend_setting('max_resends'),
            people=self._myndaris_resend_people_sql(), refused=self._myndaris_resend_refused_sql())

    def _get_recipients_domain(self):
        """The people of a resend are looked up every time, so that whoever has opened the mailing just before it is
        sent does not receive it again. The filter and the lists of the mailing still apply."""
        domain = super()._get_recipients_domain()
        mode = self.env.context.get('myndaris_resend_mode')
        if not mode and self.myndaris_resend_mode:
            if not self.myndaris_resend_source_id:
                return Domain.FALSE
            mode = self.myndaris_resend_mode
        if mode:
            domain &= Domain('id', 'in', SQL(
                "SELECT UNNEST(people.res_ids) FROM (%s) AS people WHERE people.reason = 'selected'",
                self._myndaris_resend_status_sql(mode)))
        return domain

    def _myndaris_resend_count_recipients(self):
        # With the rights of the user, like Odoo: the filter of a mailing can ask about any field of any model, and a
        # count as superuser would answer about those that the user cannot read.
        return self.env[self.mailing_model_real].search_count(self._get_recipients_domain())

    def _myndaris_resend_summary(self, mode):
        """How many recipients of the first mailing would receive a resend, and why the others would not."""
        self.ensure_one()
        summary = {reason: int(count) for reason, count in self.env.execute_query(SQL(
            "SELECT people.reason, SUM(CARDINALITY(people.res_ids)) FROM (%s) AS people GROUP BY people.reason",
            self._myndaris_resend_status_sql(mode)))}
        received, selected = sum(summary.values()), summary.get('selected', 0)
        recipients = self.with_context(myndaris_resend_mode=mode)._myndaris_resend_count_recipients()
        return {**summary, 'received': received, 'selected': recipients, 'changed': selected - recipients}

    def _myndaris_resend_render_results(self):
        """Results of the first mailing and its resends together: each person counts once."""
        self.ensure_one()
        if not self.myndaris_resend_total:
            return False
        [(received, *counts)] = self.env.execute_query(SQL(
            """
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE people.opened), COUNT(*) FILTER (WHERE people.first_opened),
                   COUNT(*) FILTER (WHERE people.clicked), COUNT(*) FILTER (WHERE people.first_clicked),
                   COUNT(*) FILTER (WHERE people.replied), COUNT(*) FILTER (WHERE people.first_replied)
              FROM (%s) AS people
            """, self._myndaris_resend_people_sql()))
        if not received:
            return False

        def number(value, digits=0):
            return formatLang(self.env, value, digits=digits)

        rows = []
        for name, total, first in zip(('opened', 'clicked', 'replied'), counts[::2], counts[1::2]):
            rows.append({
                'name': name,
                'total': number(total),
                'total_ratio': number(100 * total / received, 1),
                'first': number(first),
                'first_ratio': number(100 * first / received, 1),
                'first_width': round(100 * first / received, 2),
                'extra': number(total - first),
                'extra_width': round(100 * (total - first) / received, 2),
            })
        return self.env['ir.qweb']._render(
            'myndaris_resend_mailing.resend_results', {'received': number(received), 'rows': rows})

    # ------------------------------------------------------------
    # Resend
    # ------------------------------------------------------------

    def _myndaris_resend_check(self):
        self.ensure_one()
        if self.mailing_type != 'mail' or self.state != 'done':
            raise UserError(_("Only an email mailing that has already been sent can be resent."))

    def _myndaris_resend_lock(self):
        """If two people resend a mailing at once, Odoo starts again the second one when the first one has finished, so
        that it sees what has been done. A lock without writing would not do it."""
        self.env.cr.execute(SQL("UPDATE mailing_mailing SET write_date = write_date WHERE id IN %s", tuple(self.ids)))

    def _myndaris_resend_create(self, mode, subject, preview=False, departure=False, **values):
        """Copy the mailing for the people of a mode. The resend of a resend belongs to the first mailing too."""
        self._myndaris_resend_check()
        source = self.myndaris_resend_source_id or self
        source._myndaris_resend_lock()
        resend = self.copy({
            'name': _("%s (resend)", source.name),
            'subject': subject,
            'preview': preview,
            # a mailing deletes its own files when it is deleted
            'attachment_ids': [Command.set([
                attachment.copy({'name': attachment.name}).id for attachment in self.attachment_ids])],
            'ab_testing_enabled': False,
            'schedule_type': 'scheduled' if departure else 'now',
            'schedule_date': departure,
            'myndaris_resend_mode': mode,
            'myndaris_resend_source_id': source.id,
            'myndaris_resend_auto': False,
            **values,
        })
        source._message_log(body=_("Resend prepared: %s", resend._get_html_link()))
        return resend

    def action_put_in_queue(self):
        """Only one resend of a mailing can be waiting: its people depend on what they have received before, and the
        minimum wait counts from the last one."""
        for resend in self.filtered(lambda mailing: mailing.state == 'draft' and mailing.myndaris_resend_source_id):
            resend.myndaris_resend_source_id._myndaris_resend_lock()
            waiting = resend._myndaris_resend_get_waiting()
            if waiting:
                raise UserError(_(
                    "Another resend of this mailing is already waiting to be sent: \"%(subject)s\", on %(date)s. Cancel "
                    "it first, or keep this one as a draft until the other one has gone out.",
                    subject=waiting.subject, date=format_datetime(self.env, waiting.calendar_date)))
        return super().action_put_in_queue()

    def _process_mass_mailing_queue(self):
        result = super()._process_mass_mailing_queue()
        self._myndaris_resend_plan()
        return result

    @api.model
    def _myndaris_resend_plan(self):
        """Schedule the resend of the mailings that have just been sent and ask for it."""
        for mailing in self.search([
            ('state', '=', 'done'),
            ('mailing_type', '=', 'mail'),
            ('myndaris_resend_auto', '=', True),
            ('myndaris_resend_auto_done', '=', False),
            ('myndaris_resend_mode', '=', False),
        ]):
            user = mailing.user_id or self.env.user
            mailing.with_context(**self.env['res.users'].with_user(user).context_get())._myndaris_resend_prepare_auto()

    def _myndaris_resend_prepare_auto(self):
        """Done only once. If something fails, whoever is responsible for the mailing is told and can finish it by hand,
        and the other mailings go on."""
        self.ensure_one()
        now = fields.Datetime.now()
        departure = (self.sent_date or now) + timedelta(days=self.myndaris_resend_auto_days)
        self.myndaris_resend_auto_done = True
        resend = self.browse()
        try:
            with self.env.cr.savepoint():
                resend = self._myndaris_resend_create(
                    self.myndaris_resend_auto_mode,
                    self.myndaris_resend_auto_subject or self.subject,
                    preview=self.myndaris_resend_auto_preview,
                    departure=departure > now and departure,
                )
            with self.env.cr.savepoint():
                resend.action_put_in_queue()
        except OperationalError:
            raise  # someone was changing the same data: nothing is saved and the queue does it in its next run
        except Exception as error:
            _logger.warning("The automatic resend of the mailing %s could not be scheduled", self.id, exc_info=True)
            reason = str(error) if isinstance(error, UserError) else _("unexpected error, see the log of the server.")
            if resend.exists():
                body = _("The automatic resend could not be scheduled and has been left as a draft: %(resend)s. "
                         "Reason: %(reason)s", resend=resend._get_html_link(), reason=reason)
            else:
                body = _("The automatic resend could not be prepared. You can do it with the button \"Resend to "
                         "non-openers\". Reason: %s", reason)
            self.message_post(body=body, partner_ids=self.user_id.partner_id.ids)

    def _myndaris_resend_fix_recipients(self):
        """Turn resends into normal drafts, with the people who would receive them now written in their filter."""
        for mailing in self:
            res_ids = mailing._get_remaining_recipients()
            mailing.write({
                'state': 'draft',
                'schedule_type': 'now',
                'schedule_date': False,
                'mailing_model_id': self.env['ir.model']._get_id(mailing.mailing_model_real),
                'mailing_filter_id': False,
            })
            self.env.flush_all()
            mailing.mailing_domain = repr([('id', 'in', res_ids)])
        self.env.flush_all()

    # ------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------

    def action_myndaris_resend(self):
        self._myndaris_resend_check()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Resend the Mailing"),
            'res_model': 'myndaris.mailing.resend',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_mailing_id': self.id},
        }

    def action_myndaris_resend_people(self):
        """Show who would receive the resend at this moment."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Recipients: %s", self.subject),
            'res_model': self.mailing_model_real,
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.env[self.mailing_model_real].search(self._get_recipients_domain()).ids)],
            'context': {'create': False},
        }

    def action_myndaris_resend_family(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Mailing and Resends"),
            'res_model': 'mailing.mailing',
            'view_mode': 'list,kanban,form,calendar',
            'domain': [('id', 'in', self._myndaris_resend_get_family().ids)],
            'context': {'create': False, 'active_test': False},
        }

    def action_myndaris_resend_detach(self):
        """Turn a resend that has not been sent into a normal mailing, for all the people of its lists or filter."""
        if any(mailing.state != 'draft' for mailing in self):
            raise UserError(_("Only a draft can be turned into a normal mailing."))
        self.write({'myndaris_resend_mode': False, 'myndaris_resend_source_id': False})
