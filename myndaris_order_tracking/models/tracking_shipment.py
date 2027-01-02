from odoo import api, fields, models
from odoo.exceptions import ValidationError


class MyndarisTrackingShipment(models.Model):
    """What Odoo forgets of a delivery note made from the order, without the Inventory app."""
    _name = 'myndaris.tracking.shipment'
    _description = "Order Tracking Shipment"
    _order = 'date, id'
    _rec_name = 'parcel_number'

    order_id = fields.Many2one('sale.order', string="Order", required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True, index=True)
    date = fields.Date(string="Sent On", required=True, default=fields.Date.context_today)
    carrier_id = fields.Many2one('delivery.carrier', string="Delivery Method")
    parcel_number = fields.Char(string="Parcel Number")
    parcel_link = fields.Char(string="Parcel Link")
    quantities = fields.Json(string="Quantity Sent of Each Order Line", readonly=True)
    products = fields.Char(string="Products", compute='_compute_products')

    @api.depends('quantities')
    def _compute_products(self):
        for shipment in self:
            shipment.products = ', '.join(
                f"{line.product_id.display_name} × {quantity:g}"
                for line, quantity in shipment._get_sent_lines().items())

    @api.constrains('parcel_link')
    def _check_parcel_link(self):
        for shipment in self:
            link = shipment.parcel_link
            if link and not self.env['sale.order']._is_myndaris_tracking_web_link(link):
                raise ValidationError(self.env._("The link of the parcel must start with https:// or http://."))

    def _get_sent_lines(self):
        """ Return the lines of the order that travel in this shipment, with their quantities. """
        self.ensure_one()
        quantities = self.quantities or {}
        return {line: quantities[str(line.id)] for line in self.order_id.order_line if str(line.id) in quantities}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    myndaris_tracking_shipment_ids = fields.One2many(
        'myndaris.tracking.shipment', 'order_id', string="Shipments for the Customer", copy=False)

    def _get_myndaris_tracking_notes(self):
        """ Return the shipments made with delivery notes, with the lines and the quantities of each one. """
        return [
            (shipment, shipment._get_sent_lines())
            for shipment in self.myndaris_tracking_shipment_ids if self.state == 'sale']

    def _get_myndaris_tracking_progress(self, website, kind):
        progress = super()._get_myndaris_tracking_progress(website, kind)
        notes = self._get_myndaris_tracking_notes()
        if not notes:
            return progress
        if progress['transfers']['open'] or progress['transfers']['sent']:
            # The Inventory app was installed later: its transfers only know about the rest of the order.
            progress['waiting_lines'] = progress['waiting_lines'].filtered(
                lambda line: sum(lines.get(line, 0) for _note, lines in notes) < line.product_uom_qty)
            if progress['transfers']['open'] or progress['waiting_lines']:
                progress['partial'] = True
                if kind == 'shipping':
                    progress['stage'] = 'shipped'
        else:
            progress['waiting_lines'] = self._get_myndaris_tracking_products().filtered(
                lambda line: line.qty_delivered < line.product_uom_qty)
        days = [shipment.date for shipment, _lines in notes]
        days += [
            self._get_myndaris_tracking_day(date)
            for date in (progress['dates'].get('shipped'), progress['left_on']) if date]
        progress['left_on'] = max(days)
        progress['dates']['shipped'] = min(days)
        if self._is_myndaris_tracking_handed_over(website, kind):
            progress['dates']['delivered'] = max(days)
        return progress

    def _get_myndaris_tracking_known_shipments(self, website, kind, progress):
        transfers = super()._get_myndaris_tracking_known_shipments(website, kind, progress)
        notes = self._get_myndaris_tracking_notes()
        stage = 'delivered' if self._is_myndaris_tracking_handed_over(website, kind) else 'shipped'
        shipments = []
        if notes and not transfers:
            # The team can also write the quantities in the order, without a delivery note.
            others = {}
            for line in self._get_myndaris_tracking_products():
                quantity = line.qty_delivered - sum(lines.get(line, 0) for _note, lines in notes)
                if line.product_uom_id.compare(quantity, 0) > 0:
                    others[line] = quantity
            if others:
                shipments.append(self._prepare_myndaris_tracking_note(website, stage, others))
        for note, lines in notes:
            shipments.append({
                **self._prepare_myndaris_tracking_note(website, stage, lines),
                'date': self._format_myndaris_tracking_date(note.date),
                'carrier': note.carrier_id.name or '',
                'parcels': [{
                    'number': note.parcel_number or '', 'url': note.parcel_link or '',
                }] if note.parcel_number or note.parcel_link else [],
            })
        return shipments + transfers

    def _prepare_myndaris_tracking_note(self, website, stage, lines):
        return {
            'stage': stage,
            'date': '',
            'is_dropship': False,
            'carrier': '',
            'parcels': [],
            'lines': [
                self._get_myndaris_tracking_product(line.product_id, quantity, line.product_uom_id)
                for line, quantity in lines.items()
            ] if website.myndaris_tracking_show_products else [],
        }

    def _get_myndaris_tracking_last_change(self):
        dates = self.myndaris_tracking_shipment_ids.mapped('date')
        return max([super()._get_myndaris_tracking_last_change(), *map(fields.Datetime.to_datetime, dates)])
