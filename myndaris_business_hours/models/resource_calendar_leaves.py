from datetime import datetime, time

from pytz import timezone, utc

from odoo import api, fields, models
from odoo.exceptions import UserError


class ResourceCalendarLeaves(models.Model):
    _inherit = 'resource.calendar.leaves'

    business_hours_text = fields.Char(
        string="Text on the Website", translate=True,
        help="For example: Summer holidays. If it is empty, visitors only see the dates.")
    business_hours_notice = fields.Boolean(
        string="Notice on the Website",
        help="Show a notice at the top of the website before and during these dates.")

    @api.model
    def _get_business_closing_website(self):
        """ Return the website whose closing dates are being written, in sudo mode. """
        # sudo: whoever writes the days off may have no access to the websites. Only their company,
        # their working schedule and its time zone are used.
        # The settings of a website can be opened from the address of another one.
        websites = self.env['website'].sudo()
        website = websites.browse(self.env.context.get('business_hours_website_id')).exists()
        if website:
            return website
        website = websites.get_current_website()
        if website.company_id not in self.env.companies:
            # Nobody has chosen that website: use one of the companies selected at the top of the screen.
            websites = websites.search([('company_id', 'in', self.env.companies.ids)])
            website = websites.filtered(lambda site: site.company_id == self.env.company)[:1] \
                or websites[:1] or website
        return website

    @api.model
    def default_get(self, fields_list):
        """ Closing dates opened from the website start with the whole day and its working schedule. """
        res = super().default_get(fields_list)
        if not self.env.context.get('business_hours_closing'):
            return res
        website = self._get_business_closing_website()
        calendar = website._get_business_hours_calendar()
        if 'calendar_id' in fields_list and not res.get('calendar_id'):
            if calendar and (not calendar.company_id or calendar.company_id in self.env.companies):
                res['calendar_id'] = calendar.id
                if calendar.company_id and 'company_id' in fields_list:
                    # The form shows it, and Odoo would start with the company being used.
                    res['company_id'] = calendar.company_id.id
            elif website.company_id != self.env.company:
                # Without a schedule, Odoo writes the days off for the whole company being used. They
                # would close the websites of that company, and not the one being configured.
                raise UserError(self.env._(
                    "Select the company %s at the top of the screen before writing the closing dates of its website.",
                    website.company_id.name))
        if 'date_from' in fields_list and 'date_to' in fields_list:
            tz = timezone(calendar.tz or 'UTC')
            today = fields.Datetime.now().replace(tzinfo=utc).astimezone(tz).date()
            if res.get('calendar_id') and hasattr(self, '_prepare_public_holidays_values'):
                # The Time Off app takes the dates of a new day off as read on the clock of the user, and
                # moves them to the time zone of the schedule. Without this they would be moved twice.
                tz = timezone(self.env.user.tz or 'UTC')
            res.update({
                name: tz.localize(datetime.combine(today, moment)).astimezone(utc).replace(tzinfo=None)
                for name, moment in (('date_from', time.min), ('date_to', time(23, 59, 59)))
            })
        return res

    @api.model_create_multi
    def create(self, vals_list):
        leaves = super().create(vals_list)
        leaves._clear_business_hours_pages()
        return leaves

    def write(self, vals):
        # Before and after, because the closing can be moved to another schedule.
        self._clear_business_hours_pages()
        result = super().write(vals)
        if 'resource_id' in vals and not vals['resource_id']:
            # Odoo only checks the access before the change. Without this, employees could turn their
            # own days off into closing dates of the business, shown on every page of the website.
            self.check_access('write')
        self._clear_business_hours_pages()
        return result

    def update_field_translations(self, field_name, translations, source_lang=''):
        # The translations of the text for the website are saved without calling write().
        result = super().update_field_translations(field_name, translations, source_lang=source_lang)
        self._clear_business_hours_pages()
        return result

    def unlink(self):
        self._clear_business_hours_pages()
        return super().unlink()

    def _copy_leave_vals(self):
        # The values with which Odoo repeats a day off of the company in another of its schedules.
        return {
            **super()._copy_leave_vals(),
            'business_hours_text': self.business_hours_text,
            'business_hours_notice': self.business_hours_notice,
        }

    def _clear_business_hours_pages(self):
        """ Odoo keeps the pages sent to visitors for one hour, with the closing notices they had.

        The time off of a person does not change the opening hours: only general days off do.
        """
        closings = self.filtered(lambda leave: not leave.resource_id)
        if not closings:
            return
        # Days off without a schedule belong to a whole company.
        if any(not closing.calendar_id for closing in closings) \
                or self.env['website']._has_business_closing_notices(closings.calendar_id):
            self.env.registry.clear_cache('templates')
