import base64

from odoo import models
from odoo.tools import file_open


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _myndaris_has_goods(self):
        """ Tell whether the order has goods, to which the legal guarantee notice applies. """
        self.ensure_one()
        # The products chosen in a combo have their own lines.
        return any(line.product_id.type == 'consu' for line in self.order_line)

    def _myndaris_get_garan_products(self):
        """ Return the products of the order that have a GARAN label. """
        self.ensure_one()
        return self.order_line.product_id.product_tmpl_id.filtered(
            lambda product: product._myndaris_get_garan_values())

    def _process_attachments_for_template_post(self, mail_template):
        """ Add the notice and the labels to the order confirmation email of the online shop. """
        result = super()._process_attachments_for_template_post(mail_template)
        for order in self:
            if not (
                order.website_id.myndaris_guarantee_enabled
                and order.website_id.myndaris_guarantee_in_email
                and mail_template == order._get_confirmation_template()
            ):
                continue
            attachments = order._myndaris_get_guarantee_attachments()
            if attachments:
                result.setdefault(order.id, {}).setdefault('attachments', []).extend(attachments)
        return result

    def _myndaris_get_guarantee_attachments(self):
        """ Return the files for the customer as (name, content in base64). """
        self.ensure_one()
        attachments = []
        website = self.website_id
        if self._myndaris_has_goods():
            notice = website._myndaris_get_notice(
                website._myndaris_get_notice_lang(self.partner_id.lang))
            with file_open(notice['pdf_path'], 'rb') as notice_file:
                attachments.append((
                    f"{notice['title']}.pdf", base64.b64encode(notice_file.read())))
        for product in self._myndaris_get_garan_products().with_context(bin_size=False):
            attachments.append((
                f"GARAN {product.myndaris_garan_brand} {product.myndaris_garan_model}.png",
                product.myndaris_garan_label))
        return attachments
