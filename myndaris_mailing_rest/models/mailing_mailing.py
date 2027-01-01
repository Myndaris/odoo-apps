from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.osv import expression
from odoo.tools import SQL, format_date, formatLang


class MailingMailing(models.Model):
    _inherit = 'mailing.mailing'

    myndaris_rest_mode = fields.Selection([
        ('general', "Normal: leave out the people who are resting"),
        ('custom', "Another limit for this mailing"),
        ('off', "Important: send it to everyone"),
    ], string="Rest period", default='general', required=True)
    myndaris_rest_max = fields.Integer(
        "Emails per person", default=lambda self: self.env.company.myndaris_rest_max)
    myndaris_rest_days = fields.Integer(
        "Days of the limit", default=lambda self: self.env.company.myndaris_rest_days)
    myndaris_rest_later = fields.Boolean(
        "Send it later to those who rest", default=lambda self: self.env.company.myndaris_rest_later,
        help="When the mailing has been sent, a copy is scheduled only for the people who were left out. It goes out "
             "when the last one of them has rested.")
    myndaris_rest_counts = fields.Boolean(
        "Count it for later mailings", default=True,
        help="Uncheck it if receiving this mailing must not stop a person from receiving the next ones.")
    myndaris_rest_company_id = fields.Many2one(
        'res.company', string="Company of the mailing", compute='_compute_myndaris_rest_company_id',
        store=True, readonly=False, precompute=True,
        help="Its limit applies to this mailing. Each company can count only its own mailings or those of all of them.")

    # later mailing for the people who were left out; its copies are for the same people
    myndaris_rest_followup = fields.Boolean("Only for people who were resting", readonly=True)
    myndaris_rest_source_id = fields.Many2one(
        'mailing.mailing', string="Left out of", readonly=True, index='btree_not_null')
    myndaris_rest_followup_ids = fields.One2many(
        'mailing.mailing', 'myndaris_rest_source_id', string="Mailings for those who rested")

    # what the form shows
    myndaris_rest_rule = fields.Char("Current limit", compute='_compute_myndaris_rest_rule')
    myndaris_rest_count = fields.Integer("People resting", compute='_compute_myndaris_rest_count')
    myndaris_rest_message = fields.Char("Rest period notice", compute='_compute_myndaris_rest_count')

    @api.constrains('myndaris_rest_mode', 'myndaris_rest_max', 'myndaris_rest_days')
    def _check_myndaris_rest_limit(self):
        for mailing in self.filtered(lambda mailing: mailing.myndaris_rest_mode == 'custom'):
            self.env['res.company']._myndaris_rest_validate(mailing.myndaris_rest_max, mailing.myndaris_rest_days)

    @api.constrains('ab_testing_enabled', 'myndaris_rest_followup')
    def _check_myndaris_rest_followup(self):
        if any(mailing.ab_testing_enabled and mailing.myndaris_rest_followup for mailing in self):
            raise ValidationError(_("A mailing for the people who were resting cannot be an A/B test."))

    @api.depends('user_id')
    def _compute_myndaris_rest_company_id(self):
        for mailing in self.filtered(lambda mailing: not mailing.myndaris_rest_company_id):
            user = mailing.user_id
            mailing.myndaris_rest_company_id = (
                user.company_id if user and user != self.env.user else self.env.company)

    @api.depends('mailing_type', 'myndaris_rest_mode', 'myndaris_rest_max', 'myndaris_rest_days',
                 'myndaris_rest_company_id')
    def _compute_myndaris_rest_rule(self):
        for mailing in self:
            limit = mailing._myndaris_rest_limit()
            if not limit:
                mailing.myndaris_rest_rule = _("No limit")
                continue
            maximum, days = limit
            if days == 1:
                rule = _("1 email a day") if maximum == 1 else _("%(max)s emails a day", max=maximum)
            elif maximum == 1:
                rule = _("1 email every %(days)s days", days=days)
            else:
                rule = _("%(max)s emails every %(days)s days", max=maximum, days=days)
            mailing.myndaris_rest_rule = rule

    @api.depends('state', 'mailing_type', 'mailing_model_id', 'mailing_domain', 'contact_list_ids',
                 'schedule_type', 'schedule_date', 'myndaris_rest_rule', 'myndaris_rest_later',
                 'ab_testing_enabled', 'campaign_id', 'user_id')
    def _compute_myndaris_rest_count(self):
        for mailing in self:
            mailing.myndaris_rest_count = 0
            mailing.myndaris_rest_message = False
            if mailing.mailing_type != 'mail':
                continue
            if mailing.state in ('sending', 'done'):
                count = len(mailing._myndaris_rest_left_out_ids())
                mailing.myndaris_rest_count = count
                if count == 1:
                    mailing.myndaris_rest_message = _("1 person was left out of this mailing because of the rest period.")
                elif count:
                    mailing.myndaris_rest_message = _(
                        "%(count)s people were left out of this mailing because of the rest period.",
                        count=formatLang(self.env, count, digits=0))
                continue
            people = mailing._myndaris_rest_people_sql()
            if not people:
                continue
            [(count, free_date)] = self.env.execute_query(
                SQL("SELECT COUNT(*), MAX(people.free_date) FROM (%s) AS people", people))
            mailing.myndaris_rest_count = count
            mailing.myndaris_rest_message = mailing._myndaris_rest_notice(count, free_date)

    def _myndaris_rest_notice(self, count, free_date):
        self.ensure_one()
        if not count:
            return _("None of the recipients is resting.")
        total = self.env[self.mailing_model_real].search_count(self._myndaris_rest_recipients_domain())
        values = {
            'count': formatLang(self.env, count, digits=0),
            'total': formatLang(self.env, total, digits=0),
            'rule': self.myndaris_rest_rule,
            'date': format_date(self.env, free_date),
        }
        if self.ab_testing_enabled and not self.ab_testing_is_winner_mailing:
            if count == 1:
                return _("1 of the %(total)s recipients is resting (limit: %(rule)s). This test version will only be "
                         "sent to some of the others.", **values)
            return _("%(count)s of the %(total)s recipients are resting (limit: %(rule)s). This test version will only "
                     "be sent to some of the others.", **values)
        if self.myndaris_rest_later:
            if count == 1:
                return _("1 of the %(total)s recipients is resting (limit: %(rule)s) and will receive this mailing "
                         "later, on %(date)s.", **values)
            return _("%(count)s of the %(total)s recipients are resting (limit: %(rule)s) and will receive this "
                     "mailing later, on %(date)s.", **values)
        if count == 1:
            return _("1 of the %(total)s recipients is resting (limit: %(rule)s) and will be left out of this "
                     "mailing.", **values)
        return _("%(count)s of the %(total)s recipients are resting (limit: %(rule)s) and will be left out of this "
                 "mailing.", **values)

    # ------------------------------------------------------------
    # Who is resting
    # ------------------------------------------------------------

    def _myndaris_rest_limit(self):
        """Emails and days that apply to the mailing, or None if it has to reach everyone."""
        self.ensure_one()
        if self.mailing_type != 'mail' or self.myndaris_rest_mode == 'off':
            return None
        # the emails of an automated campaign (Odoo Enterprise) follow the steps of that campaign
        if 'use_in_marketing_automation' in self._fields and self.use_in_marketing_automation:
            return None
        if self.myndaris_rest_mode == 'custom':
            return max(self.myndaris_rest_max, 1), max(self.myndaris_rest_days, 1)
        company = (self.myndaris_rest_company_id or self.env.company).sudo()
        return (company.myndaris_rest_max, company.myndaris_rest_days) if company.myndaris_rest_active else None

    def _myndaris_rest_timezone(self):
        """Time zone of the days of the limit: the one of the responsible user or else of the company."""
        company = self.myndaris_rest_company_id or self.env.company
        return pytz.timezone(self.user_id.sudo().tz or company.sudo().partner_id.tz or 'UTC')

    def _myndaris_rest_to_local(self, moment):
        return pytz.utc.localize(moment).astimezone(self._myndaris_rest_timezone())

    def _myndaris_rest_to_utc(self, day, hour=time.min):
        moment = self._myndaris_rest_timezone().localize(datetime.combine(day, hour))
        return moment.astimezone(pytz.utc).replace(tzinfo=None)

    def _myndaris_rest_same_message(self):
        """Mailings that do not count for this one because they are the same message: itself and, if it is a resend of the
        module Resend to Non-Openers, the first mailing and its other resends. Otherwise a resend would reach nobody."""
        mailings = self._origin
        if 'myndaris_resend_source_id' in self._fields:
            mailings |= self._myndaris_resend_get_family()
        return mailings

    def _myndaris_rest_history_sql(self, moment=None, addresses=None):
        """Query with the addresses that have already reached the limit of the mailing: what they have received and
        the day when they can be written to again.

        The days are calendar days: with a limit of 7, whoever received an email on a Monday is free again on the next
        Monday, at any hour. Otherwise a weekly mailing would find everyone resting.

        Only real mailings count: emails that were delivered and those that are leaving right now. Tests, bounces,
        cancelled emails, text messages and the same message do not count. The people in a list that ignores the rest
        period are not in the result."""
        self.ensure_one()
        maximum, days = self._myndaris_rest_limit()
        now = fields.Datetime.now()
        today = self._myndaris_rest_to_local(max(moment or now, now)).date()
        # the days of the limit, up to the one of the mailing; an email of the first one allows another on the next day
        day_starts = [self._myndaris_rest_to_utc(today - timedelta(days=days - 1 - day)) for day in range(days)]
        company = (self.myndaris_rest_company_id or self.env.company).sudo()
        address = self.env['mailing.trace']._myndaris_rest_address_sql(SQL("trace.email"))

        conditions = [
            SQL("trace.trace_type = 'mail'"),
            SQL("trace.mass_mailing_id NOT IN %s", tuple(self._myndaris_rest_same_message().ids) or (0,)),
            SQL("mailing.myndaris_rest_counts IS NOT FALSE"),
        ]
        if not company.myndaris_rest_all_companies:
            conditions.append(SQL("mailing.myndaris_rest_company_id = %s", company.id))
        if addresses is not None:
            conditions.append(SQL("%s = ANY(%s)", address, list(addresses)))
        exempt_lists = self.contact_list_ids.filtered('myndaris_rest_exempt')
        if self.mailing_on_mailing_list and exempt_lists:
            self.env['mailing.contact'].flush_model(['email_normalized'])
            self.env['mailing.subscription'].flush_model(['contact_id', 'list_id', 'opt_out'])
            conditions.append(SQL(
                """
                NOT EXISTS (
                    SELECT 1
                      FROM mailing_subscription sub
                      JOIN mailing_contact contact ON contact.id = sub.contact_id
                     WHERE sub.list_id IN %s AND sub.opt_out IS NOT TRUE AND contact.email_normalized = %s)
                """, tuple(exempt_lists.ids), address))

        self.env['mailing.mailing'].flush_model(['myndaris_rest_counts', 'myndaris_rest_company_id'])
        self.env['mailing.trace'].flush_model()
        self.env['mail.mail'].flush_model(['state'])
        return SQL(
            """
            SELECT history.address,
                   COUNT(*) AS received,
                   MAX(history.sent_on) AS last_date,
                   (ARRAY_AGG(history.mailing_id ORDER BY history.sent_on DESC))[1] AS last_mailing_id,
                   %(today)s + width_bucket(
                       (ARRAY_AGG(history.sent_on ORDER BY history.sent_on DESC))[%(maximum)s], %(day_starts)s) AS free_date
              FROM (
                    SELECT %(address)s AS address, trace.sent_datetime AS sent_on, trace.mass_mailing_id AS mailing_id
                      FROM mailing_trace trace
                      JOIN mailing_mailing mailing ON mailing.id = trace.mass_mailing_id
                     WHERE trace.sent_datetime >= %(since)s
                       AND trace.trace_status IN ('sent', 'open', 'reply')
                       AND %(conditions)s
                 UNION ALL
                    SELECT %(address)s, %(now)s, trace.mass_mailing_id
                      FROM mail_mail mail
                      JOIN mailing_trace trace ON trace.mail_mail_id = mail.id
                      JOIN mailing_mailing mailing ON mailing.id = trace.mass_mailing_id
                     WHERE mail.state = 'outgoing'
                       AND trace.trace_status = 'outgoing'
                       AND %(now)s >= %(since)s
                       AND %(conditions)s
                   ) AS history
          GROUP BY history.address
            HAVING COUNT(*) >= %(maximum)s
            """,
            address=address, maximum=maximum, today=today, day_starts=day_starts, since=day_starts[0], now=now,
            conditions=SQL(" AND ").join(conditions),
        )

    def _myndaris_rest_check(self, addresses):
        """Return {address: (emails received, last date)} for those addresses that are resting."""
        if not addresses:
            return {}
        history = self._myndaris_rest_history_sql(addresses=addresses)
        return {
            address: (received, last_date)
            for address, received, last_date in self.env.execute_query(
                SQL("SELECT history.address, history.received, history.last_date FROM (%s) AS history", history))
        }

    def _myndaris_rest_reached_sql(self):
        """Query with the addresses that the mailing or, in an A/B test, its campaign has already dealt with. Another
        recipient with the same address is a duplicate for Odoo, not someone who rests."""
        if self.ab_testing_enabled:
            scope = SQL("trace.campaign_id = %s", self.campaign_id.id or 0)
        else:
            scope = SQL("trace.mass_mailing_id = %s", self._origin.id or 0)
        self.env['mailing.trace'].flush_model()
        return SQL(
            "SELECT %s AS address FROM mailing_trace trace"
            " WHERE trace.trace_type = 'mail' AND trace.failure_type IS DISTINCT FROM 'myndaris_rest' AND %s",
            self.env['mailing.trace']._myndaris_rest_address_sql(SQL("trace.email")), scope)

    def _myndaris_rest_reached(self, addresses):
        """Return those addresses that the mailing, or the campaign of its A/B test, has already dealt with."""
        return {address for [address] in self.env.execute_query(SQL(
            "SELECT reached.address FROM (%s) AS reached WHERE reached.address = ANY(%s)",
            self._myndaris_rest_reached_sql(), list(addresses)))}

    def _myndaris_rest_people_sql(self):
        """Query with the recipients of the mailing who will be resting when it is sent, or None if it does not apply.
        The user only sees the recipients that Odoo lets them read."""
        self.ensure_one()
        if not self.mailing_model_real or not self._myndaris_rest_limit():
            return None
        recipients = self.env[self.mailing_model_real]
        address, customer_join = self._myndaris_rest_recipient_sql(recipients)
        if not address:
            return None
        try:
            selected = recipients._search(self._myndaris_rest_recipients_domain())
        except (AccessError, ValueError):
            return None

        self.env['mail.blacklist'].flush_model(['active', 'email'])
        conditions = [
            SQL("recipient.id IN %s", selected.subselect()),
            SQL("NOT EXISTS (SELECT 1 FROM mail_blacklist WHERE mail_blacklist.active AND mail_blacklist.email = history.address)"),
        ]
        if self.mailing_on_mailing_list:
            self.env['mailing.subscription'].flush_model(['contact_id', 'list_id', 'opt_out'])
            subscribed = "EXISTS (SELECT 1 FROM mailing_subscription sub WHERE sub.contact_id = recipient.id AND sub.list_id IN %s AND sub.opt_out IS NOT TRUE)"
            conditions.append(SQL(subscribed, tuple(self.contact_list_ids.ids) or (0,)))
        if self.ab_testing_enabled:
            conditions.append(SQL(
                "NOT EXISTS (SELECT 1 FROM (%s) AS reached WHERE reached.address = history.address)",
                self._myndaris_rest_reached_sql()))
        return SQL(
            """
            SELECT recipient.id,
                   history.address AS email,
                   history.received,
                   history.last_date,
                   history.last_mailing_id,
                   history.free_date
              FROM %(table)s AS recipient
                   %(customer_join)s
              JOIN (%(history)s) AS history ON history.address = %(address)s
             WHERE %(conditions)s
            """,
            table=SQL.identifier(recipients._table), customer_join=customer_join, address=address,
            history=self._myndaris_rest_history_sql(moment=self.schedule_type == 'scheduled' and self.schedule_date),
            conditions=SQL(" AND ").join(conditions),
        )

    @api.model
    def _myndaris_rest_recipient_sql(self, recipients):
        """Return the SQL of the address Odoo writes to for a model (its customer or its own email field) and the join
        it needs."""
        def stored(names):
            return [
                name for name in names
                if name in recipients._fields and recipients._fields[name].store and recipients._fields[name].column_type
            ]

        names = stored(['email_normalized']) or stored(dict.fromkeys(
            [recipients._mail_get_primary_email_field() or '', 'contact_email', 'email_from', 'partner_email', 'email']))
        recipients.flush_model(names)
        normalize = self.env['mailing.trace']._myndaris_rest_address_sql
        parts = [SQL("NULLIF(%s, '')", normalize(SQL.identifier('recipient', name))) for name in names]

        address = SQL("COALESCE(%s)", SQL(", ").join(parts)) if parts else None
        customer_join = SQL()
        # these models write to their own address, and not to the one of their customer
        own_address = recipients._name in ('crm.lead', 'event.registration', 'event.track')
        if not own_address and (customers := stored(['partner_id'])):
            recipients.flush_model(customers)
            self.env['res.partner'].flush_model(['email_normalized'])
            customer_join = SQL(
                "LEFT JOIN res_partner customer ON customer.id = %s", SQL.identifier('recipient', customers[0]))
            address = SQL(
                "CASE WHEN customer.id IS NULL THEN %s ELSE NULLIF(customer.email_normalized, '') END",
                address or SQL("NULL"))
        return address, customer_join

    def _myndaris_rest_people_ids(self):
        """IDs of the recipients who are resting."""
        people = self._myndaris_rest_people_sql()
        if not people:
            return set()
        return {res_id for [res_id] in self.env.execute_query(SQL("SELECT people.id FROM (%s) AS people", people))}

    def _myndaris_rest_left_out_ids(self):
        """IDs of the recipients who were left out of a mailing that has been sent."""
        self.ensure_one()
        self.env['mailing.trace'].flush_model(['mass_mailing_id', 'failure_type', 'model', 'res_id'])
        return [res_id for [res_id] in self.env.execute_query(SQL(
            "SELECT DISTINCT res_id FROM mailing_trace"
            " WHERE mass_mailing_id = %s AND failure_type = 'myndaris_rest' AND model = %s",
            self._origin.id or 0, self.mailing_model_real or '',
        ))]

    # ------------------------------------------------------------
    # Recipients
    # ------------------------------------------------------------

    def _get_recipients(self):
        if self.ab_testing_enabled and not self.ab_testing_is_winner_mailing:
            self = self.with_context(myndaris_rest_ab_mailing_id=self.id)
        return super()._get_recipients()

    def _get_recipients_domain(self):
        domain = super()._get_recipients_domain()
        if self.myndaris_rest_followup:
            source = self.myndaris_rest_source_id
            same_model = source.mailing_model_real == self.mailing_model_real
            left_out_ids = source._myndaris_rest_left_out_ids() if source and same_model else []
            domain = expression.AND([domain, [('id', 'in', left_out_ids)]])
        return domain

    def _myndaris_rest_recipients_domain(self):
        """Recipients that the mailing can reach. Whoever has received a version of an A/B test does not receive the
        other versions, nor the final one."""
        domain = self._get_recipients_domain()
        if self.ab_testing_enabled:
            [[done_ids]] = self.env['mailing.trace']._read_group([
                ('mass_mailing_id', 'in', self._get_ab_testing_siblings_mailings().ids),
                ('model', '=', self.mailing_model_real),
            ], aggregates=['res_id:array_agg'])
            domain = expression.AND([domain, [('id', 'not in', done_ids or [])]])
        return domain

    # ------------------------------------------------------------
    # Later mailing
    # ------------------------------------------------------------

    def _myndaris_rest_plan_followup(self):
        """Once the mailing has been sent, schedule it for the people who were left out, if the user asked for it."""
        for mailing in self.filtered('myndaris_rest_later'):
            is_ab_test = mailing.ab_testing_enabled and not mailing.ab_testing_is_winner_mailing
            if is_ab_test or mailing.myndaris_rest_followup_ids or not mailing._myndaris_rest_left_out_ids():
                continue
            followup = mailing._myndaris_rest_create_followup()
            followup.action_put_in_queue()
            mailing._message_log(body=_(
                "Scheduled for the people who were resting: %s", followup._get_html_link()))

    def _myndaris_rest_create_followup(self):
        self.ensure_one()
        return self.copy({
            'name': _("%s (after their rest)", self.name),
            'ab_testing_enabled': False,
            'schedule_type': 'scheduled',
            'schedule_date': self._myndaris_rest_followup_date(),
            'myndaris_rest_followup': True,
            'myndaris_rest_source_id': self.id,
            'myndaris_rest_later': False,
        })

    def _myndaris_rest_followup_date(self):
        """Day when the last person who was left out has rested, at the same hour as the first mailing."""
        now = fields.Datetime.now()
        soon = now.replace(second=0, microsecond=0) + timedelta(minutes=6)
        free_date = False
        if self._myndaris_rest_limit():
            [[free_date]] = self.env.execute_query(SQL(
                """
                SELECT MAX(history.free_date)
                  FROM (%s) AS history
                 WHERE history.address IN (
                        SELECT %s FROM mailing_trace trace
                         WHERE trace.mass_mailing_id = %s AND trace.failure_type = 'myndaris_rest')
                """,
                self._myndaris_rest_history_sql(),
                self.env['mailing.trace']._myndaris_rest_address_sql(SQL("trace.email")),
                self.id,
            ))
        if not free_date:
            return soon
        first = self._myndaris_rest_to_local(self.schedule_date or self.sent_date or now)
        return max(self._myndaris_rest_to_utc(free_date, first.time().replace(second=0, microsecond=0)), soon)

    def _myndaris_rest_fix_recipients(self):
        """Turn later mailings into normal drafts, with the people who were left out written in their filter."""
        for mailing in self:
            model_name = mailing.mailing_model_real
            domain = mailing._get_recipients_domain()
            if mailing.mailing_on_mailing_list:
                subscriptions = self.env['mailing.subscription'].search([
                    ('list_id', 'in', mailing.contact_list_ids.ids), ('opt_out', '=', False)])
                domain = expression.AND([domain, [('id', 'in', subscriptions.contact_id.ids)]])
            res_ids = self.env[model_name].search(domain).ids
            mailing.write({
                'state': 'draft',
                'schedule_type': 'now',
                'schedule_date': False,
                'mailing_model_id': self.env['ir.model']._get_id(model_name),
            })
            self.env.flush_all()
            mailing.mailing_domain = repr([('id', 'in', res_ids)])
        self.env.flush_all()

    # ------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------

    def action_myndaris_rest_people(self):
        """Show who will be left out, or who was left out if the mailing has been sent."""
        self.ensure_one()
        if self.state in ('sending', 'done'):
            title = _("Left out: %s", self.subject)
            return {
                **self._action_view_traces_filtered('myndaris_rest'),
                'name': title,
                'display_name': title,
                'views': [
                    (self.env.ref('myndaris_mailing_rest.mailing_trace_view_list').id, 'list'),
                    (self.env.ref('mass_mailing.mailing_trace_view_form').id, 'form'),
                ],
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _("Resting: %s", self.subject),
            'res_model': 'myndaris.mailing.rest.person',
            'view_mode': 'list,kanban',
            'mobile_view_mode': 'kanban',
            'context': {'myndaris_rest_mailing_id': self.id},
        }

    def action_myndaris_rest_followup(self):
        """Open the mailing for the people who were left out. If there is none, prepare it as a draft."""
        self.ensure_one()
        followup = self.myndaris_rest_followup_ids.sorted('id')[:1] or self._myndaris_rest_create_followup()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mailing.mailing',
            'view_mode': 'form',
            'res_id': followup.id,
        }
