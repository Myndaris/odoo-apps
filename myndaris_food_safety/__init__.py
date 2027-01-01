from . import controllers
from . import models
from . import wizard


def uninstall_hook(env):
    """The records protect the plan that they belong to: remove them first, so that nothing is left behind."""
    for model in ('correction', 'incident', 'reading', 'cleaning', 'reception'):
        env[f'myndaris.food.{model}'].search([]).unlink()
    env['mail.activity'].with_context(active_test=False).search([('res_model', '=', 'myndaris.food.site')]).unlink()
