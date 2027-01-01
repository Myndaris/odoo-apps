from . import controllers
from . import models
from . import report
from . import wizard


def uninstall_hook(env):
    """The page of the join form disappears with the module: remove its links from the website menus."""
    env['website.menu'].search([('url', '=', '/club-membership')]).unlink()
