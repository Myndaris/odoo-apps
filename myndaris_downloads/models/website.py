from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class Website(models.Model):
    _inherit = 'website'

    myndaris_downloads_design = fields.Selection(
        [('cards', "Cards"), ('table', "Compact table")], string="Design of the Downloads Page", default='cards',
        required=True)
    myndaris_downloads_consent = fields.Text(
        string="Consent Text of the Download Form", translate=True,
        help="The visitors have to accept it to send the form, and it is saved with their answer. Without it, the form "
             "uses a general text.")
    myndaris_downloads_privacy_url = fields.Char(
        string="Privacy Policy for the Download Form", help="The form links to this page.")
    myndaris_downloads_retention_months = fields.Integer(
        string="Months to Keep the Download Form Answers", default=12,
        help="Older answers are deleted automatically. 0 to keep them.")
    myndaris_downloads_create_lead = fields.Boolean(
        string="Create an Opportunity from Each Download Form",
        help="The form creates it in the CRM, with the name, the email, the company and the document. It is not deleted "
             "with the answers.")
    myndaris_downloads_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the downloads")

    @api.constrains('myndaris_downloads_privacy_url')
    def _check_myndaris_downloads_privacy_url(self):
        for website in self:
            url = website.myndaris_downloads_privacy_url
            if url and not url.startswith(('https://', 'http://')) and (url[0] != '/' or url[1:2] in ('/', '\\')):
                raise ValidationError(_(
                    "Write the address of the privacy policy like this: /privacy or https://www.example.com/privacy"))

    @api.constrains('myndaris_downloads_retention_months')
    def _check_myndaris_downloads_retention_months(self):
        if any(website.myndaris_downloads_retention_months < 0 for website in self):
            raise ValidationError(_("The months to keep the answers cannot be negative."))

    def _is_myndaris_downloads_manager(self):
        """ Tell if the user manages the documents of this website. Those of other companies are normal visitors. """
        self.ensure_one()
        user = self.env.user
        return (user.has_group('myndaris_downloads.group_downloads_manager')
                and self.sudo().company_id.id in user._get_company_ids())

    def _get_myndaris_downloads_user_tags(self):
        """ Return the numbers of the tags of who is signed in and of its company, with the tags above them. """
        partner = self.env.user.partner_id.sudo()
        tags = partner.category_id | partner.commercial_partner_id.category_id
        return {int(tag_id) for tag in tags for tag_id in tag.parent_path.split('/') if tag_id}

    def _get_myndaris_downloads_domain(self):
        """ Return the domain of the documents that the visitor can see on this website. Those who manage them also see
        the ones that are not visible yet. """
        self.ensure_one()
        domain = [('active', '=', True), ('website_id', 'in', (False, self.id))]
        if self._is_myndaris_downloads_manager():
            return domain
        now = fields.Datetime.now()
        domain += [
            ('is_published', '=', True), ('version_id', '!=', False),
            '|', ('date_from', '=', False), ('date_from', '<=', now),
            '|', ('date_to', '=', False), ('date_to', '>', now),
        ]
        if self.env.user._is_public():
            return domain + ['|', ('hide_locked', '=', False), ('access', 'in', ('public', 'form'))]
        return domain + [
            '|', '|', ('hide_locked', '=', False), ('access', '!=', 'tag'),
            ('access_tag_ids', 'in', list(self._get_myndaris_downloads_user_tags()))]

    def _get_myndaris_downloads(self, domain=(), **kwargs):
        """ Return the documents that the visitor can see, as the superuser: visitors have no access to the model. """
        return self.env['myndaris.download'].sudo().search([*self._get_myndaris_downloads_domain(), *domain], **kwargs)

    def _get_myndaris_downloads_consent(self):
        self.ensure_one()
        # sudo: customers of other companies cannot read this one, and only its name is needed.
        return self.myndaris_downloads_consent or _(
            "I agree that %s keeps these details and contacts me about this document.", self.sudo().company_id.name)

    def _get_myndaris_product_downloads(self, product):
        """ Return what the page of a product shows of its documents. """
        lines = self.env['myndaris.download.product'].sudo().search(
            [('product_ref', '=', f'product.template,{product.id}')])
        if not lines:
            return []
        documents = self._get_myndaris_downloads([('id', 'in', lines.document_id.ids)])
        return documents._get_public_values(self)

    def _search_get_details(self, search_type, order, options):
        result = super()._search_get_details(search_type, order, options)
        if search_type in ('all', 'myndaris_downloads'):
            result.append(self.env['myndaris.download']._search_get_detail(self, order, options))
        return result

    @api.autovacuum
    def _gc_myndaris_download_answers(self):
        """ Delete the answers of the download form that are older than the months of each website. """
        Answer = self.env['myndaris.download.answer']
        for website in self.search([]):
            months = website.myndaris_downloads_retention_months
            if months:
                Answer.search([
                    ('website_id', '=', website.id),
                    ('create_date', '<', fields.Datetime.now() - relativedelta(months=months)),
                ]).unlink()
