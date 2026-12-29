import json
from datetime import timedelta

from markupsafe import Markup
from pytz import utc

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.http import request

# Days of opening hours sent to the browser, for pages that stay open or are cached.
SCHEDULE_DAYS = 8
MAX_OFFSET = 400


class Website(models.Model):
    _inherit = 'website'

    contact_buttons_enabled = fields.Boolean(string="Contact Buttons", default=True)
    contact_buttons_position = fields.Selection(
        [('right', "Bottom right"), ('left', "Bottom left")],
        string="Contact Buttons Position", default='right')
    contact_buttons_offset = fields.Integer(
        string="Distance to the Bottom (px)", default=24)
    contact_buttons_show_labels = fields.Boolean(string="Show the Text Next to the Icon")
    contact_buttons_calendar_id = fields.Many2one(
        'resource.calendar', string="Opening Hours", ondelete='set null')

    @api.constrains('contact_buttons_offset')
    def _check_contact_buttons_offset(self):
        for website in self:
            if not 0 <= website.contact_buttons_offset <= MAX_OFFSET:
                raise ValidationError(_(
                    "The distance to the bottom must be between 0 and %s pixels.", MAX_OFFSET))

    @api.constrains('contact_buttons_calendar_id')
    def _check_contact_buttons_calendar(self):
        # sudo: whoever changes the website may have no access to the working schedules.
        for calendar in self.sudo().contact_buttons_calendar_id:
            if not self._has_opening_times(calendar):
                raise ValidationError(_(
                    "The opening hours need a working schedule with the start and end time of each day, "
                    "and \"%s\" does not have them.", calendar.name))

    @api.model
    def _has_opening_times(self, calendar):
        """ Return whether the schedule says when each day starts and ends, not only how many hours it has. """
        return not calendar.flexible_hours and not calendar.duration_based

    @api.model
    def _is_contact_buttons_schedule(self, calendars):
        """ Return whether a website uses one of these schedules as opening hours. """
        # sudo: whoever edits the schedules may have no access to the websites.
        return bool(self.sudo().search_count([('contact_buttons_calendar_id', 'in', calendars.ids)], limit=1))

    @api.model
    def _clear_contact_buttons_schedule(self):
        """ Forget the pages kept for visitors, that include the opening hours of the buttons. """
        # sudo: whoever edits the schedule or the days off may have no access to the websites.
        if self.sudo().search_count([('contact_buttons_calendar_id', '!=', False)], limit=1):
            self.env.registry.clear_cache('templates')

    def _get_contact_buttons_intervals(self):
        """ Return the coming opening intervals as [start, end] timestamps, or None without a usable schedule. """
        self.ensure_one()
        # sudo: visitors cannot read working schedules; only opening times are exposed.
        website = self.sudo()
        calendar = website.contact_buttons_calendar_id
        # A schedule can lose its times after being chosen. Odoo would then place its hours around
        # noon: nobody has chosen those opening hours, so they are not used.
        if not calendar or not self._has_opening_times(calendar):
            return None
        start = fields.Datetime.now().replace(tzinfo=utc)
        # Days off without a schedule belong to a whole company: keep only those of the website.
        leaves_domain = [
            ('time_type', '=', 'leave'),
            '|', ('calendar_id', '!=', False), ('company_id', '=', website.company_id.id),
        ]
        intervals = calendar._work_intervals_batch(
            start, start + timedelta(days=SCHEDULE_DAYS), domain=leaves_domain)[False]
        # round(): a day that ends at 24:00 is stored as 23:59:59.999999.
        return [[round(begin.timestamp()), round(end.timestamp())] for begin, end, _records in intervals]

    def _get_contact_buttons_page(self, main_object, title):
        """ Return the name and the address of the page being viewed, for the prepared message. """
        self.ensure_one()
        if not request:
            return self.name, self.get_base_url()
        # Canonical address: without the query string, that could hold access tokens or searches.
        url = self.env['ir.http']._url_localized(
            lang_code=request.lang.code, canonical_domain=self.get_base_url())
        if request.httprequest.path == '/':
            return self.name, url
        name = title
        if not name and isinstance(main_object, models.BaseModel) and len(main_object) == 1 \
                and 'name' in main_object:
            name = main_object.name
        if hasattr(name, '__html__'):
            # A title written as the content of a t-set is HTML: "R&amp;D" has to be read as "R&D".
            name = Markup(name).unescape()
        return ' '.join(str(name or self.name).split()), url

    def _get_contact_buttons_values(self, main_object=None, title=None):
        """ Return the values of the floating buttons of the current page, or False without buttons. """
        self.ensure_one()
        if not self.contact_buttons_enabled:
            return False
        # sudo: visitors have no access to the model; only the published values are rendered.
        buttons = self.env['myndaris.contact.button'].sudo().search(self.website_domain())
        if not buttons:
            return False
        page_name, page_url = self._get_contact_buttons_page(main_object, title)
        intervals = None
        if any(buttons.mapped('follow_schedule')):
            intervals = self._get_contact_buttons_intervals()
        now = fields.Datetime.now().replace(tzinfo=utc).timestamp()
        is_open = intervals is None or any(begin <= now < end for begin, end in intervals)
        items = []
        for button in buttons:
            scheduled = intervals is not None and button.follow_schedule
            items.append(dict(
                button._get_render_values(page_name, page_url),
                scheduled=scheduled,
                hidden=scheduled and not is_open,
            ))
        return {
            'buttons': items,
            'hidden': all(item['hidden'] for item in items),
            'intervals': json.dumps(intervals) if intervals is not None else None,
            'position': self.contact_buttons_position or 'right',
            'offset': self.contact_buttons_offset,
            'show_labels': self.contact_buttons_show_labels,
            'title': _("Contact"),
        }
