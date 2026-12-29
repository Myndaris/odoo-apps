from odoo import api, models


class ResourceCalendar(models.Model):
    _inherit = 'resource.calendar'

    def write(self, vals):
        # The working hours are edited from this form, so their changes also come through here.
        result = super().write(vals)
        self._clear_business_hours_pages()
        return result

    def unlink(self):
        # The database empties the field of the websites by itself, without calling their write().
        is_used = self.env['website']._has_business_closing_notices(self)
        result = super().unlink()
        if is_used:
            self.env.registry.clear_cache('templates')
        return result

    def _clear_business_hours_pages(self):
        """ Forget the pages kept for visitors, that include the opening hours in the closing notices. """
        if self.env['website']._has_business_closing_notices(self):
            self.env.registry.clear_cache('templates')


class ResourceCalendarAttendance(models.Model):
    _inherit = 'resource.calendar.attendance'

    @api.model_create_multi
    def create(self, vals_list):
        attendances = super().create(vals_list)
        attendances.calendar_id._clear_business_hours_pages()
        return attendances

    def write(self, vals):
        # Before and after, because the line can be moved to another schedule.
        self.calendar_id._clear_business_hours_pages()
        result = super().write(vals)
        self.calendar_id._clear_business_hours_pages()
        return result

    def unlink(self):
        calendars = self.calendar_id
        result = super().unlink()
        calendars._clear_business_hours_pages()
        return result
