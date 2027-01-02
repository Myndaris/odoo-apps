from odoo.tests import TransactionCase


class BackorderRescueCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.suppliers = cls.env.ref('stock.stock_location_suppliers')
        cls.customers = cls.env.ref('stock.stock_location_customers')
        cls.partner = cls.env['res.partner'].create({'name': "Northern Timber"})
        cls.desk, cls.lamp = cls.env['product.product'].create([
            {'name': "Desk", 'is_storable': True},
            {'name': "Lamp", 'is_storable': True},
        ])
        cls.units = cls.env.ref('uom.product_uom_unit')
        cls.dozen = cls.env.ref('uom.product_uom_dozen')
        cls.user = cls.env['res.users'].create({
            'name': "Warehouse Worker",
            'login': "backorder_rescue_worker",
            'groups_id': [(6, 0, [cls.env.ref('stock.group_stock_user').id])],
        })

    @classmethod
    def _transfer(cls, kind, products, origin="Test"):
        """Confirmed receipt or delivery. products: list of (product, quantity) or (product, quantity, unit)."""
        receipt = kind == 'receipt'
        picking_type = cls.warehouse.in_type_id if receipt else cls.warehouse.out_type_id
        source, destination = (cls.suppliers, cls.stock) if receipt else (cls.stock, cls.customers)
        picking = cls.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'partner_id': cls.partner.id,
            'location_id': source.id,
            'location_dest_id': destination.id,
            'origin': origin,
            'move_ids': [
                (0, 0, {
                    'name': line[0].name,
                    'product_id': line[0].id,
                    'product_uom_qty': line[1],
                    'product_uom': (line[2] if len(line) > 2 else line[0].uom_id).id,
                    'location_id': source.id,
                    'location_dest_id': destination.id,
                })
                for line in products
            ],
        })
        picking.action_confirm()
        return picking

    @classmethod
    def _put_in_stock(cls, product, quantity, location=None, lot=None):
        cls.env['stock.quant']._update_available_quantity(product, location or cls.stock, quantity, lot_id=lot)

    @classmethod
    def _confirmation(cls, picking, quantities):
        """Press Validate with those quantities. Returns the window that offers the backorder."""
        picking.action_assign()
        for move, quantity in zip(picking.move_ids.sorted('id'), quantities):
            move.quantity = quantity
            move.picked = bool(quantity)
        action = picking.button_validate()
        cls.env.flush_all()
        assert action is not True and action['res_model'] == 'stock.backorder.confirmation', action
        return cls.env['stock.backorder.confirmation'].with_context(**action['context']).create({})

    @classmethod
    def _cut(cls, picking, quantities):
        """Validate those quantities and press "No Backorder"."""
        cls._confirmation(picking, quantities).process_cancel_backorder()
        assert picking.state == 'done'
        return picking

    @classmethod
    def _rescue(cls, picking):
        return cls.env['myndaris.backorder.rescue'].browse(picking.action_backorder_rescue()['res_id'])

    @classmethod
    def _recover(cls, picking, quantities=None):
        """Recover everything, or those quantities. Returns the new transfer."""
        rescue = cls._rescue(picking)
        for line, quantity in zip(rescue.line_ids, quantities or []):
            line.quantity = quantity
        return cls.env['stock.picking'].browse(rescue.action_recover()['res_id'])

    @classmethod
    def _finish(cls, picking):
        """Validate everything."""
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.move_ids.picked = True
        picking.button_validate()
        assert picking.state == 'done', picking.state
