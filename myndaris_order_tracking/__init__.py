from . import controllers, models, wizard


def uninstall_hook(env):
    """The page disappears with the module: remove its links from the menus of the websites."""
    env['website.menu'].search([('url', '=', '/track-order')]).unlink()
