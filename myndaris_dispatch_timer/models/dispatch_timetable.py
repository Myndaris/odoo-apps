import json
import math
import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import babel.dates
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.addons.base.models.res_partner import _tz_get
from odoo.exceptions import ValidationError
from odoo.tools import babel_locale_parse, format_date, format_time, get_lang

from ..tools import DAY, Closing, DispatchCalendar

# The hours of a day that an absence in the working calendar must take to close the business.
MIN_HOLIDAY = timedelta(hours=6)


class DispatchTimetable(models.Model):
    _name = 'myndaris.dispatch.timetable'
    _description = "Dispatch Timetable"
    _order = 'company_id, website_id, id'
    _check_company_auto = True

    def _default_tz(self):
        # The user who installs the modules is the system, which has no time zone.
        admin = self.env.ref('base.user_admin', raise_if_not_found=False)
        zones = (
            self.env.company.sudo().tz,
            self.env.context.get('tz'),
            self.env.user.tz,
            admin and admin.sudo().tz,
        )
        # UTC is the value that Odoo writes when nobody has chosen a time zone.
        return next((zone for zone in zones if zone and zone != 'UTC'), 'UTC')

    def _default_day_ids(self):
        return [
            fields.Command.create({
                'weekday': str(weekday),
                'dispatch': weekday < 5,
                'delivery': weekday < 5,
            })
            for weekday in range(7)
        ]

    published = fields.Boolean(
        string="Show in the Shop",
        copy=False,
        help="Check the days and hours with the preview before you turn it on: customers rely on them.")
    company_id = fields.Many2one(
        comodel_name='res.company', required=True, default=lambda self: self.env.company, index=True)
    website_id = fields.Many2one(
        comodel_name='website',
        ondelete='cascade',
        copy=False,
        domain="[('company_id', '=', company_id)]",
        check_company=True,
        index=True,
        help="If it is empty, the timetable is used in all the websites of the company that do not have"
             " their own one.")

    # Days
    tz = fields.Selection(
        selection=_tz_get, string="Time Zone of the Warehouse", required=True, default=_default_tz)
    local_time = fields.Char(string="Time There Now", compute='_compute_local_time')
    day_ids = fields.One2many(
        comodel_name='myndaris.dispatch.day',
        inverse_name='timetable_id',
        string="Days of the Week",
        default=_default_day_ids,
        copy=True,
    )
    holiday_ids = fields.One2many(
        comodel_name='myndaris.dispatch.holiday',
        inverse_name='timetable_id',
        string="Holidays",
        copy=True,
    )
    is_missing_holidays = fields.Boolean(compute='_compute_is_missing_holidays')

    # Preparation and transport
    preparation_days = fields.Integer(
        string="Days to Prepare Any Order",
        help="Dispatch days needed before an order can leave. With 0, it leaves on the same day if it is"
             " placed before the cut-off time. Products and categories can have their own days.")
    use_customer_lead = fields.Boolean(
        string="Use the Delivery Time of the Product",
        help="For the products without their own preparation days, use the delivery time of the product,"
             " counted in dispatch days.")
    has_customer_lead = fields.Boolean(compute='_compute_has_customer_lead')
    backorder_days = fields.Integer(
        string="Extra Days of Back Orders",
        help="Dispatch days that are added when a product is sold without stock. With 0, no date is"
             " shown for them.")
    transit_min = fields.Integer(string="Min. Transit Days", default=1)
    transit_max = fields.Integer(string="Max. Transit Days", default=2)
    use_delivery_methods = fields.Boolean(
        string="Use the Dates of the Delivery Methods",
        default=True,
        help="If the delivery method of the customer has its own estimated dates, show the same dates as"
             " in the checkout instead of counting the days in transit. Before the customer chooses"
             " one, it is the first method that delivers to the country of the customer.")
    zone_ids = fields.One2many(
        comodel_name='myndaris.dispatch.zone',
        inverse_name='timetable_id',
        string="Other Destinations",
        copy=True,
    )

    # Look
    on_product_page = fields.Boolean(string="On the Product Page", default=True)
    in_cart = fields.Boolean(string="In the Cart", default=True)
    in_orders = fields.Boolean(string="In the Confirmed Order", default=True)
    in_email = fields.Boolean(string="In the Order Email", default=True)
    display_mode = fields.Selection(
        selection=[
            ('countdown', "Live countdown"),
            ('time', "Text with the cut-off time"),
        ],
        string="Before the Cut-off, Show",
        default='countdown',
        required=True,
    )
    show_seconds = fields.Boolean(string="Count the Seconds Too")
    position = fields.Selection(
        selection=[
            ('price', "Below the price"),
            ('before_cart', "Above the Add to Cart button"),
            ('after_cart', "Below the Add to Cart button"),
        ],
        string="Position on the Product Page",
        default='after_cart',
        required=True,
    )
    style = fields.Selection(
        selection=[
            ('tint', "Highlighted with the color of the theme"),
            ('box', "Box with a border"),
            ('plain', "Only the text"),
        ],
        default='tint',
        required=True,
    )
    icon = fields.Selection(
        selection=[
            ('truck', "Truck"),
            ('clock', "Clock"),
            ('box', "Parcel"),
            ('calendar', "Calendar"),
            ('none', "No icon"),
        ],
        default='truck',
        required=True,
    )
    date_style = fields.Selection(
        selection=[
            ('long', "Tuesday, January 5"),
            ('short', "Tue, Jan 5"),
        ],
        string="Date Format",
        default='long',
        required=True,
    )

    # Texts. An empty one uses the default text, which is already translated.
    text_before = fields.Char(string="Before the Cut-off Time", translate=True)
    text_after = fields.Char(string="After the Cut-off Time", translate=True)
    text_closed = fields.Char(string="Day without Dispatch", translate=True)
    text_holiday = fields.Char(string="Holiday Text", translate=True)
    text_preparation = fields.Char(string="Order That Needs Preparation", translate=True)
    text_arrival = fields.Char(string="Estimated Arrival Text", translate=True)
    show_backorder = fields.Boolean(string="Say It for Back Orders", default=True)
    text_backorder = fields.Char(string="Back Order without a Date", translate=True)
    show_out_of_stock = fields.Boolean(string="Say It for Products out of Stock")
    text_out_of_stock = fields.Char(string="Product out of Stock", translate=True)
    show_service = fields.Boolean(string="Say It for Services")
    text_service = fields.Char(string="Service or Digital Product", translate=True)
    show_pickup = fields.Boolean(string="Say It for Orders to Collect")
    text_pickup = fields.Char(string="Order to Collect in the Store", translate=True)
    show_undated = fields.Boolean(string="Say It for Carts without a Date", default=True)
    text_undated = fields.Char(string="Cart with a Product without Date", translate=True)

    _transit_range = models.Constraint(
        'CHECK(transit_min >= 0 AND transit_max >= transit_min)',
        "The maximum number of transit days cannot be lower than the minimum.")
    _positive_days = models.Constraint(
        'CHECK(preparation_days >= 0 AND backorder_days >= 0)', "The days cannot be negative.")

    # === FORM === #

    @api.depends('website_id.name', 'company_id.name')
    def _compute_display_name(self):
        for timetable in self:
            timetable.display_name = timetable.website_id.name or self.env._(
                "All the websites of %s", timetable.company_id.name)

    @api.depends('tz')
    def _compute_local_time(self):
        now = fields.Datetime.now()
        for timetable in self:
            timetable.local_time = timetable.tz and babel.dates.format_datetime(
                timetable._to_local(now), 'EEEE HH:mm', locale=timetable._get_locale())

    @api.depends('holiday_ids.date_to', 'holiday_ids.yearly')
    def _compute_is_missing_holidays(self):
        today = fields.Date.context_today(self)
        for timetable in self:
            timetable.is_missing_holidays = not any(
                holiday.yearly or holiday.date_to and holiday.date_to >= today
                for holiday in timetable.holiday_ids)

    def _compute_has_customer_lead(self):
        self.has_customer_lead = 'sale_delay' in self.env['product.template']._fields

    @api.constrains('website_id', 'company_id')
    def _check_website_id(self):
        for timetable in self:
            if self.search_count([
                ('id', '!=', timetable.id),
                ('company_id', '=', timetable.company_id.id),
                ('website_id', '=', timetable.website_id.id),
            ], limit=1):
                raise ValidationError(self.env._(
                    "There is already a dispatch timetable for: %s", timetable.display_name))

    @api.constrains('published', 'day_ids')
    def _check_published(self):
        for timetable in self.filtered('published'):
            if not any(timetable.day_ids.mapped('dispatch')):
                raise ValidationError(self.env._(
                    "Choose at least one day on which orders leave before you show it in the shop."))
            if not any(timetable.day_ids.mapped('delivery')):
                raise ValidationError(self.env._(
                    "Choose at least one day on which orders arrive before you show it in the shop."))

    @api.model
    def action_open(self):
        """Open the timetable, or the list if there are several."""
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_dispatch_timer.dispatch_timetable_action')
        timetable = self.search([], limit=2)
        if len(timetable) == 1:
            action.update(res_id=timetable.id, views=[(False, 'form')], view_mode='form')
        return action

    def action_preview(self):
        self.ensure_one()
        return {
            'name': self.env._("What a Customer Would See"),
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.dispatch.preview',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_timetable_id': self.id},
        }

    def action_import_holidays(self):
        """Copy the public holidays of the working calendar of the company that are not here yet."""
        self.ensure_one()
        known_dates = {(holiday.date_from, holiday.date_to) for holiday in self.holiday_ids}
        values = []
        for leave in self._get_calendar_leaves():
            first_day, last_day = self._get_closed_days(leave.date_from, leave.date_to)
            if last_day < first_day or (first_day, last_day) in known_dates:
                continue
            known_dates.add((first_day, last_day))
            values.append({
                'timetable_id': self.id,
                'name': leave.name or self.env._("Holiday"),
                'date_from': first_day,
                'date_to': last_day,
            })
        self.env['myndaris.dispatch.holiday'].create(values)
        if values:
            message = self.env._("Holidays added from the working calendar: %s", len(values))
        else:
            message = self.env._("There are no new public holidays in the working calendar of the company.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success' if values else 'warning',
                'message': message,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def _get_closed_days(self, start, end):
        """Return the first and the last day on which an absence closes the business.

        The days of which it only takes some hours do not count. A holiday that was written in another
        time zone also has some hours of the day before or of the next one.

        :param datetime start: naive UTC datetime
        :param datetime end: naive UTC datetime
        :return: two dates. If no day is closed, the last one is before the first one
        """
        first_day = self._to_local(start).date()
        last_day = self._to_local(end).date()
        if min(end, self._from_local(first_day, 24)) - start < MIN_HOLIDAY:
            first_day += DAY
        if end - max(start, self._from_local(last_day, 0)) < MIN_HOLIDAY:
            last_day -= DAY
        return first_day, last_day

    def _get_calendar_leaves(self):
        """Return the future holidays of the company, not the absences of its employees.

        sudo: whoever manages the shop may not have access to the working calendars.
        """
        calendar = self.company_id.sudo().resource_calendar_id
        return self.env['resource.calendar.leaves'].sudo().search([
            ('resource_id', '=', False),
            ('company_id', '=', self.company_id.id),
            ('calendar_id', 'in', [False, calendar.id]),
            ('count_as', '=', 'absence'),
            ('date_to', '>=', fields.Datetime.now()),
        ])

    # === DATES === #

    @api.model
    def _get_for_website(self, website):
        """Return the timetable of a website or, if it has none, the one of its company."""
        timetables = self.search([
            ('company_id', '=', website.company_id.id),
            ('website_id', 'in', [website.id, False]),
        ])
        return timetables.filtered('website_id') or timetables

    def _to_local(self, moment):
        """Convert a naive UTC datetime to the time of the warehouse."""
        return moment.replace(tzinfo=UTC).astimezone(ZoneInfo(self.tz))

    def _from_local(self, day, hours):
        """Return the UTC datetime, without time zone, of a time of the warehouse.

        :param date day: the day
        :param float hours: 14.5 is half past two in the afternoon, and 24 is the end of the day
        """
        days, minutes = divmod(round(hours * 60), 24 * 60)
        moment = datetime.combine(
            day + days * DAY, time(*divmod(minutes, 60)), tzinfo=ZoneInfo(self.tz))
        return moment.astimezone(UTC).replace(tzinfo=None)

    def _get_cutoff(self, day):
        """Return the cut-off of a dispatch day, as a naive UTC datetime."""
        weekday = self.day_ids.filtered(lambda line: line.weekday == str(day.weekday()))
        return self._from_local(day, weekday.cutoff)

    def _get_dispatch_calendar(self, website=None):
        closings = self.holiday_ids._get_closings()
        vacation = website and website._myndaris_dt_get_vacation()
        if vacation:
            closings.append(Closing(
                '', vacation['start'].date(), vacation['back'] - DAY, False, False))
        return DispatchCalendar(
            {int(day.weekday) for day in self.day_ids if day.dispatch},
            {int(day.weekday) for day in self.day_ids if day.delivery},
            closings,
        )

    def _get_transit_days(self, country, state):
        """Return the minimum and the maximum days in transit to a destination.

        :return: an empty tuple if they are not known: the general ones are for the country of the
            company, and another country needs its own destination
        """
        for zone in self.zone_ids:
            if zone._includes(country, state):
                return zone.transit_min, zone.transit_max
        home_country = self.company_id.country_id
        if country and home_country and country != home_country:
            return ()
        return self.transit_min, self.transit_max

    def _get_delivery_method(self, website=None, country=None, state=None, order=None):
        """Return the delivery method of the order or, before there is one, the first one that the
        checkout would propose to the customer."""
        order = order and order.sudo()
        if order and order.carrier_id:
            return order.carrier_id
        partner = self.env['res.partner'].sudo().new({
            'country_id': country and country.id,
            'state_id': state and state.id,
            'zip': order.partner_shipping_id.zip if order else False,
        })
        # sudo: visitors cannot read the delivery methods.
        methods = self.env['delivery.carrier'].sudo()
        return next((method for method in methods.search([
            *methods._check_company_domain(self.company_id),
            ('is_published', '=', True),
            ('website_id', 'in', [False, website.id if website else False]),
            ('delivery_type', '!=', 'in_store'),
        ]) if method._match_address(partner)), methods)

    def _get_arrival(
        self, calendar, dispatch, now, website=None, country=None, state=None, order=None,
    ):
        """Return the first and the last day on which an order can arrive, or None twice."""
        method = self.use_delivery_methods and self._get_delivery_method(website, country, state, order)
        days = method and method._myndaris_dt_get_delivery_days(now)
        if days:
            # The customer can choose a day in the checkout.
            chosen_day = order and order.commitment_date and order.commitment_date.date()
            first, last = (chosen_day, chosen_day) if chosen_day in days else (days[0], days[-1])
            # Without an arrival before the dispatch: the checkout does not know the preparation days.
            return (first, last) if first >= dispatch else (None, None)

        days = [
            calendar.get_delivery_day(dispatch, transit)
            for transit in self._get_transit_days(country, state)
        ]
        return days if days and all(days) else (None, None)

    def _get_estimate(
        self, now=None, preparation=0, website=None, country=None, state=None, order=None,
    ):
        """Calculate when an order placed now leaves and arrives.

        :param datetime now: another moment, as a naive UTC datetime
        :param int preparation: dispatch days needed before the order can leave
        :return: an empty dict if the business does not ship; otherwise, a dict with:
            - situation: `before` or `after` the cut-off of today, `closed` (today is not a dispatch
              day), `holiday` or `preparation`
            - holiday: the name of the holiday of today
            - preparation: the days of preparation
            - now, cutoff: naive UTC datetimes. An order placed after the cut-off leaves later
            - today, dispatch, arrival_from, arrival_to: dates. The last two can be empty
            - expiry: the moment from which the message is different
        """
        self.ensure_one()
        now = now or fields.Datetime.now()
        today = self._to_local(now).date()
        calendar = self._get_dispatch_calendar(website)
        first_day = next(
            (day for day in calendar.iter_dispatch_days(today) if self._get_cutoff(day) > now), None)
        dispatch = first_day and calendar.get_dispatch_day(first_day, preparation)
        if not dispatch:
            return {}

        closing = calendar.get_closing(today)
        if preparation:
            situation = 'preparation'
        elif first_day == today:
            situation = 'before'
        elif today.weekday() not in calendar.dispatch_weekdays:
            situation = 'closed'
        elif closing:
            situation = 'holiday'
        else:
            situation = 'after'
        arrival_from, arrival_to = self._get_arrival(
            calendar, dispatch, now, website=website, country=country, state=state, order=order)
        cutoff = self._get_cutoff(first_day)
        return {
            'situation': situation,
            'holiday': closing and closing.name or '',
            'preparation': preparation,
            'now': now,
            'cutoff': cutoff,
            'today': today,
            'dispatch': dispatch,
            'arrival_from': arrival_from,
            'arrival_to': arrival_to,
            # Tomorrow, "tomorrow" is "today".
            'expiry': min(cutoff, self._from_local(today, 24)),
        }

    def _get_stock_status(self, days, shortage=''):
        """Return what can be said about a product that needs some days of preparation.

        :param str shortage: result of `product.template._myndaris_dt_get_shortage`
        """
        if shortage == 'out_of_stock':
            return {'kind': 'out_of_stock'}
        if shortage == 'backorder':
            if not self.backorder_days:
                return {'kind': 'backorder'}
            days += self.backorder_days
        return {'kind': 'ship', 'days': max(days, 0)}

    # === TEXTS === #

    def _get_text(self, name, **options):
        """Return one of the texts, without replacing its marks such as {dispatch}."""
        return (self[f'text_{name}'] or '').strip() or self._get_default_text(name, **options)

    def _get_default_text(self, name, country=None):
        _ = self.env._
        if name == 'before' and self.display_mode == 'time':
            return _("Order before {cutoff} and it ships today.")
        if name == 'arrival' and country and self.zone_ids:
            return _("Estimated arrival ({country}): {arrival}.")
        return {
            'before': _("Order within {countdown} and it ships today."),
            'after': _("Order now and it ships {dispatch}."),
            'closed': _("We do not ship today. Order now and it ships {dispatch}."),
            'holiday': _("Today is a holiday for us. Order now and it ships {dispatch}."),
            'preparation': _("It needs some preparation: order now and it ships {dispatch}."),
            'arrival': _("Estimated arrival: {arrival}."),
            'backorder': _("On back order: the dispatch date depends on our supplier."),
            'out_of_stock': _("Out of stock: there is no dispatch date for now."),
            'service': _("There is nothing to ship: this is a service or a digital product."),
            'pickup': _("You will collect this order in the store."),
            'undated': _(
                "Some products in your cart have no dispatch date yet, so we cannot estimate when the"
                " order arrives."),
        }[name]

    def _fill_text(self, text, estimate, country=None):
        """Replace the marks of a text with the values of an estimate."""
        strong = Markup('<strong>%s</strong>')
        marks = {
            'countdown': lambda: Markup(
                '<strong class="o_myndaris_dt_countdown text-nowrap" role="timer">%s</strong>'
            ) % self._format_countdown(estimate['cutoff'] - estimate['now']),
            'cutoff': lambda: strong % self._format_cutoff(estimate['cutoff'], country),
            'dispatch': lambda: strong % self._format_dispatch(estimate['dispatch'], estimate['today']),
            'arrival': lambda: estimate['arrival_from'] and strong % self._format_date_range(
                estimate['arrival_from'], estimate['arrival_to'], self.date_style) or '',
            'days': lambda: str(estimate['preparation']),
            'holiday': lambda: estimate['holiday'],
            'country': lambda: country.name if country else '',
        }
        html = escape(text)
        for mark, get_value in marks.items():
            if f'{{{mark}}}' in html:
                html = html.replace(f'{{{mark}}}', get_value())
        return html

    def _get_countdown_units(self):
        """Return the units of the countdown, from the longest one, with their seconds."""
        _ = self.env._
        units = [(86400, _("d")), (3600, _("h")), (60, _("min")), (1, _("s"))]
        return units if self.show_seconds else units[:-1]

    def _format_countdown(self, delta):
        units = self._get_countdown_units()
        smallest = units[-1][0]
        seconds = max(int(delta.total_seconds()), smallest)
        parts = []
        for size, label in units:
            value, seconds = divmod(seconds, size)
            if value or parts or size == smallest:
                parts.append(f'{value}\N{NO-BREAK SPACE}{label}')
        return ' '.join(parts)

    def _format_cutoff(self, cutoff, country=None):
        cutoff = self._to_local(cutoff).time()
        if cutoff == time(0):
            # The end of the day would be 0:00, which reads like a time that is already over.
            cutoff = time(23, 59)
        cutoff = format_time(self.env, cutoff, time_format='short')
        if not country or country == self.company_id.country_id or '/' not in self.tz:
            return cutoff
        # Customers of other countries may be in another time zone.
        return self.env._(
            "%(time)s (%(city)s time)", time=cutoff, city=self.tz.split('/')[-1].replace('_', ' '))

    def _format_dispatch(self, day, today):
        if day == today:
            return self.env._("today")
        if day == today + DAY:
            return self.env._("tomorrow")
        return self.env._("on %s", self._format_date(day, self.date_style))

    @api.model
    def _get_locale(self):
        return babel_locale_parse(get_lang(self.env).code)

    @api.model
    def _format_date(self, day, style='long'):
        """Write a date with its weekday and without its year, as it is usual in each language."""
        locale = self._get_locale()
        skeletons = locale.datetime_skeletons
        pattern = skeletons.get('MMMEd' if style == 'short' else 'MMMMEd') or skeletons.get('MMMEd')
        if not pattern:
            return format_date(self.env, day)
        pattern = pattern.pattern
        if style == 'long':
            # Four letters are the full name of the weekday (E or c) and of the month (M or L). The
            # text between quotes is literal.
            pattern = "'".join(
                part if index % 2 else re.sub(r'E+|c+|M{3,}|L{3,}', lambda name: name[0][0] * 4, part)
                for index, part in enumerate(pattern.split("'")))
        return babel.dates.format_date(day, pattern, locale=locale)

    @api.model
    def _format_date_range(self, first_day, last_day, style='long'):
        """Return the HTML of two dates, in which a line can only end between both of them."""
        days = [first_day] if first_day == last_day else [first_day, last_day]
        return Markup(' – ').join(
            Markup('<span class="text-nowrap">%s</span>') % self._format_date(day, style) for day in days)

    # === MESSAGE === #

    def _render_status(
        self, status, now=None, website=None, country=None, state=None, order=None, attributes=None,
    ):
        """Return the message of a product or of a cart.

        :param dict status: `kind` and, in some cases, `days` or `text`. The kinds are:
            - ship: there are dates, after some `days` of preparation
            - text: show this `text`
            - backorder, out_of_stock, service, pickup, undated: there are no dates, and the settings
              say whether there is a text
            - hidden: show nothing
        :param dict attributes: attributes of the element, that the script sends back to update it
        :return: the HTML of the message, or an empty text if there is nothing to show
        """
        self.ensure_one()
        kind = status['kind']
        values = {'timetable': self, 'attributes': dict(attributes or {}), 'arrival': ''}
        if kind == 'ship':
            estimate = self._get_estimate(
                now=now, preparation=status['days'], website=website, country=country, state=state,
                order=order)
            if not estimate:
                return ''
            values['message'] = self._fill_text(
                self._get_text(estimate['situation']), estimate, country)
            if estimate['arrival_from']:
                values['arrival'] = self._fill_text(
                    self._get_text('arrival', country=country), estimate, country)
            values['attributes'].update(self._get_countdown_attributes(estimate))
        elif kind == 'text':
            values['message'] = status['text']
        elif kind != 'hidden' and self[f'show_{kind}']:
            values['message'] = self._get_text(kind)
        if not values.get('message'):
            return ''
        return self.env['ir.ui.view']._render_template(
            'myndaris_dispatch_timer.dispatch_message', values)

    def _get_countdown_attributes(self, estimate):
        """Return what the script needs: seconds, because the clock of the visitor can be wrong."""
        now = estimate['now']
        return {
            'data-dt-now': int(now.replace(tzinfo=UTC).timestamp()),
            'data-dt-cutoff': int((estimate['cutoff'] - now).total_seconds()),
            # One more second, so that the next message is already another one.
            'data-dt-expiry': math.ceil((estimate['expiry'] - now).total_seconds()) + 1,
            'data-dt-units': json.dumps(self._get_countdown_units()),
        }
