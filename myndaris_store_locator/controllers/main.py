import json

from odoo import http
from odoo.http import request
from odoo.tools.json import scriptsafe as json_scriptsafe
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)


class StoreLocator(http.Controller):

    def _sitemap_stores(env, rule, qs):
        website = env['website'].get_current_website()
        stores = env['myndaris.store'].sudo().search([
            ('is_published', '=', True), ('website_id', 'in', (False, website.id)),
        ])
        if stores and (not qs or qs.lower() in '/stores'):
            yield {'loc': '/stores'}
        for store in stores:
            if not qs or qs.lower() in store.website_url.lower():
                yield {'loc': store.website_url, 'lastmod': store.write_date.date()}

    def _get_map_values(self, website, is_store_page=False):
        """ Return the map service of the website, as the templates and the script of the page need it. """
        values = website._get_myndaris_stores_map()
        return dict(values, credits=json.dumps(values['credits']), unit=website.myndaris_stores_unit)

    @http.route('/stores', type='http', auth='public', website=True, readonly=True,
                sitemap=_sitemap_stores, list_as_website_content=_lt("Stores"))
    def myndaris_stores(self, **kwargs):
        website = request.website
        is_editor = request.env.user.has_group('website.group_website_designer')
        domain = [('website_id', 'in', (False, website.id))]
        if not is_editor:
            domain.append(('is_published', '=', True))
        stores = request.env['myndaris.store'].search(domain)
        with_country = len(stores.country_id) > 1
        stores_values = [store._get_website_values(website, with_country=with_country) for store in stores]
        services = request.env['myndaris.store.service'].sudo().search([('store_ids', 'in', stores.ids)])
        map_values = self._get_map_values(website)
        return request.render('myndaris_store_locator.stores', {
            'stores': stores_values,
            'services': services,
            'store_map': map_values,
            'show_map': map_values['mode'] != 'off' and any(values['has_position'] for values in stores_values),
            'can_locate': any(values['has_position'] for values in stores_values),
            'is_store_editor': is_editor,
        })

    @http.route('/stores/<model("myndaris.store"):store>', type='http', auth='public', website=True,
                readonly=True, sitemap=False)
    def myndaris_store(self, store, **kwargs):
        website = request.website
        is_editor = request.env.user.has_group('website.group_website_designer')
        is_visible = store.is_published and store.active
        if store.website_id and store.website_id != website or not (is_visible or is_editor):
            raise request.not_found()
        map_values = self._get_map_values(website)
        base_url = website.get_base_url()
        url = request.env['ir.http']._url_localized(
            lang_code=request.lang.code, canonical_domain=base_url)
        values = store._get_website_values(website)
        return request.render('myndaris_store_locator.store', {
            **values,
            'main_object': store,
            'store_values': values,
            'store_map': map_values,
            'show_map': map_values['mode'] != 'off' and values['has_position'],
            'is_store_editor': is_editor,
            'store_data': json_scriptsafe.dumps({
                '@context': 'https://schema.org',
                **store._get_structured_data(url, base_url),
            }, ensure_ascii=False),
        })
