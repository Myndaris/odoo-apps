from . import controllers
from . import models
from . import wizard


def post_init_hook(env):
    """Prepare the general reply in every website and list the forms that already exist."""
    websites = env['website'].search([])
    websites.form_inbox_reply_id = env.ref('myndaris_form_inbox.reply_general')
    env['myndaris.form.inbox.form']._find_forms(websites)
