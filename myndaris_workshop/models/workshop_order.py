import base64
from datetime import datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.http import request
from odoo.tools import format_date, formatLang
from odoo.tools.image import image_process

MAX_PHOTO_SIZE = 15 * 1024 * 1024
MAX_RECEIPT_PHOTOS = 6

# What the customer signs on the deposit receipt: it can only change with a new signature
SIGNED_FIELDS = (
    'estimate_waived', 'authorised_amount', 'parts_declined', 'used_parts_accepted',
    'road_test_accepted', 'reminder_consent', 'signed_by')


def add_working_days(date, days):
    """Add days to a date without counting Saturdays and Sundays."""
    while days > 0:
        date += timedelta(days=1)
        if date.weekday() < 5:
            days -= 1
    return date


class WorkshopOrder(models.Model):
    _name = 'myndaris.workshop.order'
    _description = "Workshop Job Order"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'priority desc, date_promised, id desc'
    _rec_names_search = ['name', 'vehicle_id', 'partner_id.name']
    _check_company_auto = True

    def _default_stage_id(self):
        return self._get_stage('received')

    name = fields.Char(
        string="Reference", required=True, readonly=True, copy=False, default="/", index='trigram')
    active = fields.Boolean(default=True)
    priority = fields.Selection(
        selection=[('0', "Normal"), ('1', "Urgent")], string="Priority", default='0')
    stage_id = fields.Many2one(
        comodel_name='myndaris.workshop.stage', string="Stage", required=True, index=True,
        default=_default_stage_id, group_expand='_read_group_stage_ids', ondelete='restrict',
        tracking=True, copy=False)
    state = fields.Selection(related='stage_id.state', string="Status", store=True, index=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one(
        comodel_name='res.users', string="Service Adviser", tracking=True, index=True,
        default=lambda self: self.env.user, domain=[('share', '=', False)], check_company=True)
    mechanic_id = fields.Many2one(
        comodel_name='myndaris.workshop.mechanic', string="Mechanic", tracking=True,
        check_company=True, ondelete='restrict')

    # Vehicle and customer
    vehicle_id = fields.Many2one(
        comodel_name='myndaris.workshop.vehicle', string="Vehicle", required=True, index=True,
        check_company=True, ondelete='restrict', tracking=True)
    license_plate = fields.Char(related='vehicle_id.license_plate')
    vehicle_description = fields.Char(related='vehicle_id.description', string="Make and Model")
    partner_id = fields.Many2one(
        comodel_name='res.partner', string="Customer", required=True, index=True, tracking=True,
        compute='_compute_partner_id', store=True, readonly=False, precompute=True,
        check_company=True, ondelete='restrict')
    partner_phone = fields.Char(related='partner_id.phone', string="Phone", readonly=False)
    partner_email = fields.Char(related='partner_id.email', string="Email", readonly=False)

    # Reception
    date_in = fields.Datetime(
        string="Received on", required=True, default=fields.Datetime.now, copy=False)
    date_promised = fields.Datetime(string="Expected Delivery", tracking=True, copy=False)
    is_late = fields.Boolean(string="Late", compute='_compute_is_late')
    deposit_reason = fields.Selection(
        selection=[('repair', "Repair or service"), ('estimate', "Estimate only")],
        string="Left for", required=True, default='repair')
    request = fields.Text(
        string="Customer's Request", help="What the customer says or asks for, in their own words.")
    odometer_in = fields.Integer(string="Odometer at Reception", aggregator=None, copy=False)
    odometer_unit = fields.Selection(related='company_id.myndaris_workshop_odometer_unit')
    last_odometer = fields.Integer(string="Previous Reading", compute='_compute_last_odometer')
    fuel_level = fields.Selection(
        selection=[
            ('0', "Reserve"), ('25', "1/4"), ('50', "1/2"), ('75', "3/4"), ('100', "Full")],
        string="Fuel or Battery", copy=False)
    condition_notes = fields.Text(
        string="Damage and Objects", copy=False,
        help="Scratches, dents, warning lights, objects left inside...")
    photo_ids = fields.Many2many(
        comodel_name='ir.attachment', relation='myndaris_workshop_order_photo_rel',
        column1='order_id', column2='attachment_id', string="Photos", copy=False)

    # Decisions of the customer, printed on the deposit receipt. References: Royal Decree 1457/1986
    # (Spain), https://www.boe.es/buscar/act.php?id=BOE-A-1986-18896
    estimate_waived = fields.Boolean(
        string="Gives up the written estimate", copy=False, tracking=True,
        help="The work can start without an estimate if the customer signs this (art. 14.5 of the "
             "Spanish Royal Decree 1457/1986).")
    authorised_amount = fields.Monetary(
        string="Authorised up to", copy=False, tracking=True,
        help="Maximum amount, taxes included, that the customer accepts without an estimate.")
    parts_declined = fields.Boolean(
        string="Does not want the replaced parts back", copy=False, tracking=True,
        help="Otherwise the workshop returns them on delivery (art. 9.5 of the Spanish Royal Decree "
             "1457/1986).")
    used_parts_accepted = fields.Boolean(
        string="Accepts used or reconditioned parts", copy=False, tracking=True,
        help="They need the written consent of the customer (art. 9.1 of the Spanish Royal Decree "
             "1457/1986).")
    road_test_accepted = fields.Boolean(
        string="Allows a road test", copy=False, tracking=True,
        help="The workshop needs the express permission of the owner to use the vehicle (art. 16.9 "
             "of the Spanish Royal Decree 1457/1986).")
    signature = fields.Image(
        string="Customer's Signature", max_width=1024, max_height=1024, copy=False, attachment=True)
    signed_by = fields.Char(string="Signed by", copy=False)
    signed_on = fields.Datetime(
        string="Signed on", readonly=True, copy=False, tracking=True)
    receipt_missing = fields.Char(
        string="Missing on the Receipt", compute='_compute_receipt_missing')

    # Work
    diagnosis = fields.Text(
        string="Diagnosis", copy=False, help="The customer sees it on the online estimate.")
    service_ids = fields.Many2many(
        comodel_name='myndaris.workshop.service', relation='myndaris_workshop_order_service_rel',
        column1='order_id', column2='service_id', string="Common Jobs",
        help="Their labour and parts are added to the first estimate.")
    task_ids = fields.One2many(
        comodel_name='myndaris.workshop.task', inverse_name='order_id', string="Tasks")
    planned_hours = fields.Float(
        string="Planned Hours", compute='_compute_hours', store=True)
    spent_hours = fields.Float(string="Hours Spent", compute='_compute_hours', store=True)
    recommendations = fields.Text(
        string="Recommendations", copy=False,
        help="Faults found that the customer has not wanted to repair, or advice for the next "
             "visit. They are printed on the invoice.")

    # Estimates
    sale_order_ids = fields.One2many(
        comodel_name='sale.order', inverse_name='myndaris_workshop_order_id', string="Estimates",
        groups='sales_team.group_sale_salesman')
    estimate_count = fields.Integer(
        string="Estimate Count", compute='_compute_estimates', compute_sudo=True)
    estimate_state = fields.Selection(
        selection=[
            ('draft', "Estimate to send"),
            ('sent', "Estimate sent"),
            ('sale', "Estimate accepted"),
            ('cancel', "Estimate declined"),
        ],
        string="Estimate", compute='_compute_estimate_state', store=True, compute_sudo=True)
    amount_accepted = fields.Monetary(
        string="Accepted Amount", compute='_compute_estimates', compute_sudo=True,
        groups='sales_team.group_sale_salesman')
    can_invoice = fields.Boolean(compute='_compute_estimates', compute_sudo=True)
    invoice_count = fields.Integer(
        string="Invoice Count", compute='_compute_estimates', compute_sudo=True)

    # Delivery and warranty
    date_ready = fields.Datetime(string="Ready on", readonly=True, copy=False)
    ready_notified_on = fields.Datetime(
        string="Customer Told on", readonly=True, copy=False, tracking=True)
    date_delivered = fields.Datetime(string="Delivered on", copy=False, tracking=True)
    odometer_out = fields.Integer(string="Odometer on Delivery", aggregator=None, copy=False)
    warranty_until = fields.Date(string="Warranty until", copy=False, tracking=True)
    warranty_odometer = fields.Integer(string="Warranty up to", aggregator=None, copy=False)
    warranty_order_id = fields.Many2one(
        comodel_name='myndaris.workshop.order', string="Previous Job under Warranty",
        compute='_compute_warranty_order_id')
    is_warranty = fields.Boolean(
        string="Warranty Repair", copy=False,
        help="Free of charge for the customer: it repairs a job that is still under warranty.")

    # Next visit
    next_inspection_date = fields.Date(related='vehicle_id.next_inspection_date', readonly=False)
    next_service_date = fields.Date(related='vehicle_id.next_service_date', readonly=False)
    next_service_odometer = fields.Integer(
        related='vehicle_id.next_service_odometer', readonly=False, aggregator=None)
    customer_is_owner = fields.Boolean(compute='_compute_customer_is_owner')
    reminder_consent = fields.Boolean(
        string="Accepts Reminders by Email", compute='_compute_reminder_consent',
        inverse='_inverse_reminder_consent',
        help="Tick it only if the customer has said yes. It is unticked when the owner changes.")

    # === COMPUTE METHODS === #

    @api.model
    def _get_stage(self, state):
        return self.env['myndaris.workshop.stage'].search([('state', '=', state)], limit=1)

    @api.model
    def _read_group_stage_ids(self, stages, domain):
        return stages.search([])

    @api.depends('name', 'license_plate')
    def _compute_display_name(self):
        for order in self:
            order.display_name = order.name != "/" and " · ".join(
                filter(None, [order.license_plate, order.name]))

    @api.depends('vehicle_id')
    def _compute_partner_id(self):
        for order in self:
            order.partner_id = order.vehicle_id.partner_id or order.partner_id

    @api.depends('partner_id', 'vehicle_id.partner_id')
    def _compute_customer_is_owner(self):
        for order in self:
            owner = order.vehicle_id.partner_id
            order.customer_is_owner = not owner or owner == order.partner_id

    @api.depends('customer_is_owner', 'vehicle_id.reminder_consent')
    def _compute_reminder_consent(self):
        for order in self:
            order.reminder_consent = order.customer_is_owner and order.vehicle_id.reminder_consent

    def _inverse_reminder_consent(self):
        # The reminders are sent to the owner: nobody else can accept or refuse them.
        for order in self:
            if order.customer_is_owner:
                order.vehicle_id.reminder_consent = order.reminder_consent

    @api.depends('date_promised', 'state')
    def _compute_is_late(self):
        now = fields.Datetime.now()
        for order in self:
            order.is_late = (
                bool(order.date_promised) and order.date_promised < now
                and order.state not in ('ready', 'delivered'))

    @api.depends('vehicle_id', 'date_in')
    def _compute_last_odometer(self):
        for order in self:
            previous = order._get_previous_orders()
            order.last_odometer = max(
                previous.mapped('odometer_in') + previous.mapped('odometer_out'), default=0)

    @api.depends('vehicle_id', 'date_in', 'odometer_in')
    def _compute_warranty_order_id(self):
        for order in self:
            order.warranty_order_id = order._get_previous_orders().filtered(
                lambda previous: previous._is_warranty_valid(order.date_in, order.odometer_in)
            ).sorted('date_in')[-1:]

    @api.depends(
        'company_id.vat', 'company_id.street', 'partner_id.street', 'vehicle_id.make_id',
        'vehicle_id.model_name', 'odometer_in', 'request', 'date_promised')
    def _compute_receipt_missing(self):
        """List what art. 14.7 of the Spanish Royal Decree 1457/1986 asks for and is still empty. It
        is sensible information for the receipt in any country."""
        _ = self.env._
        for order in self:
            company = order.company_id.sudo()
            order.receipt_missing = ", ".join(label for label, value in [
                (_("tax ID of the workshop"), company.vat),
                (_("address of the workshop"), company.street),
                (_("address of the customer"), order.partner_id.street),
                (_("make"), order.vehicle_id.make_id),
                (_("model"), order.vehicle_id.model_name),
                (_("odometer reading"), order.odometer_in),
                (_("customer's request"), order.request),
                (_("expected delivery"), order.date_promised),
            ] if not value)

    @api.depends('task_ids.planned_hours', 'task_ids.spent_hours')
    def _compute_hours(self):
        for order in self:
            order.planned_hours = sum(order.task_ids.mapped('planned_hours'))
            order.spent_hours = sum(order.task_ids.mapped('spent_hours'))

    def _get_estimates(self):
        """All the estimates of the job orders. The field sale_order_ids may only have the ones that
        the user can see, even in superuser mode, because its value is shared in the cache."""
        return self.env['sale.order'].sudo().search([('myndaris_workshop_order_id', 'in', self.ids)])

    @api.depends('sale_order_ids.state')
    def _compute_estimate_state(self):
        estimates = self._get_estimates().grouped('myndaris_workshop_order_id')
        for order in self:
            states = estimates.get(order._origin, self.env['sale.order']).mapped('state')
            # An estimate without an answer needs more attention than the ones already accepted.
            order.estimate_state = next(
                (state for state in ('sent', 'draft', 'sale', 'cancel') if state in states), False)

    @api.depends(
        'sale_order_ids.state', 'sale_order_ids.amount_total', 'sale_order_ids.invoice_status',
        'sale_order_ids.invoice_ids')
    def _compute_estimates(self):
        all_estimates = self._get_estimates().grouped('myndaris_workshop_order_id')
        for order in self:
            estimates = all_estimates.get(order._origin, self.env['sale.order'])
            accepted = estimates.filtered(lambda estimate: estimate.state == 'sale')
            order.estimate_count = len(estimates)
            order.amount_accepted = sum(
                estimate.currency_id._convert(
                    estimate.amount_total, order.currency_id, order.company_id,
                    estimate.date_order)
                for estimate in accepted)
            order.can_invoice = any(
                estimate.invoice_status == 'to invoice' for estimate in accepted)
            order.invoice_count = len(estimates.invoice_ids)

    # === CONSTRAINTS === #

    @api.constrains('odometer_in', 'odometer_out', 'warranty_odometer', 'authorised_amount')
    def _check_not_negative(self):
        for order in self:
            if min(order.odometer_in, order.odometer_out, order.warranty_odometer) < 0:
                raise ValidationError(self.env._("The odometer reading cannot be negative."))
            if order.authorised_amount < 0:
                raise ValidationError(self.env._("The authorised amount cannot be negative."))

    @api.constrains('odometer_in', 'odometer_out')
    def _check_odometer_out(self):
        for order in self:
            if order.odometer_out and order.odometer_out < order.odometer_in:
                raise ValidationError(self.env._(
                    "The odometer on delivery cannot be lower than at the reception."))

    @api.constrains('date_in', 'date_delivered')
    def _check_date_delivered(self):
        for order in self:
            if order.date_delivered and order.date_delivered < order.date_in:
                raise ValidationError(self.env._(
                    "The vehicle cannot be delivered before it is received."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_accepted(self):
        if 'sale' in self._get_estimates().mapped('state'):
            raise UserError(self.env._(
                "The job orders with an accepted estimate cannot be deleted. Archive them instead."))

    # === CRUD METHODS === #

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', "/") == "/":
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(company_id).next_by_code(
                    'myndaris.workshop.order') or "/"
            if vals.get('signature'):
                vals['signed_on'] = fields.Datetime.now()
            self._set_vehicle_owner(vals.get('vehicle_id'), vals.get('partner_id'))
        orders = super().create(vals_list)
        for order in orders:
            order._link_photos()
            order._update_vehicle_odometer()
            if order.state in ('ready', 'delivered'):
                order._on_state_changed(notify=False)
        return orders

    def write(self, vals):
        if 'signature' in vals:
            vals = {**vals, 'signed_on': vals['signature'] and fields.Datetime.now()}
        else:
            self._check_signed_decisions(vals)
        if vals.get('partner_id') or vals.get('vehicle_id'):
            for order in self:
                self._set_vehicle_owner(
                    vals.get('vehicle_id', order.vehicle_id.id),
                    vals.get('partner_id', order.partner_id.id))
        old_states = {order: order.state for order in self} if 'stage_id' in vals else {}
        old_photos = {order: order.photo_ids for order in self} if 'photo_ids' in vals else {}
        old_warranties = {
            order: order._get_warranty_values() for order in self
            if order.state == 'delivered' and order.date_delivered
        } if 'date_delivered' in vals or 'odometer_out' in vals else {}
        res = super().write(vals)
        for order, photos in old_photos.items():
            order._link_photos()
            (photos - order.photo_ids).unlink()
        if 'odometer_in' in vals or 'odometer_out' in vals or 'vehicle_id' in vals:
            for order in self:
                order._update_vehicle_odometer()
        for order, old_values in old_warranties.items():
            # The warranty follows the delivery, except what somebody has changed by hand.
            order.write({
                name: value for name, value in order._get_warranty_values().items()
                if name not in vals and order[name] == old_values[name]})
        for order, state in old_states.items():
            if order.state != state:
                order._on_state_changed()
        return res

    def _check_signed_decisions(self, vals):
        for order in self.filtered('signed_on'):
            if any(name in vals and vals[name] != order[name] for name in SIGNED_FIELDS):
                raise UserError(self.env._(
                    "The customer has already signed the decisions of the job order %s. To change "
                    "them, use the button \"Change and Sign Again\".", order.name))

    @api.model
    def _set_vehicle_owner(self, vehicle_id, partner_id):
        """The first customer who brings a vehicle without owner is its owner."""
        vehicle = self.env['myndaris.workshop.vehicle'].browse(vehicle_id or [])
        if vehicle and partner_id and not vehicle.partner_id:
            vehicle.partner_id = partner_id

    def _link_photos(self):
        """Attach the photos to the job order, which also decides who can see them."""
        self.ensure_one()
        for photo in self.photo_ids:
            if photo.res_model != self._name or photo.res_id not in (0, self.id):
                raise UserError(self.env._("Upload the photos again from this job order."))
            mimetype = photo.mimetype or ''
            if not mimetype.startswith('image/') or 'svg' in mimetype:
                raise UserError(self.env._(
                    "%s is not a photo. Use JPG, PNG or WEBP images.", photo.name))
            if photo.file_size > MAX_PHOTO_SIZE:
                raise UserError(self.env._("The photo %s is too big (15 MB at most).", photo.name))
            if not photo.res_id:
                photo.res_id = self.id

    def _update_vehicle_odometer(self):
        self.ensure_one()
        reading = max(self.odometer_in, self.odometer_out)
        if reading > self.vehicle_id.odometer:
            self.vehicle_id.odometer = reading

    # === WORKFLOW === #

    def _get_previous_orders(self):
        self.ensure_one()
        if not self.vehicle_id:
            return self.browse()
        return self.search([
            ('vehicle_id', '=', self.vehicle_id._origin.id),
            ('id', '!=', self._origin.id),
            ('date_in', '<', self.date_in or fields.Datetime.now()),
        ])

    def _is_warranty_valid(self, date, odometer):
        self.ensure_one()
        return (
            bool(self.warranty_until and date)
            and fields.Date.to_date(date) <= self.warranty_until
            and (not self.warranty_odometer or not odometer or odometer <= self.warranty_odometer))

    def _on_state_changed(self, notify=True):
        """Do what the new stage means: fill in the dates and the warranty, and tell the customer."""
        self.ensure_one()
        now = fields.Datetime.now()
        if self.state in ('ready', 'delivered'):
            self.task_ids.action_stop()
        if self.state == 'ready':
            self.date_ready = now
            if notify and self.company_id.myndaris_workshop_ready_mail and not self.ready_notified_on:
                self._send_ready_mail()
        if self.state == 'delivered':
            self.write({
                'date_delivered': self.date_delivered or now,
                'odometer_out': self.odometer_out or self.odometer_in,
            })
            self._set_warranty()
        elif self.date_delivered:
            self.write({
                'date_delivered': False, 'warranty_until': False, 'warranty_odometer': 0})

    def _has_work(self):
        """Whether something has been repaired, and not only checked or estimated."""
        self.ensure_one()
        return (
            'sale' in self._get_estimates().mapped('state')
            or self.estimate_waived or any(self.task_ids.mapped('done')))

    def _get_warranty_values(self):
        """Return the warranty of the settings. Only the delivered jobs with work done have it.

        The default values are the minimum of art. 16.2 of the Spanish Royal Decree 1457/1986: 3
        months or 2,000 km from the delivery, and 15 days or 2,000 km for industrial vehicles.
        """
        self.ensure_one()
        no_warranty = {'warranty_until': False, 'warranty_odometer': 0}
        if not self.date_delivered or not self._has_work():
            return no_warranty
        company = self.company_id
        delivered = fields.Datetime.context_timestamp(self, self.date_delivered).date()
        if self.vehicle_id.vehicle_type == 'industrial':
            until = delivered + timedelta(days=company.myndaris_workshop_warranty_industrial_days)
        else:
            until = delivered + relativedelta(months=company.myndaris_workshop_warranty_months)
        if until == delivered:
            return no_warranty
        distance = company.myndaris_workshop_warranty_distance
        return {
            'warranty_until': until,
            'warranty_odometer': self.odometer_out + distance if distance and self.odometer_out else 0,
        }

    def _set_warranty(self):
        """Fill in the warranty, unless somebody has already written another one."""
        self.ensure_one()
        values = self._get_warranty_values()
        if values['warranty_until'] and not self.warranty_until:
            self.write(values)

    def _format_distance(self, distance):
        self.ensure_one()
        return f"{formatLang(self.env, distance, digits=0)} {self.odometer_unit}"

    def _get_warranty_text(self):
        """Terms of the warranty for the documents of the customer."""
        self.ensure_one()
        _ = self.env._
        if self.warranty_until:
            date = format_date(self.env, self.warranty_until)
            if self.warranty_odometer:
                return _("Until %(date)s or %(distance)s on the odometer",
                         date=date, distance=self._format_distance(self.warranty_odometer))
            return _("Until %(date)s", date=date)
        company = self.company_id
        if self.vehicle_id.vehicle_type == 'industrial':
            days = company.myndaris_workshop_warranty_industrial_days
            duration = _("%s days", days) if days else ""
        else:
            months = company.myndaris_workshop_warranty_months
            duration = _("%s months", months) if months else ""
        distance = company.myndaris_workshop_warranty_distance
        if duration and distance:
            return _("%(duration)s or %(distance)s from the delivery",
                     duration=duration, distance=self._format_distance(distance))
        return duration and _("%(duration)s from the delivery", duration=duration)

    def _move_to(self, state, only_from=None):
        """Move the job orders to the first stage with that meaning, if they are in some states."""
        orders = self.filtered(lambda order: not only_from or order.state in only_from)
        stage = self._get_stage(state)
        if orders and stage:
            orders.stage_id = stage
        elif orders and not only_from:
            raise UserError(self.env._(
                "No stage has the meaning \"%s\". Set it in Configuration > Stages.",
                dict(self._fields['state']._description_selection(self.env))[state]))

    def _on_estimate_sent(self):
        self._move_to('approval', ('received', 'diagnosis'))

    def _on_estimate_answered(self, estimate):
        """The estimate has been accepted or declined, by the customer online or by the team."""
        self.ensure_one()
        # The portal works as the superuser: the visitor is the user of the request.
        online = bool(request) and not request.env.user._is_internal()
        if estimate.state == 'sale':
            if self.state in ('ready', 'delivered'):
                # The work is already done, and this is only its bill: there are no tasks to do.
                self._set_warranty()
            else:
                self._create_tasks(estimate)
                if estimate.myndaris_workshop_days:
                    self.date_promised = self._get_delivery_date(estimate.myndaris_workshop_days)
                self._move_to('progress', ('received', 'diagnosis', 'approval'))
            body = self.env._("The customer has accepted the estimate %s online.", estimate.name) \
                if online else self.env._("The estimate %s is accepted.", estimate.name)
        else:
            body = self.env._(
                "The customer has declined the estimate %s. Their reason is in the estimate.",
                estimate.name
            ) if online else self.env._("The estimate %s is cancelled.", estimate.name)
            not_started = self.task_ids.filtered(
                lambda task: task.sale_line_id.order_id == estimate
                and not (task.done or task.started_at or task.spent_hours))
            if not_started:
                not_started.unlink()
                body += " " + self.env._("Its tasks that had not started have been deleted.")
        self.message_post(
            body=body,
            author_id=estimate.partner_id.id if online else self.env.user.partner_id.id,
            partner_ids=self.user_id.partner_id.ids if online else [],
        )

    def _get_delivery_date(self, working_days):
        """Return 18:00 of the last working day, in the time zone of the workshop."""
        self.ensure_one()
        order = self.with_context(
            tz=self.user_id.tz or self.company_id.partner_id.tz or self.env.context.get('tz'))
        today = fields.Datetime.context_timestamp(order, fields.Datetime.now()).date()
        delivery = datetime.combine(add_working_days(today, working_days), time(18))
        return delivery - fields.Datetime.context_timestamp(order, delivery).utcoffset()

    def _create_tasks(self, estimate):
        """One task for each service of the accepted estimate."""
        self.ensure_one()
        hour = self.env.ref('uom.product_uom_hour', raise_if_not_found=False)
        lines = estimate.order_line.filtered(
            lambda line: not line.display_type and not line.is_downpayment
            and line.product_id.type == 'service' and line.product_uom_qty > 0)
        self.env['myndaris.workshop.task'].create([{
            'order_id': self.id,
            'name': ": ".join(line.label.split("\n")[:2]),
            'planned_hours': line.product_uom_qty if line.product_uom_id == hour else 0,
            'sale_line_id': line.id,
        } for line in lines - self.task_ids.sale_line_id])

    # === ACTION METHODS === #

    def action_create_estimate(self):
        """Open a new quotation for the vehicle, with the common jobs if it is the first one."""
        self.ensure_one()
        company = self.company_id
        lines = [] if self.estimate_count else self.service_ids._prepare_estimate_lines(
            self.partner_id.lang)
        # Art. 14.1 of the Spanish Royal Decree 1457/1986: valid for at least 12 working days.
        validity = add_working_days(
            fields.Date.context_today(self), company.myndaris_workshop_validity_days)
        estimate = self.env['sale.order'].with_company(company).create({
            'partner_id': self.partner_id.id,
            # Otherwise it would be of the usual salesperson of the customer, and a user who only has
            # access to their own documents could not create it.
            'user_id': self.env.user.id,
            'company_id': company.id,
            'origin': self.name,
            'myndaris_workshop_order_id': self.id,
            'validity_date': validity,
            'require_signature': True,
            'order_line': [Command.create(line) for line in lines],
        })
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Estimate"),
            'res_model': 'sale.order',
            'view_mode': 'form',
            'res_id': estimate.id,
        }

    def action_view_estimates(self):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': self.env._("Estimates"),
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.sale_order_ids.ids)],
            'context': {'create': False},
        }
        if len(self.sale_order_ids) == 1:
            action.update(view_mode='form', res_id=self.sale_order_ids.id)
        return action

    def action_create_invoice(self):
        self.ensure_one()
        to_invoice = self._get_estimates().filtered(
            lambda estimate: estimate.invoice_status == 'to invoice')
        if not to_invoice:
            raise UserError(self.env._("There is no accepted estimate to invoice."))
        estimates = to_invoice.sudo(False)._filtered_access('read')
        if not estimates:
            raise UserError(self.env._(
                "The accepted estimate belongs to another salesperson (%s) and you do not have access "
                "to it. Ask them to create the invoice, or ask your administrator for the access "
                "\"User: All Documents\" to Sales.",
                ", ".join(to_invoice.user_id.mapped('name'))))
        action = self.env['ir.actions.act_window']._for_xml_id(
            'sale.action_view_sale_advance_payment_inv')
        action['context'] = {
            'active_model': 'sale.order', 'active_ids': estimates.ids, 'active_id': estimates[0].id}
        return action

    def action_view_invoices(self):
        self.ensure_one()
        return self.sale_order_ids.action_view_invoice()

    def action_view_history(self):
        return self.vehicle_id.action_view_orders()

    def action_ready(self):
        self._move_to('ready')

    def action_deliver(self):
        self._move_to('delivered')

    def action_sign_again(self):
        """Delete the signature, to change the decisions of the customer and ask for a new one."""
        self.write({'signature': False})

    def action_print_receipt(self):
        return self.env.ref('myndaris_workshop.action_report_workshop_receipt').report_action(self)

    def action_send_receipt(self):
        return self._get_mail_action('myndaris_workshop.mail_template_workshop_receipt')

    def action_customer_told(self):
        """The customer has been told by phone or in person."""
        self.ready_notified_on = fields.Datetime.now()

    def action_send_ready_mail(self):
        for order in self:
            if not order._send_ready_mail():
                raise UserError(self.env._(
                    "%s has no email address. Add it, or tell them by phone.", order.partner_id.name))

    def _send_ready_mail(self):
        """Tell the customer that the vehicle is ready. Return whether the email has been sent."""
        self.ensure_one()
        template = self.env.ref(
            'myndaris_workshop.mail_template_workshop_ready', raise_if_not_found=False)
        if not template or not self.partner_id.email:
            return False
        self.message_post_with_source(
            template,
            email_layout_xmlid='mail.mail_notification_light',
            subtype_xmlid='mail.mt_comment',
        )
        self.ready_notified_on = fields.Datetime.now()
        return True

    def _get_mail_action(self, template_xmlid):
        self.ensure_one()
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': self._name,
                'default_res_ids': self.ids,
                'default_template_id': template.id if template else False,
                'default_composition_mode': 'comment',
                'default_email_layout_xmlid': 'mail.mail_notification_light',
                'force_email': True,
            },
        }

    # === DOCUMENTS === #

    def _get_receipt_photos(self):
        """Return the first photos as small images that can be printed."""
        self.ensure_one()
        sources = []
        for photo in self.photo_ids.sorted('id')[:MAX_RECEIPT_PHOTOS]:
            try:
                image = image_process(
                    photo.raw, size=(480, 360), crop='center', quality=75, output_format='JPEG')
            except UserError:
                continue  # a format that cannot be converted
            sources.append("data:image/jpeg;base64," + base64.b64encode(image).decode())
        return sources

    def _get_receipt_estimate(self):
        """The estimate whose price is printed on the receipt: the last one accepted or sent. The
        ones made after the signature are left out, because the customer has not signed their price."""
        self.ensure_one()
        estimates = self._get_estimates().filtered(
            lambda estimate: estimate.state in ('sent', 'sale')
            and (not self.signed_on or estimate.create_date <= self.signed_on)).sorted('id')
        return estimates.filtered(lambda estimate: estimate.state == 'sale')[-1:] or estimates[-1:]

    # === PRIVACY === #

    @api.model
    def _cron_clean_photos(self):
        """Delete the photos that were never saved in a job order, and the photos and signatures of the
        old job orders, as set in each company."""
        self.env['ir.attachment'].search([
            ('res_model', '=', self._name),
            ('res_id', '=', 0),
            ('write_date', '<', fields.Datetime.now() - timedelta(days=1)),
        ]).unlink()
        for company in self.env['res.company'].search([('myndaris_workshop_photo_months', '>', 0)]):
            limit = fields.Datetime.now() - relativedelta(
                months=company.myndaris_workshop_photo_months)
            orders = self.with_context(active_test=False).search([
                ('company_id', '=', company.id),
                '|', ('date_delivered', '<', limit),
                # The archived job orders without a delivery count from the reception.
                '&', '&', ('active', '=', False), ('date_delivered', '=', False),
                ('date_in', '<', limit),
                '|', ('photo_ids', '!=', False), ('signed_on', '!=', False),
            ])
            orders.photo_ids.unlink()
            orders.write({'signature': False, 'signed_by': False})
