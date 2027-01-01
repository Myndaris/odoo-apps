import base64
import io
import logging
import re
import secrets
import time
from collections import Counter

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.osv import expression
from odoo.service.model import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY
from odoo.tools import format_date, remove_accents
from odoo.tools.pdf import ArrayObject, DictionaryObject, NameObject, NumberObject, PdfFileReader, PdfFileWriter

from ..tools.page_plan import INTRO_SIZE, MARGIN, TOC_TITLE, TOP, PagePlan, split_in_parts
from ..tools.text_ruler import TextRuler

_logger = logging.getLogger(__name__)

# The PDF engine receives a part each time, so that hundreds of photos do not fill the memory of the server
PAGES_PER_PART = 20
PHOTOS_PER_PART = 60
# With up to this number of parts the PDF is made at once; with more, in the background
PARTS_AT_ONCE = 3
MAX_ATTEMPTS = 3
# Each run of the scheduled action lasts a little longer than this, and Odoo starts another one if there is work left
CRON_SECONDS = 10
# Tested limits: with them, the server needs a few minutes and the PDF has a reasonable size
MAX_PRODUCTS = 2000
MAX_PRODUCTS_LARGE_PHOTOS = {'grid_2': 1000, 'sheet': 300}
# Many mail servers refuse larger messages
MAX_EMAIL_SIZE = 10 * 1024 * 1024
POINTS_PER_PIXEL = 0.75


def _method(target, *names):
    """The first of these methods that exists: their names change with the version of PyPDF2 that Odoo finds."""
    return next(getattr(target, name) for name in names if hasattr(target, name))


