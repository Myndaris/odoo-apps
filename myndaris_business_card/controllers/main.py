from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request
from odoo.modules import get_manifest

# The biggest id of the database: a bigger number would be an error there, not a record that does not exist.
MAX_ID = 2 ** 31 - 1


class BusinessCards(http.Controller):

    def _sitemap_cards(env, rule, qs):
        # sudo: visitors have no access to the model, only to the published cards through this controller.
        cards = env['myndaris.business.card'].sudo().search([
            ('website_id', '=', env['website'].get_current_website().id),
            ('state', '=', 'published'), ('is_indexed', '=', True)])
        for card in cards:
            loc = f'/card/{card.slug}'
            if not qs or qs.lower() in loc:
                yield {'loc': loc, 'lastmod': card.write_date.date()}

    # save_session=False: the card works without a session, so it does not leave its cookie.
    @http.route(
        '/card/<string:slug>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=_sitemap_cards, save_session=False)
    def business_card(self, slug, **kwargs):
        # The visits of the team are not counted.
        return self._render_card(self._get_public_card(slug), is_counted=not request.env.user._is_internal())

    @http.route(
        '/card/<string:slug>/<string:file_name>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False, save_session=False)
    def business_card_file(self, slug, file_name, v=None, **kwargs):
        card_sudo = self._get_public_card(slug)
        if self._is_off(card_sudo) and file_name != 'logo':
            if file_name == 'contact.vcf':
                return request.redirect(f'/card/{card_sudo.slug}')
            raise request.not_found()
        return self._send_file(card_sudo, file_name, is_immutable=bool(v))

    @http.route(
        f'/card/preview/<int(max={MAX_ID}):card_id>', type='http', auth='user', methods=['GET'], website=True,
        multilang=False, sitemap=False)
    def business_card_preview(self, card_id, **kwargs):
        """ Show the card to whoever can see it in Odoo, with the design being chosen in its form. """
        card_sudo = self._get_readable_card(card_id)
        overrides = None
        if 'own_design' in kwargs:
            overrides = {**kwargs, 'own_design': kwargs['own_design'] == '1'}
        return self._render_card(card_sudo, overrides=overrides, is_preview=True)

    @http.route(
        f'/card/preview/<int(max={MAX_ID}):card_id>/<string:file_name>', type='http', auth='user', methods=['GET'],
        website=True, multilang=False, sitemap=False)
    def business_card_preview_file(self, card_id, file_name, download=None, **kwargs):
        return self._send_file(self._get_readable_card(card_id), file_name, is_download=bool(download))

    # Browsers do not let other websites send JSON here, so no CSRF token is needed.
    @http.route('/card/count', type='jsonrpc', auth='public', methods=['POST'], save_session=False)
    def business_card_count(self, card_id=None, kind=None, **kwargs):
        """ Add one visit of the card, or one contact saved, to the total of the day. """
        if not isinstance(card_id, int) or not 0 < card_id <= MAX_ID or kind not in ('view', 'save'):
            return False
        if request.env.user._is_internal() or request.env['ir.http'].is_a_bot():
            return False
        # sudo: visitors have no access to the models. Nothing about them is read or stored.
        card_sudo = request.env['myndaris.business.card'].sudo().search(
            [('id', '=', card_id), ('state', '=', 'published')])
        if card_sudo:
            request.env['myndaris.business.card.stat'].sudo()._count(card_sudo, kind)
        return True

    def _get_public_card(self, slug):
        """ Return the card of this website with that address, also when it is switched off. """
        # sudo: visitors have no access to the model. Drafts and cards of other websites are not shown.
        card_sudo = request.env['myndaris.business.card'].sudo().search([
            ('website_id', '=', request.website.id), ('slug', '=', slug.lower()), ('state', '!=', 'draft'),
        ], limit=1)
        if not card_sudo:
            raise request.not_found()
        return card_sudo

    def _get_readable_card(self, card_id):
        """ Return the card if the current user can see it in Odoo, in their language. """
        card = request.env['myndaris.business.card'].browse(card_id).exists()
        try:
            card.check_access('read')
        except AccessError:
            card = card.browse()
        if not card:
            raise request.not_found()
        if request.env.user.lang in request.env['res.lang']._get_frontend():
            request.update_context(lang=request.env.user.lang)
        # sudo: the same values as the public card, that reads fields of the website and its company.
        return card.with_context(lang=request.env.lang).sudo()

    def _is_off(self, card_sudo):
        return card_sudo.state == 'off' or (card_sudo.state == 'published' and card_sudo.has_left)

    def _send_file(self, card_sudo, file_name, is_immutable=False, is_download=False):
        """ Send one of the files of the card: its images, its QR code or the contact file. """
        if file_name in ('photo', 'logo'):
            record, field_name, size = (card_sudo, 'photo', (1024, 1024)) if file_name == 'photo' \
                else (card_sudo._get_logo_company().partner_id, 'image_1920', (480, 160))
            if not record or not record[field_name]:
                raise request.not_found()
            stream = request.env['ir.binary']._get_image_stream_from(
                record, field_name, width=size[0], height=size[1])
            stream.public = True
            # The address changes with every edition of the card: browsers can keep the image.
            response = stream.get_response(immutable=is_immutable)
        else:
            content, mimetype = {
                'contact.vcf': lambda: (card_sudo._get_vcard(), 'text/vcard; charset=utf-8'),
                'qr.svg': lambda: (card_sudo._get_qr_svg(), 'image/svg+xml'),
                'qr.png': lambda: (card_sudo._get_qr_png(), 'image/png'),
            }.get(file_name, lambda: (None, None))()
            if content is None:
                raise request.not_found()
            # "inline" makes the iPhone open the contact at once. Other systems download it just the same.
            disposition = 'attachment' if is_download else 'inline'
            name = f'{card_sudo.slug}.vcf' if file_name == 'contact.vcf' else f'{card_sudo.slug}-{file_name}'
            response = request.make_response(content, headers=[
                ('Content-Type', mimetype),
                ('Content-Length', len(content)),
                ('Content-Disposition', f'{disposition}; filename="{name}"'),
                ('X-Content-Type-Options', 'nosniff'),
            ])
        if not card_sudo.is_indexed:
            response.headers['X-Robots-Tag'] = 'noindex'
        return response

    def _render_card(self, card_sudo, overrides=None, is_preview=False, is_counted=False):
        # bin_size: the page only needs to know whether there is a photo, not to read it from the disk.
        card_sudo = card_sudo.with_context(bin_size=True)
        is_off = self._is_off(card_sudo)
        values = card_sudo._get_off_render_values(overrides) if is_off else card_sudo._get_render_values(overrides)
        is_indexed = card_sudo.is_indexed and not is_off and not is_preview
        path = f'/card/{card_sudo.slug}'
        base_url = card_sudo.website_id.get_base_url()
        IrHttp = request.env['ir.http']
        current = request.env['res.lang']._get_data(code=request.env.lang)
        languages = [{
            'name': lang.name.split('/').pop().strip(),
            'code': lang.code.replace('_', '-'),
            'hreflang': lang.hreflang,
            'is_current': lang.code == current.code,
            'url': IrHttp._url_localized(path, lang_code=lang.code, canonical_domain=base_url),
            # Through the route of Odoo that remembers the chosen language.
            'switch_url': f'/website/lang/{lang.url_code}?r={path}',
        } for lang in request.env['res.lang']._get_frontend().values()]
        response = request.render('myndaris_business_card.business_card_page', {
            **values,
            'website_sudo': card_sudo.website_id,
            'is_off': is_off,
            'is_preview': is_preview,
            'is_indexed': is_indexed,
            'is_counted': is_counted and not is_off,
            'base_url': base_url,
            'files_url': f'/card/preview/{card_sudo.id}' if is_preview else path,
            'canonical_url': IrHttp._url_localized(path, lang_code=current.code, canonical_domain=base_url),
            'default_url': base_url + path,
            'html_lang': current.code.replace('_', '-'),
            'html_dir': current.direction,
            'card_languages': languages if len(languages) > 1 else [],
            # Browsers keep the style and the script for days: their address changes with each version.
            'assets_version': get_manifest('myndaris_business_card')['version'],
        })
        if not is_indexed:
            response.headers['X-Robots-Tag'] = 'noindex'
        return response
