from datetime import datetime, time, timedelta

from odoo import api, fields, models
from odoo.tools import format_date

PLANNING_DAYS = (7, 14, 30)


class RentalBooking(models.Model):
    _inherit = 'myndaris.rental.booking'

    @api.model
    def get_planning(self, first_day=False, days=14):
        """Return the vehicles, the days and the bars of the planning, ready to draw.

        :param str first_day: first day to show; without it, yesterday
        :param int days: 7, 14 or 30
        """
        days = days if days in PLANNING_DAYS else 14
        today = self._to_local(fields.Datetime.now()).date()
        first = fields.Date.to_date(first_day) or today - timedelta(days=1)
        last = first + timedelta(days=days - 1)
        vehicles = self.env['fleet.vehicle'].search(
            [('myndaris_rental_ok', '=', True)], order='myndaris_rental_rate_id, license_plate')
        rows = {
            vehicle.id: {
                'id': vehicle.id,
                'plate': vehicle.license_plate or "",
                'model': " ".join(filter(None, (vehicle.brand_id.name, vehicle.model_id.name))),
                'rate': vehicle.myndaris_rental_rate_id.name or "",
                'rate_id': vehicle.myndaris_rental_rate_id.id,
                'status': vehicle.myndaris_rental_status,
                'status_label': dict(vehicle._fields['myndaris_rental_status']._description_selection(
                    self.env)).get(vehicle.myndaris_rental_status),
                'model_id': vehicle.model_id.id,
                'has_image': bool(vehicle.image_128),
                'bars': [],
            } for vehicle in vehicles
        }
        start = datetime.combine(first, time())
        end = start + timedelta(days=days)
        # A day of margin on each side covers any time zone.
        margin = timedelta(days=1)
        bookings = self.search([
            ('vehicle_id', 'in', vehicles.ids),
            ('state', '!=', 'cancelled'),
            ('date_start', '<', end + margin),
            '|', ('date_end', '>', start - margin), ('state', '=', 'out'),
        ])
        blocks = self.env['myndaris.rental.block'].search([
            ('vehicle_id', 'in', vehicles.ids),
            ('date_start', '<', end + margin),
            ('date_end', '>', start - margin),
        ])
        for booking in bookings:
            rows[booking.vehicle_id.id]['bars'].append(booking._get_planning_bar(start, end))
        for block in blocks:
            rows[block.vehicle_id.id]['bars'].append({
                'key': f'block-{block.id}',
                'model': block._name,
                'id': block.id,
                'state': 'block',
                'label': block.reason,
                'title': f"{block.reason}: {self._format_moment(block.date_start)} - "
                         f"{self._format_moment(block.date_end)}",
                **self._get_position(block.date_start, block.date_end, start, end),
            })
        for row in rows.values():
            self._set_lanes(row)
        return {
            'first_day': fields.Date.to_string(first),
            'previous_day': fields.Date.to_string(first - timedelta(days=days)),
            'next_day': fields.Date.to_string(first + timedelta(days=days)),
            'length': days,
            'title': f"{format_date(self.env, first, date_format='d MMM')} - "
                     f"{format_date(self.env, last, date_format='d MMM y')}",
            'days': [{
                'date': fields.Date.to_string(day),
                'number': day.day,
                'weekday': format_date(self.env, day, date_format='EEE'),
                'label': format_date(self.env, day, date_format='EEEE d MMMM'),
                'is_today': day == today,
                'is_weekend': day.weekday() >= 5,
            } for day in (first + timedelta(days=number) for number in range(days))],
            'now': self._get_position(
                fields.Datetime.now(), fields.Datetime.now(), start, end)['left']
            if first <= today <= last else False,
            'rows': list(rows.values()),
            'rates': [
                {'id': rate.id, 'name': rate.name} for rate in vehicles.myndaris_rental_rate_id],
            'counters': self._get_planning_counters(today, rows),
            'is_manager': self.env.user.has_group('myndaris_vehicle_rental.group_manager'),
        }

    def _get_planning_bar(self, start, end):
        self.ensure_one()
        now = fields.Datetime.now()
        date_start = self.date_out or self.date_start if self.state != 'booked' else self.date_start
        date_end = self.date_in if self.state == 'returned' and self.date_in else self.date_end
        if self.is_late:
            date_end = now
        return {
            'key': f'booking-{self.id}',
            'model': self._name,
            'id': self.id,
            'state': 'late' if self.is_late else self.state,
            'label': self.partner_id.name,
            'title': "\n".join((
                f"{self.name} · {self.partner_id.name}",
                f"{self._format_moment(self.date_start)} - {self._format_moment(self.date_end)}",
                self.env._("Late") if self.is_late else self._get_label('state'))),
            **self._get_position(date_start, date_end, start, end),
        }

    @api.model
    def _get_position(self, bar_start, bar_end, start, end):
        """Return where a bar starts and ends as percentages of the days shown."""
        total = (end - start).total_seconds()

        def percentage(moment):
            seconds = (self._to_local(moment) - start).total_seconds()
            return round(min(max(seconds / total, 0), 1) * 100, 3)

        left = percentage(bar_start)
        right = percentage(bar_end)
        return {'left': left, 'width': right - left}

    @api.model
    def _set_lanes(self, row):
        """Give a line to each bar, so that the ones that share dates do not cover each other."""
        row['bars'] = sorted(
            (bar for bar in row['bars'] if bar['width'] > 0), key=lambda bar: (bar['left'], bar['key']))
        lanes = []
        for bar in row['bars']:
            right = bar['left'] + bar['width']
            for number, occupied in enumerate(lanes):
                if occupied <= bar['left']:
                    lanes[number] = right
                    bar['lane'] = number
                    break
            else:
                bar['lane'] = len(lanes)
                lanes.append(right)
        row['lanes'] = max(len(lanes), 1)

    @api.model
    def _get_planning_counters(self, today, rows):
        """Return the work of today. Each counter opens its list."""
        _ = self.env._
        day_start, day_end = (
            self._to_utc(datetime.combine(day, time())) for day in (today, today + timedelta(days=1)))
        labels = {
            'pickups': _("Pick-ups today"),
            'returns': _("Returns today"),
            'late': _("Late"),
            'deposits': _("Deposits to return"),
            'invoice': _("Returned, to invoice"),
        }
        counters = [
            ('pickups', [('state', '=', 'booked'), ('date_start', '<', day_end)]),
            ('returns', [('state', '=', 'out'), ('date_end', '>=', day_start), ('date_end', '<', day_end)]),
            ('late', [('state', '=', 'out'), ('date_end', '<', fields.Datetime.now())]),
            ('deposits', [('state', 'in', ('returned', 'cancelled')), ('deposit_state', '=', 'held')]),
        ]
        if self.env.user.has_group('account.group_account_invoice'):
            counters.append(('invoice', [('state', '=', 'returned'), ('to_invoice', '=', True)]))
        result = [{
            'key': key, 'label': labels[key], 'count': self.search_count(domain),
            'model': self._name, 'domain': [
                [name, operator, fields.Datetime.to_string(value) if isinstance(value, datetime) else value]
                for name, operator, value in domain],
        } for key, domain in counters]
        result.insert(0, {
            'key': 'free', 'label': _("Free now"), 'model': False, 'domain': [],
            'count': sum(row['status'] == 'free' for row in rows.values()),
        })
        Communication = self.env['myndaris.rental.communication']
        if self.env.user.has_group('myndaris_vehicle_rental.group_identity') \
                and self.env.company.myndaris_rental_spain:
            domain = [('done_at', '=', False)]
            result.append({
                'key': 'communicate', 'label': _("To communicate (Spain)"), 'domain': domain,
                'model': Communication._name, 'count': Communication.search_count(domain),
            })
        return result

    @api.model
    def _to_utc(self, moment):
        """Return in UTC a date and time of the time zone of the user."""
        return moment - (self._to_local(moment) - moment)
