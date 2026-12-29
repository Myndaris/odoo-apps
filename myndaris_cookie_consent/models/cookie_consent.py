import logging
from datetime import timedelta

from odoo import api, fields, models

from ..tools import RateLimiter

_logger = logging.getLogger(__name__)

# Anyone can call the public address that saves the choices. The low limit is for each internet address, so
# that nobody can use up the records of the others. The one of the website only protects the disk.
MAX_PER_CLIENT = 60
MAX_PER_MINUTE = 1200
client_limiter = RateLimiter(MAX_PER_CLIENT)
warning_limiter = RateLimiter(1)
GC_LIMIT = 100_000


class CookieConsent(models.Model):
    _name = 'myndaris.cookie.consent'
    _description = "Cookie Consent Record"
    _order = 'date desc, id desc'
    _rec_name = 'consent_ref'
    # The user that creates the record is the visitor: it must not be saved.
    _log_access = False

    date = fields.Datetime(required=True, readonly=True, index=True, default=fields.Datetime.now)
    website_id = fields.Many2one('website', required=True, readonly=True, ondelete='cascade', index=True)
    consent_ref = fields.Char(
        string="Consent ID", required=True, readonly=True, index=True,
        help="Random number kept in the cookie of the visitor, who can see it in the cookie settings of the website.")
    action = fields.Selection(
        [('accept', "Accept all"), ('reject', "Reject all"), ('custom', "Choice by category")],
        required=True, readonly=True)
    preferences = fields.Boolean(readonly=True)
    statistics = fields.Boolean(readonly=True)
    marketing = fields.Boolean(readonly=True)
    version = fields.Integer(
        string="Banner Version", readonly=True, aggregator=None,
        help="It grows each time the visitors have to be asked again.")
    lang = fields.Char(string="Language", readonly=True)

    @api.model
    def _record_choice(self, website, consent_ref, action, categories, version, lang, client=None):
        """ Save an anonymous proof of the choice: without address, browser, user or page.

        :param client: network of the visitor, only used to limit the records of each one
        """
        if self._is_over_limit(website, client):
            if warning_limiter.allow('%s %s' % (self.env.cr.dbname, website.id)):
                _logger.warning(
                    "Too many cookie consents in a minute on website %s: some of them are not recorded", website.id)
            return self.browse()
        return self.create({
            'website_id': website.id,
            'consent_ref': consent_ref,
            'action': action,
            'preferences': 'preferences' in categories,
            'statistics': 'statistics' in categories,
            'marketing': 'marketing' in categories,
            'version': version,
            'lang': lang,
        })

    @api.model
    def _is_over_limit(self, website, client):
        if client and not client_limiter.allow('%s %s %s' % (self.env.cr.dbname, website.id, client)):
            return True
        since = fields.Datetime.now() - timedelta(minutes=1)
        domain = [('website_id', '=', website.id), ('date', '>', since)]
        return self.search_count(domain, limit=MAX_PER_MINUTE) >= MAX_PER_MINUTE

    @api.autovacuum
    def _gc_old_consents(self):
        """ Return the number of deleted records, and whether Odoo has to call this again to go on. """
        deleted, has_more = 0, False
        for website in self.env['website'].sudo().search([]):
            limit_date = fields.Datetime.now() - timedelta(days=website.cookie_consent_log_days)
            consents = self.sudo().search(
                [('website_id', '=', website.id), ('date', '<', limit_date)], limit=GC_LIMIT)
            consents.unlink()
            deleted += len(consents)
            has_more = has_more or len(consents) == GC_LIMIT
        return deleted, has_more
