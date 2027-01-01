import base64
import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, format_time

from odoo.addons.base.models.res_partner import _tz_get

_logger = logging.getLogger(__name__)

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
RECORD_MODELS = (
    'myndaris.food.incident', 'myndaris.food.reading', 'myndaris.food.cleaning', 'myndaris.food.reception')
REMINDER_TYPE = 'myndaris_food_safety.mail_activity_type_reminder'
# Records removed by each run of the scheduled action, so that it never takes too long
PURGE_LIMIT = 5000


class FoodSite(models.Model):
    _name = 'myndaris.food.site'
    _description = "Food Safety Premises"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence, id'

    name = fields.Char("Name", required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', "Company", required=True, index=True, default=lambda self: self.env.company)
    address = fields.Char(
        "Address", help="Printed on the reports for inspections. Your customers also see it on the public allergen "
                        "page, if several premises have one.")
    responsible_id = fields.Many2one(
        'res.users', "Person in charge", domain=[('share', '=', False)], tracking=True,
        default=lambda self: self.env.user,
        help="Receives the daily reminder and the incidents to check.")
    tz = fields.Selection(
        _tz_get, "Time zone", help="Leave it empty to use the time zone of the person in charge.")
    mon = fields.Boolean("Mon", default=True)
    tue = fields.Boolean("Tue", default=True)
    wed = fields.Boolean("Wed", default=True)
    thu = fields.Boolean("Thu", default=True)
    fri = fields.Boolean("Fri", default=True)
    sat = fields.Boolean("Sat", default=True)
    sun = fields.Boolean("Sun", default=True)
    closure_ids = fields.One2many('myndaris.food.closure', 'site_id', "Closed dates")
    day_end = fields.Float(
        "The day ends at", default=0.0,
        help="Until this time, what is registered after midnight still counts for the day before. If you close "
             "late at night, write for example 05:00.")
    equipment_ids = fields.One2many('myndaris.food.equipment', 'site_id', "Equipment", copy=True)
    area_ids = fields.One2many('myndaris.food.area', 'site_id', "Cleaning areas", copy=True)
    task_ids = fields.One2many('myndaris.food.task', 'site_id', "Cleaning tasks", copy=False)

    reminder = fields.Boolean(
        "Daily reminder", default=True,
        help="If something is still pending at this time, the person in charge gets an activity in Odoo. No email is sent.")
    reminder_time = fields.Float("Reminder time", default=20.0)
    last_reminder_date = fields.Date(readonly=True, copy=False)
    keep_months = fields.Selection([
        ('0', "Forever"),
        ('12', "1 year"),
        ('24', "2 years"),
        ('36', "3 years"),
        ('60', "5 years"),
    ], "Keep the records", required=True, default='0', tracking=True,
        help="Older records are deleted for good, with their corrections. The records show the names of the "
             "staff: do not keep them longer than your rules ask for.")

    allergen_page = fields.Boolean("Public allergen page", copy=False)
    allergen_note = fields.Text(
        "Text on the allergen page", translate=True,
        help="Leave it empty to show the standard text, translated into the languages of your website.")
    allergen_credit = fields.Boolean(
        "Show a small \"Powered by Myndaris\" link", copy=False,
        help="At the bottom of the public allergen page. Optional.")
    website_id = fields.Many2one(
        'website', "Website", ondelete='set null',
        help="Leave it empty to show the page on all the websites of the company.")
    allergen_page_url = fields.Char("Address of the page", compute='_compute_allergen_page_url')

    pending_count = fields.Integer("Pending today", compute='_compute_pending_count')
    open_incident_count = fields.Integer("Open incidents", compute='_compute_open_incident_count')

    @api.depends('name', 'website_id', 'company_id.website_id')
    def _compute_allergen_page_url(self):
        for site in self:
            # sudo: the settings of the company and of its website
            website = site.sudo().website_id or site.sudo().company_id.website_id
            site.allergen_page_url = (
                site.get_base_url() + site._get_allergen_path() if website and site.id and site.name else False)

    def _compute_pending_count(self):
        for site in self:
            site.pending_count = site._get_day_plan()['pending'] if site.id else 0

    def _compute_open_incident_count(self):
        counts = {site.id: count for site, count in self.env['myndaris.food.incident']._read_group(
            [('site_id', 'in', self.ids), ('state', '=', 'open'), ('is_void', '=', False)], ['site_id'], ['__count'])}
        for site in self:
            site.open_incident_count = counts.get(site.id, 0)

    @api.constrains('reminder', 'reminder_time', 'day_end')
    def _check_times(self):
        for site in self:
            if not 0 <= site.reminder_time < 24:
                raise ValidationError(self.env._("The reminder time must be between 00:00 and 23:59."))
            if not 0 <= site.day_end <= 12:
                raise ValidationError(self.env._("The day can end between 00:00 and 12:00."))
            # The scheduled action runs every half an hour: later than this, the reminder could be missed
            if site.reminder and site._get_reminder_delay() > 23:
                raise ValidationError(self.env._("The reminder must be at least one hour before the day ends."))

    @api.constrains('responsible_id')
    def _check_responsible(self):
        for site in self:
            if site.responsible_id.active and not site._has_food_access(site.responsible_id):
                raise ValidationError(self.env._(
                    "%s has no access to Food Safety. Give them access first in Settings, Users.",
                    site.responsible_id.name))

    def write(self, vals):
        if 'company_id' in vals and any(site.company_id.id != vals['company_id'] for site in self) and self._has_records():
            raise UserError(self.env._("Premises with records cannot be moved to another company."))
        return super().write(vals)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if not (default or {}).get('name'):
            for site, vals in zip(self, vals_list):
                vals['name'] = self.env._("%s (copy)", site.name)
        return vals_list

    def _has_records(self):
        # sudo: all the records count, whoever registered them
        return any(
            self.env[model].sudo().search_count([('site_id', 'in', self.ids)], limit=1) for model in RECORD_MODELS)

    @api.model
    def _get_default_site(self):
        return self.search([('company_id', '=', self.env.company.id)], limit=1)

    @api.model
    def _has_food_access(self, user):
        return user.active and user.has_group('myndaris_food_safety.group_food_user')

    # === DATES === #

    def _get_tz_name(self):
        # sudo: the time zone of other users
        return self.tz or self.responsible_id.sudo().tz or self.env.user.tz or 'UTC'

    def _to_local(self, value):
        """A date and time of the database in the time zone of the premises."""
        return value.replace(tzinfo=ZoneInfo('UTC')).astimezone(ZoneInfo(self._get_tz_name()))

    def _get_day_end(self):
        return timedelta(minutes=round(self.day_end * 60))

    def _to_working_time(self, value):
        """A date and time of the database, counted from the start of the working day: its date is the day it
        belongs to, and its time how long ago that day started."""
        return self._to_local(value).replace(tzinfo=None) - self._get_day_end()

    def _get_working_day(self, value=None):
        """The working day of a date and time of the database, now by default."""
        return self._to_working_time(value or fields.Datetime.now()).date()

    def _get_utc_bounds(self, first, last):
        """Start of the first working day and end of the last one, as stored in the database."""
        tz = ZoneInfo(self._get_tz_name())
        return tuple(
            (datetime.combine(day, time.min) + self._get_day_end())
            .replace(tzinfo=tz).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
            for day in (first, last + timedelta(days=1)))

    def _get_reminder_delay(self):
        """Hours from the start of the working day to the reminder."""
        return (self.reminder_time - self.day_end) % 24

    def _is_open(self, day):
        return self[DAYS[day.weekday()]] and not any(
            closure.date_from <= day <= closure.date_to for closure in self.closure_ids)

    # === WHAT IS PENDING === #

    def _get_schedule_status(self, items, model, field, day):
        """How the equipment or the tasks are doing on a date: {item: {done, last, left, since}}."""
        start, end = self._get_utc_bounds(day, day)
        domain = [(field, 'in', items.ids), ('is_void', '=', False), ('date', '<', end)]
        last = dict(self.env[model]._read_group(domain, [field], ['date:max']))
        done = dict(self.env[model]._read_group([*domain, ('date', '>=', start)], [field], ['__count']))
        is_open = self._is_open(day)
        result = {}
        for item in items:
            last_day = self._get_working_day(last[item]) if item in last else None
            left, since = item._get_pending(day, done.get(item, 0), last_day) if is_open else (0, None)
            result[item] = {'done': done.get(item, 0), 'last_day': last_day, 'left': left, 'since': since}
        return result

    def _get_day_plan(self, day=None):
        """What has to be done on a date (today by default) and what is still pending."""
        self.ensure_one()
        day = day or self._get_working_day()
        equipment = self._get_schedule_status(self.equipment_ids, 'myndaris.food.reading', 'equipment_id', day)
        tasks = self._get_schedule_status(
            self.task_ids.filtered('area_id.active'), 'myndaris.food.cleaning', 'task_id', day)
        return {
            'day': day,
            'equipment': equipment,
            'tasks': tasks,
            'pending_equipment': sum(status['left'] for status in equipment.values()),
            'pending_tasks': sum(status['left'] for status in tasks.values()),
            'pending': sum(status['left'] for group in (equipment, tasks) for status in group.values()),
        }

    # === TODAY SCREEN === #

    @api.model
    def get_board(self, site_id=False):
        """Everything that the Today screen shows."""
        sites = self.search([('company_id', 'in', self.env.companies.ids)])
        site = sites.filtered(lambda s: s.id == site_id) or sites[:1]
        board = {
            'sites': [{'id': s.id, 'name': s.name} for s in sites],
            'is_manager': self.env.user.has_group('myndaris_food_safety.group_food_manager'),
            'user_name': self.env.user.name,
        }
        return {**board, 'site_id': site.id, **(site._get_board_data() if site else {})}

    def _get_board_data(self):
        self.ensure_one()
        plan = self._get_day_plan()
        start, end = self._get_utc_bounds(plan['day'], plan['day'])
        today = [('site_id', '=', self.id), ('date', '>=', start), ('date', '<', end), ('is_void', '=', False)]
        readings = self.env['myndaris.food.reading'].search(today).grouped('equipment_id')
        cleanings = self.env['myndaris.food.cleaning'].search(today).grouped('task_id')
        incidents = self.env['myndaris.food.incident'].search(
            [('site_id', '=', self.id), ('state', '=', 'open'), ('is_void', '=', False)], limit=20)
        staff = self.env['myndaris.food.staff'].search([('company_id', '=', self.company_id.id)]).filtered(
            lambda person: not person.site_ids or self in person.site_ids)

        def record_text(record):
            return self.env._("%(time)s, %(person)s", person=record.done_by or '', time=format_time(
                self.env, record.date, tz=self._get_tz_name(), time_format='short'))

        equipment = []
        for item, status in plan['equipment'].items():
            last = readings.get(item, self.env['myndaris.food.reading'])[:1]
            equipment.append({
                'id': item.id,
                'name': item.name,
                'type': item.equipment_type,
                'unit': '%' if item.unit == 'polar' else dict(item._fields['unit'].selection)[item.unit],
                'limit_type': item.limit_type,
                'limit_min': item.limit_min,
                'limit_max': item.limit_max,
                'limit_text': item.limit_text,
                'instructions': item.instructions or '',
                'when': item.frequency_text,
                'daily': item.frequency == 'daily',
                'done': status['done'],
                'left': status['left'],
                'last_value': last.value if last else False,
                'last_text': last._get_value_text() if last else '',
                'last_by': record_text(last) if last else '',
                'last_wrong': last.is_out_of_range,
            })
        areas = []
        planned = self.env['myndaris.food.task'].browse([task.id for task in plan['tasks']])
        for area, tasks in planned.grouped('area_id').items():
            areas.append({
                'id': area.id,
                'name': area.name,
                'tasks': [{
                    'id': task.id,
                    'name': task.name,
                    'when': task.frequency_text,
                    'product': task.product_used or '',
                    'instructions': task.instructions or '',
                    'left': status['left'],
                    'late_since': format_date(self.env, status['since'])
                        if status['since'] and status['since'] < plan['day'] else '',
                    'manual': task.frequency == 'manual',
                    'done': [record_text(record) for record in cleanings.get(task, [])],
                } for task, status in ((task, plan['tasks'][task]) for task in tasks)],
            })
        user_staff = staff.filtered(lambda person: person.user_id == self.env.user)[:1]
        return {
            'is_open': self._is_open(plan['day']),
            'day': format_date(self.env, plan['day'], date_format='full'),
            'staff': [{'id': person.id, 'name': person.name} for person in staff],
            'user_staff_id': user_staff.id,
            'equipment': equipment,
            'areas': areas,
            'pending': plan['pending'],
            'total': plan['pending'] + sum(
                min(status['done'], item.times_per_day) if item.frequency == 'daily' else min(status['done'], 1)
                for group in (plan['equipment'], plan['tasks']) for item, status in group.items()
                if item.frequency != 'manual'),
            'receptions': self.env['myndaris.food.reception'].search_count(today),
            'incidents': [{
                'id': incident.id,
                'name': incident.name,
                'date': format_date(self.env, self._to_local(incident.date).date()),
            } for incident in incidents],
        }

    @api.model
    def board_save_reading(self, equipment_id, value, staff_id=False, corrective_action=False):
        """Register a temperature from the Today screen and return the screen up to date."""
        equipment = self.env['myndaris.food.equipment'].browse(equipment_id)
        self.env['myndaris.food.reading'].create({
            'equipment_id': equipment.id,
            'value': value,
            'staff_id': staff_id,
            'corrective_action': corrective_action,
        })
        return self.get_board(equipment.site_id.id)

    @api.model
    def board_save_cleaning(self, task_ids, staff_id=False):
        """Register the chosen cleaning tasks as done and return the screen up to date."""
        tasks = self.env['myndaris.food.task'].browse(task_ids)
        self.env['myndaris.food.cleaning'].create(
            [{'task_id': task.id, 'staff_id': staff_id} for task in tasks])
        return self.get_board(tasks.site_id[:1].id)

    # === REMINDERS AND CLEANING OF OLD RECORDS === #

    def _close_reminder(self):
        """Mark the reminder as done as soon as nothing is pending."""
        for site in self:
            # sudo: the reminder belongs to the person in charge, not to who finishes the work
            reminders = site.sudo().activity_ids.filtered(
                lambda activity: activity.activity_type_id == self.env.ref(REMINDER_TYPE, raise_if_not_found=False))
            if reminders and not site._get_day_plan()['pending']:
                reminders.unlink()

    @api.model
    def _cron_send_reminders(self):
        """Once a day, at the time chosen for each premises, remind what is still pending."""
        for site in self.search([]):
            now = site._to_working_time(fields.Datetime.now())
            today = now.date()
            old = site.activity_ids.filtered(lambda activity: activity.activity_type_id == self.env.ref(REMINDER_TYPE))
            old.filtered(lambda activity: activity.date_deadline < today).unlink()
            user = site.responsible_id
            if (
                not site.reminder or not user or not site._has_food_access(user)
                or site.last_reminder_date == today or now.hour + now.minute / 60 < site._get_reminder_delay()
            ):
                continue
            site.last_reminder_date = today
            plan = site._get_day_plan(today)
            if plan['pending']:
                site = site.with_context(lang=user.lang, mail_activity_quick_update=True)
                site.activity_schedule(
                    REMINDER_TYPE, date_deadline=today, user_id=user.id, summary=site.env._(
                        "Pending today: %(temperatures)s temperatures and %(tasks)s cleaning tasks",
                        temperatures=plan['pending_equipment'], tasks=plan['pending_tasks']))

    @api.model
    def _cron_delete_old_records(self):
        """Delete for good the records older than the time chosen for each premises."""
        for site in self.with_context(active_test=False).search([('keep_months', '!=', '0')]):
            limit_date = fields.Datetime.now() - relativedelta(months=int(site.keep_months))
            total = 0
            for model in RECORD_MODELS:
                records = self.env[model].search(
                    [('site_id', '=', site.id), ('date', '<', limit_date)], limit=PURGE_LIMIT)
                self.env['myndaris.food.correction'].search(
                    [('res_model', '=', model), ('res_id', 'in', records.ids)]).unlink()
                total += len(records)
                records.unlink()
            if total:
                site.message_post(body=self.env._(
                    "%(count)s records dated before %(date)s have been deleted, as chosen in "
                    "\"Keep the records\".", count=total, date=format_date(self.env, limit_date)))
                _logger.info("Food Safety: %s old records deleted in premises %s", total, site.id)

    # === ALLERGEN PAGE === #

    @api.model
    def _get_public_sites(self, website):
        """The premises with an allergen page on a website."""
        # sudo: visitors have no access to the premises
        return self.sudo().search([
            ('allergen_page', '=', True), '|', ('website_id', '=', website.id),
            '&', ('website_id', '=', False), ('company_id', '=', website.sudo().company_id.id)])

    def _get_allergen_path(self):
        self.ensure_one()
        return f"/food-allergens/{self.env['ir.http']._slug((self.id, self.name))}"

    def _get_published_dishes(self):
        """The dishes that can be shown to customers: only those with their allergens checked."""
        self.ensure_one()
        return self.env['myndaris.food.dish'].search([
            ('company_id', '=', self.company_id.id), ('is_public', '=', True), ('is_checked', '=', True),
            '|', ('site_ids', '=', False), ('site_ids', 'in', self.ids)])

    def _get_allergen_qr(self):
        """The QR code of the public page, as an image that can be written inside a document."""
        self.ensure_one()
        image = self.env['ir.actions.report'].barcode('QR', self.allergen_page_url, width=600, height=600)
        return f"data:image/png;base64,{base64.b64encode(image).decode()}"

    # === BUTTONS === #

    def action_open_allergen_page(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self._get_allergen_path(), 'target': 'new'}

    def action_print_allergen_poster(self):
        if not all(site.allergen_page and site.allergen_page_url for site in self):
            raise UserError(self.env._("Turn on the public allergen page before printing its QR code."))
        return self.env.ref('myndaris_food_safety.action_report_allergen_poster').report_action(self)

    def action_open_incidents(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_food_safety.action_food_incident')
        return {
            **action,
            'domain': [('site_id', '=', self.id)],
            'context': {'default_site_id': self.id, 'search_default_open': 1},
        }

    def action_open_today(self):
        self.ensure_one()
        action = self.env['ir.actions.client']._for_xml_id('myndaris_food_safety.action_food_board')
        return {**action, 'params': {'site_id': self.id}}
