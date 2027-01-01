from odoo import api, fields, models
from odoo.tools import format_date
from odoo.tools.translate import html_translate

from ..tools import (
    DEFAULT_EXTENSIONS, DEFAULT_MAX_SIZE, FILE_TYPES, INLINE_MIMETYPES, format_size, get_extension, parse_extensions,
)

MANAGER_GROUP = 'myndaris_downloads.group_downloads_manager'


class Download(models.Model):
    _name = 'myndaris.download'
    _description = "Document to Download"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin', 'website.searchable.mixin']
    _order = 'sequence, name, id'

    name = fields.Char(string="Title", required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    summary = fields.Text(
        string="Short Description", translate=True,
        help="One or two sentences. They are shown in the list and in the results of the search engines.")
    description = fields.Html(
        translate=html_translate, sanitize_overridable=True, sanitize_attributes=False, sanitize_form=False,
        help="Optional. It is shown on the page of the document, and you can also write it in the website editor.")
    keywords = fields.Char(
        string="Search Words", translate=True,
        help="Other words that find this document, such as model numbers. Visitors do not see them.")
    category_id = fields.Many2one('myndaris.download.category', string="Category", ondelete='set null', index=True)
    language_ids = fields.Many2many(
        'res.lang', 'myndaris_download_lang_rel', 'document_id', 'lang_id', string="Languages",
        context={'active_test': False}, help="The languages in which the document is written.")
    # Odoo gives the images of a published record to anybody who knows its number, unless they have a group. The pages
    # show this one through the controller, that checks who is asking.
    cover = fields.Image(max_width=1024, max_height=1024, groups=MANAGER_GROUP)
    cover_small = fields.Image(
        string="Small Cover", related='cover', max_width=256, max_height=256, store=True, groups=MANAGER_GROUP)

    version_ids = fields.One2many('myndaris.download.version', 'document_id', string="Versions")
    version_id = fields.Many2one(
        'myndaris.download.version', string="Current Version", copy=False, readonly=True, ondelete='set null')
    file_type = fields.Selection(FILE_TYPES, string="Type", compute='_compute_file_type', store=True)
    show_old_versions = fields.Boolean(string="Show the Older Versions", default=True)

    access = fields.Selection([
        ('public', "Everybody"),
        ('user', "Signed-in customers"),
        ('tag', "Customers with a tag"),
        ('form', "After a short form"),
    ], string="Who Can Download", required=True, default='public')
    access_tag_ids = fields.Many2many(
        'res.partner.category', 'myndaris_download_partner_tag_rel', 'document_id', 'tag_id', string="Customer Tags",
        help="The contact that signs in, or its company, must have one of these tags or a tag below them.")
    hide_locked = fields.Boolean(
        string="Hide It from the Others",
        help="Those who cannot download the document do not see that it exists, not even with its link.")
    date_from = fields.Datetime(string="Visible From", copy=False, help="Leave it empty to show it at once.")
    date_to = fields.Datetime(string="Visible Until", copy=False, help="Leave it empty if it does not expire.")
    state = fields.Selection([
        ('no_file', "Without file"),
        ('hidden', "Hidden"),
        ('scheduled', "Scheduled"),
        ('visible', "Visible"),
        ('expired', "Expired"),
    ], string="On the Website", compute='_compute_state')

    related_ids = fields.Many2many(
        'myndaris.download', 'myndaris_download_related_rel', 'document_id', 'related_id', string="Related Documents",
        help="Without them, the page suggests others of the same category.")
    product_ids = fields.One2many('myndaris.download.product', 'document_id', string="Shop Products", copy=True)
    has_shop = fields.Boolean(compute='_compute_has_shop', default=lambda self: self._has_shop())
    count_ids = fields.One2many('myndaris.download.count', 'document_id', string="Downloads per Day")
    download_count = fields.Integer(string="Downloads", compute='_compute_download_count')
    answer_count = fields.Integer(string="Form Answers", compute='_compute_answer_count')
    file_link = fields.Char(
        string="Link to the File", compute='_compute_file_link',
        help="It never changes, so you can print it or send it: it always gives the current version.")

    _sql_constraints = [
        ('dates_order', 'CHECK(date_to > date_from)',
         "The document has to be visible from a date that is before the last one."),
    ]

    # === COMPUTES === #

    @api.depends('version_id.file_type')
    def _compute_file_type(self):
        for document in self:
            document.file_type = document.version_id.file_type

    @api.depends('is_published', 'date_from', 'date_to', 'version_id')
    def _compute_state(self):
        now = fields.Datetime.now()
        for document in self:
            if not document.version_id:
                document.state = 'no_file'
            elif not document.is_published:
                document.state = 'hidden'
            elif document.date_to and document.date_to <= now:
                document.state = 'expired'
            elif document.date_from and document.date_from > now:
                document.state = 'scheduled'
            else:
                document.state = 'visible'

    def _compute_has_shop(self):
        self.has_shop = self._has_shop()

    @api.depends('count_ids.count')
    def _compute_download_count(self):
        counts = dict(self.env['myndaris.download.count']._read_group(
            [('document_id', 'in', self.ids)], ['document_id'], ['count:sum']))
        for document in self:
            document.download_count = counts.get(document, 0)

    def _compute_answer_count(self):
        counts = dict(self.env['myndaris.download.answer']._read_group(
            [('document_ids', 'in', self.ids)], ['document_ids'], ['__count']))
        for document in self:
            document.answer_count = counts.get(document, 0)

    @api.depends('name', 'website_id')
    def _compute_website_url(self):
        """ The name is in the default language of the website, so the address is the same in all the languages and
        nobody has to be redirected. """
        super()._compute_website_url()
        for document in self:
            if document.id:
                website = document.website_id or self.env['website'].get_current_website()
                name = document.with_context(lang=website.default_lang_id.code).name
                document.website_url = f"/downloads/{self.env['ir.http']._slug((document.id, name))}"

    @api.depends('name', 'website_id')
    def _compute_file_link(self):
        for document in self:
            document.file_link = document.id and document.get_base_url() + document._get_file_path()

    # === CRUD === #

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            vals = {**vals, 'is_published': False}  # Its address must stop working too.
        return super().write(vals)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for document, vals in zip(self, vals_list):
                vals['name'] = self.env._("%s (copy)", document.name)
        return vals_list

    # === ACTIONS === #

    def action_new_version(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("New Version"),
            'res_model': 'myndaris.download.version',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_document_id': self.id},
        }

    def action_publish(self):
        self.write({'is_published': True})

    def action_unpublish(self):
        self.write({'is_published': False})

    def action_view_counts(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('myndaris_downloads.download_count_action'),
            'domain': [('document_id', '=', self.id)],
            'context': {},
        }

    def action_view_answers(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('myndaris_downloads.download_answer_action'),
            'domain': [('document_ids', 'in', self.ids)],
        }

    # === TOOLS === #

    @api.model
    def _has_shop(self):
        """ Tell if the online shop is installed, without depending on it. """
        return 'product.template' in self.env and 'public_categ_ids' in self.env['product.template']._fields

    @api.model
    def _get_file_limits(self):
        """ Return the allowed extensions and the maximum size in bytes. """
        get_param = self.env['ir.config_parameter'].sudo().get_param
        extensions = parse_extensions(get_param('myndaris_downloads.allowed_extensions')) or parse_extensions(
            DEFAULT_EXTENSIONS)
        max_size = get_param('myndaris_downloads.max_file_size') or ''
        return extensions, (int(max_size) if max_size.isdecimal() else DEFAULT_MAX_SIZE) * 1024 ** 2

    def _get_file_path(self, version=None):
        """ Return the address of the file. Without a version it is always the one of the current file. """
        self.ensure_one()
        path = f'{self.website_url}/file'
        return f'{path}/{version.id}' if version else path

    def _get_older_versions(self):
        """ Return the versions that visitors can download besides the current one. The newer ones are not there: if
        somebody has gone back to an earlier version, they have a mistake or are not valid any more. """
        self.ensure_one()
        if not self.show_old_versions:
            return self.version_ids.browse()
        return self.version_ids.filtered(lambda version: version.id < self.version_id.id)

    # === WEBSITE === #

    def _get_visitor_access(self, website, has_answered):
        """ Tell if the visitor can download the document now.

        :return: 'granted' or what is missing: 'login', 'tag' or 'form'
        """
        self.ensure_one()
        user = self.env.user
        if self.access == 'public' or website._is_myndaris_downloads_manager():
            return 'granted'
        if self.access == 'form':
            return 'granted' if has_answered else 'form'
        if user._is_public():
            return 'login'
        if self.access == 'tag' and not website._get_myndaris_downloads_user_tags() & set(self.access_tag_ids.ids):
            return 'tag'
        return 'granted'

    def _get_public_values(self, website, has_answered=False):
        """ Return what the pages show of each document. """
        types = dict(self._fields['file_type']._description_selection(self.env))
        values = []
        for document in self:
            version = document.version_id
            extension = get_extension(version.filename)
            values.append({
                'document': document,
                'url': document.website_url,
                'file_url': document._get_file_path(),
                'access': document._get_visitor_access(website, has_answered),
                'extension': extension,
                'type': document.file_type,
                'type_name': types.get(document.file_type),
                'can_open': extension in INLINE_MIMETYPES,
                'version': version.name,
                'date': format_date(self.env, version.date),
                'size': format_size(self.env, version.file_size),
                'languages': [lang.name.split(' / ')[-1] for lang in document.language_ids],
                'cover_url': f'/downloads/{document.id}/cover?v={document.write_date:%y%m%d%H%M%S}'
                             if document.sudo().cover_small else None,
                'state': document.state,
            })
        return values

    def _get_related(self, website, limit=3):
        """ Return the related documents that the visitor can see, or others of the same category. """
        self.ensure_one()
        domain = [*website._get_myndaris_downloads_domain(), ('id', '!=', self.id)]
        if self.related_ids:
            return self.search([*domain, ('id', 'in', self.related_ids.ids)])
        if self.category_id:
            return self.search([*domain, ('category_id', '=', self.category_id.id)], limit=limit)
        return self.browse()

    def _get_shop_products(self, website):
        """ Return the names and the addresses of its products that are for sale in the online shop. """
        self.ensure_one()
        ids = [line.product_ref.id for line in self.product_ids if line.product_ref]
        if not ids or not self._has_shop() or not website.has_ecommerce_access():
            return []
        # The visitor only sees the products that the shop shows.
        products = self.env['product.template'].sudo(False).search([
            ('id', 'in', ids), ('is_published', '=', True), *website.sale_product_domain()])
        return [(product.name, product.website_url) for product in products]

    def _default_website_meta(self):
        res = super()._default_website_meta()
        opengraph, twitter = res['default_opengraph'], res['default_twitter']
        opengraph['og:type'] = 'article'
        opengraph['og:title'] = twitter['twitter:title'] = self.name
        if self.summary:
            opengraph['og:description'] = twitter['twitter:description'] = self.summary
            res['default_meta_description'] = self.summary
        if self.sudo().cover:
            opengraph['og:image'] = twitter['twitter:image'] = f'/downloads/{self.id}/cover?size=big'
        return res

    @api.model
    def _search_get_detail(self, website, order, options):
        """ Let the search of the whole website find the documents that the visitor can see. """
        search_fields = ['name', 'keywords']
        fetch_fields = ['name', 'website_url']
        mapping = {
            'name': {'name': 'name', 'type': 'text', 'match': True},
            'website_url': {'name': 'website_url', 'type': 'text', 'truncate': False},
        }
        if options['displayDescription']:
            search_fields.append('summary')
            fetch_fields.append('summary')
            mapping['description'] = {'name': 'summary', 'type': 'text', 'match': True}
        return {
            'model': self._name,
            'base_domain': [website._get_myndaris_downloads_domain()],
            # The visitors have no access to the documents: the domain has all the rules.
            'requires_sudo': True,
            'search_fields': search_fields,
            'fetch_fields': fetch_fields,
            'mapping': mapping,
            'icon': 'fa-download',
        }
