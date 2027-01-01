from odoo import models
from odoo.tools import consteq, hmac


class TestimonialLinkMixin(models.AbstractModel):
    """ A record with a private link, for the person who writes the testimonial. Its models have the fields
    `website_id`, `company_id` and `lang`. """
    _name = 'myndaris.testimonial.link.mixin'
    _description = "Private Link of a Testimonial"

    # The part of the address that says which model it is.
    _link_kind = None

    def _get_token(self):
        self.ensure_one()
        return hmac(self.env(su=True), 'myndaris_testimonials', (self._name, self.id))

    def _is_token_valid(self, token):
        self.ensure_one()
        return bool(token and token.isascii() and consteq(self._get_token(), token))

    def _get_private_path(self):
        self.ensure_one()
        return f'/testimonials/{self._link_kind}/{self.id}'

    def _get_private_link(self, **params):
        """ Return the address where the person writes, changes or withdraws the testimonial. The employees never get
        it, for example in the preview of the email: if they could open it, anybody could write as a verified customer.
        Only the code that sends the emails and the pages of the website, which work as the superuser, have it. """
        self.ensure_one()
        if not self.env.su:
            return self._get_absolute_url(self._get_private_path())
        query = ''.join(f'&{name}={value}' for name, value in params.items())
        return self._get_absolute_url(f'{self._get_private_path()}?token={self._get_token()}{query}')

    def _get_website(self):
        self.ensure_one()
        Website = self.env['website']
        return (self.website_id
                or Website.search([('company_id', '=', self.company_id.id)], limit=1)
                or Website.search([], limit=1))

    def _get_absolute_url(self, path):
        self.ensure_one()
        website = self._get_website()
        lang = self.env['res.lang'].search([('code', '=', self.lang)], limit=1)
        is_translated = lang in website.language_ids and lang != website.default_lang_id
        return website.get_base_url() + (f'/{lang.url_code}' if is_translated else '') + path
