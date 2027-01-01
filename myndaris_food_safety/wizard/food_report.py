from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date, format_datetime
from odoo.tools.misc import babel_locale_parse, get_lang

from babel.dates import get_day_names, get_month_names

# How many pieces of equipment fit side by side on a landscape page
EQUIPMENT_PER_TABLE = 6


class FoodReport(models.TransientModel):
    _name = 'myndaris.food.report'
    _description = "Food Safety Monthly Report"

    def _get_years(self):
        # The new year may already have started in the time zone of the premises
        year = (fields.Date.context_today(self) + relativedelta(days=1)).year
        return [(str(y), str(y)) for y in range(year, year - 6, -1)]

    def _get_months(self):
        names = get_month_names('wide', context='stand-alone', locale=babel_locale_parse(get_lang(self.env).code))
        return [(str(month), names[month].capitalize()) for month in range(1, 13)]

    def _get_today(self):
        return self.env['myndaris.food.site']._get_default_site()._get_working_day()

    site_id = fields.Many2one(
        'myndaris.food.site', "Premises", required=True, ondelete='cascade',
        default=lambda self: self.env['myndaris.food.site']._get_default_site())
    company_id = fields.Many2one(related='site_id.company_id')
    month = fields.Selection(
        _get_months, "Month", required=True, default=lambda self: str(self._get_today().month))
    year = fields.Selection(
        _get_years, "Year", required=True, default=lambda self: str(self._get_today().year))

    @api.constrains('month', 'year')
    def _check_period(self):
        for report in self:
            if report._get_first_day() > report.site_id._get_working_day():
                raise ValidationError(self.env._("This month has not started yet."))

    def action_print(self):
        self.ensure_one()
        return self.env.ref('myndaris_food_safety.action_report_food_month').report_action(self)

    # === DATA OF THE DOCUMENT === #

    def _get_first_day(self):
        return date(int(self.year), int(self.month), 1)

    def _get_title(self):
        return format_date(self.env, self._get_first_day(), date_format='LLLL yyyy').capitalize()

    def _get_report_file_name(self):
        self.ensure_one()
        return self.env._("Food safety - %(site)s - %(month)s", site=self.site_id.name, month=self._get_title())

    def _format(self, value):
        return format_datetime(self.env, value, tz=self.site_id._get_tz_name(), dt_format='short') if value else ''

    def _get_initials(self, records):
        """Short and different initials for each person, to write them inside the tables."""
        people = {}
        for name in sorted({name for name in records if name}):
            base = "".join(word[0] for word in name.split() if word[0].isalnum()).upper()[:3] or '?'
            initials, number = base, 2
            while initials in people.values():
                initials, number = f"{base}{number}", number + 1
            people[name] = initials
        return people

    def _get_report_data(self):
        """Everything that was registered in the month, ready for the document."""
        self.ensure_one()
        site = self.site_id
        first = self._get_first_day()
        last = first + relativedelta(months=1, days=-1)
        today = site._get_working_day()
        start, end = site._get_utc_bounds(first, last)
        domain = [('site_id', '=', site.id), ('date', '>=', start), ('date', '<', end)]

        def search(model, extra=()):
            return self.env[model].search([*domain, *extra], order='date, id')

        valid = [('is_void', '=', False)]
        readings = search('myndaris.food.reading', valid)
        cleanings = search('myndaris.food.cleaning', valid)
        receptions = search('myndaris.food.reception', valid)
        # The incidents put aside are printed too, crossed out
        incidents = search('myndaris.food.incident')
        initials = self._get_initials(readings.mapped('done_by') + cleanings.mapped('done_by'))
        weekdays = get_day_names('abbreviated', locale=babel_locale_parse(get_lang(self.env).code))
        days = [{
            'date': day,
            'number': day.day,
            'weekday': weekdays[day.weekday()].rstrip('.'),
            'open': site._is_open(day),
        } for day in (first + relativedelta(days=n) for n in range(last.day))]

        def cells(records, field):
            """{(item, date): records}, with the working days of the premises."""
            result = {}
            for record in records:
                result.setdefault((record[field], site._get_working_day(record.date)), []).append(record)
            return result

        def local_time(record):
            return site._to_local(record.date).strftime('%H:%M')

        def missing(item, day, records):
            """How many times a daily check was done, if it was not done as many times as planned: an honest
            register also shows what is missing."""
            is_due = (
                item._is_planned() and item.frequency == 'daily' and day['open']
                and item.start_date <= day['date'] < today)
            return (len(records), item.times_per_day) if is_due and len(records) < item.times_per_day else None

        reading_cells = cells(readings, 'equipment_id')
        equipment = (site.with_context(active_test=False).equipment_ids.filtered('active')
                     | readings.equipment_id).sorted(lambda item: (item.sequence, item.id))
        tables = []
        for index in range(0, len(equipment), EQUIPMENT_PER_TABLE):
            chunk = equipment[index:index + EQUIPMENT_PER_TABLE]
            tables.append({
                'equipment': chunk,
                'rows': [{
                    'day': day,
                    'cells': [{
                        'readings': [{
                            'time': local_time(reading),
                            'value': reading._get_value_text(),
                            'wrong': reading.is_out_of_range,
                            'who': initials.get(reading.done_by, ''),
                            'corrected': reading.is_corrected,
                            'late': reading.is_late,
                        } for reading in found],
                        'missing': missing(item, day, found),
                    } for item, found in ((item, reading_cells.get((item, day['date']), [])) for item in chunk)],
                } for day in days],
            })

        cleaning_cells = cells(cleanings, 'task_id')
        tasks = (site.task_ids.filtered('area_id.active') | cleanings.task_id).sorted(
            lambda task: (task.area_id.sequence, task.area_id.id, task.sequence, task.id))
        areas = [{
            'name': area.name,
            'tasks': [{
                'name': task.name,
                'when': task.frequency_text,
                'cells': [{
                    'cleanings': [{
                        'time': local_time(cleaning),
                        'who': initials.get(cleaning.done_by, ''),
                        'mark': ("*" if cleaning.is_corrected else "") + ("+" if cleaning.is_late else ""),
                    } for cleaning in found],
                    'missing': missing(task, day, found),
                } for day, found in ((day, cleaning_cells.get((task, day['date']), [])) for day in days)],
            } for task in area_tasks],
        } for area, area_tasks in tasks.grouped('area_id').items()]

        corrections = self.env['myndaris.food.correction'].search([
            ('site_id', '=', site.id), '|',
            '&', ('record_date', '>=', start), ('record_date', '<', end),
            '&', ('create_date', '>=', start), ('create_date', '<', end),
        ], order='create_date, id')
        valid_incidents = incidents.filtered(lambda incident: not incident.is_void)
        return {
            'site': site,
            'company': site.company_id,
            'title': self._get_title(),
            'period': f"{format_date(self.env, first)} - {format_date(self.env, last)}",
            'printed': format_datetime(self.env, fields.Datetime.now(), tz=site._get_tz_name(), dt_format='short'),
            'days': days,
            'tables': tables,
            'areas': areas,
            'receptions': receptions,
            'incidents': incidents,
            'corrections': corrections,
            'initials': [(value, name) for name, value in initials.items()],
            'summary': [
                (self.env._("Temperatures"), len(readings)),
                (self.env._("Out of range"), len(readings.filtered('is_out_of_range'))),
                (self.env._("Cleaning tasks"), len(cleanings)),
                (self.env._("Goods received"), len(receptions)),
                (self.env._("Incidents"), len(valid_incidents)),
                (self.env._("Still open"), len(valid_incidents.filtered(lambda incident: incident.state == 'open'))),
            ],
        }
