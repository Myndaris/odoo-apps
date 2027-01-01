from odoo.fields import Command


class MadeToMeasureMixin:
    """One product of each kind, without depending on the sample data."""

    @classmethod
    def _create_mtm_product(cls, name, **values):
        return cls.env['product.template'].create({
            'name': name, 'type': 'consu', 'mtm_enabled': True, 'taxes_id': [Command.clear()], **values,
        })

    @classmethod
    def _create_mtm_products(cls):
        cls.control, = cls.env['myndaris.mtm.choice'].create([{'name': "Control"}])
        cls.blind = cls._create_mtm_product(
            "Roller Blind",
            mtm_pricing='table',
            mtm_uom='cm',
            mtm_min_width=40,
            mtm_table={'widths': [100, 150, 200], 'heights': [100, 200], 'prices': [[80, 100, 120], [110, 140, None]]},
            mtm_extra_ids=[
                Command.create({'name': "Left", 'choice_id': cls.control.id, 'sequence': 1}),
                Command.create({'name': "Motor", 'choice_id': cls.control.id, 'amount': 120, 'sequence': 2}),
                Command.create({'name': "Side guides", 'kind': 'height', 'amount': 10, 'sequence': 3}),
                Command.create({'name': "Blackout fabric", 'kind': 'percent', 'amount': 10, 'sequence': 4}),
            ],
        )
        cls.left, cls.motor, cls.guides, cls.blackout = cls.blind.mtm_extra_ids
        cls.glass = cls._create_mtm_product(
            "Tempered Glass",
            mtm_pricing='area',
            mtm_uom='mm',
            mtm_rate=50,
            mtm_min_billable=0.3,
            mtm_billing_step=60,
            mtm_min_width=100,
            mtm_max_width=2400,
            mtm_min_height=100,
            mtm_max_height=1500,
        )
        cls.rail = cls._create_mtm_product(
            "Curtain Rail",
            mtm_pricing='length',
            mtm_uom='m',
            mtm_rate=12,
            mtm_min_billable=1,
            mtm_min_width=0.5,
            mtm_max_width=6,
        )
