import logging
import time
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Time of the last warning about the limit, by database and website: one per hour is enough.
_limit_warnings = {}


class Website(models.Model):
    _inherit = 'website'

    myndaris_petition_privacy_url = fields.Char(
        string="Privacy Policy Page", help="Address of your privacy policy. The forms of the petitions link to it.")
    myndaris_petition_hour_limit = fields.Integer(
        string="Unconfirmed Signatures per Hour", default=500,
        help="When so many signatures of the last hour are still waiting for confirmation, the forms ask the visitors "
             "to try again later. The confirmed ones do not use up the limit.")
    myndaris_petition_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the petitions")

    @api.constrains('myndaris_petition_privacy_url')
    def _check_myndaris_petition_privacy_url(self):
        for website in self:
            url = website.myndaris_petition_privacy_url
            if url and not url.startswith(('https://', 'http://')) and (url[0] != '/' or url[1:2] in ('/', '\\')):
                raise ValidationError(_(
                    "Write the address of the privacy policy like this: /privacy or https://www.example.com/privacy"))

    @api.constrains('myndaris_petition_hour_limit')
    def _check_myndaris_petition_hour_limit(self):
        if any(website.myndaris_petition_hour_limit < 1 for website in self):
            raise ValidationError(_("The petitions need to accept at least one signature per hour."))

    def _get_myndaris_petitions_domain(self):
        """ Return the domain of the petitions that the visitors of this website can see. """
        self.ensure_one()
        return [('active', '=', True), ('is_published', '=', True), ('website_id', 'in', (False, self.id))]

    def _is_myndaris_petition_limit_reached(self):
        """ A last barrier for the emails, in case somebody fills in the forms from many connections.

        The confirmed signatures do not count: a petition that works well does not close its own form.
        """
        self.ensure_one()
        # sudo: visitors cannot read the signatures.
        count = self.env['myndaris.petition.signature'].sudo().search_count([
            ('website_id', '=', self.id), ('state', '=', 'pending'),
            ('create_date', '>', fields.Datetime.now() - timedelta(hours=1))])
        if count < self.myndaris_petition_hour_limit:
            return False
        key, now = (self.env.cr.dbname, self.id), time.monotonic()
        if key not in _limit_warnings or _limit_warnings[key] <= now - 3600:
            _limit_warnings[key] = now
            _logger.warning(
                "Petitions: website %s has %s signatures of the last hour without confirmation, so its forms ask the "
                "visitors to try again later. The limit is in the settings of the website.", self.id, count)
        return True
