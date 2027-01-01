from . import controllers
from . import models
from . import wizard


def uninstall_hook(env):
    """ Delete the menu of the glossary, with the copies that Odoo makes for each website.

    If the company has its own page at /glossary, the menu of that page stays. Odoo deletes every menu with the address
    of a deleted one, so the address of ours changes first.
    """
    menus = env['website.menu'].search([('url', '=', '/glossary'), ('page_id', '=', False)])
    menu = env.ref('myndaris_glossary.website_menu_glossary', raise_if_not_found=False)
    if menu:
        menus |= menu
    menus.write({'page_id': False, 'url': '/glossary-uninstalled'})
    menus.unlink()
