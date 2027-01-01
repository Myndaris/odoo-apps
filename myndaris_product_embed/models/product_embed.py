import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import format_amount

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
HOST_RE = re.compile(r'([a-z0-9_]([a-z0-9_-]*[a-z0-9])?\.)*[a-z0-9]([a-z0-9-]*[a-z0-9])?')
REFERENCE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,59}')
DEFAULT_BUTTON_COLOR = '#0E7C6F'
DEFAULT_BACKGROUND_COLOR = '#FFFFFF'
MIN_CONTRAST = 4.5
MAX_PRODUCTS = 12
# They go in a header of the answer, and the usual web servers only admit a few kilobytes there.
MAX_HOSTS = 30
STATISTICS_DAYS = 30
# Height in pixels of a row of cards and cards per row, in a column of text of a usual website.
LAYOUT_SIZES = {'card': (520, 2), 'horizontal': (230, 1), 'grid': (330, 4)}


def _get_luminance(color):
    """ Return the relative luminance of a #RRGGBB color, as WCAG 2 defines it. """
    channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = (
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _get_ink(background):
    """ Return the text color that can be read on this background. """
    luminance = _get_luminance(background)
    if 1.05 / (luminance + 0.05) >= MIN_CONTRAST:
        return '#FFFFFF'
    dark = '#14181F'
    if (luminance + 0.05) / (_get_luminance(dark) + 0.05) >= MIN_CONTRAST:
        return dark
    return '#000000'


class ProductEmbed(models.Model):
    _name = 'myndaris.product.embed'
    _description = "Product Embed"
    _order = 'id desc'

    active = fields.Boolean(default=True)
    name = fields.Char(
        compute='_compute_name', store=True, readonly=False, required=True, precompute=True,
        help="Only for you: it is not shown on the cards.")
    website_id = fields.Many2one(
        'website', string="Website", required=True, ondelete='cascade', index=True,
        default=lambda self: self._get_default_website(),
        help="The shop that the products, their prices and their links are taken from.")
    key = fields.Char(
        string="Code of the Address", required=True, readonly=True, copy=False,
        default=lambda self: secrets.token_hex(6))

    source = fields.Selection(
        [('products', "The products I choose"), ('category', "A category of the shop")],
        string="Show", required=True, default='products')
    product_ids = fields.Many2many(
        'product.template', 'myndaris_product_embed_product_rel', 'embed_id', 'product_tmpl_id',
        string="Products", domain="[('sale_ok', '=', True), ('website_id', 'in', (False, website_id))]")
    category_id = fields.Many2one(
        'product.public.category', string="Category", ondelete='set null', index='btree_not_null',
        domain="[('website_id', 'in', (False, website_id))]",
        help="The products of its subcategories are included.")
    max_products = fields.Integer(
        string="Number of Products", default=4,
        help="The first ones in the order of your shop, up to 12.")

    layout = fields.Selection(
        [('card', "Card"), ('horizontal', "Horizontal"), ('grid', "Small grid")],
        required=True, default='card')
    color_button = fields.Char(
        string="Button Color", default=lambda self: self._get_default_button_color())
    color_background = fields.Char(string="Background Color", default=DEFAULT_BACKGROUND_COLOR)
    button_text = fields.Char(
        string="Button Text", size=40,
        help="If it is empty, \"View product\" is used, in the language of the cards.")
    lang_id = fields.Many2one(
        'res.lang', string="Language", domain="[('id', 'in', website_lang_ids)]", ondelete='set null',
        help="Language of the cards and of the page that they open. If it is empty, the default "
             "language of the website is used.")
    website_lang_ids = fields.Many2many(related='website_id.language_ids')
    website_lang_count = fields.Integer(related='website_id.language_count')
    show_price = fields.Boolean(string="Show the price", default=True)
    show_old_price = fields.Boolean(
        string="Show the crossed-out price", default=True,
        help="When your shop shows a price before the reduction, the card shows it too.")
    show_availability = fields.Boolean(
        string="Show the availability", default=True,
        help="In stock, only a few left or out of stock, for the products whose inventory is tracked.")
    show_shop_name = fields.Boolean(string="Show the name of the shop", default=True)
    show_credit = fields.Boolean(
        string="Show a small 'Powered by Myndaris' link",
        help="Optional credit below the cards. It is off by default.")

    reference = fields.Char(
        string="Partner Reference", copy=False,
        help="Short name of the website where you will paste the code, for example garden-blog. It is "
             "added to the link of the product (?ref=garden-blog) and to the statistics.")
    is_sales_source = fields.Boolean(
        string="Assign the orders to this partner",
        help="Also adds the reference to the link as utm_source, so that the orders of these visitors have "
             "it as their source. For this, Odoo saves its own marketing cookie when they arrive at your shop.")
    allowed_domains = fields.Text(
        string="Allowed Websites",
        help="Only these websites and their subdomains can show the cards, 30 at most. If it is empty, any "
             "website can.")
    adjust_height = fields.Boolean(
        string="Adjust the height by itself", default=True,
        help="Adds a small script to the code, that gives the frame the exact height of the cards. "
             "Turn it off if the other website does not admit scripts.")

    code = fields.Text(string="Code to Copy", compute='_compute_code')
    notice = fields.Char(compute='_compute_notice')
    visit_count = fields.Integer(string="Visits", compute='_compute_visit_count')

    _key_uniq = models.Constraint('UNIQUE (key)', "Two embeds cannot have the same address.")

    # === DEFAULTS === #

    @api.model
    def _get_default_website(self):
        Website = self.env['website']
        return Website.search([('company_id', 'in', self.env.companies.ids)], limit=1) or Website.search([], limit=1)

    @api.model
    def _get_default_button_color(self):
        """ Return the main color of the company, if it has chosen one. """
        color = self.env.company.primary_color or ''
        return color.upper() if COLOR_RE.fullmatch(color) else DEFAULT_BUTTON_COLOR

    # === COMPUTES === #

    @api.depends('source', 'product_ids', 'category_id')
    def _compute_name(self):
        for embed in self:
            if embed.name:
                continue
            if embed.source == 'category':
                embed.name = embed.category_id.name
            elif len(embed.product_ids) > 1:
                embed.name = _(
                    "%(product)s and %(number)s more",
                    product=embed.product_ids[0].name, number=len(embed.product_ids) - 1)
            else:
                embed.name = embed.product_ids.name

    @api.depends(
        'key', 'website_id', 'website_id.domain', 'website_id.name', 'adjust_height', 'layout', 'source',
        'product_ids', 'category_id', 'max_products')
    def _compute_code(self):
        for embed in self:
            website = embed.website_id
            base_url = website.get_base_url()
            title = website.name or ''
            if embed.source == 'products' and len(embed.product_ids) == 1:
                title = f'{embed.product_ids.name or ""} – {title}'
            code = Markup(
                '<iframe src="%s/product-embed/%s" title="%s" width="100%%" height="%s" '
                'style="display: block; border: 0;" loading="lazy"></iframe>'
            ) % (base_url, embed.key, title, embed._get_initial_height())
            if embed.adjust_height:
                code += Markup(
                    '\n<script src="%s/myndaris_product_embed/static/src/embed/resize.js" async></script>'
                ) % base_url
            embed.code = str(code)

    @api.depends('source', 'product_ids', 'category_id', 'website_id')
    def _compute_notice(self):
        for embed in self:
            embed.notice = embed._get_notice()

    def _compute_visit_count(self):
        start = fields.Date.today() - timedelta(days=STATISTICS_DAYS)
        totals = dict(self.env['myndaris.product.embed.stat']._read_group(
            [('embed_id', 'in', self.ids), ('date', '>=', start)], ['embed_id'], ['total:sum']))
        for embed in self:
            embed.visit_count = totals.get(embed._origin, 0)

    # === CONSTRAINTS === #

    @api.constrains('source', 'product_ids', 'category_id', 'max_products')
    def _check_products(self):
        for embed in self:
            if embed.source == 'products' and not embed.product_ids:
                raise ValidationError(_("Choose at least one product."))
            if embed.source == 'products' and len(embed.product_ids) > MAX_PRODUCTS:
                raise ValidationError(_("Choose %s products at most.", MAX_PRODUCTS))
            if embed.source == 'category' and not 1 <= embed.max_products <= MAX_PRODUCTS:
                raise ValidationError(_("The number of products must be between 1 and %s.", MAX_PRODUCTS))

    @api.constrains('color_button', 'color_background')
    def _check_colors(self):
        for embed in self:
            if any(color and not COLOR_RE.fullmatch(color) for color in (embed.color_button, embed.color_background)):
                raise ValidationError(_("Colors must have the format #RRGGBB, for example #0E7C6F."))

    @api.constrains('reference')
    def _check_reference(self):
        for embed in self:
            if embed.reference and not REFERENCE_RE.fullmatch(embed.reference):
                raise ValidationError(_(
                    "The partner reference can only have letters without accents, numbers, dots and hyphens, "
                    "for example garden-blog."))

    @api.constrains('allowed_domains')
    def _check_allowed_domains(self):
        for embed in self:
            if len(embed._get_allowed_hosts()) > MAX_HOSTS:
                raise ValidationError(_("Write %s allowed websites at most.", MAX_HOSTS))

    # === CRUD === #

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' in (default or {}):
            return vals_list
        return [dict(vals, name=_("%s (copy)", embed.name)) for embed, vals in zip(self, vals_list)]

    # === ACTIONS === #

    @api.model
    def _open_or_create(self, domain, values, website):
        """ Return the action that opens the embeds of the domain, or a new one with these values. """
        if website:
            values = {**values, 'website_id': website.id}
        embeds = self.search(domain) if domain else self.browse()
        if not embeds:
            embeds = self.create(values)
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_product_embed.product_embed_action')
        action['context'] = {f'default_{name}': value for name, value in values.items()}
        if len(embeds) == 1:
            action.update(res_id=embeds.id, view_mode='form', views=[(False, 'form')])
        else:
            action['domain'] = domain
        return action

    def action_open(self):
        """ Open the cards alone in a new tab, as the other websites get them. """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'{self.website_id.get_base_url()}/product-embed/{self.key}',
            'target': 'new',
        }

    def action_view_statistics(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_product_embed.product_embed_stat_action')
        action.update(
            domain=[('embed_id', '=', self.id)],
            display_name=_("Visits: %s", self.name),
            context={'search_default_last_30_days': 1},
        )
        return action

    # === ALLOWED WEBSITES === #

    def _get_allowed_hosts(self):
        """ Return the hosts written in the field, whether they are names or whole addresses. """
        self.ensure_one()
        hosts = []
        for value in re.split(r'[\s,;]+', (self.allowed_domains or '').strip()):
            if not value:
                continue
            host = self._parse_host(value)
            if not host:
                raise ValidationError(_("\"%s\" is not the address of a website. Write it like example.com.", value))
            if host not in hosts:
                hosts.append(host)
        return hosts

    @api.model
    def _parse_host(self, value):
        """ Return the host of an address, or an empty text if it does not have a valid one. """
        try:
            parts = urlsplit(value if '://' in value else f'//{value}')
            host = (parts.hostname or '').removeprefix('*.').removeprefix('www.')
            host = host.encode('idna').decode()
            port = parts.port
        except ValueError:
            return ''
        if not HOST_RE.fullmatch(host) or not ('.' in host or host == 'localhost'):
            return ''
        return f'{host}:{port}' if port else host

    def _get_frame_ancestors(self):
        """ Return the value of the frame-ancestors directive, that tells browsers who can show the cards. """
        self.ensure_one()
        hosts = self._get_allowed_hosts()
        if not hosts:
            return '*'
        # Browsers admit the https address too when the source is the http one.
        sources = ["'self'"]
        for host in hosts:
            sources.append(f'http://{host}')
            if not re.search(r'\.\d+(:\d+)?$', host):
                sources.append(f'http://*.{host}')
        return ' '.join(sources)

    # === PRODUCTS === #

    def _get_lang(self):
        """ Return the language of the cards: the chosen one, if the website still has it. """
        self.ensure_one()
        website = self.website_id.sudo()
        lang = self.sudo().lang_id
        return lang if lang in website.language_ids else website.default_lang_id

    def _as_visitor(self):
        """ Return the embed as somebody without an account sees it, whoever has asked for it. """
        self.ensure_one()
        website = self.website_id.sudo()
        return self.with_user(website.user_id).with_context({
            'lang': self._get_lang().code,
            'website_id': website.id,
            'allowed_company_ids': website.company_id.ids,
        }).sudo()

    def _get_visible_products(self):
        """ Return the products of the embed that any visitor can see in the shop. Call it as a visitor. """
        self.ensure_one()
        Product = self.env['product.template']
        website = self.website_id
        if not website.has_ecommerce_access():
            return Product
        if self.source == 'category':
            own_domain = Domain('public_categ_ids', 'child_of', self.category_id.ids)
            limit = self.max_products
        else:
            own_domain = Domain('id', 'in', self.product_ids.ids)
            limit = MAX_PRODUCTS
        return Product.search(
            own_domain & Domain(website.sale_product_domain()),
            order=f'{website.shop_default_sort}, id desc', limit=min(max(limit, 1), MAX_PRODUCTS))

    def _get_notice(self):
        """ Return why some products are not shown, for whoever is preparing the embed. """
        self.ensure_one()
        if not self.website_id or not (self.product_ids if self.source == 'products' else self.category_id):
            return False
        visitor = self._as_visitor()
        if not visitor.website_id.has_ecommerce_access():
            return _("Your shop can only be seen by customers who sign in, so the cards do not show any product.")
        products = visitor._get_visible_products()
        if self.source == 'category':
            return False if products else _("This category does not have published products yet.")
        hidden = self.product_ids.filtered(lambda product: product._origin.id not in products.ids)
        if not hidden:
            return False
        return _("Not shown because they are not published in this shop: %s.", ', '.join(hidden.mapped('name')))

    def _get_pricelist(self):
        """ Return the price list of a visitor without an account, or none if the shop does not have any.

        Only the lists of the shop are used: the internal ones can have the prices of the resellers. The
        country of the visitor is not known, so those of some countries are the last option.
        """
        self.ensure_one()
        website = self.website_id
        if not self.env['res.groups']._is_feature_enabled('product.group_product_pricelist'):
            return self.env['product.pricelist']
        available = website.pricelist_ids.sorted()
        pricelist = website.user_id.partner_id.specific_property_product_pricelist
        if pricelist in available:
            return pricelist
        return available.filtered(lambda pricelist: not pricelist.country_group_ids)[:1] or available[:1]

    def _get_prices(self, products):
        """ Return the currency, and the price of each product with the one before the reduction (or 0).

        It is the calculation of product.template._get_sales_prices(). That method takes the price list
        from the session of the visitor: here everybody gets the same prices, and they can be cached.
        """
        self.ensure_one()
        website = self.website_id
        pricelist = self._get_pricelist()
        currency = pricelist.currency_id or website.company_id.currency_id
        fiscal_position = self.env['account.fiscal.position']._get_fiscal_position(website.user_id.partner_id)
        has_comparison = self.env['res.groups']._is_feature_enabled('website_sale.group_product_price_comparison')
        # A price list can have its own way to show the taxes.
        tax_display = pricelist.tax_display or website.show_line_subtotals_tax_selection
        tax_key = 'total_excluded' if tax_display == 'tax_excluded' else 'total_included'
        rules = pricelist._compute_price_rule(products, 1.0, currency=currency)
        prices = {}
        for product in products:
            price, rule_id = rules[product.id]
            old_price = 0.0
            rule = self.env['product.pricelist.item'].browse(rule_id)
            if rule._show_discount_on_shop():
                old_price = rule._compute_price_before_discount(
                    product=product, quantity=1.0, uom=product._get_main_uom(), currency=currency)
            product_taxes = product.taxes_id._filter_taxes_by_company(website.company_id)
            taxes = fiscal_position.map_tax(product_taxes)
            price, old_price = (
                product._apply_taxes_to_price(
                    value, currency, product_taxes=product_taxes, taxes=taxes, tax_display=tax_key, website=website)
                for value in (price, old_price))
            if currency.compare_amounts(old_price, price) <= 0:
                old_price = 0.0
                if has_comparison and product.compare_list_price:
                    old_price = product.currency_id._convert(
                        product.compare_list_price, currency, website.company_id, round=False)
            prices[product.id] = (price, old_price if currency.compare_amounts(old_price, price) > 0 else 0.0)
        return currency, prices

    def _get_price_texts(self, product, currency, price, old_price):
        """ Return the price and the one before the reduction as they are shown, unless the shop hides them. """
        if currency.is_zero(price) and self.website_id._prevent_product_sale(product, True):
            return {}
        return {
            'price': format_amount(self.env, price, currency),
            'old_price': old_price and self.show_old_price and format_amount(self.env, old_price, currency),
        }

    def _get_availability(self, product):
        """ Return the state of the stock and its text, or nothing if the shop does not track it. """
        if not product.is_storable:
            return {}
        quantities = [
            self.website_id._get_product_available_qty(variant) for variant in product.product_variant_ids]
        if any(quantity > 0 for quantity in quantities):
            is_low = product.show_availability and len(quantities) == 1 \
                and quantities[0] <= product.available_threshold
            if is_low:
                return {'stock_state': 'low', 'stock_text': _("Only %s left", f'{quantities[0]:g}')}
            return {'stock_state': 'in', 'stock_text': _("In stock")}
        if product.allow_out_of_stock_order:
            return {}
        return {'stock_state': 'out', 'stock_text': _("Out of stock")}

    # === PUBLIC PAGE === #

    def _get_today(self):
        """ Return the current day where the company of the website is. """
        self.ensure_one()
        timezone = self.website_id.company_id.partner_id.tz or self.create_uid.tz or 'UTC'
        return fields.Date.context_today(self.with_context(tz=timezone))

    def _get_initial_height(self):
        """ Return the height of the frame until the script adjusts it, or always if there is no script. """
        self.ensure_one()
        count = len(self.product_ids) if self.source == 'products' else self.max_products
        row_height, cards_per_row = LAYOUT_SIZES[self.layout or 'card']
        return row_height * max(-(-count // cards_per_row), 1) + 40

    def _get_css_variables(self):
        """ Return the colors for the style attribute of the page. The texts can always be read on them. """
        self.ensure_one()
        variables = {}
        for name, color, fallback in (
            ('bg', self.color_background, DEFAULT_BACKGROUND_COLOR),
            ('button', self.color_button, DEFAULT_BUTTON_COLOR),
        ):
            color = color if color and COLOR_RE.fullmatch(color) else fallback
            variables[name] = color
            variables[f'{name}-ink'] = _get_ink(color)
        return ' '.join(f'--o-mpe-{name}: {color};' for name, color in variables.items())

    def _get_product_link(self, product):
        """ Return the address of the product in the shop, with the reference of the partner. """
        self.ensure_one()
        website = self.website_id
        lang = self._get_lang()
        prefix = f'/{lang.url_code}' if lang != website.default_lang_id else ''
        params = {}
        if self.reference:
            params['ref'] = self.reference
            if self.is_sales_source:
                params.update(utm_source=self.reference, utm_medium='embed')
        return f'{website.get_base_url()}{prefix}{product.website_url}{"?" if params else ""}{urlencode(params)}'

    def _get_cards(self, is_preview=False):
        """ Return what the public template shows of each product. Call it as a visitor. """
        self.ensure_one()
        website = self.website_id
        products = self._get_visible_products()
        currency, prices = self._get_prices(products) if self.show_price else (None, {})
        cards = []
        for product in products:
            image_holder = product._get_image_holder()
            card = {
                'name': product.name,
                'image_url': website.image_url(image_holder, 'image_512') if image_holder.image_128 else False,
                # The links of the preview are not counted as visits.
                'url': self._get_product_link(product) if is_preview else f'/product-embed/{self.key}/{product.id}',
            }
            if self.show_price:
                card.update(self._get_price_texts(product, currency, *prices[product.id]))
            if self.show_availability:
                card.update(self._get_availability(product))
            cards.append(card)
        return cards

    def _get_render_values(self, is_preview=False):
        self.ensure_one()
        website = self.website_id
        lang = self.env['res.lang']._get_data(code=self.env.lang)
        return {
            'embed': self,
            'cards': self._get_cards(is_preview) if self.active else [],
            'shop_name': website.name,
            'shop_url': website.get_base_url() + '/shop',
            'css_variables': self._get_css_variables(),
            'html_lang': lang.code.replace('_', '-'),
            'html_dir': lang.direction,
            'is_preview': is_preview,
        }
