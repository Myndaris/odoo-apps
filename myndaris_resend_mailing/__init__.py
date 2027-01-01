from . import models
from . import wizard


def uninstall_hook(env):
    """A resend knows its recipients through this module. Without it, the mailing would go to the whole list again, so
    the ones that are still waiting become drafts with a fixed list of recipients."""
    env['mailing.mailing'].with_context(active_test=False).search([
        ('myndaris_resend_mode', '!=', False),
        ('state', '!=', 'done'),
    ])._myndaris_resend_fix_recipients()
    env['ir.config_parameter'].search([('key', '=like', 'myndaris\\_resend\\_mailing.%')]).unlink()
