import re
from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Rules of this server: https://operations.osmfoundation.org/policies/tiles/
# They ask for a visible credit, for the address of the website (referrer), for an address that can be
# changed without a new version of the module, and forbid to download more than what the visitor looks at.
OSM_TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
OSM_CREDIT = ["© OpenStreetMap contributors", 'https://www.openstreetmap.org/copyright']
OSM_PRIVACY_URL = 'https://osmfoundation.org/wiki/Privacy_Policy'


def get_host(url):
    """ Return the server of a web address, or an empty text if the address is not valid. """
    try:
        return urlsplit(url).hostname or ''
    except ValueError:
        return ''


class Website(models.Model):
    _inherit = 'website'

    myndaris_stores_map = fields.Selection([
        ('ask', "Ask the visitor before loading it"),
        ('auto', "Load it at once"),
        ('off', "No map, only the list"),
    ], string="Map of the Stores", required=True, default='ask')
    myndaris_stores_tile_url = fields.Char(string="Address of the Map Images")
    myndaris_stores_tile_credit = fields.Char(string="Credit of the Map Service")
    myndaris_stores_tile_credit_url = fields.Char(string="Web Page of the Map Service")
    myndaris_stores_tile_privacy_url = fields.Char(string="Privacy Policy of the Map Service")
    myndaris_stores_directions = fields.Selection([
        ('osm', "OpenStreetMap"),
        ('google', "Google Maps"),
    ], string="Directions Open In", required=True, default='osm')
    myndaris_stores_unit = fields.Selection([
        ('kilometer', "Kilometres"),
        ('mile', "Miles"),
    ], string="Distances In", required=True, default='kilometer')
    myndaris_stores_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the stores")

    @api.constrains('myndaris_stores_tile_url')
    def _check_myndaris_stores_tile_url(self):
        for website in self:
            url = website.myndaris_stores_tile_url
            if not url:
                continue
            markers = set(re.findall(r'\{(.*?)\}', url))
            # Some services write their subdomains as [abc]. Here it is {s}: brackets are not valid in a server.
            if not re.fullmatch(r'(https://[^\s"\'<>\\/\[\]]+/|/(?!/))[^\s"\'<>\\]+', url) \
                    or not (url.startswith('/') or get_host(url.replace('{s}.', ''))) \
                    or not {'z', 'x', 'y'} <= markers <= {'z', 'x', 'y', 's', 'r'}:
                raise ValidationError(_(
                    "The address of the map images must start with https:// and contain {z}, {x} and {y}, "
                    "for example %s. If the service has several subdomains, write {s} in their place.", OSM_TILE_URL))

    @api.constrains('myndaris_stores_tile_credit_url', 'myndaris_stores_tile_privacy_url')
    def _check_myndaris_stores_links(self):
        for website in self:
            for url in (website.myndaris_stores_tile_credit_url, website.myndaris_stores_tile_privacy_url):
                if url and not re.fullmatch(r'https?://[^\s"\'<>\\]+', url):
                    raise ValidationError(_("The web pages of the map service must start with https://."))

    def _get_myndaris_stores_map(self):
        """ Return the map service of the website: where its images come from and who has to be credited. """
        self.ensure_one()
        tile_url = self.myndaris_stores_tile_url or OSM_TILE_URL
        host = get_host(tile_url.replace('{s}.', ''))
        privacy_url = self.myndaris_stores_tile_privacy_url
        if not privacy_url and host == get_host(OSM_TILE_URL):
            privacy_url = OSM_PRIVACY_URL
        credits_ = [OSM_CREDIT]
        if self.myndaris_stores_tile_credit:
            credits_.insert(0, [self.myndaris_stores_tile_credit, self.myndaris_stores_tile_credit_url or ''])
        mode = self.myndaris_stores_map
        if mode == 'ask' and tile_url.startswith('/'):
            # The images are in this same website: there is no external service to ask about.
            mode = 'auto'
        return {
            'mode': mode,
            'tile_url': tile_url,
            'host': host,
            'privacy_url': privacy_url or '',
            'credits': credits_,
        }
