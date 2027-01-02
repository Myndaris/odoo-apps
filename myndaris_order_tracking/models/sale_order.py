import re
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import consteq, email_normalize, hmac
from odoo.tools.mail import email_normalize_all


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    myndaris_tracking_event_ids = fields.One2many(
        'myndaris.tracking.event', 'order_id', string="Steps Marked by Hand", copy=False)
    myndaris_tracking_received = fields.Datetime(string="Tracking: Received On", readonly=True, copy=False)
    myndaris_tracking_confirmed = fields.Datetime(string="Tracking: Confirmed On", readonly=True, copy=False)
    myndaris_tracking_date = fields.Date(
        string="Expected Date for the Customer", copy=False,
        help="Empty: the delivery date promised in the order, if there is one.")
    myndaris_tracking_note = fields.Text(
        string="Public Note", copy=False,
        help="The customer sees it at once in the tracking page of this order.")
    myndaris_tracking_note_date = fields.Datetime(string="Public Note Changed On", readonly=True, copy=False)
    myndaris_tracking_ref = fields.Char(string="Parcel Number", copy=False)
    myndaris_tracking_link = fields.Char(
        string="Parcel Link", copy=False,
        help="Web page of the carrier to follow the parcel. Empty: the one of the delivery method, if it has a tracking link.")
    myndaris_tracking_link_version = fields.Integer(readonly=True, copy=False)
    myndaris_tracking_url = fields.Char(string="Private Tracking Link", compute='_compute_myndaris_tracking_url')
    myndaris_tracking_note_mail = fields.Boolean(compute='_compute_myndaris_tracking_url')
    myndaris_tracking_title = fields.Char(string="Title Shown Now", compute='_compute_myndaris_tracking_title')
    myndaris_tracking_step_id = fields.Many2one(
        'myndaris.tracking.step', string="Step Shown Now", compute='_compute_myndaris_tracking_step')
    myndaris_tracking_next_step_id = fields.Many2one(
        'myndaris.tracking.step', string="Next Step", compute='_compute_myndaris_tracking_step')
    myndaris_tracking_available_step_ids = fields.Many2many(
        'myndaris.tracking.step', compute='_compute_myndaris_tracking_step')

    @api.depends('website_id', 'company_id', 'state', 'myndaris_tracking_link_version')
    def _compute_myndaris_tracking_url(self):
        for order in self:
            website = order._get_myndaris_tracking_website()
            is_open = bool(order._origin.id and website and order._is_myndaris_tracking_open(website))
            order.myndaris_tracking_url = is_open and order._get_myndaris_tracking_url(website)
            order.myndaris_tracking_note_mail = website.myndaris_tracking_note_mail

    @api.depends(
        'state', 'website_id', 'carrier_id', 'order_line.qty_delivered', 'order_line.product_uom_qty',
        'myndaris_tracking_event_ids.step_id')
    def _compute_myndaris_tracking_step(self):
        for order in self:
            website = order._get_myndaris_tracking_website()
            steps = order._get_myndaris_tracking_steps(website)
            order.myndaris_tracking_available_step_ids = steps
            line = []
            if website and order.state in ('sent', 'sale'):
                line = order._get_myndaris_tracking_line(website)
            order.myndaris_tracking_step_id = next(
                (step['record'] for step in line if step['state'] == 'current'), False)
            order.myndaris_tracking_next_step_id = next(
                (step['record'] for step in line if step['state'] == 'next'), False)

    @api.depends('state', 'myndaris_tracking_step_id')
    @api.depends_context('lang')
    def _compute_myndaris_tracking_title(self):
        """ The same title as in the page, for the emails: 'Partly on its way', 'This order has been cancelled'. """
        for order in self:
            website = order._get_myndaris_tracking_website()
            order.myndaris_tracking_title = order._get_myndaris_tracking(website)['title'] if website else False

    @api.constrains('myndaris_tracking_link')
    def _check_myndaris_tracking_link(self):
        for order in self:
            if order.myndaris_tracking_link and not self._is_myndaris_tracking_web_link(order.myndaris_tracking_link):
                raise ValidationError(self.env._("The link of the parcel must start with https:// or http://."))

    def write(self, vals):
        now = fields.Datetime.now()
        state = vals.get('state')
        received = self.filtered(
            lambda order: not order.myndaris_tracking_received) if state in ('sent', 'sale') else self.browse()
        confirmed = self.filtered(lambda order: order.state != 'sale') if state == 'sale' else self.browse()
        reopened = self.filtered(lambda order: order.state != 'draft') if state == 'draft' else self.browse()
        note = (vals.get('myndaris_tracking_note') or '').strip()
        noted = self.browse()
        if 'myndaris_tracking_note' in vals:
            noted = self.filtered(lambda order: (order.myndaris_tracking_note or '').strip() != note)
        result = super().write(vals)
        if received:
            super(SaleOrder, received).write({'myndaris_tracking_received': now})
        if confirmed:
            super(SaleOrder, confirmed).write({'myndaris_tracking_confirmed': now})
        if reopened:
            # What the team marked belongs to the previous confirmation. sudo: who can reopen the order can do it.
            reopened.sudo().myndaris_tracking_event_ids.unlink()
            super(SaleOrder, reopened).write({'myndaris_tracking_ref': False, 'myndaris_tracking_link': False})
        if noted:
            super(SaleOrder, noted).write({'myndaris_tracking_note_date': now if note else False})
            if note and not self.env.context.get('myndaris_tracking_no_mail'):
                noted._filter_myndaris_tracking_note_mail()._send_myndaris_tracking_news()
        return result

    # === Private link === #

    def _get_myndaris_tracking_website(self):
        """ Return the website whose page shows the order, as superuser. """
        self.ensure_one()
        order = self.sudo()
        return order.website_id or order.company_id.website_id

    def _get_myndaris_tracking_signature(self):
        self.ensure_one()
        return hmac(
            self.sudo().env, 'myndaris_order_tracking',
            (self._origin.id, self.sudo().myndaris_tracking_link_version or 0))[:32]

    def _get_myndaris_tracking_url(self, website):
        self.ensure_one()
        return f"{website.get_base_url()}/track-order/{self._origin.id}/{self._get_myndaris_tracking_signature()}"

    def _is_myndaris_tracking_signature(self, signature):
        return bool(re.fullmatch(r'[0-9a-f]{32}', signature or '')) \
            and consteq(signature, self._get_myndaris_tracking_signature())

    def _get_myndaris_tracking_mail_button(self):
        """ Return the button that goes at the end of the emails, in the language of the customer. """
        self.ensure_one()
        order = self.sudo().with_context(lang=self.sudo().partner_id.lang or self.env.lang)
        return Markup(order.env['ir.qweb']._render('myndaris_order_tracking.mail_button', {
            'tracking_url': order._get_myndaris_tracking_url(order._get_myndaris_tracking_website()),
            'company': order.company_id,
        }))

    # === Who can see an order === #

    def _is_myndaris_tracking_open(self, website):
        """ Whether the page of the website shows this order to whoever proves that it is theirs. """
        self.ensure_one()
        order = self.sudo()
        if not website.myndaris_tracking_enabled or order.company_id != website.sudo().company_id:
            return False
        if order.website_id:
            if order.website_id != website or order.state not in ('sent', 'sale', 'cancel'):
                return False
        elif not website.myndaris_tracking_all_orders:
            return False
        elif order.state != 'sale' and not (order.state == 'cancel' and order.myndaris_tracking_confirmed):
            # A quotation prepared by the team is not an order yet.
            return False
        limit = fields.Datetime.now() - timedelta(days=website.myndaris_tracking_max_days)
        return order._get_myndaris_tracking_last_change() >= limit

    def _get_myndaris_tracking_last_change(self):
        self.ensure_one()
        dates = [
            self.date_order, self.create_date, self.myndaris_tracking_received, self.myndaris_tracking_confirmed,
            self.myndaris_tracking_note_date, self.commitment_date,
            *self.myndaris_tracking_event_ids.mapped('date'),
            *(transfer.date_done for transfer in self._get_myndaris_tracking_transfers()['sent']),
        ]
        if self.myndaris_tracking_date:
            dates.append(fields.Datetime.to_datetime(self.myndaris_tracking_date))
        return max(date for date in dates if date)

    @api.model
    def _find_myndaris_tracked_order(self, website, number, proof, visitor):
        """ Look for the order of a customer without an account.

        The caller must give the same answer to all the searches without result: the page never tells whether
        the number exists.

        :param website website: website of the page, as superuser
        :param str number: order number written by the visitor
        :param str proof: email or postcode written by the visitor
        :param str visitor: network address of the visitor
        :return: the order as superuser, empty if it is not found, and the limit reached: 'visitor', 'order',
            'email' or False
        :rtype: tuple(sale.order, str | bool)
        """
        nothing = self.sudo().browse()
        number = number.lstrip('#').strip()
        Attempt = self.env['myndaris.tracking.attempt'].sudo()
        limit, attempts = Attempt._start_search(Attempt._get_limits(website, number, proof, visitor))
        if limit:
            return nothing, limit

        orders = nothing.search([
            ('name', 'in', list({number, number.upper()})),
            ('company_id', '=', website.company_id.id),
            ('state', 'in', ('sent', 'sale', 'cancel')),
        ], order='id desc', limit=5)
        for order in orders:
            if order._is_myndaris_tracking_proof(proof, website) and order._is_myndaris_tracking_open(website):
                Attempt._forget_search(attempts)
                return order, False
        return nothing, False

    def _is_myndaris_tracking_proof(self, proof, website):
        """ Whether the email or the postcode is the one of the customer. """
        self.ensure_one()
        partners = self.partner_id | self.partner_invoice_id | self.partner_shipping_id
        if '@' in proof:
            if website.myndaris_tracking_identify == 'postcode':
                return False
            emails = {email for partner in partners for email in email_normalize_all(partner.email or '')}
            # Some shops write their own email in the customers who have none: everybody knows it.
            emails -= {
                email_normalize(email or '')
                for email in (self.company_id.email, website.myndaris_tracking_contact_email)}
            return email_normalize(proof) in emails
        if website.myndaris_tracking_identify == 'email':
            return False
        # The address of a collection point is public.
        if self._is_myndaris_tracking_collection_point():
            partners = self.partner_id | self.partner_invoice_id
        postcodes = {re.sub(r'[\W_]', '', partner.zip or '').upper() for partner in partners}
        postcode = re.sub(r'[\W_]', '', proof).upper()
        return bool(postcode) and postcode in postcodes

    def _is_myndaris_tracking_collection_point(self):
        """ Whether the delivery address is that of a shop or of a collection point of the carrier. """
        self.ensure_one()
        partner = self.partner_shipping_id
        return bool(
            self.carrier_id._is_myndaris_tracking_pickup()
            or ('pickup_location_data' in self._fields and self.pickup_location_data)
            or ('pickup_location_data' in partner._fields and partner.pickup_location_data)
            or ('is_pickup_location' in partner._fields and partner.is_pickup_location))

    # === Work of the team === #

    def action_myndaris_tracking_next(self):
        """ Mark the next step of the order by hand. """
        self.ensure_one()
        if not self.myndaris_tracking_next_step_id:
            raise UserError(self.env._("This order is already in its last step."))
        self._mark_myndaris_tracking_step(self.myndaris_tracking_next_step_id)

    def _get_myndaris_tracking_own_step(self, step):
        """ Return the step of this order that means the same as another one: 'Collected' for 'Delivered'. """
        self.ensure_one()
        steps = self._get_myndaris_tracking_steps(self._get_myndaris_tracking_website())
        if step in steps:
            return step
        return steps.filtered(lambda own: own.stage == step.stage and step.stage != 'manual')[:1]

    def _mark_myndaris_tracking_step(self, step, date=None):
        """ Mark a step by hand. If it was already marked, only its date changes. """
        date = date or fields.Datetime.now()
        for order in self:
            event = order.myndaris_tracking_event_ids.filtered(lambda event: event.step_id == step)
            if event:
                event.date = date
            else:
                order.write({'myndaris_tracking_event_ids': [fields.Command.create({'step_id': step.id, 'date': date})]})

    def action_open_myndaris_tracking_page(self):
        self.ensure_one()
        if not self.myndaris_tracking_url:
            raise UserError(self.env._(
                "The tracking page does not show this order. Check that it is confirmed, that it is not too old and "
                "the settings of the page in Website > Configuration > Settings."))
        return {'type': 'ir.actions.act_url', 'url': self.myndaris_tracking_url, 'target': 'new'}

    def action_renew_myndaris_tracking_link(self):
        """ Make a new private link: the previous one stops working. """
        for order in self:
            order.myndaris_tracking_link_version += 1

    def action_send_myndaris_tracking_news(self):
        """ Email the customer with the step of the order and the public note. """
        if not self._send_myndaris_tracking_news():
            raise UserError(self.env._(
                "The email has not been sent: the customer has no email address or the tracking page does not show "
                "this order."))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': self.env._("The email is on its way to the customer.")},
        }

    def _filter_myndaris_tracking_note_mail(self):
        """ Return the orders whose website emails the changes of the public note. """
        return self.filtered(lambda order: order._get_myndaris_tracking_website().myndaris_tracking_note_mail)

    def _send_myndaris_tracking_news(self):
        """ Email the customers of the orders. Return the orders with an email. """
        template = self.env.ref('myndaris_order_tracking.mail_template_news', raise_if_not_found=False)
        orders = self.filtered(
            lambda order: order.partner_id.email and order.myndaris_tracking_url) if template else self.browse()
        for order in orders:
            order.message_post_with_source(
                template, email_layout_xmlid='mail.mail_notification_light', subtype_xmlid='mail.mt_comment')
        return orders
