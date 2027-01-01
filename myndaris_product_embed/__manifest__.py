{
    'name': "Embed Product Cards",
    'summary': "Show your shop products on blogs, partner and press websites with an embed code: live price, stock and link",
    'description': """
Product cards for other websites. Choose a product, a group of products or a category of the shop, pick a layout
and colors, and copy the code: an iframe that always shows the current photo, name, price and availability, with
a button to the product page. It counts the visits of each partner per day, only as totals and without cookies.
""",
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/product_embed_security.xml',
        'views/product_embed_stat_views.xml',
        'views/product_embed_views.xml',
        'views/product_template_views.xml',
        'views/product_public_category_views.xml',
        'views/product_embed_templates.xml',
    ],
    'assets': {
        'myndaris_product_embed.assets_card': [
            'myndaris_product_embed/static/src/card/card.css',
            'myndaris_product_embed/static/src/card/card.js',
        ],
        'web.assets_backend': [
            'myndaris_product_embed/static/src/preview/product_embed_preview.js',
            'myndaris_product_embed/static/src/preview/product_embed_preview.xml',
            'myndaris_product_embed/static/src/preview/product_embed_preview.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
