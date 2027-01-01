import io

from lxml import html
from PIL import Image

from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import BinaryBytes

from ..tools.catalog_renderer import CatalogRenderer


class CatalogCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context={**cls.env.context, 'lang': 'en_US', 'tz': 'UTC', 'mail_create_nolog': True})
        cls.company = cls.env['res.company'].create({
            'name': "Green Corner",
            'currency_id': cls.env.ref('base.EUR').id,
            'country_id': cls.env.ref('base.es').id,
            'street': "Calle del Jazmín 12",
            'email': "shop@example.com",
        })
        cls.env.ref('base.EUR').active = True
        cls.env.user.write({'company_ids': [Command.link(cls.company.id)], 'company_id': cls.company.id})
        cls.env = cls.env(context={**cls.env.context, 'allowed_company_ids': cls.company.ids})
        cls.user = new_test_user(
            cls.env, login='catalog_seller', groups='sales_team.group_sale_salesman', company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)])
        cls.parent_category = cls.env['product.category'].create({'name': "Catalog plants"})
        cls.outdoor, cls.indoor = cls.env['product.category'].create([
            {'name': "Outdoor", 'parent_id': cls.parent_category.id},
            {'name': "Indoor", 'parent_id': cls.parent_category.id},
        ])
        cls.rose, cls.cactus, cls.fern = cls.env['product.template'].create([
            cls._product_values("Rose bush", 12.5, cls.outdoor, default_code='C-3', description_sale="Flowers from May to October."),
            cls._product_values("Cactus", 8, cls.indoor, default_code='A-1', image_1920=cls._image()),
            cls._product_values("Élan fern", 20, cls.indoor, default_code='B-2'),
        ])

    @classmethod
    def _product_values(cls, name, price, category, **values):
        return {'name': name, 'list_price': price, 'categ_id': category.id, 'taxes_id': False, 'company_id': cls.company.id, **values}

    @staticmethod
    def _image(color='#2E7D32'):
        stream = io.BytesIO()
        Image.new('RGB', (600, 400), color).save(stream, 'PNG')
        return BinaryBytes(stream.getvalue())

    @classmethod
    def _create_catalog(cls, **values):
        return cls.env['myndaris.product.catalog'].create({
            'name': "Spring",
            'source': 'category',
            'category_ids': [Command.set(cls.parent_category.ids)],
            'tax_mode': 'excluded',
            'lang': 'en_US',
            'layout': 'grid_3',
            **values,
        })

    @classmethod
    def _create_sizes(cls, template, sizes, **extra):
        """Adds variants to a product: ``{name: extra price}``"""
        attribute = cls.env['product.attribute'].create({
            'name': "Pot size",
            'value_ids': [Command.create({'name': name, 'sequence': sequence}) for sequence, name in enumerate(sizes)],
            **extra,
        })
        line = cls.env['product.template.attribute.line'].create({
            'product_tmpl_id': template.id,
            'attribute_id': attribute.id,
            'value_ids': [Command.set(attribute.value_ids.ids)],
        })
        for value in line.product_template_value_ids:
            value.price_extra = sizes[value.name]
        return template.product_variant_ids

    @classmethod
    def _render(cls, catalog):
        """Text of each page of the catalog, and the whole HTML."""
        catalog = catalog._for_printing()
        document = CatalogRenderer(catalog).render(catalog._plan_pages()[0])
        pages = html.fromstring(document).find_class('page')
        return [' '.join(' '.join(page.itertext()).split()) for page in pages], document

    def _printed_names(self, catalog):
        return [template.name for template, _variant in catalog._get_products()]
