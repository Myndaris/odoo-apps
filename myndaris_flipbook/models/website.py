from odoo import fields, models

from .flipbook import MANAGER_GROUP


class Website(models.Model):
    _inherit = 'website'

    myndaris_flipbook_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the flipbooks")

    def _is_myndaris_flipbook_manager(self):
        """ Tell if the user manages the flipbooks of this website. Those of other companies are normal visitors. """
        self.ensure_one()
        user = self.env.user
        return user.has_group(MANAGER_GROUP) and self.sudo().company_id.id in user._get_company_ids()

    def _get_myndaris_flipbook_domain(self):
        """ Return the domain of the flipbooks that the visitor can see on this website. Those who manage them also see
        the ones that are not published yet. """
        self.ensure_one()
        domain = [('active', '=', True), ('website_id', 'in', (False, self.id))]
        if not self._is_myndaris_flipbook_manager():
            domain.append(('is_published', '=', True))
        return domain

    def _get_myndaris_flipbooks(self, domain=(), **kwargs):
        """ Return the flipbooks that the visitor can see, as the superuser: visitors have no access to the model. """
        return self.env['myndaris.flipbook'].sudo().search([*self._get_myndaris_flipbook_domain(), *domain], **kwargs)

    def _search_get_details(self, search_type, order, options):
        result = super()._search_get_details(search_type, order, options)
        if search_type in ('all', 'myndaris_flipbook'):
            result.append(self.env['myndaris.flipbook']._search_get_detail(self, order, options))
        return result
