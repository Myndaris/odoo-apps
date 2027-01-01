from . import models
from . import report

from odoo.tools.sql import drop_index


def uninstall_hook(env):
    """A later mailing knows its recipients through this module. Without it, the mailing would go to the whole list
    again, so the ones that are still waiting become drafts with a fixed list of recipients."""
    env['mailing.mailing'].with_context(active_test=False).search([
        ('myndaris_rest_followup', '=', True),
        ('state', '!=', 'done'),
    ])._myndaris_rest_fix_recipients()
    traces = env['mailing.trace']
    for name in traces._myndaris_rest_indexes():
        drop_index(env.cr, name, traces._table)
