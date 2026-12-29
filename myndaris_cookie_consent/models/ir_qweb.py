from markupsafe import Markup

from odoo import api, models
from odoo.http import request

from ..tools import hold_attributes


class IrQweb(models.AbstractModel):
    _inherit = 'ir.qweb'

    def _get_template_cache_keys(self):
        return super()._get_template_cache_keys() + ['cookie_consent_block']

    def _prepare_frontend_environment(self, values):
        irQweb = super()._prepare_frontend_environment(values)
        website = request.website
        if not website.cookie_consent_enabled:
            return irQweb
        return irQweb.with_context(
            # Odoo compiles each template twice, with and without its own blocking. That is not needed: this
            # module turns it off (see _should_remove_third_party_trackers).
            cookies_allowed=True,
            cookie_consent_block=website._cookie_consent_must_block(),
        )

    def _post_processing_att(self, tagName, atts):
        """ Block the scripts and frames that need consent.

        The result does not depend on the choice of the visitor, because it can be cached: the browser
        releases what the visitor has accepted (see consent_head.js).
        """
        held = {}
        if (
            tagName in ('iframe', 'script')
            and self.env.context.get('cookie_consent_block')
            and self.env.context.get('website_id')
            and not atts.get('data-no-post-process')
        ):
            website = self.env['website'].browse(self.env.context['website_id'])
            category = website._cookie_consent_classify(tagName, atts)
            if category:
                held = hold_attributes(tagName, atts, category)
                # Kept apart: the website module would translate or move to the CDN the original address.
                atts = {name: value for name, value in atts.items() if name not in ('src', 'type')}
        atts = super()._post_processing_att(tagName, atts)
        if held:
            held.pop('__is_static_node', None)
            atts = {**held, **atts}
        return atts

    def _compile_node(self, el, compile_context, level):
        """ Block the scripts of the "Embed Code" blocks as the custom code of the website, because the users paste
        there the code of other websites. It is done here because the class of the block is not kept later.
        """
        if (
            self.env.context.get('cookie_consent_block')
            and 's_embed_code' in (el.get('class') or '').split()
            and (website := self.env['website'].browse(self.env.context.get('website_id')))
        ):
            for script in el.iter('script'):
                attrs = dict(script.attrib)
                category = website._cookie_consent_classify(
                    'script', attrs, content=script.text or '', is_custom_code=True)
                if category:
                    script.attrib.clear()
                    script.attrib.update(hold_attributes('script', attrs, category))
        return super()._compile_node(el, compile_context, level)


class IrQwebFieldHtml(models.AbstractModel):
    _inherit = 'ir.qweb.field.html'

    @api.model
    def value_to_html(self, value, options):
        """ Block the scripts of the content of the records, such as the posts of a blog. """
        result = super().value_to_html(value, options)
        if (
            result
            and '<script' in result
            and self.env.context.get('cookie_consent_block')
            and (website := self.env['website'].browse(self.env.context.get('website_id')))
        ):
            # Markup: the field is already trusted HTML, and only the attributes of its scripts change.
            result = Markup(website._cookie_consent_filter_content(str(result)))
        return result
