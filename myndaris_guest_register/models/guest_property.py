from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Royal Decree 933/2021, article 5.3: professionals keep the register for three years from the end of
# the service. https://www.boe.es/buscar/act.php?id=BOE-A-2021-17461
LEGAL_RETENTION_MONTHS = 36
# Article 6.3: the data is communicated at once and, in any case, within 24 hours.
DEADLINE_HOURS = 24


class GuestProperty(models.Model):
    _name = 'myndaris.guest.property'
    _description = "Property"
    _order = 'sequence, name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer(string="Color")
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    website_id = fields.Many2one(
        comodel_name='website', string="Website", ondelete='set null',
        help="Website whose address and design are used in the private links. If it is empty, the "
             "one of the company is used.")
    user_id = fields.Many2one(
        comodel_name='res.users',
        string="Responsible",
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]",
        default=lambda self: self._default_user_id(),
        ondelete='set null',
        help="Receives the warnings before the deadlines and the notice when a guest sends the form.",
    )

    # What the register asks about the holder and the property (Annex I, part A, points 1 and 2).
    activity_type = fields.Selection(
        selection=[
            ('professional', "Professional"),
            ('occasional', "Occasional (not professional)"),
        ],
        string="Activity",
        required=True,
        default='professional',
        help="The Royal Decree asks occasional hosts for less data: the support number of the "
             "identity document is not requested, and they are not obliged to keep the register.",
    )
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string="Holder",
        check_company=True,
        default=lambda self: self.env.company.partner_id,
        help="Company or person who runs the property. Their name, tax ID, address, phone, email and "
             "website are printed in the register book and shown in the privacy notice.",
    )
    property_type = fields.Selection(
        selection=[
            ('home', "Holiday home or apartment"),
            ('rural', "Rural house"),
            ('hostel', "Hostel"),
            ('guesthouse', "Guest house"),
            ('hotel', "Hotel"),
            ('campsite', "Campsite"),
            ('other', "Other"),
        ],
        string="Type",
        required=True,
        default='home',
    )
    authority_code = fields.Char(
        string="Property Code",
        help="Code that the authority's platform gave to this property, if you have it. It is only "
             "printed in the documents so that you have it at hand.")
    listing_url = fields.Char(string="Listing Address", help="Web address of the advert.")
    street = fields.Char(string="Street")
    zip = fields.Char(string="Postal Code")
    city = fields.Char(string="City")
    state_id = fields.Many2one(
        comodel_name='res.country.state', string="Province", domain="[('country_id', '=', country_id)]")
    country_id = fields.Many2one(
        comodel_name='res.country', string="Country",
        default=lambda self: self.env.ref('base.es', raise_if_not_found=False))
    room_count = fields.Integer(string="Rooms", default=1)
    has_internet = fields.Boolean(string="Internet Connection", default=True)

    # Stays
    tz = fields.Selection(
        selection=[
            ('Europe/Madrid', "Peninsula, Balearic Islands, Ceuta and Melilla"),
            ('Atlantic/Canary', "Canary Islands"),
        ],
        string="Time Zone",
        required=True,
        default='Europe/Madrid',
    )
    checkin_hour = fields.Float(string="Check-in Time", default=16.0)
    checkout_hour = fields.Float(string="Check-out Time", default=11.0)

    # Guest form
    guest_message = fields.Text(
        string="Message for the Guest",
        translate=True,
        help="Shown when the guest has sent the form, for example how to collect the keys. Do not "
             "write key codes: anyone with the private link can read it.",
    )
    privacy_note = fields.Text(
        string="Your Own Privacy Notice",
        translate=True,
        help="Replaces the standard privacy notice of the guest form. Leave it empty to use the "
             "standard one, which is already translated.",
    )
    allow_late_signature = fields.Boolean(
        string="Guests May Sign on Arrival",
        default=True,
        help="If it is off, the guest cannot send the form until everyone over fourteen has signed.",
    )
    show_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link")
    auto_send_days = fields.Integer(
        string="Send the Link Automatically",
        help="Days before the arrival. Write 0 to send it only by hand.")
    auto_reminder = fields.Boolean(
        string="Remind the Guest the Day Before",
        help="Sends the link again the day before the arrival if the form is still not complete.")

    # Deadlines and retention
    track_booking = fields.Boolean(
        string="Also Track Bookings and Cancellations",
        default=True,
        help="The Royal Decree sets a 24-hour deadline for the booking and its cancellation, besides "
             "the one for the arrival. Turn it off if someone else communicates your bookings: the "
             "pending ones are removed. If you turn it on again, only the ones whose deadline has not "
             "passed are added.")
    warning_hours = fields.Integer(
        string="Warn Me", default=12,
        help="Hours before each 24-hour deadline when the responsible receives a warning.")
    retention_months = fields.Integer(
        string="Keep the Data", default=LEGAL_RETENTION_MONTHS,
        help="Months from the check-out. Then the stay, the travellers and their signatures are "
             "deleted automatically.")

    # Overview
    stay_ids = fields.One2many(
        comodel_name='myndaris.guest.stay', inverse_name='property_id', string="Stays")
    arrival_count = fields.Integer(compute='_compute_overview')
    waiting_count = fields.Integer(compute='_compute_overview')
    review_count = fields.Integer(compute='_compute_overview')
    todo_count = fields.Integer(compute='_compute_overview')
    late_count = fields.Integer(compute='_compute_overview')

    # === DEFAULT METHODS === #

    @api.model
    def _default_user_id(self):
        user = self.env.user
        return user if user.active and user.has_group('myndaris_guest_register.group_user') else False

    # === COMPUTE METHODS === #

    def _compute_overview(self):
        Stay = self.env['myndaris.guest.stay']
        Communication = self.env['myndaris.guest.communication']
        now = fields.Datetime.now()

        def count(model, domain):
            groups = model._read_group(
                [('property_id', 'in', self.ids), *domain], ['property_id'], ['__count'])
            return {guest_property.id: number for guest_property, number in groups}

        waiting = count(Stay, [('state', '=', 'waiting')])
        review = count(Stay, [('state', '=', 'review')])
        todo = count(Communication, [
            ('done_at', '=', False), ('due_at', '<=', now + timedelta(hours=DEADLINE_HOURS))])
        late = count(Communication, [('done_at', '=', False), ('due_at', '<', now)])
        for guest_property in self:
            start, end = guest_property._get_today()
            guest_property.arrival_count = Stay.search_count([
                ('property_id', '=', guest_property.id),
                ('state', '!=', 'cancel'),
                ('checkin', '>=', start),
                ('checkin', '<', end),
            ]) if guest_property.id else 0
            guest_property.waiting_count = waiting.get(guest_property.id, 0)
            guest_property.review_count = review.get(guest_property.id, 0)
            guest_property.todo_count = todo.get(guest_property.id, 0)
            guest_property.late_count = late.get(guest_property.id, 0)

    # === CONSTRAINTS === #

    @api.constrains('warning_hours', 'auto_send_days', 'room_count', 'checkin_hour', 'checkout_hour')
    def _check_numbers(self):
        for guest_property in self:
            if not 1 <= guest_property.warning_hours < DEADLINE_HOURS:
                raise ValidationError(_("The warning must be between 1 and 23 hours before the deadline."))
            if not 0 <= guest_property.auto_send_days <= 60:
                raise ValidationError(_("The link can be sent between 0 and 60 days before the arrival."))
            if guest_property.room_count < 0:
                raise ValidationError(_("The number of rooms cannot be negative."))
            if not all(0 <= hour < 24 for hour in (guest_property.checkin_hour, guest_property.checkout_hour)):
                raise ValidationError(_("The check-in and check-out times must be between 00:00 and 23:59."))

    @api.constrains('retention_months', 'activity_type')
    def _check_retention_months(self):
        for guest_property in self:
            months = guest_property.retention_months
            if guest_property.activity_type == 'professional' and months < LEGAL_RETENTION_MONTHS:
                raise ValidationError(_(
                    "Professional hosts must keep the register for three years (36 months) from the end "
                    "of the stay: article 5.3 of Royal Decree 933/2021."))
            if not 1 <= months <= 120:
                raise ValidationError(_("The data can be kept between 1 and 120 months."))

    @api.constrains('user_id', 'company_id')
    def _check_user_id(self):
        for guest_property in self:
            user = guest_property.user_id
            if user and not guest_property._can_be_responsible(user):
                raise ValidationError(_(
                    "%(user)s cannot be the responsible: they need access to Guest Register and to the "
                    "company %(company)s.",
                    user=user.name, company=guest_property.company_id.name))

    @api.onchange('company_id')
    def _onchange_company_id(self):
        """Propose the new company as the holder, unless the holder is an ordinary contact."""
        # sudo: only to know whether the holder is one of the companies.
        is_company = self.env['res.company'].sudo().search_count([('partner_id', '=', self.partner_id.id)], limit=1)
        if self.company_id and (is_company or not self.partner_id):
            self.partner_id = self.company_id.partner_id

    # === CRUD METHODS === #

    def write(self, vals):
        result = super().write(vals)
        if 'track_booking' in vals:
            self.stay_ids._sync_communications(in_time_only=True)
        return result

    # === ACTION METHODS === #

    def action_open_stays(self):
        """Open the stays of the property, with the filter given in the context."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_guest_register.guest_stay_action')
        context = {'search_default_property_id': self.id, 'default_property_id': self.id}
        stay_filter = self.env.context.get('guest_stay_filter')
        if stay_filter:
            context[f'search_default_{stay_filter}'] = 1
        action['context'] = context
        return action

    def action_open_communications(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_guest_register.guest_communication_action')
        action['context'] = {'search_default_property_id': self.id, 'search_default_todo': 1}
        return action

    def action_new_stay(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("New Stay"),
            'res_model': 'myndaris.guest.stay',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'context': {'default_property_id': self.id},
        }

    def action_install_languages(self):
        """Open the wizard of Odoo to add the languages in which the guest form is translated."""
        languages = self.env['res.lang'].with_context(active_test=False).search([
            ('code', 'in', ('es_ES', 'en_US', 'fr_FR', 'de_DE', 'it_IT', 'pt_PT', 'nl_NL')),
        ])
        website = self.website_id or self.company_id.website_id or self.env['website'].search([], limit=1)
        action = self.env['ir.actions.act_window']._for_xml_id('base.action_view_base_language_install')
        action['context'] = {
            'default_lang_ids': (languages - website.language_ids).ids,
            'default_website_ids': website.ids,
            'default_overwrite': False,
        }
        return action

    # === BUSINESS METHODS === #

    def _can_be_responsible(self, user):
        """Whether the user can take care of the stays of the property."""
        self.ensure_one()
        # sudo: only to check the permissions of the user, who may not be the current one.
        user_sudo = user.sudo()
        return (
            user_sudo.active
            and self.company_id in user_sudo.company_ids
            and user_sudo.has_group('myndaris_guest_register.group_user')
        )

    def _get_responsible(self):
        """Return who receives the warnings: the responsible or, without one, a manager.

        :rtype: res.users
        """
        self.ensure_one()
        managers = self.env.ref('myndaris_guest_register.group_manager').sudo().all_user_ids
        for user in [self.user_id, *managers.sorted('id')]:
            if user and self._can_be_responsible(user):
                return user
        return self.env['res.users']

    def _to_local(self, moment):
        """Return the date and time given in UTC, in the time zone of the property.

        :param datetime moment: naive date and time, as stored by Odoo
        :rtype: datetime
        """
        self.ensure_one()
        return fields.Datetime.context_timestamp(self.with_context(tz=self.tz or 'Europe/Madrid'), moment)

    def _to_utc(self, moment):
        """Return in UTC the naive date and time given in the time zone of the property."""
        self.ensure_one()
        return moment - self._to_local(moment).utcoffset()

    def _get_today(self):
        """Return the start and the end of the current day of the property, in UTC."""
        self.ensure_one()
        start = self._to_local(fields.Datetime.now()).replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
        return self._to_utc(start), self._to_utc(start + relativedelta(days=1))

    def _get_address(self):
        """Return the address in one line."""
        self.ensure_one()
        town = " ".join(filter(None, (self.zip, self.city)))
        return ", ".join(filter(None, (self.street, town, self.state_id.name)))
