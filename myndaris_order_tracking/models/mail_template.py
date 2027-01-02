from odoo import models


class MailTemplate(models.Model):
    _inherit = 'mail.template'

    def _generate_template(self, res_ids, render_fields, *args, **kwargs):
        """ Add the tracking button to the emails that confirm an order or its shipment. """
        results = super()._generate_template(res_ids, render_fields, *args, **kwargs)
        if 'body_html' in render_fields and self.model in ('sale.order', 'stock.picking', 'delivery.note.wizard'):
            for res_id, order in self._get_myndaris_tracking_orders(res_ids).items():
                body = results.get(res_id, {}).get('body_html')
                if body and '/track-order/' not in body:
                    results[res_id]['body_html'] = body + order._get_myndaris_tracking_mail_button()
        return results

    def _get_myndaris_tracking_orders(self, res_ids):
        """ Return the orders whose link goes in the emails made with this template, by id of the record. """
        self.ensure_one()
        # sudo: the person who sends the email may not have access to the sales orders.
        records = self.env[self.model].sudo().browse([res_id for res_id in res_ids if res_id]).exists()
        orders = {}
        for record in records:
            if self.model == 'sale.order':
                order = record
                templates = order._get_confirmation_template() if order.state == 'sale' else self.browse()
            elif self.model == 'delivery.note.wizard':
                order = record.so_id
                templates = self.env.ref('delivery.mail_template_data_delivery_note', raise_if_not_found=False) or self.browse()
            else:
                order = record.sale_id if 'sale_id' in record._fields else self.env['sale.order']
                templates = record.company_id.stock_mail_confirmation_template_id
            website = order._get_myndaris_tracking_website() if order and self in templates else None
            if website and website.myndaris_tracking_mail_button and order._is_myndaris_tracking_open(website):
                orders[record.id] = order
        return orders
