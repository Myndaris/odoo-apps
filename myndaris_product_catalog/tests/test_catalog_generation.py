import base64
import io
from unittest.mock import patch

from freezegun import freeze_time
from lxml import html
from psycopg2.errors import SerializationFailure

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger
from odoo.tools.pdf import PdfFileReader

from ..models import product_catalog
from ..tools.catalog_renderer import CatalogRenderer
from .common import CatalogCommon


@tagged('-at_install', 'post_install')
class TestCatalogGeneration(CatalogCommon):

    def _check_pdf_engine(self):
        if self.env['ir.actions.report'].get_wkhtmltopdf_state() in ('install', 'broken'):
            self.skipTest("wkhtmltopdf is not installed")

    def _read_pdf(self, catalog):
        return PdfFileReader(io.BytesIO(base64.b64decode(catalog.pdf_file)), strict=False)

    # Products

    def test_only_products_for_sale(self):
        catalog = self._create_catalog()
        self.assertEqual(catalog.product_count, 3)
        self.rose.sale_ok = False
        self.cactus.active = False
        catalog.invalidate_recordset(['product_count'])
        self.assertEqual(catalog.product_count, 1)
        self.assertEqual(self._printed_names(catalog), ["Élan fern"])
        catalog.write({'source': 'list', 'line_ids': [Command.create({'product_tmpl_id': product.id}) for product in (self.rose, self.cactus, self.fern)]})
        self.assertEqual(self._printed_names(catalog), ["Élan fern"])
        self.assertEqual(catalog.left_out_count, 2)
        self.fern.active = False
        with self.assertRaises(UserError):
            catalog.action_generate()

    def test_selections(self):
        tag = self.env['product.tag'].create({'name': "Catalog offer", 'product_template_ids': [Command.set(self.fern.ids)]})
        saved_filter = self.env['ir.filters'].create({'name': "Cheap", 'model_id': 'product.template', 'domain': "[('list_price', '<', 10), ('categ_id', 'child_of', %s)]" % self.parent_category.id})
        self.assertEqual(self._printed_names(self._create_catalog(category_ids=[Command.set(self.outdoor.ids)])), ["Rose bush"])
        self.assertEqual(self._printed_names(self._create_catalog(source='tag', tag_ids=[Command.set(tag.ids)])), ["Élan fern"])
        self.assertEqual(self._printed_names(self._create_catalog(source='filter', filter_id=saved_filter.id)), ["Cactus"])
        self.assertIn("Cactus", self._printed_names(self._create_catalog(source='all')))
        self.assertFalse(self._printed_names(self._create_catalog(category_ids=False)))
        saved_filter.domain = "[('a_field_that_does_not_exist', '=', 1)]"
        with self.assertRaises(UserError):
            self._printed_names(self._create_catalog(source='filter', filter_id=saved_filter.id))

    def test_order(self):
        catalog = self._create_catalog(sort_by='name')
        self.assertEqual(self._printed_names(catalog), ["Cactus", "Élan fern", "Rose bush"])
        catalog.sort_by = 'reference'
        self.assertEqual(self._printed_names(catalog), ["Cactus", "Élan fern", "Rose bush"])
        self.cactus.default_code = 'Z-9'
        self.assertEqual(self._printed_names(catalog), ["Élan fern", "Rose bush", "Cactus"])
        catalog.action_fill_list()
        self.assertEqual((catalog.source, catalog.sort_by), ('list', 'manual'))
        self.assertEqual(self._printed_names(catalog), ["Élan fern", "Rose bush", "Cactus"])
        catalog.line_ids.sorted('sequence')[-1].sequence = 0
        catalog.invalidate_recordset(['line_ids'])
        self.assertEqual(self._printed_names(catalog), ["Cactus", "Élan fern", "Rose bush"])

    def test_contents_has_the_right_pages(self):
        catalog = self._create_catalog(group_by='page', intro_text="Welcome to our garden.")
        pages, _document = self._render(catalog)
        self.assertEqual(len(pages), 6)  # cover, introduction, contents, two categories and back cover
        self.assertIn("Welcome to our garden.", pages[1])
        self.assertRegex(pages[2], r"Indoor.* 4 .*Outdoor.* 5")
        self.assertIn("Cactus", pages[3])
        self.assertIn("Rose bush", pages[4])
        self.assertIn("Calle del Jazmín 12", pages[5])

    def test_categories_with_the_same_name(self):
        tools, furniture = self.env['product.category'].create([{'name': name, 'parent_id': self.parent_category.id} for name in ("Tools", "Furniture")])
        for product, parent in ((self.rose, tools), (self.cactus, furniture)):
            product.categ_id = self.env['product.category'].create({'name': "Accessories", 'parent_id': parent.id})
        names = [group['name'] for group in self._create_catalog()._get_groups()]
        self.assertEqual(names, ["Furniture / Accessories", "Indoor", "Tools / Accessories"])

    def test_too_many_products(self):
        with patch.object(product_catalog, 'MAX_PRODUCTS', 2), self.assertRaises(UserError):
            self._create_catalog().action_generate()
        with patch.dict(product_catalog.MAX_PRODUCTS_LARGE_PHOTOS, sheet=2), self.assertRaises(UserError):
            self._create_catalog(layout='sheet').action_generate()

    # What is printed

    def test_what_is_shown(self):
        catalog = self._create_catalog()
        text = ' '.join(self._render(catalog)[0])
        for expected in ("Rose bush", "C-3", "Flowers from May to October.", "12.50", "Green Corner"):
            self.assertIn(expected, text)
        catalog.write({'show_reference': False, 'show_description': False, 'price_mode': 'none'})
        text = ' '.join(self._render(catalog)[0])
        self.assertIn("Rose bush", text)
        for hidden in ("C-3", "Flowers from May", "12.50", "Prices in"):
            self.assertNotIn(hidden, text)

    def test_costs_and_suppliers_are_never_printed(self):
        supplier = self.env['res.partner'].create({'name': "Secret Supplier"})
        self.rose.write({
            'standard_price': 7.77,
            'description': "Internal note",
            'seller_ids': [Command.create({'partner_id': supplier.id, 'price': 6.66, 'product_name': "Supplier name", 'product_code': "SUP-1"})],
        })
        for layout in ('grid_3', 'list', 'sheet', 'price_list'):
            document = self._render(self._create_catalog(layout=layout, show_uom=True, show_barcode=True, price_mode='from'))[1]
            for secret in ("7.77", "6.66", "Secret Supplier", "Supplier name", "SUP-1", "Internal note"):
                self.assertNotIn(secret, document)

    def test_texts_are_escaped(self):
        self.rose.write({'name': "<b>Rose</b>", 'description_sale': "<script>alert(1)</script>"})
        document = self._render(self._create_catalog(cover_title="<i>Spring</i>", back_text="<u>Bye</u>"))[1]
        for tag in ("<b>", "<script>", "<i>", "<u>"):
            self.assertNotIn(tag, document)
        self.assertIn("&lt;script&gt;", document)

    def test_photos(self):
        """The products without a photo have their first letter, and Odoo's sample logo is not printed."""
        catalog = self._create_catalog(has_cover=False, has_contents=False)
        document = self._render(catalog)[1]
        self.assertEqual(document.count('data:image/jpeg'), 1)
        self.company.logo = self._image('#AA3300')
        self.assertGreater(self._render(catalog)[1].count('data:image/jpeg'), 1)

    def test_language_of_the_catalog(self):
        self.env['res.lang']._activate_lang('fr_FR')
        self.cactus.with_context(lang='fr_FR').name = "Le cactus"
        text = ' '.join(self._render(self._create_catalog(lang='fr_FR'))[0])
        self.assertIn("Le cactus", text)
        self.assertIn("12,50", text)

    def test_labels_in_other_languages(self):
        contents = {'ca_ES': "Índex", 'de_DE': "Inhalt", 'es_ES': "Índice", 'fr_FR': "Sommaire", 'it_IT': "Indice", 'nl_NL': "Inhoud", 'pt_PT': "Índice"}
        for lang in contents:
            self.env['res.lang']._activate_lang(lang)
        self.env['ir.module.module'].search([('name', '=', 'myndaris_product_catalog')])._update_translations(list(contents))
        self._create_sizes(self.rose, {f"Size {number}": number for number in range(14)})
        for lang, title in contents.items():
            for layout in ('price_list', 'sheet'):
                with self.subTest(lang=lang, layout=layout):
                    catalog = self._create_catalog(lang=lang, layout=layout, variant_mode='table', show_barcode=True, show_uom=True, valid_until='2027-06-30')
                    text = ' '.join(self._render(catalog)[0])
                    self.assertIn(title, text)
                    for label in ("Contents", "Reference", "Price", "From ", "axes not included", "Valid until", "(continued)", "Shall we talk?"):
                        self.assertNotIn(label, text)

    def test_credit_is_off_by_default(self):
        catalog = self._create_catalog()
        self.assertFalse(catalog.show_credit)
        self.assertNotIn("Myndaris", self._render(catalog)[1])
        catalog.show_credit = True
        pages, document = self._render(catalog)
        self.assertEqual(document.count("Powered by Myndaris"), 1)
        self.assertIn("Powered by Myndaris", pages[-1])
        self.assertIn('href="https://myndaris.com/"', document)

    # Variants and prices

    def test_variants(self):
        variants = self._create_sizes(self.rose, {"S": 0, "M": 2, "L": 5})
        for variant in variants:
            variant.default_code = f"R-{variant.product_template_attribute_value_ids.name}"
        catalog = self._create_catalog(category_ids=[Command.set(self.outdoor.ids)])
        text = ' '.join(self._render(catalog)[0])
        self.assertRegex(text, r"From\s*€?\s*12\.50")
        self.assertIn("Pot size: S, M, L", text)
        self.assertNotIn("17.50", text)
        catalog.write({'variant_mode': 'table', 'layout': 'grid_2'})
        text = ' '.join(self._render(catalog)[0])
        self.assertRegex(text, r"(?s)R-S.*12\.50.*R-M.*14\.50.*R-L.*17\.50")
        self.assertNotIn("Pot size", text)
        catalog.variant_mode = 'separate'
        self.assertEqual(catalog._plan_pages()[1], 3)
        self.assertNotIn("From", ' '.join(self._render(catalog)[0]))

    def test_options_without_variants_say_from(self):
        """An option that raises the price without a variant of its own is not hidden."""
        self._create_sizes(self.rose, {"S": 0, "L": 5}, create_variant='no_variant')
        self.assertIn("From", ' '.join(self._render(self._create_catalog(category_ids=[Command.set(self.outdoor.ids)]))[0]))

    def test_prices_of_the_pricelist(self):
        self.env.ref('base.group_user')._apply_group(self.env.ref('product.group_product_pricelist'))
        pricelist = self.env['product.pricelist'].create({
            'name': "Shops",
            'company_id': self.company.id,
            'currency_id': self.company.currency_id.id,
            'item_ids': [Command.create({'compute_price': 'percentage', 'percent_price': 20, 'applied_on': '3_global'})],
        })
        customer = self.env['res.partner'].create({'name': "The Flower Shop", 'company_id': self.company.id, 'property_product_pricelist': pricelist.id})
        catalog = self._create_catalog(partner_id=customer.id)
        self.assertEqual(catalog.pricelist_id, pricelist)
        other_catalog = self._create_catalog()
        other_catalog.write({'partner_id': customer.id, 'lang': 'en_US'})
        self.assertEqual(other_catalog.pricelist_id, pricelist, "The pricelist of the customer must arrive also when the language is written with it")
        pages = self._render(catalog)[0]
        self.assertIn("The Flower Shop", pages[0])
        self.assertIn("10.00", ' '.join(pages))
        self.assertNotIn("12.50", ' '.join(pages))
        # A product without price must not look free
        self.rose.list_price = 0
        self.assertIn("On request", ' '.join(self._render(catalog)[0]))

    def test_pricelist_of_each_company(self):
        self.env.ref('base.group_user')._apply_group(self.env.ref('product.group_product_pricelist'))
        other_company = self.env['res.company'].create({'name': "Other shop"})
        self.env.user.company_ids += other_company
        companies = self.company + other_company
        pricelists = self.env['product.pricelist'].create([{'name': f"For {company.name}", 'company_id': company.id} for company in companies])
        customer = self.env['res.partner'].create({'name': "The Flower Shop"})
        for company, pricelist in zip(companies, pricelists):
            customer.with_company(company).property_product_pricelist = pricelist
        catalog = self._create_catalog(partner_id=customer.id).with_context(allowed_company_ids=companies.ids)
        self.assertEqual(catalog.pricelist_id, pricelists[0])
        catalog.company_id = other_company
        self.assertEqual(catalog.pricelist_id, pricelists[1])

    def test_prices_with_more_decimals(self):
        """The decimals of the product prices of the company are printed when a price needs them."""
        tax = self._create_tax()
        self.env['decimal.precision'].search([('name', '=', 'Product Price')]).digits = 4
        for product, price in ((self.rose, 0.0125), (self.cactus, 0.0042), (self.fern, 9.99)):
            product.list_price = price
        expected = {'excluded': ("0.0125", "0.0042", "9.99"), 'included': ("0.0138", "0.0046", "10.99")}
        for taxes in (tax.browse(), tax):
            (self.rose + self.cactus + self.fern).taxes_id = taxes
            for tax_mode, prices in expected.items():
                with self.subTest(taxes=taxes, tax_mode=tax_mode):
                    text = ' '.join(self._render(self._create_catalog(tax_mode=tax_mode))[0])
                    for price in prices if taxes else expected['excluded']:
                        self.assertRegex(text, rf"(?<![\d.]){price.replace('.', '[.]')}(?!\d)")
                    self.assertNotIn("On request", text)
        self.rose.list_price = 1.2345
        self.cactus.list_price = 0
        text = ' '.join(self._render(self._create_catalog())[0])
        self.assertIn("1.2345", text)
        self.assertIn("On request", text)

    def test_currency_without_cents(self):
        yen = self.env.ref('base.JPY')
        yen.active = True
        self.env['res.currency.rate'].create([
            {'currency_id': self.company.currency_id.id, 'rate': 1, 'name': '2020-01-01', 'company_id': self.company.id},
            {'currency_id': yen.id, 'rate': 160.123, 'name': '2020-01-01', 'company_id': self.company.id},
        ])
        self.assertRegex(' '.join(self._render(self._create_catalog(currency_id=yen.id))[0]), r"2,002(?![.\d])")

    def test_links_to_the_website_of_the_company(self):
        if not self.env['myndaris.product.catalog']._has_shop():
            self.skipTest("The online shop is not installed")
        website, other_website = self.env['website'].create([
            {'name': name, 'domain': f'https://{name}.example.com', 'company_id': self.company.id} for name in ('plants', 'outlet')])
        (self.rose + self.cactus + self.fern).is_published = True
        self.cactus.website_id = other_website
        self.fern.is_published = False
        document = self._render(self._create_catalog(show_qr=True))[1]
        links = {link.rpartition('/')[0] for link in html.fromstring(document).xpath("//a[img]/@href")}
        self.assertEqual(links, {f'{website.domain}/shop', f'{other_website.domain}/shop'})

    def test_qr_to_the_shop(self):
        """The shop may not be installed: its answer is simulated."""
        self.cactus.barcode = '8410000000016'
        for layout in ('grid_2', 'grid_3', 'grid_4', 'list', 'sheet'):
            with self.subTest(layout=layout):
                catalog = self._create_catalog(layout=layout, show_qr=True, show_barcode=True)
                with patch.object(type(catalog), '_has_shop', lambda catalog: True), patch.object(
                        CatalogRenderer, '_get_shop_url', lambda renderer, product: 'https://shop.example.com/shop/cactus-1' if product.name == "Cactus" else ''):
                    document = self._render(catalog)[1]
                codes = html.fromstring(document).xpath("//a[@href='https://shop.example.com/shop/cactus-1']/img[starts-with(@src, 'data:image/png')]")
                self.assertEqual(len(codes), 1)
        if not catalog._has_shop():
            self.assertFalse(catalog.shop_installed)
            self.assertNotIn('/shop/', self._render(catalog)[1])

    def _create_tax(self):
        tax_group = self.env['account.tax.group'].create({'name': "Catalog", 'company_id': self.company.id, 'country_id': self.company.country_id.id})
        return self.env['account.tax'].create({
            'name': "Catalog 10%", 'amount': 10, 'company_id': self.company.id, 'country_id': self.company.country_id.id,
            'tax_group_id': tax_group.id, 'price_include_override': 'tax_excluded'})

    def test_taxes(self):
        self.rose.taxes_id = self._create_tax()
        catalog = self._create_catalog(tax_mode='included')
        text = ' '.join(self._render(catalog)[0])
        self.assertIn("13.75", text)
        self.assertIn("taxes included", text)
        catalog.tax_mode = 'excluded'
        text = ' '.join(self._render(catalog)[0])
        self.assertIn("12.50", text)
        self.assertIn("taxes not included", text)

    def test_currency(self):
        dollar = self.env.ref('base.USD')
        dollar.active = True
        self.env['res.currency.rate'].create([
            {'currency_id': self.company.currency_id.id, 'rate': 1, 'name': '2020-01-01', 'company_id': self.company.id},
            {'currency_id': dollar.id, 'rate': 2, 'name': '2020-01-01', 'company_id': self.company.id},
        ])
        text = ' '.join(self._render(self._create_catalog(currency_id=dollar.id))[0])
        self.assertIn("25.00", text)
        self.assertIn("USD", text)

    # The PDF

    def test_every_layout(self):
        self._check_pdf_engine()
        self._create_sizes(self.rose, {f"Size {number}": number for number in range(14)})
        for layout, _label in self.env['myndaris.product.catalog']._fields['layout'].selection:
            with self.subTest(layout=layout):
                catalog = self._create_catalog(layout=layout, variant_mode='table', show_barcode=True, paper='letter' if layout == 'list' else 'a4')
                catalog.action_generate()
                self.assertEqual(catalog.state, 'done')
                reader = self._read_pdf(catalog)
                self.assertEqual(len(reader.pages), catalog.page_count)
                box = reader.pages[0].mediabox
                expected = (612, 792) if layout == 'list' else (595, 842)
                self.assertAlmostEqual(float(box.width), expected[0], delta=1)
                self.assertAlmostEqual(float(box.height), expected[1], delta=1)
                self.assertFalse(catalog.part_ids)

    def test_no_words_are_lost(self):
        """The engine draws some letters wider than the ruler expects: even so, every line has to fit in its box."""
        self._check_pdf_engine()
        texts = [
            "Darker petals and several flowers on each stem.",
            "Glazed stoneware for indoors and outdoors. It resists frost.",
            "Evergreen shrub with large flowers from May to October. Full sun and regular watering.",
            "Rechargeable lamp with three levels of light and up to forty hours of battery.",
            "Waterproof jacket with taped seams, adjustable hood and two inside pockets.",
            "Cold pressed extra virgin olive oil from our own trees in the south of Spain.",
        ]
        self.env['product.template'].create([self._product_values(f"Plant {number}", 10, self.indoor, description_sale=text) for number, text in enumerate(texts)])
        for font in ('Lato', 'Roboto', 'Open_Sans', 'Oswald'):
            self.company.font = font
            for layout in ('grid_3', 'grid_4'):
                with self.subTest(font=font, layout=layout):
                    catalog = self._create_catalog(layout=layout, has_cover=False, has_contents=False, has_back=False)._for_printing()
                    # Without this class, the lines that do not fit are cut
                    document = CatalogRenderer(catalog).render(catalog._plan_pages()[0]).replace('line whole', 'line')
                    reader = PdfFileReader(io.BytesIO(catalog._html_to_pdf(document)), strict=False)
                    printed = ''.join(''.join(page.extract_text() for page in reader.pages).split())
                    lines = [''.join(line.text_content().split()) for line in html.fromstring(document).find_class('body-text')]
                    self.assertGreater(len(lines), 8)
                    self.assertEqual([line for line in lines if line not in printed], [])

    def test_generate_again(self):
        self._check_pdf_engine()
        catalog = self._create_catalog(name='Spring: 50% / "new"').with_user(self.user)
        catalog.action_generate()
        self.assertEqual(catalog.state, 'done')
        self.assertEqual(catalog.sudo().generated_by, self.user)
        with self.assertRaises(AccessError):
            catalog.generated_by = self.env.ref('base.user_admin')
        self.assertEqual(catalog.printed_count, 3)
        self.assertEqual(catalog.pdf_filename, "Spring 50% new.pdf")
        self.assertFalse(catalog.needs_update)
        reader = self._read_pdf(catalog)
        self.assertEqual(len(reader.pages[1]['/Annots']), 2)  # a link for each category of the table of contents
        catalog.public_until = '2030-01-01'
        self.assertFalse(catalog.needs_update)
        catalog.layout = 'list'
        self.assertTrue(catalog.needs_update)
        catalog.action_generate()
        self.assertFalse(catalog.needs_update)

    def _run_cron(self):
        self.env.flush_all()
        self.registry.enter_test_mode(self.cr)
        try:
            with self.registry.cursor() as cursor:
                self.env(cr=cursor, user=self.env.ref('base.user_root').id)['myndaris.product.catalog']._cron_generate()
        finally:
            self.registry.leave_test_mode()
        self.env.invalidate_all()

    def test_large_catalog_in_the_background(self):
        self._check_pdf_engine()
        catalog = self._create_catalog(group_by='page').with_user(self.user)
        other = self._create_catalog(layout='price_list', has_cover=False, has_contents=False)
        with patch.object(product_catalog, 'PAGES_PER_PART', 1):
            catalog.action_generate()
            with patch.object(product_catalog, 'PARTS_AT_ONCE', 0):
                other.action_generate()
        self.assertEqual(catalog.state, 'running')
        self.assertEqual(len(catalog.sudo().part_ids), 5)
        # Five pages and two pages, and joining the parts of each catalog
        self.assertEqual(self.env['myndaris.product.catalog']._count_steps(), 9)
        with self.assertRaises(UserError):
            catalog.layout = 'list'
        self._run_cron()
        self.assertEqual(catalog.state, 'done')
        self.assertEqual(other.state, 'done')
        self.assertEqual(len(self._read_pdf(catalog).pages), 5)
        self.assertEqual(catalog.sudo().generated_by, self.user)

    def test_stop(self):
        catalog = self._create_catalog(group_by='page')
        with patch.object(product_catalog, 'PARTS_AT_ONCE', 0), patch.object(type(catalog), '_check_pdf_engine', lambda self: None):
            catalog.action_generate()
        self.assertEqual(catalog.state, 'running')
        catalog.action_stop()
        self.assertEqual(catalog.state, 'draft')
        self.assertFalse(catalog.part_ids)
        self._run_cron()
        self.assertEqual(catalog.state, 'draft')

    @mute_logger('odoo.addons.myndaris_product_catalog.models.product_catalog')
    def test_errors_in_the_background(self):
        catalog = self._create_catalog()
        with patch.object(product_catalog, 'PARTS_AT_ONCE', 0), patch.object(type(catalog), '_check_pdf_engine', lambda self: None):
            catalog.action_generate()
            with patch.object(type(catalog), '_html_to_pdf', side_effect=UserError("Without memory")):
                self._run_cron()
            self.assertEqual((catalog.state, catalog.error_message), ('error', "Without memory"))
            # A server that stops each time does not try for ever, neither with a part nor when it joins them
            for joining in (False, True):
                catalog.action_generate()
                self.assertFalse(catalog.attempts)
                (catalog if joining else catalog.part_ids).attempts = product_catalog.MAX_ATTEMPTS
                with patch.object(type(catalog), '_html_to_pdf', return_value=b''), patch.object(type(catalog), '_merge_parts') as merge:
                    self._run_cron()
                merge.assert_not_called()
                self.assertEqual(catalog.state, 'error')
                self.assertIn("The server could not finish the PDF", catalog.error_message)

    def _run_cron_without_engine(self, catalog, **methods):
        """Generates the catalog in the background, and returns the notices for the user."""
        notices = []
        with patch.object(product_catalog, 'PARTS_AT_ONCE', 0), patch.multiple(
                type(catalog), _check_pdf_engine=lambda self: None, _html_to_pdf=lambda self, html: b'', _merge_parts=lambda self: b'%PDF-1.4',
                _notify_user=lambda self, kind, title: notices.append((kind, title)), **methods):
            catalog.action_generate()
            self._run_cron()
        return notices

    def test_changes_at_the_same_time(self):
        """A download of the previous PDF while the new one is saved does not throw away the work."""
        catalog = self._create_catalog()
        finish = type(catalog)._finish
        conflicts = [SerializationFailure()]

        def finish_with_conflict(catalog, pdf):
            if conflicts:
                raise conflicts.pop()
            finish(catalog, pdf)

        notices = self._run_cron_without_engine(catalog, _finish=finish_with_conflict)
        self.assertFalse(conflicts)
        self.assertEqual((catalog.state, catalog.attempts), ('done', 2))
        self.assertEqual(notices, [('success', "Your catalog is ready")])

    def test_archived_while_it_is_generated(self):
        catalog = self._create_catalog()
        self._run_cron_without_engine(catalog, _search_running=lambda self: self.browse())
        self.assertEqual(catalog.state, 'running')
        catalog.active = False
        self._run_cron_without_engine(self._create_catalog())
        self.assertEqual(catalog.state, 'done')

    @mute_logger('odoo.addons.myndaris_product_catalog.models.product_catalog')
    def test_messages_in_the_language_of_the_user(self):
        """The catalog is for a customer, but the notices and the errors are for the user."""
        self.env['res.lang']._activate_lang('es_ES')
        self.user.lang = 'es_ES'
        catalog = self._create_catalog(lang='en_US').with_user(self.user).with_context(lang='es_ES')
        self.assertEqual(self._run_cron_without_engine(catalog), [('success', "Tu catálogo está listo")])

        def fail(catalog, pdf):
            raise ValueError

        self.assertEqual(self._run_cron_without_engine(catalog, _finish=fail), [('danger', "No se ha podido generar el catálogo")])
        self.assertIn("Un error inesperado", catalog.error_message)
        catalog.category_ids = False
        for user_lang, catalog_lang, message in (('es_ES', 'en_US', "No hay productos"), ('en_US', 'es_ES', "There are no products")):
            self.user.lang = user_lang
            catalog.lang = catalog_lang
            with patch.object(type(catalog), '_check_pdf_engine', lambda self: None), self.assertRaises(UserError) as error:
                catalog.with_context(lang=user_lang).action_generate()
            self.assertIn(message, str(error.exception))

    # Buttons

    def test_create_from_products(self):
        variants = self._create_sizes(self.rose, {"S": 0, "M": 2, "L": 5})
        action = self.env['myndaris.product.catalog'].action_create_from_products(self.cactus + self.rose)
        catalog = self.env['myndaris.product.catalog'].browse(action['res_id'])
        self.assertEqual(self._printed_names(catalog), ["Cactus", "Rose bush"])
        action = self.env['myndaris.product.catalog'].action_create_from_products(variants[:2] + self.cactus.product_variant_id)
        catalog = self.env['myndaris.product.catalog'].browse(action['res_id'])
        self.assertEqual(catalog.line_ids.product_id, variants[:2])
        self.assertEqual(catalog.product_count, 3)
        self.rose.sale_ok = False
        with self.assertRaises(UserError):
            self.env['myndaris.product.catalog'].action_create_from_products(self.rose)

    def test_new_catalog_for_a_customer(self):
        self.env['res.lang']._activate_lang('fr_FR')
        customer = self.env['res.partner'].create({'name': "The Flower Shop", 'lang': 'fr_FR'})
        action = self.env['myndaris.product.catalog'].with_user(self.user).action_new_for_partner(customer)
        with Form(self.env['myndaris.product.catalog'].with_user(self.user).with_context(**action['context'])) as form:
            form.layout = 'price_list'
        self.assertEqual(form.record.partner_id, customer)
        self.assertEqual(form.record.lang, 'fr_FR')
        self.assertEqual(form.record.name, "Catalog for The Flower Shop")

    def test_send_by_email(self):
        customer = self.env['res.partner'].create({'name': "The Flower Shop", 'email': "flowers@example.com"})
        catalog = self._create_catalog(partner_id=customer.id)
        with self.assertRaises(UserError):
            catalog.action_send_email()
        catalog.write({'pdf_file': base64.b64encode(b'%PDF-1.4'), 'pdf_size': 8, 'state': 'done'})
        catalog.action_create_link()
        action = catalog.with_user(self.user).action_send_email()
        composer = self.env['mail.compose.message'].with_user(self.user).with_context(**action['context']).create({})
        self.assertIn(catalog.public_url, composer.body)
        self.assertEqual(composer.partner_ids, customer)
        composer.action_send_mail()
        message = catalog.message_ids[0]
        self.assertEqual(message.attachment_ids.name, "Spring.pdf")
        self.assertEqual(message.partner_ids, customer)
        # A PDF that the mail servers would refuse is sent as a link
        catalog.pdf_size = product_catalog.MAX_EMAIL_SIZE + 1
        self.assertNotIn('default_attachment_ids', catalog.action_send_email()['context'])
        catalog.action_withdraw_link()
        with self.assertRaises(UserError):
            catalog.action_send_email()

    def test_copy(self):
        catalog = self._create_catalog(pdf_size=8, state='done')
        catalog.action_create_link()
        duplicate = catalog.copy()
        self.assertEqual(duplicate.name, "Spring (copy)")
        self.assertEqual(duplicate.state, 'draft')
        self.assertFalse(duplicate.public_url)
        self.assertFalse(duplicate.pdf_size)

    def test_colors(self):
        with self.assertRaises(ValidationError):
            self._create_catalog(color_primary='red; background: url(x)')

    # Access

    def test_access(self):
        catalog = self._create_catalog()
        self.assertEqual(catalog.with_user(self.user).name, "Spring")
        employee = new_test_user(self.env, login='catalog_employee', groups='base.group_user', company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
        with self.assertRaises(AccessError):
            catalog.with_user(employee).read(['name'])
        other_company = self.env['res.company'].create({'name': "Other shop"})
        other_user = new_test_user(self.env, login='catalog_other', groups='sales_team.group_sale_salesman', company_id=other_company.id, company_ids=[Command.set(other_company.ids)])
        with self.assertRaises(AccessError):
            catalog.with_user(other_user).with_context(allowed_company_ids=other_company.ids).read(['name'])

    def test_products_of_other_companies(self):
        other_company = self.env['res.company'].create({'name': "Other shop"})
        self.env['product.template'].create({**self._product_values("Foreign", 5, self.indoor), 'company_id': other_company.id})
        self.assertNotIn("Foreign", self._printed_names(self._create_catalog()))

    def test_validity(self):
        with freeze_time('2027-03-01'):
            catalog = self._create_catalog(valid_until='2027-06-30')
            self.assertEqual(' '.join(self._render(catalog)[0]).count("06/30/2027"), 3)  # the cover, the products and the back cover
            template = self.env.ref('myndaris_product_catalog.mail_template_catalog')
            self.assertIn("The prices are valid until", template._render_field('body_html', catalog.ids)[catalog.id])
            # A catalog without prices has no date for them
            catalog.price_mode = 'none'
            self.assertNotIn("Valid until", ' '.join(self._render(catalog)[0]))
            self.assertNotIn("The prices are valid until", template._render_field('body_html', catalog.ids)[catalog.id])
