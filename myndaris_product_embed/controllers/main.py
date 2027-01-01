import json

from odoo import http
from odoo.http import request

# How long browsers and proxies can keep the cards, in seconds.
CACHE_DURATION = 300
# The biggest id of the database: a bigger number would be an error there, not a record that does not exist.
MAX_ID = 2 ** 31 - 1
# Values of the form that change the cards.
PREVIEW_FIELDS = (
    'website_id', 'source', 'product_ids', 'category_id', 'max_products', 'layout', 'color_button',
    'color_background', 'button_text', 'lang_id', 'show_price', 'show_old_price', 'show_availability',
    'show_shop_name', 'show_credit',
)


class ProductEmbedController(http.Controller):

    # Without website=True and with save_session=False, the answers do not leave any cookie. The session
    # of a visitor who has signed in to the shop is not used either: see _as_visitor().

    @http.route('/product-embed/<string:key>', type='http', auth='public', methods=['GET'], save_session=False)
    def product_embed(self, key, **kwargs):
        """ The cards alone, to be shown in a frame of another website. """
        self._ignore_campaign()
        embed = self._get_embed(key)
        return self._render_embed(embed, {
            'Cache-Control': f'public, max-age={CACHE_DURATION}',
            # Browsers give it priority over an X-Frame-Options header added by the web server.
            'Content-Security-Policy': f'frame-ancestors {embed._get_frame_ancestors()}',
        }, status=200 if embed.active else 404)

    @http.route(
        f'/product-embed/<string:key>/<int(max={MAX_ID}):product_id>', type='http', auth='public',
        methods=['GET'], save_session=False)
    def product_embed_visit(self, key, product_id, **kwargs):
        """ Add a visit to the total of the day and go to the page of the product. """
        self._ignore_campaign()
        embed = self._get_embed(key)
        product = embed.active and embed._get_visible_products().filtered(lambda product: product.id == product_id)
        if not product:
            # It is no longer shown, but the browser of the visitor had kept the card.
            url = f'{embed.website_id.get_base_url()}/shop'
        else:
            url = embed._get_product_link(product)
            if request.httprequest.method == 'GET' and not request.env['ir.http'].is_a_bot():
                request.env['myndaris.product.embed.stat'].sudo()._count(embed, product)
        response = request.redirect(url, code=302, local=False)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response

    @http.route('/product-embed/preview', type='http', auth='user', methods=['GET'])
    def product_embed_preview(self, values='{}', **kwargs):
        """ The cards with the values of the form, also before they are saved. """
        Embed = request.env['myndaris.product.embed']
        if not Embed.has_access('create'):
            raise request.not_found()
        try:
            values = json.loads(values)
            embed = Embed.new({name: values[name] for name in PREVIEW_FIELDS if name in values})
        except (ValueError, TypeError):
            raise request.not_found() from None
        if not embed.website_id.exists():
            raise request.not_found()
        return self._render_embed(embed._as_visitor(), {
            'Cache-Control': 'no-store',
            'Content-Security-Policy': "frame-ancestors 'self'",
        }, is_preview=True)

    def _ignore_campaign(self):
        """ Forget the campaign parameters of the address: Odoo would save its marketing cookies with them. """
        for parameter, _field, _cookie in request.env['utm.mixin'].tracking_fields():
            request.params.pop(parameter, None)

    def _get_embed(self, key):
        # sudo: visitors have no access to the model. Only the embed with this key is read. The archived ones
        # too, so that the other websites show a tidy message instead of an error page.
        embed_sudo = request.env['myndaris.product.embed'].sudo().with_context(active_test=False).search(
            [('key', '=', key)], limit=1)
        if not embed_sudo:
            raise request.not_found()
        return embed_sudo._as_visitor()

    def _render_embed(self, embed, headers, is_preview=False, status=200):
        html = embed.env['ir.qweb']._render(
            'myndaris_product_embed.embed_page', embed._get_render_values(is_preview=is_preview))
        return request.make_response(html, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('X-Robots-Tag', 'noindex, nofollow'),
            *headers.items(),
        ], status=status)
