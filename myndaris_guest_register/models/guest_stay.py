import logging
import re
import secrets
from datetime import datetime, time, timedelta
from urllib.parse import quote

from dateutil.relativedelta import relativedelta

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import email_normalize, format_date, format_datetime, format_time

from odoo.addons.myndaris_guest_register.models.guest_property import DEADLINE_HOURS

_logger = logging.getLogger(__name__)

# The register is a legal document: these fields cannot change once the check-in is complete.
LOCKED_FIELDS = {
    'property_id', 'booking_reference', 'booked_at', 'checkin', 'checkout', 'payment_type',
    'payment_holder', 'payment_reference', 'payment_card_expiry', 'payment_date',
}
MAX_TRAVELLERS = 200
# The guest can add a few more people than expected, not an endless list.
MAX_EXTRA_TRAVELLERS = 5
# Stays deleted in each run of the scheduled action.
DELETE_BATCH = 200
CARD_NUMBER_RE = re.compile(r'(?<!\d)\d(?:[ .-]?\d){12,18}(?!\d)')


class GuestStay(models.Model):
    _name = 'myndaris.guest.stay'
    _description = "Stay"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'checkin desc, id desc'
    _check_company_auto = True

    name = fields.Char(string="Stay", required=True, readonly=True, copy=False, default="/")
    state = fields.Selection(
        selection=[
            ('waiting', "Waiting for Guest"),
            ('review', "To Check"),
            ('done', "Checked In"),
            ('cancel', "Cancelled"),
        ],
        string="Status",
        required=True,
        readonly=True,
        default='waiting',
        copy=False,
        index=True,
        tracking=True,
    )
    property_id = fields.Many2one(
        comodel_name='myndaris.guest.property', string="Property", required=True, index=True,
        ondelete='restrict', check_company=True, default=lambda self: self._default_property_id())
    company_id = fields.Many2one(related='property_id.company_id', store=True, index=True)
    color = fields.Integer(related='property_id.color')

    # Contract (Annex I, part A, points 4.a and 4.b)
    booking_reference = fields.Char(
        string="Booking Reference", copy=False,
        help="Number of the booking or contract. If it is empty, the number of the stay is used.")
    booked_at = fields.Datetime(
        string="Booked On", required=True, copy=False, default=fields.Datetime.now, tracking=True,
        help="The 24 hours to communicate the booking start now.")
    checkin = fields.Datetime(string="Check-in", required=True, tracking=True, copy=False)
    checkout = fields.Datetime(string="Check-out", required=True, tracking=True, copy=False)
    guest_count = fields.Integer(string="Travellers Expected", required=True, default=2)

    # Contact: only to send the private link. Never in the chatter, in the emails to the team or in logs.
    contact_name = fields.Char(string="Contact Name")
    contact_email = fields.Char(string="Contact Email")
    contact_phone = fields.Char(string="Contact Phone")
    lang = fields.Selection(
        selection=lambda self: self.env['res.lang'].get_installed(),
        string="Language",
        default=lambda self: self.env.lang,
        help="Language of the messages. The guest can choose another one in the form.",
    )

    # Payment (Annex I, part A, point 4.d)
    payment_type = fields.Selection(
        selection=[
            ('cash', "Cash"),
            ('card', "Credit or debit card"),
            ('platform', "Booking platform"),
            ('transfer', "Bank transfer"),
            ('mobile', "Mobile payment"),
            ('other', "Other"),
        ],
        string="Payment Method",
        copy=False,
    )
    payment_holder = fields.Char(string="Paid By", copy=False)
    payment_reference = fields.Char(
        string="Payment Details", copy=False,
        help="For example the type of card and its last four digits, the bank account or the number of "
             "the operation. Full card numbers are not accepted: storing them is a security risk.")
    payment_card_expiry = fields.Char(string="Card Expiry", size=7, copy=False)
    payment_date = fields.Date(string="Payment Date", copy=False)

    # Private link
    access_token = fields.Char(
        required=True, readonly=True, copy=False, index=True,
        default=lambda self: self._default_access_token(),
        groups='myndaris_guest_register.group_user')
    link_url = fields.Char(string="Private Link", compute='_compute_link_url')
    link_expires_at = fields.Datetime(
        string="Link Valid Until", compute='_compute_link_expires_at', store=True, readonly=False,
        copy=False, help="By default, 24 hours after the check-in.")
    link_expired = fields.Boolean(compute='_compute_link_expired')
    link_sent_at = fields.Datetime(string="Link Sent On", readonly=True, copy=False)
    reminder_sent_at = fields.Datetime(string="Reminder Sent On", readonly=True, copy=False)
    submitted_at = fields.Datetime(string="Form Received On", readonly=True, copy=False)

    # Register
    traveller_ids = fields.One2many(
        comodel_name='myndaris.guest.traveller', inverse_name='stay_id', string="Travellers", copy=False)
    traveller_count = fields.Integer(
        string="Travellers Registered", compute='_compute_traveller_count', store=True)
    pending_text = fields.Text(string="Pending", compute='_compute_pending_text')
    completed_at = fields.Datetime(string="Check-in Completed On", readonly=True, copy=False)
    completed_uid = fields.Many2one(
        comodel_name='res.users', string="Check-in Completed By", readonly=True, copy=False,
        ondelete='set null')
    cancelled_at = fields.Datetime(string="Cancelled On", readonly=True, copy=False)
    delete_on = fields.Date(
        string="Automatic Deletion", compute='_compute_delete_on', store=True, index=True,
        help="On this day the stay, its travellers and their signatures are deleted for good.")

    # Communications
    communication_ids = fields.One2many(
        comodel_name='myndaris.guest.communication', inverse_name='stay_id', string="Communications",
        copy=False)
    next_due_at = fields.Datetime(
        string="Next Deadline", compute='_compute_next_due_at', store=True, index=True)
    communication_state = fields.Selection(
        selection=[
            ('upcoming', "Not yet"),
            ('todo', "To communicate"),
            ('late', "Overdue"),
            ('done', "Communicated"),
        ],
        string="Communication",
        compute='_compute_communication_state',
    )

    # === DEFAULT METHODS === #

    @api.model
    def _default_property_id(self):
        return self.env['myndaris.guest.property'].search(
            [('company_id', '=', self.env.company.id)], limit=1)

    @api.model
    def _default_access_token(self):
        return secrets.token_urlsafe(32)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        guest_property = self.env['myndaris.guest.property'].browse(values.get('property_id') or [])
        if guest_property:
            for field, moment in self._get_usual_dates(guest_property, values.get('checkin')).items():
                if field in fields_list and not values.get(field):
                    values[field] = moment
        return values

    @api.model
    def _get_usual_dates(self, guest_property, checkin=None):
        """Return the dates of a stay of one night, from the given check-in or from today."""
        checkin = fields.Datetime.to_datetime(checkin or None) or self._get_moment(
            guest_property, guest_property._to_local(fields.Datetime.now()).date(), guest_property.checkin_hour)
        day = guest_property._to_local(checkin).date() + timedelta(days=1)
        return {
            'checkin': checkin,
            'checkout': self._get_moment(guest_property, day, guest_property.checkout_hour),
        }

    @api.model
    def _get_moment(self, guest_property, day, hour):
        """Return in UTC the day and the time (as a decimal number) given for the property."""
        minutes = round(hour * 60)
        return guest_property._to_utc(datetime.combine(day, time()) + timedelta(minutes=minutes))

    # === COMPUTE METHODS === #

    @api.depends('name', 'property_id.name')
    def _compute_display_name(self):
        # The name goes in the chatter, in the activities and in the emails to the team: it never has
        # any data of the guests.
        for stay in self:
            stay.display_name = " - ".join(filter(None, (stay.name, stay.property_id.name)))

    @api.depends('access_token', 'property_id')
    def _compute_link_url(self):
        for stay in self:
            token = stay.sudo().access_token
            stay.link_url = (
                f"{stay.property_id.get_base_url()}/guest-register/{token}"
                if stay.property_id and token else False)

    @api.depends('checkin')
    def _compute_link_expires_at(self):
        for stay in self:
            stay.link_expires_at = stay.checkin and stay.checkin + timedelta(days=1)

    @api.depends('link_expires_at')
    def _compute_link_expired(self):
        now = fields.Datetime.now()
        for stay in self:
            stay.link_expired = bool(stay.link_expires_at and stay.link_expires_at <= now)

    @api.depends('traveller_ids')
    def _compute_traveller_count(self):
        for stay in self:
            stay.traveller_count = len(stay.traveller_ids)

    @api.depends('traveller_ids.pending_text', 'traveller_count', 'guest_count', 'payment_type')
    def _compute_pending_text(self):
        for stay in self:
            stay.pending_text = "\n".join(stay._get_pending()) or False

    @api.depends('checkout', 'state', 'cancelled_at', 'property_id.retention_months', 'property_id.tz')
    def _compute_delete_on(self):
        for stay in self:
            end = stay.cancelled_at if stay.state == 'cancel' else stay.checkout
            stay.delete_on = (
                stay.property_id._to_local(end or stay.checkout).date()
                + relativedelta(months=stay.property_id.retention_months)
            ) if stay.property_id and (end or stay.checkout) else False

    @api.depends('communication_ids.due_at', 'communication_ids.done_at')
    def _compute_next_due_at(self):
        for stay in self:
            pending = stay.communication_ids.filtered(lambda line: not line.done_at and line.due_at)
            stay.next_due_at = min(pending.mapped('due_at'), default=False)

    @api.depends('next_due_at', 'communication_ids')
    def _compute_communication_state(self):
        now = fields.Datetime.now()
        for stay in self:
            if not stay.next_due_at:
                stay.communication_state = 'done' if stay.communication_ids else False
            elif stay.next_due_at < now:
                stay.communication_state = 'late'
            elif stay.next_due_at <= now + timedelta(days=1):
                stay.communication_state = 'todo'
            else:
                stay.communication_state = 'upcoming'

    # === ONCHANGE AND CONSTRAINTS === #

    @api.onchange('property_id')
    def _onchange_property_id(self):
        """Use the usual times of the property in the days already chosen."""
        if self._origin or not self.property_id:
            return
        for field, hour in (('checkin', 'checkin_hour'), ('checkout', 'checkout_hour')):
            if self[field]:
                day = self.property_id._to_local(self[field]).date()
                self[field] = self._get_moment(self.property_id, day, self.property_id[hour])

    @api.constrains('checkin', 'checkout')
    def _check_dates(self):
        for stay in self:
            if stay.checkout <= stay.checkin:
                raise ValidationError(_("The check-out must be after the check-in."))

    @api.constrains('guest_count')
    def _check_guest_count(self):
        for stay in self:
            if not 1 <= stay.guest_count <= MAX_TRAVELLERS:
                raise ValidationError(_(
                    "The number of travellers must be between 1 and %s.", MAX_TRAVELLERS))

    @api.constrains('contact_email')
    def _check_contact_email(self):
        for stay in self:
            if stay.contact_email and not email_normalize(stay.contact_email):
                raise ValidationError(_("The email address of the contact is not valid."))

    @api.constrains('payment_reference', 'payment_holder')
    def _check_card_number(self):
        for stay in self:
            for text in (stay.payment_reference, stay.payment_holder):
                if any(self._is_card_number(match) for match in CARD_NUMBER_RE.findall(text or '')):
                    raise ValidationError(_(
                        "Do not write the full number of a card: for security, use only the type of "
                        "card and its last four digits."))

    @api.constrains('payment_card_expiry')
    def _check_card_expiry(self):
        for stay in self:
            if stay.payment_card_expiry and not re.fullmatch(
                    r'(0[1-9]|1[0-2])/(\d{2}|\d{4})', stay.payment_card_expiry):
                raise ValidationError(_("Write the expiry date of the card as month/year, for example 08/2029."))

    @api.model
    def _is_card_number(self, text):
        """Whether the digits pass the check that all card numbers pass (Luhn algorithm)."""
        digits = [int(char) for char in text if char.isdigit()]
        total = sum(digits[-1::-2]) + sum(sum(divmod(2 * digit, 10)) for digit in digits[-2::-2])
        return total % 10 == 0

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        guest_properties = self.env['myndaris.guest.property']
        for vals in vals_list:
            if vals.get('name', "/") == "/":
                guest_property = guest_properties.browse(
                    vals.get('property_id') or self._default_property_id().id or [])
                company = guest_property.company_id or self.env.company
                vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code(
                    'myndaris.guest.stay') or "/"
        stays = super().create(vals_list)
        stays._sync_communications()
        return stays

    def copy_data(self, default=None):
        """The copy is another stay: propose the usual dates, as in a new one."""
        vals_list = super().copy_data(default=default)
        for vals in vals_list:
            guest_property = self.env['myndaris.guest.property'].browse(vals['property_id'])
            for field, moment in self._get_usual_dates(guest_property, vals.get('checkin')).items():
                vals.setdefault(field, moment)
        return vals_list

    def write(self, vals):
        if LOCKED_FIELDS & set(vals) and any(stay.state == 'done' for stay in self):
            raise UserError(_(
                "This check-in is complete and belongs to the register. Reopen it to change its data."))
        result = super().write(vals)
        if {'state', 'property_id'} & set(vals):
            self._sync_communications()
        if {'checkin', 'booked_at'} & set(vals):
            # The deadlines have changed: warn again when the time comes.
            self.sudo().communication_ids.filtered(lambda line: not line.done_at)._reset_warning()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_in_register(self):
        for stay in self:
            if stay.state == 'done' and not stay._is_expired():
                raise UserError(_(
                    "%(stay)s belongs to the register and will be deleted automatically after "
                    "%(date)s. If it was a mistake, reopen it first.",
                    stay=stay.name, date=format_date(self.env, stay.delete_on)))

    def _is_expired(self):
        """Whether the retention period of the stay is over."""
        self.ensure_one()
        today = self.property_id._to_local(fields.Datetime.now()).date()
        return bool(self.delete_on and self.delete_on < today)

    # === ACTION METHODS === #

    def action_send_link(self):
        for stay in self:
            if stay.state != 'waiting':
                raise UserError(_("The form of %s has already been received.", stay.name))
            if not stay.contact_email:
                raise UserError(_("Write the email address of the contact first."))
            if stay.link_expired:
                raise UserError(_("The private link has expired. Create a new one first."))
            stay._send_link()
        return self._notify_done(_("The private link is on its way to the guest."))

    def action_whatsapp(self):
        """Open WhatsApp with the message ready. The host reviews it and sends it."""
        self.ensure_one()
        if self.link_expired:
            raise UserError(_("The private link has expired. Create a new one first."))
        text = self._with_guest_lang()._get_link_message()
        self.sudo().link_sent_at = fields.Datetime.now()
        return {
            'type': 'ir.actions.act_url',
            'url': f"https://wa.me/{self._get_whatsapp_number()}?text={quote(text)}",
            'target': 'new',
        }

    def action_open_form(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.link_url, 'target': 'new'}

    def action_new_link(self):
        """Replace the private link: the old one stops working."""
        for stay in self:
            stay.sudo().write({
                'access_token': self._default_access_token(),
                'link_expires_at': max(stay.checkin, fields.Datetime.now()) + timedelta(days=1),
                'link_sent_at': False,
                'reminder_sent_at': False,
            })
            stay._message_log(body=_("New private link created. The old one no longer works."))
        return self._notify_done(_("New private link created. The old one no longer works."))

    def action_return_to_guest(self):
        """Let the guest correct the form."""
        for stay in self.filtered(lambda stay: stay.state == 'review'):
            stay.state = 'waiting'

    def action_complete(self):
        """Close the check-in: from now on it belongs to the register."""
        for stay in self:
            if stay.state not in ('waiting', 'review'):
                raise UserError(_("The check-in of %s is not open.", stay.name))
            if not stay.traveller_ids:
                raise UserError(_("Add the travellers before completing the check-in."))
            pending = [
                line
                for number, traveller in enumerate(stay.traveller_ids, start=1)
                for line in traveller._get_pending(number)
            ]
            if pending:
                raise UserError(_("Some data is missing:\n%s", "\n".join(pending)))
        self.write({
            'state': 'done',
            'completed_at': fields.Datetime.now(),
            'completed_uid': self.env.uid,
        })

    def action_reopen(self):
        if not self.env.user.has_group('myndaris_guest_register.group_manager'):
            raise AccessError(_("Only a manager can reopen a completed check-in."))
        self.filtered(lambda stay: stay.state == 'done').write({
            'state': 'review', 'completed_at': False, 'completed_uid': False})

    def action_cancel(self):
        for stay in self:
            if stay.state == 'done':
                raise UserError(_("%s is already checked in and cannot be cancelled.", stay.name))
        self.write({'state': 'cancel', 'cancelled_at': fields.Datetime.now()})

    def action_restore(self):
        """Undo a cancellation made by mistake."""
        self.filtered(lambda stay: stay.state == 'cancel').write({'state': 'waiting', 'cancelled_at': False})

    @api.model
    def _notify_done(self, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': message,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    # === BUSINESS METHODS === #

    def _get_pending(self):
        """Return what is missing to complete the check-in, one sentence each.

        The travellers are identified by their number: these texts may end up in the log of the server.
        """
        self.ensure_one()
        pending = []
        for number, traveller in enumerate(self.traveller_ids, start=1):
            pending += traveller._get_pending(number)
        if self.traveller_ids and len(self.traveller_ids) != self.guest_count:
            pending.append(_(
                "%(expected)s travellers were expected and %(registered)s are registered.",
                expected=self.guest_count, registered=len(self.traveller_ids)))
        if self.traveller_ids and not self.payment_type:
            pending.append(_("The payment method is missing (Payment tab)."))
        return pending

    def _get_deadline(self, kind):
        """Return the end of the 24 hours to communicate something, or ``False`` if it has no date yet."""
        start = {
            'booking': self.booked_at,
            'arrival': self.checkin,
            'cancellation': self.cancelled_at,
        }.get(kind)
        return start and start + timedelta(hours=DEADLINE_HOURS)

    def _sync_communications(self, in_time_only=False):
        """Create the communications that each stay needs and remove the pending ones it no longer needs.

        Royal Decree 933/2021, article 6.3: the data is communicated within 24 hours of the booking (or
        its cancellation) and of the start of the stay.

        :param bool in_time_only: do not create the ones whose deadline is already over
        """
        # sudo: the users cannot create or delete communications by hand.
        Communication = self.env['myndaris.guest.communication'].sudo()
        now = fields.Datetime.now()
        unneeded = Communication
        vals_list = []
        for stay in self.sudo():
            kinds = {'cancellation'} if stay.state == 'cancel' else {'arrival'}
            kinds.add('booking')
            if not stay.property_id.track_booking:
                kinds -= {'booking', 'cancellation'}
            lines = stay.communication_ids
            unneeded |= lines.filtered(lambda line: not line.done_at and line.kind not in kinds)
            missing = kinds - set(lines.mapped('kind'))
            vals_list += [
                {'stay_id': stay.id, 'kind': kind}
                for kind in ('booking', 'arrival', 'cancellation')
                if kind in missing and not (in_time_only and (stay._get_deadline(kind) or now) <= now)
            ]
        unneeded.unlink()
        Communication.create(vals_list)

    def _with_guest_lang(self):
        self.ensure_one()
        return self.with_context(lang=self.lang or self.company_id.partner_id.lang or self.env.lang)

    def _get_link_message(self):
        self.ensure_one()
        return self.env._(
            "Hello! Please fill in the traveller registration for your stay at %(property)s "
            "(%(date)s) with this private link: %(link)s",
            property=self.property_id.name, date=self._get_moment_text(self.checkin), link=self.link_url)

    def _get_whatsapp_number(self):
        self.ensure_one()
        phone = (self.contact_phone or '').strip()
        digits = re.sub(r'\D', '', re.sub(r'^(\+|00)(.*)\(0\)', r'\1\2', phone))
        if phone.startswith('+'):
            number = digits
        elif phone.startswith('00'):
            number = digits[2:]
        elif re.fullmatch(r'[6-9]\d{8}', digits):
            number = f'34{digits}'
        else:
            number = ''
        if not 8 <= len(number) <= 15:
            raise UserError(_("Write the phone of the contact with its country code, for example +34 600 000 000."))
        return number

    def _send_link(self):
        """Queue the email with the private link and ask the mail queue to run right away."""
        self.ensure_one()
        template = self.env.ref(
            'myndaris_guest_register.mail_template_guest_link', raise_if_not_found=False)
        if not template:
            raise UserError(_("The email template of the private link no longer exists."))
        # sudo: the users of the register may not have access to the outgoing emails.
        template.sudo().send_mail(self.id)
        self.sudo().link_sent_at = fields.Datetime.now()
        self._message_log(body=_("Private link sent to the guest by email."))
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _get_moment_text(self, moment):
        """Return the date and time of the property, in the current language."""
        self.ensure_one()
        tz = self.property_id.tz
        day = self.property_id._to_local(moment).date()
        return f"{format_date(self.env, day, date_format='long')}, {format_time(self.env, moment, tz=tz, time_format='short')}"

    def _get_timestamp_text(self, moment):
        """Return the date and time of the property in a short format, for the documents."""
        self.ensure_one()
        return format_datetime(self.env, moment, tz=self.property_id.tz, dt_format='short') if moment else ''

    def _get_payment_text(self):
        """Return the payment in one line, for the documents."""
        self.ensure_one()
        label = dict(self._fields['payment_type']._description_selection(self.env)).get(self.payment_type)
        return " · ".join(filter(None, (
            label, self.payment_reference, self.payment_card_expiry, self.payment_holder,
            self.payment_date and format_date(self.env, self.payment_date))))

    # === GUEST FORM === #

    @api.model
    def _find_by_token(self, token):
        """Return the stay of a private link that is still valid, or an empty recordset.

        Meant to be called in sudo mode by the website controller.
        """
        if not isinstance(token, str) or len(token) < 40:
            return self.browse()
        stay = self.search([('access_token', '=', token), ('state', '!=', 'cancel')], limit=1)
        return stay if stay and not stay.link_expired else self.browse()

    def _can_add_traveller(self):
        """Whether the guest can still add someone to the form."""
        self.ensure_one()
        return self.state == 'waiting' and len(self.traveller_ids) < min(
            self.guest_count + MAX_EXTRA_TRAVELLERS, MAX_TRAVELLERS)

    def _submit_form(self):
        """Register that the guest has sent the form and tell the responsible.

        Meant to be called in sudo mode by the website controller, once the data is complete.
        """
        self.ensure_one()
        stay = self.with_user(SUPERUSER_ID)
        stay.write({'state': 'review', 'submitted_at': fields.Datetime.now()})
        user = stay.property_id._get_responsible()
        if user:
            stay = stay.with_context(lang=user.lang or self.env.lang)
            stay.message_notify(
                partner_ids=user.partner_id.ids,
                subject=stay.env._("Guest form received: %s", stay.display_name),
                body=stay.env._(
                    "The guest has sent the form of %s. Check the data and complete the check-in.",
                    stay.display_name),
            )

    # === SCHEDULED ACTIONS === #

    @api.model
    def _cron_send_links(self):
        """Send the private links and the reminders of the properties that have asked for it."""
        now = fields.Datetime.now()
        stays = self.search([
            ('state', '=', 'waiting'),
            ('contact_email', '!=', False),
            ('checkin', '>', now),
            ('link_expires_at', '>', now),
            '|', ('property_id.auto_send_days', '>', 0), ('property_id.auto_reminder', '=', True),
        ])
        for stay in stays:
            guest_property = stay.property_id
            if not stay.link_sent_at:
                if stay.checkin <= now + timedelta(days=guest_property.auto_send_days):
                    stay._send_link()
            elif (
                guest_property.auto_reminder
                and not stay.reminder_sent_at
                and stay.checkin <= now + timedelta(days=1)
                and stay.link_sent_at <= now - timedelta(hours=12)
            ):
                stay._send_link()
                stay.reminder_sent_at = now

    @api.model
    def _cron_delete_expired(self):
        """Delete the stays whose retention period is over, with everything they contain."""
        limit_date = fields.Date.today() + timedelta(days=1)
        stays = self.search([('delete_on', '<', limit_date)], limit=DELETE_BATCH, order='delete_on, id')
        expired = stays.filtered(lambda stay: stay._is_expired())
        count = len(expired)
        expired.unlink()
        if count:
            _logger.info("Guest Register: %s stays deleted at the end of their retention period", count)
        if count == DELETE_BATCH:
            self.env.ref('myndaris_guest_register.ir_cron_guest_delete_expired')._trigger()
