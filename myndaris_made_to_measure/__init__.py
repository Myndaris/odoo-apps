from . import controllers
from . import models
from odoo.tools import sql


def pre_init_hook(env):
    """Create the columns of the order lines beforehand, so that Odoo does not calculate them, always empty, in every
    line of the old orders."""
    for column, column_type in (
        ('mtm_width', 'float8'), ('mtm_height', 'float8'), ('mtm_uom', 'varchar'), ('mtm_reference', 'varchar'),
    ):
        if not sql.column_exists(env.cr, 'sale_order_line', column):
            sql.create_column(env.cr, 'sale_order_line', column, column_type)
    if not sql.table_exists(env.cr, 'myndaris_mtm_extra_sale_order_line_rel'):
        env.cr.execute("""
            CREATE TABLE myndaris_mtm_extra_sale_order_line_rel (
                line_id INTEGER NOT NULL, extra_id INTEGER NOT NULL, PRIMARY KEY (line_id, extra_id)
            );
            CREATE INDEX ON myndaris_mtm_extra_sale_order_line_rel (extra_id, line_id);
        """)
