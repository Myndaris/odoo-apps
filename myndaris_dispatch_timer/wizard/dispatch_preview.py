from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models

from ..tools import DAY

SCHEDULE_DAYS = 14


class DispatchPreview(models.TransientModel):
    _name = 'myndaris.dispatch.preview'
    _description = "Dispatch Message Preview"

    def _default_moment(self):
        timetable = self.env['myndaris.dispatch.timetable'].browse(
            self.env.context.get('default_timetable_id'))
        return timetable._to_local(fields.Datetime.now()) if timetable else fields.Datetime.now()

    timetable_id = fields.Many2one(
        comodel_name='myndaris.dispatch.timetable', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='timetable_id.company_id')
    day = fields.Date(
        string="Day of the Visit", required=True, default=lambda self: self._default_moment().date())
    hour = fields.Float(
        string="Time of the Visit",
        help="In the time zone of the warehouse.",
        default=lambda self: self._default_moment().hour + self._default_moment().minute / 60)
    product_tmpl_id = fields.Many2one(
        comodel_name='product.template',
        string="Product",
        domain="[('sale_ok', '=', True), ('company_id', 'in', [False, company_id])]",
        help="To use its preparation days or its text. If it is empty, a product without special days.")
    shortage = fields.Selection(
        selection=[
            ('available', "In stock"),
            ('backorder', "Sold on back order"),
            ('out_of_stock', "Out of stock"),
        ],
        string="Stock",
        default='available',
        required=True,
    )
    country_id = fields.Many2one(comodel_name='res.country', string="Country of the Customer")
    state_id = fields.Many2one(
        comodel_name='res.country.state',
        string="State or Province",
        domain="[('country_id', '=', country_id)]")
    lang = fields.Selection(
        selection=lambda self: self.env['res.lang'].get_installed(),
        string="Language",
        required=True,
        default=lambda self: self.env.lang or 'en_US',
    )
    message = fields.Html(compute='_compute_message', sanitize=False)
    schedule = fields.Html(compute='_compute_message', sanitize=False)

    @api.onchange('country_id')
    def _onchange_country_id(self):
        if self.state_id.country_id != self.country_id:
            self.state_id = False

    @api.depends(
        'timetable_id', 'day', 'hour', 'product_tmpl_id', 'shortage', 'country_id', 'state_id', 'lang')
    def _compute_message(self):
        for preview in self:
            timetable = preview.timetable_id.with_context(lang=preview.lang)
            if not timetable or not preview.day:
                preview.message = preview.schedule = False
                continue
            website = timetable.website_id or self.env['website'].search(
                [('company_id', '=', timetable.company_id.id)], limit=1)
            options = {
                'website': website,
                'country': preview.country_id.with_context(lang=preview.lang),
                'state': preview.state_id,
            }
            shortage = '' if preview.shortage == 'available' else preview.shortage
            if preview.product_tmpl_id:
                product = preview.product_tmpl_id.with_context(lang=preview.lang)
                status = product._myndaris_dt_get_status(timetable, shortage)
            else:
                status = timetable._get_stock_status(timetable.preparation_days, shortage)
            hour = min(max(preview.hour, 0), 23.99)
            message = timetable._render_status(
                status, now=timetable._from_local(preview.day, hour), **options)
            preview.message = message or Markup('<p class="text-muted fst-italic mb-0">%s</p>') % (
                self.env._("Nothing is shown in this case."))
            preview.schedule = self.env['ir.ui.view']._render_template(
                'myndaris_dispatch_timer.dispatch_schedule', {
                    'rows': preview._get_schedule(timetable, status, options),
                })

    def _get_schedule(self, timetable, status, options):
        """Return what happens on each one of the next days, in the language of the user."""
        timetable = timetable.with_context(lang=self.env.lang)
        calendar = timetable._get_dispatch_calendar(options['website'])
        rows = []
        for day in (self.day + offset * DAY for offset in range(SCHEDULE_DAYS)):
            closing = calendar.get_closing(day)
            row = {
                'day': timetable._format_date(day, 'short'),
                'is_open': calendar.is_dispatch_day(day),
            }
            if row['is_open']:
                cutoff = timetable._get_cutoff(day)
                row['cutoff'] = timetable._format_cutoff(cutoff)
                estimate = status['kind'] == 'ship' and timetable._get_estimate(
                    now=cutoff - timedelta(minutes=1), preparation=status['days'], **options)
                if estimate:
                    row['dispatch'] = timetable._format_date(estimate['dispatch'], 'short')
                    row['arrival'] = estimate['arrival_from'] and timetable._format_date_range(
                        estimate['arrival_from'], estimate['arrival_to'], 'short')
            elif day.weekday() in calendar.dispatch_weekdays and closing:
                row['reason'] = closing.name or self.env._("Shop holiday")
            else:
                row['reason'] = self.env._("No dispatch on this weekday")
            rows.append(row)
        return rows