class MyndarisProductCatalog(models.Model):
    _name = 'myndaris.product.catalog'
    _description = "Product Catalog"
    _inherit = ['mail.thread']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(required=True, help="Only you see this name, unless the cover has no title of its own.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string="Company", required=True, default=lambda self: self.env.company)
    partner_id = fields.Many2one(
        'res.partner', string="Customer", check_company=True,
        help="Optional. The catalog uses the pricelist, the language and the taxes of this customer, and the cover says that it has been prepared for them.")
    lang = fields.Selection(
        selection='_selection_lang', string="Language", required=True,
        compute='_compute_lang', store=True, readonly=False, precompute=True,
        help="Language of the product names, the descriptions and the texts that the catalog adds. Your own texts are printed as you write them. "
             "The texts that the catalog adds are in English, Spanish, Catalan, Dutch, French, German, Italian and Portuguese: in any other language, they are printed in English.")

    # Products
    source = fields.Selection([
        ('all', "All the products for sale"),
        ('category', "Some categories"),
        ('tag', "Some tags"),
        ('list', "A list that I choose"),
        ('filter', "A saved filter"),
    ], string="Products", required=True, default='all')
    category_ids = fields.Many2many(
        'product.category', 'myndaris_product_catalog_category_rel', 'catalog_id', 'category_id', string="Categories",
        help="The categories inside them are included too.")
    tag_ids = fields.Many2many('product.tag', 'myndaris_product_catalog_tag_rel', 'catalog_id', 'tag_id', string="Tags")
    filter_id = fields.Many2one(
        'ir.filters', string="Saved Filter", domain="[('model_id', '=', 'product.template')]", ondelete='set null',
        help="A filter that you have saved as a favorite in the list of products.")
    line_ids = fields.One2many('myndaris.product.catalog.line', 'catalog_id', string="List of Products", copy=True)
    sort_by = fields.Selection([
        ('category', "Category and name"),
        ('name', "Name"),
        ('reference', "Reference"),
        ('manual', "Manual order"),
    ], string="Order", required=True, default='name',
        help="Manual order: the one of your list. Without a list, the order of the products in Odoo.")
    group_by = fields.Selection([
        ('none', "Without categories"),
        ('heading', "One after another, with their name"),
        ('page', "Each category on a new page"),
    ], string="Categories in the Catalog", required=True, default='heading')
    variant_mode = fields.Selection([
        ('none', "Only the product"),
        ('table', "The product with a table of its variants"),
        ('separate', "Each variant as a different product"),
    ], string="Variants", required=True, default='none')
    product_count = fields.Integer("Products to Print", compute='_compute_product_count')
    left_out_count = fields.Integer("Products Left Out", compute='_compute_product_count')

    # What is printed of each product
    show_reference = fields.Boolean("Reference", default=True)
    show_description = fields.Boolean("Sales description", default=True)
    show_attributes = fields.Boolean("Attributes", default=True, help="For example, the colors and sizes that the customer can choose.")
    show_uom = fields.Boolean("Unit of measure", help="Next to the price: per kilogram, per box...")
    show_barcode = fields.Boolean("Barcode")
    show_qr = fields.Boolean(
        "QR code of the online shop",
        help="Opens the page of the product in your online shop. The name of the product is also a link in the PDF. "
             "Only for published products; the price list has no room for it.")
    shop_installed = fields.Boolean(compute='_compute_shop_installed')

    # Prices
    price_mode = fields.Selection([
        ('exact', "Price"),
        ('from', "Price from"),
        ('none', "Without prices"),
    ], string="Prices", required=True, default='exact',
        help="Price: if the variants of a product have different prices, it prints 'From' and the lowest one.\n"
             "Price from: it always prints 'From' and the lowest price.")
    pricelist_id = fields.Many2one(
        'product.pricelist', string="Pricelist", check_company=True,
        compute='_compute_pricelist_id', store=True, readonly=False, precompute=True,
        help="Leave it empty to print the sales price of the products.")
    currency_id = fields.Many2one('res.currency', string="Currency", help="Leave it empty to use the currency of the pricelist.")
    tax_mode = fields.Selection([
        ('included', "Taxes included"),
        ('excluded', "Taxes not included"),
    ], string="Taxes", required=True, default=lambda self: self._default_tax_mode())
    valid_until = fields.Date("Prices Valid Until", help="Optional. It is printed on the cover and at the foot of the pages.")

    # Design
    layout = fields.Selection([
        ('grid_2', "Large photos"),
        ('grid_3', "Grid of three"),
        ('grid_4', "Grid of four"),
        ('list', "List with photo"),
        ('sheet', "One product per page"),
        ('price_list', "Price list"),
    ], string="Layout", required=True, default='grid_3')
    image_fit = fields.Selection([
        ('contain', "Show the whole photo"),
        ('cover', "Crop to fill the space"),
    ], string="Photos", required=True, default='contain')
    color_primary = fields.Char("Main Color", required=True, default=lambda self: self._default_color('primary_color', '#1F5C6B'))
    color_secondary = fields.Char("Highlight Color", required=True, default=lambda self: self._default_color('secondary_color', '#E8A33D'))
    paper = fields.Selection([('a4', "A4"), ('letter', "US Letter")], string="Paper", required=True, default=lambda self: self._default_paper())
    show_logo = fields.Boolean("Company logo", default=True)

    # Cover and texts
    has_cover = fields.Boolean("Cover", default=True)
    cover_title = fields.Char("Title", help="Leave it empty to use the name of the catalog.")
    cover_subtitle = fields.Char("Subtitle")
    cover_season = fields.Char("Season", help="A short label on the cover, such as 'Spring 2027' or 'New collection'.")
    cover_image = fields.Image("Cover Photo", max_width=1920, max_height=1920)
    intro_title = fields.Char("Introduction Title")
    intro_text = fields.Text("Introduction")
    has_contents = fields.Boolean(
        "Table of contents", default=True,
        help="With the page of each category or, in a catalog without categories, of each product. Each line is a link in the PDF.")
    has_back = fields.Boolean("Back cover with your contact details", default=True)
    back_title = fields.Char("Back Cover Title")
    back_text = fields.Text("Back Cover Text")
    show_credit = fields.Boolean(
        "Show a small \"Powered by Myndaris\" link on the back cover and the download page",
        help="Optional. It is switched off by default.")

    # Result
    state = fields.Selection([
        ('draft', "Draft"),
        ('running', "In Progress"),
        ('done', "Ready"),
        ('error', "Error"),
    ], string="Status", required=True, default='draft', copy=False, readonly=True)
    error_message = fields.Text(copy=False, readonly=True)
    pdf_file = fields.Binary("PDF", attachment=True, copy=False, readonly=True)
    pdf_filename = fields.Char(compute='_compute_pdf_filename')
    pdf_size = fields.Integer("PDF Size", copy=False, readonly=True)
    page_count = fields.Integer("Pages", copy=False, readonly=True)
    printed_count = fields.Integer("Printed Products", copy=False, readonly=True)
    needs_update = fields.Boolean(copy=False, readonly=True)
    generated_on = fields.Datetime("Generated on", copy=False, readonly=True)
    # The PDF is made with the rights of this user, so nobody can write another one here
    generated_by = fields.Many2one('res.users', string="Generated by", copy=False, readonly=True, groups='base.group_system')
    generation_start = fields.Datetime(copy=False, readonly=True)
    part_ids = fields.One2many('myndaris.product.catalog.part', 'catalog_id', groups='base.group_system')
    attempts = fields.Integer("Attempts to Join the Parts", copy=False, readonly=True)
    progress = fields.Integer(compute='_compute_progress', compute_sudo=True)

    # Public download page. It shows what the cover of the PDF says, because the settings can change afterwards
    printed_cover = fields.Json(copy=False, readonly=True)
    printed_image = fields.Image("Photo of the Printed Cover", max_width=900, max_height=900, copy=False, readonly=True)
    public_token = fields.Char(copy=False, readonly=True, index='btree_not_null', groups='sales_team.group_sale_salesman')
    public_url = fields.Char("Link", compute='_compute_public_url')
    public_until = fields.Date("Link Works Until", copy=False, help="Optional. The link works until the end of that day.")
    public_expired = fields.Boolean(compute='_compute_public_url')
    download_count = fields.Integer("Downloads", copy=False, readonly=True, help="Times that the PDF has been downloaded from the public page. It does not save who downloads it.")

    # -------------------------------------------------------------------------
    # Defaults and computed fields
    # -------------------------------------------------------------------------

    @api.model
    def _selection_lang(self):
        return self.env['res.lang'].get_installed()

    @api.model
    def _default_tax_mode(self):
        return 'included' if self.env.company.account_price_include == 'tax_included' else 'excluded'

    @api.model
    def _default_color(self, field, fallback):
        color = self.env.company[field] or ''
        return color if re.fullmatch(r'#[0-9a-fA-F]{6}', color) else fallback

    @api.model
    def _default_paper(self):
        return 'letter' if self.env.company.paperformat_id.format == 'Letter' else 'a4'

    # Two methods: with only one, writing the language together with the customer would keep the old pricelist
    @api.depends('partner_id')
    def _compute_lang(self):
        installed = dict(self._selection_lang())
        for catalog in self:
            lang = catalog.partner_id.lang if catalog.partner_id.lang in installed else catalog.lang
            catalog.lang = lang or self.env.lang or 'en_US'

    @api.depends('partner_id', 'company_id')
    def _compute_pricelist_id(self):
        for catalog in self:
            partner = catalog.partner_id.with_company(catalog.company_id)
            catalog.pricelist_id = partner.property_product_pricelist if partner else catalog.pricelist_id

    @api.depends('source', 'category_ids', 'tag_ids', 'filter_id', 'line_ids.product_tmpl_id', 'line_ids.product_id', 'company_id')
    def _compute_product_count(self):
        for catalog in self:
            catalog.left_out_count = 0
            if catalog.source == 'list':
                catalog.product_count = len(catalog._get_allowed_lines())
                catalog.left_out_count = len(catalog.line_ids) - catalog.product_count
                continue
            try:
                catalog.product_count = self.env['product.template'].search_count(catalog._get_product_domain())
            except UserError:
                catalog.product_count = 0

    def _compute_shop_installed(self):
        self.shop_installed = self._has_shop()

    @api.depends('name', 'cover_title', 'printed_cover')
    def _compute_pdf_filename(self):
        for catalog in self:
            title = (catalog.printed_cover or {}).get('title') or catalog._get_title()
            name = ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', title).split()).strip(' .')
            catalog.pdf_filename = f"{name[:100] or 'catalog'}.pdf"

    @api.depends('state', 'part_ids.done')
    def _compute_progress(self):
        for catalog in self:
            parts = catalog.part_ids
            catalog.progress = 100 * len(parts.filtered('done')) // len(parts) if parts else 0

    @api.depends('public_token', 'public_until')
    def _compute_public_url(self):
        for catalog in self:
            token = catalog.sudo().public_token
            catalog.public_url = f'{catalog.get_base_url()}/product-catalog/{token}' if token else False
            catalog.public_expired = bool(token and catalog.public_until and catalog.public_until < catalog._get_today())

    @api.constrains('color_primary', 'color_secondary')
    def _check_colors(self):
        for catalog in self:
            if not all(re.fullmatch(r'#[0-9a-fA-F]{6}', color or '') for color in (catalog.color_primary, catalog.color_secondary)):
                raise ValidationError(self.env._("Write the colors with six digits, for example #1F5C6B."))

    # -------------------------------------------------------------------------
    # Changes
    # -------------------------------------------------------------------------

    @api.model
    def _get_printed_fields(self):
        """Fields that change what the PDF shows."""
        return {
            'name', 'company_id', 'partner_id', 'lang', 'source', 'category_ids', 'tag_ids', 'filter_id', 'line_ids', 'sort_by',
            'group_by', 'variant_mode', 'show_reference', 'show_description', 'show_attributes', 'show_uom', 'show_barcode',
            'show_qr', 'price_mode', 'pricelist_id', 'currency_id', 'tax_mode', 'valid_until', 'layout', 'image_fit',
            'color_primary', 'color_secondary', 'paper', 'show_logo', 'has_cover', 'cover_title', 'cover_subtitle',
            'cover_season', 'cover_image', 'intro_title', 'intro_text', 'has_contents', 'has_back', 'back_title', 'back_text',
            'show_credit',
        }

    def write(self, vals):
        if self._get_printed_fields() & vals.keys():
            if any(catalog.state == 'running' for catalog in self):
                # The parts that are ready and the ones that are missing must be alike
                raise UserError(self.env._("This catalog is being generated. Wait until it is ready, or stop it, before you change it."))
            vals = {'needs_update': True, **vals}
        return super().write(vals)

    def copy_data(self, default=None):
        return [
            {**vals, 'name': (default or {}).get('name') or self.env._("%s (copy)", catalog.name)}
            for catalog, vals in zip(self, super().copy_data(default))
        ]

    # -------------------------------------------------------------------------
    # Products of the catalog
    # -------------------------------------------------------------------------

    @api.model
    def _has_shop(self):
        return {'website_url', 'is_published'} <= self.env['product.template']._fields.keys()

    def _prints_qr(self):
        return self.show_qr and self._has_shop()

    def _get_title(self):
        return self.cover_title or self.name or ''

    def _get_valid_until(self):
        """Last day of the prices, if the catalog has prices."""
        return self.price_mode != 'none' and self.valid_until

    def _get_currency(self):
        return self.currency_id or self.pricelist_id.currency_id or self.company_id.currency_id

    def _get_today(self):
        return fields.Date.context_today(self.with_context(tz=self.company_id.partner_id.tz or self.env.user.tz))

    def _get_sellable_domain(self):
        """Archived products and products that are not for sale are never printed."""
        return expression.AND([[('sale_ok', '=', True)], self.env['product.template']._check_company_domain(self.company_id)])

    def _get_product_domain(self):
        self.ensure_one()
        if self.source == 'category':
            domain = [('categ_id', 'child_of', self.category_ids.ids)] if self.category_ids else expression.FALSE_DOMAIN
        elif self.source == 'tag':
            domain = ['|', ('product_tag_ids', 'in', self.tag_ids.ids), ('product_variant_ids.additional_product_tag_ids', 'in', self.tag_ids.ids)]
        elif self.source == 'filter':
            domain = self._get_filter_domain()
        elif self.source == 'list':
            domain = [('id', 'in', self.line_ids.product_tmpl_id.ids)]
        else:
            domain = expression.TRUE_DOMAIN
        return expression.AND([self._get_sellable_domain(), domain])

    def _get_filter_domain(self):
        # The favorites of other people cannot be read, but their conditions only restrict what each user sees
        product_filter = self.filter_id.sudo()
        if not product_filter:
            return expression.FALSE_DOMAIN
        try:
            domain = product_filter._get_eval_domain()
            self.env['product.template'].search_count(domain, limit=1)
        except (KeyError, NameError, SyntaxError, TypeError, ValueError) as error:
            raise UserError(self._for_messages().env._("The saved filter \"%s\" cannot be used here. Choose another one.", product_filter.name)) from error
        return domain

    def _get_allowed_lines(self):
        """Lines of the list whose product is for sale."""
        templates = self.env['product.template'].search(expression.AND([[('id', 'in', self.line_ids.product_tmpl_id.ids)], self._get_sellable_domain()]))
        return self.line_ids.filtered(lambda line: line.product_tmpl_id._origin in templates and (not line.product_id or line.product_id.active))

    def _get_variants(self, template):
        """Variants in the order of their attributes: S, M, L instead of L, M, S."""
        return template.product_variant_ids.sorted(lambda variant: [
            (value.attribute_line_id.sequence, value.attribute_line_id.id, value.product_attribute_value_id.sequence, value.id)
            for value in variant.product_template_attribute_value_ids.sorted(lambda value: (value.attribute_line_id.sequence, value.attribute_line_id.id))
        ])

    def _get_products(self):
        """Products to print, in order: list of ``(product.template, product.product or empty)``"""
        self.ensure_one()
        no_variant = self.env['product.product']
        if self.source == 'list':
            products = [(line.product_tmpl_id, line.product_id) for line in self._get_allowed_lines()]
        else:
            products = [(template, no_variant) for template in self.env['product.template'].search(self._get_product_domain(), order='sequence, name, id')]

        def text(value):
            return remove_accents(value or '').lower()

        if self.sort_by == 'name':
            products.sort(key=lambda item: text(item[0].name))
        elif self.sort_by == 'category':
            products.sort(key=lambda item: (text(item[0].categ_id.complete_name), text(item[0].name)))
        elif self.sort_by == 'reference':
            products.sort(key=lambda item: (
                text(item[1].default_code or item[0].default_code or next((variant.default_code for variant in self._get_variants(item[0]) if variant.default_code), '') or '\uffff'),
                text(item[0].name)))
        return products

    def _get_groups(self):
        """Products by category, as the page plan needs them."""
        groups = {}
        for template, variant in self._get_products():
            entry = {'product': template.id, 'variant': variant.id, 'variants': 0}
            entries = [entry]
            if not variant and self.variant_mode != 'none':
                variants = self._get_variants(template)
                if len(variants) > 1 and self.variant_mode == 'table':
                    entry['variants'] = len(variants)
                elif len(variants) > 1:
                    entries = [{**entry, 'variant': item.id} for item in variants]
            category = template.categ_id if self.group_by != 'none' else template.categ_id.browse()
            groups.setdefault(category, []).extend(entries)
        if self.sort_by != 'manual':
            groups = dict(sorted(groups.items(), key=lambda item: (not item[0], remove_accents(item[0].complete_name or '').lower())))
        other = self.env._("Other products") if self.group_by != 'none' else ''
        names = Counter(category.name for category in groups)

        def get_name(category):
            if names[category.name] > 1 and category.parent_id:
                return f'{category.parent_id.name} / {category.name}'  # two categories can have the same name
            return category.name or other

        return [{'name': get_name(category), 'entries': entries} for category, entries in groups.items()]

    # -------------------------------------------------------------------------
    # Pages
    # -------------------------------------------------------------------------

    def _get_page_plan(self):
        return PagePlan(
            self.layout, self.paper, page_per_category=self.group_by == 'page', with_description=self.show_description,
            two_codes=self.show_barcode and self._prints_qr())

    def _plan_pages(self):
        """All the pages of the catalog, without the data of the products."""
        groups = self._get_groups()
        count = sum(len(group['entries']) for group in groups)
        messages = self._for_messages()
        if not count:
            raise UserError(messages.env._("There are no products to print. Check the selection: archived products and products that are not for sale are left out."))
        limit = min(MAX_PRODUCTS, MAX_PRODUCTS_LARGE_PHOTOS.get(self.layout, MAX_PRODUCTS))
        if count > limit:
            raise UserError(messages.env._(
                "This catalog has %(count)s products and the limit of this layout is %(limit)s. Make several catalogs, for example one for each category.",
                count=count, limit=limit))
        plan = self._get_page_plan()
        products = plan.products(groups)
        before = [{'kind': 'cover'}] if self.has_cover else []
        if self.intro_text and self.intro_text.strip():
            lines = TextRuler(self.company_id.font).wrap(self.intro_text, INTRO_SIZE, plan.body_width - 40)
            before += plan.introduction(lines)
        if self.has_contents:
            entries = self._get_contents_entries(products)
            first = len(before) + len(plan.contents(entries)) + 1
            before += plan.contents([(name, first + index) for name, index in entries])
        pages = before + products + ([{'kind': 'back'}] if self.has_back else [])
        for number, page in enumerate(pages, 1):
            page['number'] = number
        return pages, count

    def _get_contents_entries(self, pages):
        """Names of the table of contents with the position of their page."""
        if self.group_by != 'none':
            return [(name, index) for index, page in enumerate(pages) for name in page['opens']]
        entries = {}
        for index, page in enumerate(pages):
            for block in page['blocks']:
                for piece in block.get('pieces', ()):
                    entries.setdefault(piece['product'], index)
        templates = self.env['product.template'].browse(entries)
        return [(template.name, entries[template.id]) for template in templates]

    # -------------------------------------------------------------------------
    # Generation
    # -------------------------------------------------------------------------

    def _for_printing(self):
        """The catalog with the rights of the person who generates it, and the company and language of the PDF."""
        self.ensure_one()
        user = self.sudo().generated_by or self.env.user
        return self.with_user(user).with_context(allowed_company_ids=self.company_id.ids, lang=self.lang, bin_size=False)

    def _for_messages(self):
        """The catalog in the language of the user, which may not be the one of the PDF."""
        return self.with_context(lang=self.env.user.lang)

    def action_generate(self):
        self.ensure_one()
        self.check_access('write')
        if self.state == 'running':
            return True
        self._check_pdf_engine()
        self.write({
            'state': 'running',
            'error_message': False,
            'generation_start': fields.Datetime.now(),
            'attempts': 0,
        })
        self.sudo().generated_by = self.env.uid
        pages, count = self._for_printing()._plan_pages()
        self.printed_count = count
        self.sudo().part_ids.unlink()
        parts = self.env['myndaris.product.catalog.part'].sudo().create([
            {'catalog_id': self.id, 'sequence': sequence, 'pages': part}
            for sequence, part in enumerate(split_in_parts(pages, PAGES_PER_PART, PHOTOS_PER_PART))
        ])
        if len(parts) <= PARTS_AT_ONCE:
            for part in parts:
                part._generate()
            self._finish(self._merge_parts())
        else:
            self.env.ref('myndaris_product_catalog.ir_cron_generate').sudo()._trigger()
        return True

    def action_stop(self):
        """Forgets the PDF in progress. The previous one, if there is one, is kept."""
        for catalog in self.filtered(lambda catalog: catalog.state == 'running'):
            catalog.write({'state': 'done' if catalog.pdf_file else 'draft', 'needs_update': bool(catalog.pdf_file)})
            catalog.sudo().part_ids.unlink()
        return True

    @api.model
    def _check_pdf_engine(self):
        if self.env['ir.actions.report'].get_wkhtmltopdf_state() in ('install', 'broken'):
            raise UserError(self.env._("The program that makes the PDF files (wkhtmltopdf) is not installed on this server. Ask your administrator: it is the same one that Odoo uses for the invoices."))

    def _html_to_pdf(self, html):
        # Only the paper is needed from the report, so there is no report in the database
        paperformat = self.env.ref(f'myndaris_product_catalog.paperformat_{self.paper}').sudo()
        report = self._for_messages().env['ir.actions.report'].sudo().new({'paperformat_id': paperformat.id})
        return report._run_wkhtmltopdf([html])

    @api.model
    def _cron_generate(self):
        """Generates the large catalogs, one part after another."""
        end = time.monotonic() + CRON_SECONDS
        done = 0
        self._commit_progress(done)
        for catalog in self._search_running():
            parts = catalog.part_ids.filtered(lambda part: not part.done)
            for part in [*parts, parts.browse()]:  # the last step joins the parts
                if not catalog._generate_in_background(part):
                    break
                done += 1
                self._commit_progress(done)
                if time.monotonic() > end and self.env.context.get('ir_cron_progress_id'):
                    return  # Odoo calls it again at once, because there is work left
            self._commit_progress(done)

    @api.model
    def _commit_progress(self, done):
        self.env['ir.cron']._notify_progress(done=done, remaining=self._count_steps())
        self.env.cr.commit()

    @api.model
    def _search_running(self):
        """Catalogs in progress, also those that somebody has archived in the meantime."""
        return self.with_context(active_test=False).search([('state', '=', 'running')], order='generation_start, id')

    @api.model
    def _count_steps(self):
        """Work left: the missing parts of all the catalogs and, for each one, joining them."""
        running = self._search_running()
        return len(running) + len(running.part_ids.filtered(lambda part: not part.done))

    def _is_running(self):
        """False if somebody has stopped or deleted the catalog."""
        self.env.invalidate_all()
        return bool(self.exists()) and self.state == 'running'

    def _generate_in_background(self, part):
        """Generates a part or, without it, the whole PDF. If something fails, the catalog keeps the error."""
        step = part or self
        while self._is_running() and step.exists():  # somebody can have started it again, with other parts
            messages = self._for_printing()._for_messages()
            if step.attempts >= MAX_ATTEMPTS:
                # The server has stopped again and again in this step, probably without memory
                self._set_error(messages.env._("The server could not finish the PDF. Try again with fewer products or with smaller photos."))
                return False
            try:
                step.attempts += 1
                self.env.cr.commit()  # the attempt counts even if the server stops
                if part:
                    part._generate()
                else:
                    pdf = self._merge_parts()
                    # Joining the parts can take minutes. A new transaction knows what has changed since then, such as the count of downloads
                    self.env.cr.commit()
                    if not self._is_running():
                        return False
                    self._finish(pdf)
                    self._notify_user('success', messages.env._("Your catalog is ready"))
                self.env.flush_all()
                return True
            except PG_CONCURRENCY_EXCEPTIONS_TO_RETRY:
                self.env.cr.rollback()  # somebody has written in the same catalog at that moment: once more
            except Exception as error:
                self.env.cr.rollback()
                if self._is_running():
                    _logger.warning("The catalog %s could not be generated", self.id, exc_info=True)
                    self._set_error(str(error) if isinstance(error, UserError) else messages.env._("An unexpected error stopped the PDF. Your administrator can see the details in the log of Odoo."))
                return False
        return False

    def _set_error(self, message):
        self.part_ids.unlink()
        self.write({'state': 'error', 'error_message': message})
        self._notify_user('danger', self._for_printing()._for_messages().env._("The catalog could not be generated"))

    def _notify_user(self, kind, title):
        self.sudo().generated_by._bus_send('simple_notification', {'type': kind, 'title': title, 'message': self.name})

    def _finish(self, pdf):
        """Keeps the PDF and what its cover says."""
        parts = self.sudo().part_ids
        valid_until = self._get_valid_until()
        self.write({
            'state': 'done',
            'pdf_file': base64.b64encode(pdf),
            'pdf_size': len(pdf),
            'page_count': sum(len(part.pages) for part in parts),
            'generated_on': fields.Datetime.now(),
            'needs_update': False,
            'printed_cover': {
                'title': self._get_title(),
                'subtitle': self.has_cover and self.cover_subtitle,
                'season': self.has_cover and self.cover_season,
                'valid_until': valid_until and fields.Date.to_string(valid_until),
                'color_primary': self.color_primary,
                'color_secondary': self.color_secondary,
            },
            'printed_image': self.has_cover and self.with_context(bin_size=False).cover_image,
        })
        parts.unlink()

    def _merge_parts(self):
        """Joins the parts and adds the links of the table of contents and a bookmark for each category."""
        parts = self.sudo().part_ids
        pages = [page for part in parts for page in part.pages]
        writer = PdfFileWriter()
        for part in parts:
            writer.appendPagesFromReader(PdfFileReader(io.BytesIO(base64.b64decode(part.pdf)), strict=False))
            part.invalidate_recordset(['pdf'])  # the writer has a copy already, and there can be many megabytes
        references = _method(writer._pages, 'get_object', 'getObject')()['/Kids']
        if len(references) != len(pages):
            _logger.warning("The catalog %s has %s pages instead of %s", self.id, len(references), len(pages))
        plan = self._get_page_plan()
        for page, reference in zip(pages, references):
            for name in page.get('opens', ()):
                _method(writer, 'add_outline_item', 'addBookmark')(name, page['number'] - 1)
            if page['kind'] == 'contents':
                links = ArrayObject()
                for position, (_name, number) in enumerate(page['entries']):
                    top = TOP + TOC_TITLE + position * page['line']
                    links.append(writer._addObject(DictionaryObject({
                        NameObject('/Type'): NameObject('/Annot'),
                        NameObject('/Subtype'): NameObject('/Link'),
                        NameObject('/Rect'): ArrayObject([NumberObject(round(value * POINTS_PER_PIXEL)) for value in (
                            MARGIN, plan.height - top - page['line'], plan.width - MARGIN, plan.height - top)]),
                        NameObject('/Border'): ArrayObject([NumberObject(0)] * 3),
                        NameObject('/Dest'): ArrayObject([references[number - 1], NameObject('/Fit')]),
                    })))
                _method(reference, 'get_object', 'getObject')()[NameObject('/Annots')] = links
        _method(writer, 'add_metadata', 'addMetadata')({'/Title': self._get_title(), '/Author': self.company_id.name})
        stream = io.BytesIO()
        writer.write(stream)
        return stream.getvalue()

    # -------------------------------------------------------------------------
    # Buttons
    # -------------------------------------------------------------------------

    def action_download(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{self._name}/{self.id}/pdf_file?filename_field=pdf_filename&download=true',
            'target': 'download',
        }

    def action_view_products(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Products of the Catalog"),
            'res_model': 'product.template',
            'view_mode': 'kanban,list,form',
            'domain': [('id', 'in', [template.id for template, _variant in self._get_products()])],
            'context': {'create': False},
        }

    def action_fill_list(self):
        """Turns the current selection into a list, to remove products or to put them in another order."""
        self.ensure_one()
        products = self._get_products()
        if len(products) > MAX_PRODUCTS:
            raise UserError(self.env._("A list can have up to %s products.", MAX_PRODUCTS))
        self.write({
            'source': 'list',
            'sort_by': 'manual',
            'line_ids': [Command.clear()] + [
                Command.create({'product_tmpl_id': template.id, 'product_id': variant.id, 'sequence': sequence})
                for sequence, (template, variant) in enumerate(products, 1)
            ],
        })
        return True

    def action_send_email(self):
        self.ensure_one()
        if not self.pdf_file:
            raise UserError(self.env._("Generate the PDF before you send it."))
        context = {
            'default_model': self._name,
            'default_res_ids': self.ids,
            'default_composition_mode': 'comment',
            'default_email_layout_xmlid': 'mail.mail_notification_light',
            'default_partner_ids': self.partner_id.ids,
            'force_email': True,
        }
        template = self.env.ref('myndaris_product_catalog.mail_template_catalog', raise_if_not_found=False)
        if template:
            context['default_template_id'] = template.id
        if self.pdf_size <= MAX_EMAIL_SIZE:
            # A copy, so that the message keeps this file when the catalog is generated again
            context['default_attachment_ids'] = self.env['ir.attachment'].create({
                'name': self.pdf_filename,
                'datas': self.with_context(bin_size=False).pdf_file,
                'mimetype': 'application/pdf',
                'res_model': 'mail.compose.message',
                'res_id': 0,
            }).ids
        elif not self._is_public():
            raise UserError(self.env._(
                "This PDF is %s MB and many mail servers would refuse it. Create the public link first: the email will have a button to download the PDF instead of the file.",
                round(self.pdf_size / 1024 / 1024)))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Send the Catalog"),
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': context,
        }

    @api.model
    def action_create_from_products(self, products):
        """Creates a catalog with the products or variants that are selected in a list."""
        variants = products if products._name == 'product.product' else self.env['product.product']
        templates = variants.product_tmpl_id or products
        sellable = templates.filtered(lambda template: template.sale_ok and template.active)
        if not sellable:
            raise UserError(self.env._("None of these products is for sale."))
        if len(products) > MAX_PRODUCTS:
            raise UserError(self.env._("A list can have up to %s products.", MAX_PRODUCTS))
        lines = []
        for template in sellable:
            chosen = variants.filtered(lambda variant: variant.product_tmpl_id == template)  # noqa: B023
            if not chosen or chosen == template.product_variant_ids:
                lines.append({'product_tmpl_id': template.id})
            else:
                lines += [{'product_tmpl_id': template.id, 'product_id': variant.id} for variant in chosen]
        catalog = self.create({
            'name': self.env._("Catalog of %s", format_date(self.env, fields.Date.context_today(self))),
            'source': 'list',
            'sort_by': 'manual',
            'group_by': 'none',
            'line_ids': [Command.create({**line, 'sequence': sequence}) for sequence, line in enumerate(lines, 1)],
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': catalog.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    @api.model
    def action_new_for_partner(self, partner):
        """Opens a new catalog with the prices, the language and the taxes of a customer."""
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("New Catalog"),
            'res_model': self._name,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'context': {'default_partner_id': partner.id, 'default_name': self.env._("Catalog for %s", partner.name or partner.display_name)},
        }

    # -------------------------------------------------------------------------
    # Public download page
    # -------------------------------------------------------------------------

    def action_create_link(self):
        for catalog in self:
            catalog.write({'public_token': secrets.token_urlsafe(32), 'public_until': catalog.public_until or catalog._get_valid_until()})
        return True

    def action_withdraw_link(self):
        """The address stops working for ever: a new link has another address."""
        self.write({'public_token': False, 'public_until': False})
        return True

    def _is_public(self):
        self.ensure_one()
        return bool(self.active and self.sudo().public_token and not self.public_expired and self.pdf_file)
