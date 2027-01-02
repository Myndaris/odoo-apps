import json
import re
from collections import defaultdict
from datetime import datetime, time, timedelta

import babel.dates

from odoo import api, fields, models
from odoo.tools import float_compare
from odoo.tools.misc import babel_locale_parse, formatLang, get_lang

from .tracking_step import STEP_ICONS

# Order of the steps that Odoo can reach by itself. An order is either shipped or collected.
STAGE_RANK = {'received': 0, 'confirmed': 1, 'preparing': 2, 'shipped': 3, 'ready': 3, 'delivered': 4}
# Days of courtesy after the promised one before asking the customer whether the parcel has arrived.
DAYS_AFTER_EXPECTED = 2
STEPS_BY_KIND = {
    'shipping': ('all', 'goods', 'shipping'),
    'pickup': ('all', 'goods', 'pickup'),
    'service': ('all', 'service'),
}


def get_last_stage(stages):
    """ Return the stage that is further ahead. The steps written by the shop do not say where the products are. """
    return max(stages, key=lambda stage: STAGE_RANK.get(stage, -1))


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _get_myndaris_tracking(self, website):
        """ Return what the tracking page shows, already written.

        The page only receives this: no addresses, names, phones, prices, payments or documents.
        """
        self.ensure_one()
        order = self.sudo()
        kind = order._get_myndaris_tracking_kind()
        progress = order._get_myndaris_tracking_progress(website, kind)
        line = order._get_myndaris_tracking_line(website, progress)
        current = next((step for step in line if step['state'] == 'current'), None)
        stage = get_last_stage(
            [progress['stage'], *(step['record'].stage for step in line if step['state'] != 'next')])
        values = {
            'name': order.name,
            'placed_on': order._format_myndaris_tracking_date(
                order.myndaris_tracking_received or order.date_order),
            'status': 'open',
            'title': current['name'] if current else self.env._("Your order"),
            'message': (current['record'].message or '') if current else '',
            'icon': current['icon'] if current else STEP_ICONS['receipt'],
            'expected': '',
            'notices': [],
            'steps': line,
            'note': order.myndaris_tracking_note or '',
            'note_date': order._format_myndaris_tracking_date(order.myndaris_tracking_note_date),
            'shipments': [],
            'contact': website._get_myndaris_tracking_contact(order.name),
        }
        if order.state == 'cancel':
            values.update({
                'status': 'cancelled',
                'title': self.env._("This order has been cancelled"),
                'message': self.env._("If you did not expect this, please contact us."),
                'icon': "M6 6l12 12M18 6L6 18",
                'steps': [],
            })
            return values
        if progress['returned'] == 'all':
            values.update({
                'status': 'returned',
                'title': self.env._("Your products are back with us"),
                'message': self.env._(
                    "We received the products you returned on %s.",
                    order._format_myndaris_tracking_date(progress['returned_on'])),
                'icon': "M9 14l-5-5 5-5M4 9h10a6 6 0 0 1 0 12h-3",
                'steps': [],
            })
        else:
            values.update(order._get_myndaris_tracking_texts(website, kind, progress, current, stage))
        values['shipments'] = order._get_myndaris_tracking_shipments(website, kind, progress, line)
        return values

    def _get_myndaris_tracking_texts(self, website, kind, progress, current, stage):
        """ Return the expected date, the notices and the text of an order delivered in several parts. """
        today = fields.Date.context_today(self)
        values = {'notices': []}
        # A step marked by hand counts for the whole order.
        is_partial = progress['partial'] and not (current and current['marked'])
        if is_partial:
            if kind == 'pickup' and progress['stage'] == 'ready':
                values['message'] = self.env._("You already have part of your order. The rest is ready to collect.")
            elif kind == 'pickup':
                values['message'] = self.env._("You already have part of your order. We are preparing the rest.")
            elif kind == 'service':
                values['message'] = self.env._("Part of your order is done. We are working on the rest.")
            elif website.myndaris_tracking_delivery_means == 'delivered':
                values['title'] = self.env._("Partly delivered")
                values['message'] = self.env._("You already have part of your order. We are preparing the rest.")
            else:
                values['title'] = self.env._("Partly on its way")
                values['message'] = self.env._(
                    "Part of your order is on its way. We are preparing the rest and will send it separately.")
        if progress['returned'] == 'part':
            values['notices'].append(self.env._(
                "We received some products that you returned on %s.",
                self._format_myndaris_tracking_date(progress['returned_on'])))
        if progress['cancelled']:
            values['notices'].append(self.env._(
                "The delivery of this order has been cancelled. Please contact us if you did not expect it."))
        if progress['unsent']:
            values['notices'].append(self.env._(
                "Some products of this order will not be delivered. Please contact us if you have any question."))
        if stage in ('ready', 'delivered'):
            return values

        expected = self._get_myndaris_tracking_expected_day()
        if expected and expected >= today:
            values['expected'] = self._format_myndaris_tracking_date(expected, 'MMMEd')
        elif stage == 'shipped' and not is_partial:
            # Odoo does not know when a parcel arrives: the customer may already have it.
            left_on = progress['left_on']
            if current and (current['marked'] or not left_on):
                left_on = current['date_value']
            days = website.myndaris_tracking_arrival_days
            limits = [
                day + timedelta(days=margin)
                for day, margin in ((self._get_myndaris_tracking_day(left_on), days), (expected, DAYS_AFTER_EXPECTED))
                if day]
            if days and limits and max(limits) < today:
                values['notices'].append(self.env._(
                    "It should have arrived by now. If you do not have it yet, please contact us."))
        elif expected:
            values['notices'].append(self.env._(
                "It was expected on %s and it is taking longer. We are sorry. If you have any question, please "
                "contact us.", self._format_myndaris_tracking_date(expected)))
        return values

    def _get_myndaris_tracking_expected_day(self):
        """ Return the day promised to the customer, or nothing. """
        promised = self.commitment_date
        if self.myndaris_tracking_date or not promised:
            return self.myndaris_tracking_date
        if promised.time() == time.min:
            # A day chosen without a time: it is the same day in all the time zones.
            return promised.date()
        return self._get_myndaris_tracking_day(promised)

    # === Situation of the order === #

    def _get_myndaris_tracking_kind(self):
        self.ensure_one()
        if not self._get_myndaris_tracking_products():
            return 'service' if self._get_myndaris_tracking_services() else 'shipping'
        return 'pickup' if self.carrier_id._is_myndaris_tracking_pickup() else 'shipping'

    def _get_myndaris_tracking_products(self):
        """ Return the lines with something to deliver. """
        return self.order_line.filtered(
            lambda line: not line.display_type and line.product_id.type == 'consu' and line.product_uom_qty > 0)

    def _get_myndaris_tracking_services(self):
        """ Return the lines with services, without shipping costs, discounts or down payments. """
        return self.order_line.filtered(
            lambda line: not line.display_type and line.product_id.type == 'service' and line.product_uom_qty > 0
            and not line.is_delivery and not line.is_downpayment and line.price_unit >= 0
            and not ('is_reward_line' in line._fields and line.is_reward_line))

    def _get_myndaris_tracking_transfers(self):
        """ Return the transfers that take the products to the customer and those that bring them back.

        Without the Inventory app there are none: the quantities delivered and the steps marked by hand are used.
        """
        self.ensure_one()
        if 'picking_ids' not in self._fields:
            return {'open': (), 'sent': (), 'returned': (), 'cancelled': ()}
        transfers = self.sudo().picking_ids
        to_customer = transfers.filtered(lambda transfer: transfer.location_dest_id.usage == 'customer')
        return {
            'open': to_customer.filtered(lambda transfer: transfer.state not in ('done', 'cancel')),
            'sent': to_customer.filtered(lambda transfer: transfer.state == 'done'),
            'returned': transfers.filtered(
                lambda transfer: transfer.location_id.usage == 'customer' and transfer.state == 'done'),
            'cancelled': to_customer.filtered(lambda transfer: transfer.state == 'cancel'),
        }

    def _get_myndaris_tracking_progress(self, website, kind):
        """ Return what Odoo knows about the order, without the steps marked by hand. """
        self.ensure_one()
        transfers = self._get_myndaris_tracking_transfers()
        received = self.myndaris_tracking_received or self.date_order
        confirmed = self.myndaris_tracking_confirmed or self.date_order
        progress = {
            'stage': 'confirmed' if self.state == 'sale' else 'received',
            'dates': {'received': min(received, confirmed), 'confirmed': confirmed},
            'partial': False,
            'returned': False,
            'returned_on': None,
            'cancelled': False,
            'unsent': False,
            'left_on': None,
            'arrived_transfers': (),
            'transfers': transfers,
            'waiting_lines': self.env['sale.order.line'],
        }
        if self.state != 'sale':
            return progress
        complete = 'delivered' if self._is_myndaris_tracking_handed_over(website, kind) else 'shipped'
        if transfers['open'] or transfers['sent']:
            self._update_myndaris_tracking_progress(progress, kind, complete)
            return progress

        lines = self._get_myndaris_tracking_products() or self._get_myndaris_tracking_services()
        if lines and all(line.qty_delivered >= line.product_uom_qty for line in lines):
            progress['stage'] = complete
        elif any(line.qty_delivered > 0 for line in lines):
            progress.update(partial=True, stage='shipped' if kind == 'shipping' else 'preparing')
        elif transfers['cancelled']:
            progress['cancelled'] = True
        return progress

    @api.model
    def _is_myndaris_tracking_handed_over(self, website, kind):
        """ Whether the customer already has what Odoo says that has been delivered. """
        return kind != 'shipping' or website.myndaris_tracking_delivery_means == 'delivered'

    def _update_myndaris_tracking_progress(self, progress, kind, complete):
        """ Complete the situation of an order with the transfers of the Inventory app. """
        to_send, sent = progress['transfers']['open'], progress['transfers']['sent']
        moves = self.picking_ids.move_ids.filtered(lambda move: move.location_id.usage != 'customer')
        open_moves = moves.filtered(lambda move: move.state not in ('done', 'cancel'))
        missing = self._get_myndaris_tracking_products().filtered(
            lambda line: line.qty_delivered < line.product_uom_qty)
        progress['waiting_lines'] = missing.filtered(
            lambda line: line not in (open_moves & to_send.move_ids).sale_line_id
            and (line in open_moves.sale_line_id or line not in moves.sale_line_id))
        # Nothing is going to take them to the customer, and it is not because the customer returned them.
        unsent = missing & (moves - open_moves).sale_line_id
        progress['unsent'] = bool(
            unsent - open_moves.sale_line_id - progress['transfers']['returned'].move_ids.sale_line_id)
        picked = to_send.move_ids.move_orig_ids.filtered(
            lambda move: move.state == 'done' and move.location_id.usage == 'internal')
        if picked:
            progress['dates']['preparing'] = min(picked.mapped('date'))
        if sent:
            dates = [date for date in sent.mapped('date_done') if date]
            progress['left_on'] = max(dates, default=None)
            progress['dates']['shipped'] = min(dates, default=None)
            if complete == 'delivered':
                progress['dates']['delivered'] = progress['left_on']
            progress['partial'] = bool(to_send or progress['waiting_lines'])
            progress['stage'] = complete
            if progress['partial']:
                progress['stage'] = 'shipped' if kind == 'shipping' else 'preparing'
            self._update_myndaris_tracking_returns(progress)
        if not sent or progress['stage'] == 'preparing':
            if kind == 'pickup' and to_send and all(
                    self._is_myndaris_tracking_transfer_ready(transfer) for transfer in to_send):
                progress['stage'] = 'ready'
            elif picked or sent or any(transfer.state == 'assigned' for transfer in to_send):
                progress['stage'] = 'preparing'

    def _update_myndaris_tracking_returns(self, progress):
        returned = progress['transfers']['returned']
        if not returned:
            return
        balance = defaultdict(float)
        for transfers, sign in ((progress['transfers']['sent'], 1), (returned, -1)):
            for move in transfers.move_ids.filtered(lambda move: move.state == 'done'):
                balance[move.product_id] += sign * move.product_uom._compute_quantity(
                    move.quantity, move.product_id.uom_id)
        everything = not progress['partial'] and all(
            float_compare(quantity, 0, precision_rounding=product.uom_id.rounding) <= 0
            for product, quantity in balance.items())
        progress['returned'] = 'all' if everything else 'part'
        progress['returned_on'] = max((date for date in returned.mapped('date_done') if date), default=None)
        # What the customer returns had already arrived.
        sent = progress['transfers']['sent']
        arrived = returned.move_ids.origin_returned_move_id.picking_id & sent
        if everything or not arrived:
            arrived = sent
        progress['arrived_transfers'] = arrived
        if not progress['partial'] and arrived == sent:
            progress['stage'] = 'delivered'

    @api.model
    def _is_myndaris_tracking_transfer_ready(self, transfer):
        """ Whether the products of a transfer are already prepared, not only reserved. """
        return transfer.state == 'assigned' and any(
            move.state == 'done' and move.location_id.usage == 'internal'
            for move in transfer.move_ids.move_orig_ids)

    # === Line of steps === #

    def _get_myndaris_tracking_steps(self, website):
        """ Return the steps that can be used in this order. """
        self.ensure_one()
        kinds = STEPS_BY_KIND[self.sudo()._get_myndaris_tracking_kind()]
        # sudo: visitors and some employees cannot read the steps.
        Step = self.env['myndaris.tracking.step'].sudo()
        steps = Step.search([('website_id', 'in', (False, website.id)), ('applies_to', 'in', kinds)])
        return (steps | self.sudo().myndaris_tracking_event_ids.step_id).sorted(
            lambda step: (step.sequence, step.id or 0))

    def _get_myndaris_tracking_line(self, website, progress=None):
        """ Return the steps of the order: those done, the current one and those to come. """
        self.ensure_one()
        order = self.sudo()
        progress = progress or order._get_myndaris_tracking_progress(website, order._get_myndaris_tracking_kind())
        marks = {event.step_id.id: event.date for event in order.myndaris_tracking_event_ids if event.step_id}
        rank = STAGE_RANK[progress['stage']]
        steps = order._get_myndaris_tracking_steps(website)
        reached = steps.filtered(lambda step: step.id in marks or STAGE_RANK.get(step.stage, 99) <= rank)
        current = reached[-1:]
        line = []
        is_past = bool(current)
        for step in steps:
            # The order has gone ahead without a step that only the team can mark: nobody has done it.
            is_skipped = is_past and step.stage == 'manual'
            if step not in reached and (is_skipped or not step.show_before):
                continue
            date = marks.get(step.id) or (step in reached and progress['dates'].get(step.stage)) or None
            line.append({
                'record': step,
                'name': step.name,
                'icon': STEP_ICONS[step.icon],
                'state': 'current' if step == current else 'done' if is_past else 'next',
                'marked': step.id in marks,
                'date_value': date,
                'date': order._format_myndaris_tracking_date(date),
            })
            is_past = is_past and step != current
        return line

    # === Shipments === #

    def _get_myndaris_tracking_shipments(self, website, kind, progress, line):
        """ Return each shipment with its situation, its carrier and its products. """
        # A step marked by hand also counts for the transfers that nobody has updated.
        marked = get_last_stage(['received', *(step['record'].stage for step in line if step['marked'])])
        show_products = website.myndaris_tracking_show_products
        parcel = self._get_myndaris_tracking_parcel()
        shipments = self._get_myndaris_tracking_known_shipments(website, kind, progress)
        for shipment in shipments:
            shipment['stage'] = get_last_stage([shipment['stage'], marked])
            shipment['label'] = self._get_myndaris_tracking_stage_label(shipment['stage'], kind)
        pending = progress['waiting_lines']
        if not shipments:
            pending = self._get_myndaris_tracking_products() or self._get_myndaris_tracking_services()
        if pending and (show_products or shipments or parcel):
            has_left = STAGE_RANK[marked] > STAGE_RANK['preparing']
            stage = '' if not shipments else marked if has_left else 'confirmed'
            # Without shipments, one single list says what has left and what has not.
            is_mixed = not shipments and progress['partial'] and not has_left
            shipments.append({
                'stage': stage,
                'label': self._get_myndaris_tracking_stage_label(stage, kind),
                'date': '',
                'is_dropship': False,
                'carrier': self.carrier_id.name or '' if not shipments else '',
                'parcels': [],
                'lines': [
                    self._get_myndaris_tracking_pending_line(line, kind, is_mixed) for line in pending
                ] if show_products else [],
            })
        if parcel and shipments:
            # The number written in the order belongs to the last shipment that has none.
            target = next((item for item in reversed(shipments) if not item['parcels'] and item['stage'] in (
                'shipped', 'delivered', '')), shipments[0])
            target['parcels'].append(parcel)
        for number, shipment in enumerate(shipments, start=1):
            shipment['title'] = self._get_myndaris_tracking_shipment_title(shipment, kind, number, len(shipments))
        return shipments

    def _get_myndaris_tracking_known_shipments(self, website, kind, progress):
        """ Return the shipments that Odoo knows: the transfers of the Inventory app. """
        transfers = progress['transfers']
        sent = sorted(transfers['sent'], key=lambda transfer: (transfer.date_done or datetime.max, transfer.id))
        to_send = sorted(transfers['open'], key=lambda transfer: (transfer.scheduled_date or datetime.max, transfer.id))
        shipments = []
        for transfer in [*sent, *to_send]:
            is_dropship = transfer.location_id.usage == 'supplier'
            carrier = transfer.carrier_id if 'carrier_id' in transfer._fields else self.env['delivery.carrier']
            if not carrier and not is_dropship:
                carrier = self.carrier_id
            shipments.append({
                'stage': 'delivered' if transfer in progress['arrived_transfers']
                         else self._get_myndaris_tracking_transfer_stage(transfer, website, kind),
                'date': self._format_myndaris_tracking_date(transfer.date_done) if transfer in sent else '',
                'is_dropship': is_dropship,
                'carrier': carrier.name or '',
                'parcels': self._get_myndaris_tracking_parcels(transfer),
                'lines': self._get_myndaris_tracking_moves(transfer) if website.myndaris_tracking_show_products else [],
            })
        return shipments

    def _get_myndaris_tracking_shipment_title(self, shipment, kind, number, total):
        if total == 1:
            return self.env._("In this order") if shipment['lines'] else self.env._("Your shipment")
        if kind == 'pickup':
            return self.env._("Part %(number)s of %(total)s", number=number, total=total)
        return self.env._("Shipment %(number)s of %(total)s", number=number, total=total)

    def _get_myndaris_tracking_stage_label(self, stage, kind):
        return {
            'received': self.env._("Pending"),
            'confirmed': self.env._("Pending"),
            'preparing': self.env._("In preparation"),
            'ready': self.env._("Ready to collect"),
            'shipped': self.env._("On its way"),
            'delivered': self.env._("Collected") if kind == 'pickup' else self.env._("Delivered"),
        }.get(stage, '')

    def _get_myndaris_tracking_transfer_stage(self, transfer, website, kind):
        if transfer.state == 'done':
            return 'delivered' if self._is_myndaris_tracking_handed_over(website, kind) else 'shipped'
        if self._is_myndaris_tracking_transfer_ready(transfer):
            return 'ready' if kind == 'pickup' else 'preparing'
        return 'preparing' if transfer.state == 'assigned' else 'confirmed'

    def _get_myndaris_tracking_moves(self, transfer):
        """ Return the products of a transfer. A kit appears with its own name, not with its components. """
        lines, kits = [], self.env['sale.order.line']
        for move in transfer.move_ids.filtered(lambda move: move.state != 'cancel'):
            quantity = move.quantity if move.state == 'done' else move.product_uom_qty
            if not quantity:
                continue
            sale_line = move.sale_line_id
            if sale_line and sale_line.product_id != move.product_id:
                if sale_line not in kits:
                    kits |= sale_line
                    lines.append(self._get_myndaris_tracking_product(sale_line.product_id))
                continue
            lines.append(self._get_myndaris_tracking_product(move.product_id, quantity, move.product_uom))
        return lines

    def _get_myndaris_tracking_pending_line(self, line, kind, is_mixed):
        """ Return a product of the order and, if only a part has been delivered, which one. """
        product = self._get_myndaris_tracking_product(line.product_id, line.product_uom_qty, line.product_uom)
        if 0 < line.qty_delivered < line.product_uom_qty:
            quantity = self._write_myndaris_tracking_quantity(line.qty_delivered, line.product_uom)
            product['situation'] = (
                self.env._("Sent so far: %s", quantity) if kind == 'shipping'
                else self.env._("Delivered so far: %s", quantity))
        elif is_mixed and not line.qty_delivered:
            product['situation'] = self.env._("Still to come")
        return product

    def _get_myndaris_tracking_product(self, product, quantity=None, uom=None):
        """ Return a product without what the customer wrote when buying it, that can be personal. """
        # The visitor only sees the picture of the products that are published in the shop.
        is_visible = bool(product.sudo(False)._filtered_access('read'))
        return {
            'name': product.with_context(display_default_code=False).display_name,
            'quantity': self._write_myndaris_tracking_quantity(quantity, uom) if quantity else '',
            'situation': '',
            'image': f'/web/image/product.product/{product.id}/image_128' if is_visible and product.image_128 else '',
        }

    def _write_myndaris_tracking_quantity(self, quantity, uom):
        text = str(int(quantity)) if quantity == int(quantity) else formatLang(self.env, quantity, digits=2)
        is_unit = not uom or uom == self.env.ref('uom.product_uom_unit', raise_if_not_found=False)
        return text if is_unit else f"{text} {uom.name}"

    def _get_myndaris_tracking_parcels(self, transfer):
        """ Return the tracking numbers of a transfer, with their links: one shipment can have several parcels. """
        if 'carrier_tracking_ref' not in transfer._fields or not transfer.carrier_tracking_ref:
            return []
        link = transfer.carrier_tracking_url or ''
        try:
            parcels = json.loads(link)
        except ValueError:
            parcels = None
        if isinstance(parcels, list):
            parcels = [item for item in parcels if isinstance(item, (list, tuple)) and len(item) == 2]
        if not parcels or not isinstance(parcels, list):
            parcels = [(transfer.carrier_tracking_ref, link)]
        return [{
            'number': str(number),
            'url': url if self._is_myndaris_tracking_web_link(url) else '',
        } for number, url in parcels]

    def _get_myndaris_tracking_parcel(self):
        """ Return the parcel written by hand in the order. """
        number = (self.myndaris_tracking_ref or '').strip()
        link = self.myndaris_tracking_link or ''
        if number and not link:
            link = (self.carrier_id.tracking_url or '').replace('<shipmenttrackingnumber>', number)
        if not self._is_myndaris_tracking_web_link(link):
            link = ''
        return {'number': number, 'url': link} if number or link else None

    @api.model
    def _is_myndaris_tracking_web_link(self, link):
        return isinstance(link, str) and bool(re.fullmatch(r'https?://[^\s"\'<>\\]+', link))

    def _get_myndaris_tracking_day(self, value):
        """ Return the day of a date or of a moment, in the time zone of the visitor. """
        return fields.Datetime.context_timestamp(self, value).date() if isinstance(value, datetime) else value

    def _format_myndaris_tracking_date(self, value, skeleton='MMMd'):
        """ Write a date as people do, in the language and the time zone of the visitor: 'Jan 4', '4 ene'. """
        if not value:
            return ''
        value = self._get_myndaris_tracking_day(value)
        if value.year != fields.Date.context_today(self).year:
            skeleton = f'y{skeleton}'
        return babel.dates.format_skeleton(skeleton, value, locale=babel_locale_parse(get_lang(self.env).code))
