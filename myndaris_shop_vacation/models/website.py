from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import fields, models
from odoo.tools import format_date


class Website(models.Model):
    _inherit = 'website'

    myndaris_vacation_enabled = fields.Boolean(string="Shop Holiday")
    myndaris_vacation_mode = fields.Selection(
        selection=[
            ('closed', "Customers cannot buy"),
            ('delayed', "Customers can buy, and orders ship when you are back"),
        ],
        string="During the Holiday",
        required=True,
        default='closed',
    )
    myndaris_vacation_start = fields.Date(string="First Day of the Holiday")
    myndaris_vacation_end = fields.Date(
        string="Last Day of the Holiday",
        help="The shop is back to normal the day after, or on the day on which orders ship.")
    myndaris_vacation_ship_date = fields.Date(
        string="Orders Ship From",
        help="If it is empty, the day after the last day of the holiday."
             " Customers see the notice until this day.")
    myndaris_vacation_text = fields.Text(string="Holiday Notice", translate=True)
    myndaris_vacation_order_text = fields.Char(string="Holiday Line for Orders", translate=True)

    def _myndaris_get_vacation(self):
        """Return the holiday of the shop that is in progress or still to come.

        The days start and end at midnight in the time zone of the company of the website.

        If orders ship some days after the last day, it goes on until then: the customers who buy on
        those days have to know it too.

        :return: an empty dict if there is none; otherwise, a dict with the keys `mode`, `active`,
            `start` and `end` (aware datetimes, the end is excluded), `is_over` (whether the last
            day has passed and orders still wait to be shipped) and `back` (the day on which
            customers can buy again or, in the other mode, on which orders ship)
        """
        # Orders created by hand have no website
        if not self:
            return {}
        self.ensure_one()
        # sudo: visitors may have no access to the company, which holds the time zone.
        website = self.sudo()
        first_day = website.myndaris_vacation_start
        last_day = website.myndaris_vacation_end
        if (
            not website.myndaris_vacation_enabled
            or not first_day
            or not last_day
            or last_day < first_day
        ):
            return {}

        mode = website.myndaris_vacation_mode
        reopening_day = last_day + timedelta(days=1)
        back = reopening_day
        ship_date = website.myndaris_vacation_ship_date
        # An earlier date was left there by a previous holiday.
        if mode == 'delayed' and ship_date and ship_date > last_day:
            back = ship_date

        timezone = ZoneInfo(website.company_id.tz or 'UTC')
        start = datetime.combine(first_day, time.min, tzinfo=timezone)
        reopening = datetime.combine(reopening_day, time.min, tzinfo=timezone)
        end = datetime.combine(back, time.min, tzinfo=timezone)
        now = fields.Datetime.now().replace(tzinfo=UTC)
        if now >= end:
            return {}

        return {
            'mode': mode,
            'active': now >= start,
            'start': start,
            'end': end,
            'is_over': now >= reopening,
            'back': back,
        }

    def _myndaris_is_shop_closed(self):
        """Return whether customers cannot buy at this moment."""
        vacation = self._myndaris_get_vacation()
        return bool(vacation and vacation['active'] and vacation['mode'] == 'closed')

    def _myndaris_get_vacation_notice(self, order=None):
        """Return the values to render the notice, also before the holiday starts: the page shows
        it at the right moment even if it is still open or comes from a cache.

        :param order: the cart, on the pages of the checkout
        """
        vacation = self._myndaris_get_vacation()
        if not vacation:
            return {}
        # The notice of a closed shop hides the buttons to pay.
        if order and vacation['mode'] == 'closed' and order._is_partially_paid():
            return {}
        return {
            'mode': vacation['mode'],
            'active': vacation['active'],
            'start': int(vacation['start'].timestamp() * 1000),
            'end': int(vacation['end'].timestamp() * 1000),
            'text': self._myndaris_get_vacation_text(),
        }

    def _myndaris_get_vacation_text(self):
        """Return the notice for the shop in the current language."""
        vacation = self._myndaris_get_vacation()
        if not vacation:
            return ''
        text = (self.myndaris_vacation_text or '').strip()
        if not text and vacation['mode'] == 'closed':
            text = self.env._(
                "We are on holiday. You can look around the shop, and you will be able to place"
                " orders again from {back}."
            )
        elif not text and vacation['is_over']:
            text = self.env._("You can place your order now, and we will ship it from {back}.")
        elif not text:
            text = self.env._(
                "We are on holiday. You can place your order now, and we will ship it from {back}."
            )
        return self._myndaris_fill_vacation_dates(text, vacation['back'])

    def _myndaris_get_vacation_order_text(self):
        """Return the line for the orders in the current language, only while orders are accepted
        to be shipped later."""
        vacation = self._myndaris_get_vacation()
        if not vacation or not vacation['active'] or vacation['mode'] != 'delayed':
            return ''
        text = (self.myndaris_vacation_order_text or '').strip()
        if not text and vacation['is_over']:
            text = self.env._("We will ship your order from {back}.")
        elif not text:
            text = self.env._("We are on holiday, so we will ship your order from {back}.")
        return self._myndaris_fill_vacation_dates(text, vacation['back'])

    def _myndaris_fill_vacation_dates(self, text, back):
        for placeholder, day in (
            ('{start}', self.myndaris_vacation_start),
            ('{end}', self.myndaris_vacation_end),
            ('{back}', back),
        ):
            text = text.replace(placeholder, format_date(self.env, day, date_format='long'))
        return text
