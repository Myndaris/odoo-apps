{
    'name': "Backorder Rescue",
    'summary': "Clicked No Backorder by mistake? Recover the missing quantities of a receipt or delivery in a new transfer",
    'description': """
Undo for the "No Backorder" button. Shows what was ordered, done and cancelled in a validated transfer and
creates a new one for the rest, linked to the original transfer and to its sales or purchase order.
It can also hide that button, or ask for a reason, in each operation type.
""",
    'version': '18.0.1.0.0',
    'category': 'Inventory/Inventory',
    'author': "Myndaris",
    'website': 'https://myndaris.com',
    'license': 'LGPL-3',
    'depends': ['stock'],
    'data': [
        'security/ir.model.access.csv',
        'security/backorder_rescue_security.xml',
        'wizard/backorder_rescue_views.xml',
        'wizard/stock_backorder_confirmation_views.xml',
        'views/stock_picking_type_views.xml',
        'views/stock_picking_views.xml',
    ],
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.jpg',
    ],
    'installable': True,
    'application': False,
}
