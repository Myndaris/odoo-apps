from odoo import api, models


class ResourceCalendar(models.Model):
    _inherit = 'resource.calendar'

    def write(self, vals):
        # The working hours are edited from this form, so their changes also come through here.
        result = super().write(vals)
        self.env['website']._clear_contact_buttons_schedule()
        return result

    def unlink(self):
        # The database empties the field of the websites by itself, without calling their write().
        is_used = self.env['website']._is_contact_buttons_schedule(self)
        result = super().unlink()
        if is_used:
            self.env.registry.clear_cache('templates')
        return result


class ResourceCalendarAttendance(models.Model):
    _inherit = 'resource.calendar.attendance'

    @api.model_create_multi
    def create(self, vals_list):
        attendances = super().create(vals_list)
        attendances._clear_contact_buttons_schedule()
        return attendances

    def write(self, vals):
        # Before and after, because the line can be moved to another schedule.
        self._clear_contact_buttons_schedule()
        result = super().write(vals)
        self._clear_contact_buttons_schedule()
        return result

    def unlink(self):
        calendars = self.calendar_id
        result = super().unlink()
        if self.env['website']._is_contact_buttons_schedule(calendars):
            self.env.registry.clear_cache('templates')
        return result

    def _clear_contact_buttons_schedule(self):
        """ Working hours can also be changed outside the form of their schedule. """
        if self.env['website']._is_contact_buttons_schedule(self.calendar_id):
            self.env.registry.clear_cache('templates')


class ResourceCalendarLeaves(models.Model):
    _inherit = 'resource.calendar.leaves'

    @api.model_create_multi
    def create(self, vals_list):
        leaves = super().create(vals_list)
        leaves._clear_contact_buttons_schedule()
        return leaves

    def write(self, vals):
        result = super().write(vals)
        self._clear_contact_buttons_schedule()
        return result

    def unlink(self):
        self._clear_contact_buttons_schedule()
        return super().unlink()

    def _clear_contact_buttons_schedule(self):
        """ The time off of a person does not change the opening hours: only general days off do. """
        if any(not leave.resource_id for leave in self):
            self.env['website']._clear_contact_buttons_schedule()
