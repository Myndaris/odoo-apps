import re

from odoo.http import Controller, request, route
from odoo.tools import consteq
from odoo.tools.misc import format_date, formatLang

from ..tools.colors import ink_on


class ProductCatalogController(Controller):

    def _get_catalog(self, token):
        """Catalog of a public link that still works, or an empty record."""
        catalog = request.env['myndaris.product.catalog'].sudo()
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            return catalog
        catalog = catalog.search([('public_token', '=', token)], limit=1)
        if not catalog or not consteq(catalog.public_token, token) or not catalog._is_public():
            return catalog.browse()
        return catalog

    def _make_private(self, response):
        """The address is a secret: it must not reach the search engines or the websites that are opened from the page."""
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    def _render_page(self, catalog):
        # The same answer for links that have expired, that were withdrawn and that never existed
        values = {'catalog': catalog}
        if catalog:
            cover = catalog.printed_cover
            megabytes = formatLang(request.env, max(catalog.pdf_size / 1024 ** 2, 0.1), digits=1)
            values.update(
                cover=cover,
                ink=ink_on(cover['color_primary']),
                valid_until=format_date(request.env, cover['valid_until']),
                size=request.env._("PDF, %(pages)s pages, %(megabytes)s MB", pages=catalog.page_count, megabytes=megabytes))
        return self._make_private(request.render('myndaris_product_catalog.public_page', values, status=200 if catalog else 404))

    @route('/product-catalog/<string:token>', type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def product_catalog_page(self, token, **kwargs):
        return self._render_page(self._get_catalog(token))

    @route('/product-catalog/<string:token>/cover', type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def product_catalog_cover(self, token, **kwargs):
        catalog = self._get_catalog(token)
        if not catalog.printed_image:
            return self._render_page(catalog.browse())
        stream = request.env['ir.binary'].sudo()._get_image_stream_from(catalog, 'printed_image')
        return self._make_private(stream.get_response())

    @route('/product-catalog/<string:token>/download', type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def product_catalog_download(self, token, **kwargs):
        catalog = self._get_catalog(token)
        if not catalog:
            return self._render_page(catalog)
        stream = request.env['ir.binary'].sudo()._get_stream_from(catalog, 'pdf_file', filename=catalog.pdf_filename, mimetype='application/pdf')
        if request.httprequest.method == 'GET' and 'Range' not in request.httprequest.headers:
            catalog.download_count += 1  # only the total: nothing about who downloads it is saved
        return self._make_private(stream.get_response(as_attachment=True))
