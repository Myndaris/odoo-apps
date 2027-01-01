import logging
import time
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Time of the last warning about the limit, by database and website: one per hour is enough.
_limit_warnings = {}

# Orders that visitors and blocks can choose. The first one is the order that the company gives in Odoo.
ORDERS = {
    'chosen': 'sequence, date desc, id desc',
    'newest': 'date desc, id desc',
    'highest': 'rating desc, date desc, id desc',
    'lowest': 'rating, date desc, id desc',
}


class Website(models.Model):
    _inherit = 'website'

    myndaris_testimonial_open_form = fields.Boolean(
        string="Open Testimonial Form",
        help="Any visitor can write a testimonial. They are always reviewed before they are published, and they are not "
             "shown as verified customers.")
    myndaris_testimonial_hour_limit = fields.Integer(
        string="Open Form Testimonials per Hour", default=20,
        help="When the website has received so many in the last hour, the form asks the visitors to try again later.")
    myndaris_testimonial_user_id = fields.Many2one(
        'res.users', string="Who Reviews the Testimonials",
        domain=lambda self: [('all_group_ids', 'in', self.env.ref('myndaris_testimonials.group_testimonial_manager').id)],
        ondelete='set null',
        help="This person receives an activity for each new testimonial. Without it, the one who asked for it does or, if "
             "they cannot review it, somebody who can.")
    myndaris_testimonial_question = fields.Char(
        string="Question of the Testimonial Form", translate=True,
        help="Helps people to write something useful. Without it, the form uses a general question.")
    myndaris_testimonial_message = fields.Text(
        string="Message to Ask for Testimonials", translate=True,
        help="The first text of the email. You can change it each time.")
    myndaris_testimonial_reminder_days = fields.Integer(
        string="Days Until the Testimonial Reminder", default=7,
        help="If there is no answer, one reminder is sent after these days, and never another one. 0 for no reminder.")
    myndaris_testimonial_policy_note = fields.Text(
        string="More About the Testimonials", translate=True,
        help="Shown after the text that explains how the testimonials are checked. If you give something in exchange, "
             "such as a discount or a draw, say it here.")
    myndaris_testimonial_privacy_url = fields.Char(
        string="Privacy Policy for the Testimonials", help="The forms link to this page.")
    myndaris_testimonial_retention_months = fields.Integer(
        string="Months to Keep Unpublished Testimonials", default=12,
        help="After these months, the requests without answer and the testimonials that are not published are deleted. Of "
             "the hidden ones, only an anonymous record is kept to count them. 0 to keep everything.")
    myndaris_testimonial_credit = fields.Boolean(
        string="Show a small 'Powered by Myndaris' link under the testimonials")

    @api.constrains('myndaris_testimonial_privacy_url')
    def _check_myndaris_testimonial_privacy_url(self):
        for website in self:
            url = website.myndaris_testimonial_privacy_url
            if url and not url.startswith(('https://', 'http://')) and (url[0] != '/' or url[1:2] in ('/', '\\')):
                raise ValidationError(_(
                    "Write the address of the privacy policy like this: /privacy or https://www.example.com/privacy"))

    @api.constrains('myndaris_testimonial_hour_limit', 'myndaris_testimonial_reminder_days',
                    'myndaris_testimonial_retention_months')
    def _check_myndaris_testimonial_numbers(self):
        for website in self:
            if (website.myndaris_testimonial_hour_limit < 1 or website.myndaris_testimonial_reminder_days < 0
                    or website.myndaris_testimonial_retention_months < 0):
                raise ValidationError(_(
                    "The testimonials per hour start at 1, and the days and the months cannot be negative."))

    def _get_myndaris_testimonial_question(self):
        self.ensure_one()
        return self.myndaris_testimonial_question or _("What did you need, and how did we help you?")

    def _get_myndaris_testimonial_message(self):
        self.ensure_one()
        return self.myndaris_testimonial_message or _(
            "Thank you for trusting us. Would you tell us in a few words how it went?\n\n"
            "Your opinion helps us to improve, and it helps other people who are thinking about working with us.")

    def _get_myndaris_testimonials(self, tag_ids=(), rating=None, order='chosen', limit=None, offset=0):
        """ Return the published testimonials of this website, sudoed. """
        self.ensure_one()
        domain = self._get_myndaris_testimonials_domain(tag_ids, rating)
        # sudo: visitors have no access to the testimonials. Only _get_public_values() is shown.
        return self.env['myndaris.testimonial'].sudo().search(
            domain, order=ORDERS.get(order, ORDERS['chosen']), limit=limit, offset=offset)

    def _get_myndaris_testimonials_domain(self, tag_ids=(), rating=None):
        self.ensure_one()
        domain = [
            ('company_id', '=', self.company_id.id), ('website_id', 'in', (False, self.id)), ('state', '=', 'published')]
        if tag_ids:
            domain.append(('tag_ids', 'in', list(tag_ids)))
        if rating:
            domain.append(('rating', '=', rating))
        return domain

    def _get_myndaris_testimonial_stats(self):
        """ Return the numbers of all the testimonials of the website, without filters. The average counts all the
        published ones that have stars. """
        self.ensure_one()
        domain = [('company_id', '=', self.company_id.id), ('website_id', 'in', (False, self.id))]
        Testimonial = self.env['myndaris.testimonial'].sudo()
        ratings = {str(stars): 0 for stars in range(6)}
        ratings.update(Testimonial._read_group([*domain, ('state', '=', 'published')], ['rating'], ['__count']))
        ratings = {int(stars): count for stars, count in ratings.items()}
        published = sum(ratings.values())
        rated = published - ratings[0]
        points = sum(stars * count for stars, count in ratings.items())
        return {
            'published': published,
            'rated': rated,
            # Rounded down: 4.96 is not shown as 5.
            'average': points * 10 // rated / 10 if rated else 0,
            'bars': [(stars, ratings[stars], 100 * ratings[stars] // rated if rated else 0) for stars in range(5, 0, -1)],
            'hidden': Testimonial.search_count(
                [*domain, ('state', '=', 'hidden'), ('hidden_reason', '!=', 'private')]),
            'withdrawn': Testimonial.search_count([*domain, ('withdrawn_by', '=', 'company')]),
            'waiting': Testimonial.search_count([*domain, ('state', '=', 'new'), ('can_publish', '=', True)]),
            # A request without proof is not the same as one to a customer.
            'origins': {'verified' if is_verified else origin for origin, is_verified in Testimonial._read_group(
                [*domain, ('state', '=', 'published')], ['origin', 'is_verified'])},
        }

    def _is_myndaris_testimonial_limit_reached(self):
        """ A last barrier for the open form, in case somebody fills it in from many connections. """
        self.ensure_one()
        # sudo: visitors cannot read the testimonials.
        count = self.env['myndaris.testimonial'].sudo().search_count([
            ('website_id', '=', self.id), ('origin', '=', 'form'),
            ('create_date', '>', fields.Datetime.now() - timedelta(hours=1))])
        if count < self.myndaris_testimonial_hour_limit:
            return False
        key, now = (self.env.cr.dbname, self.id), time.monotonic()
        if key not in _limit_warnings or _limit_warnings[key] <= now - 3600:
            _limit_warnings[key] = now
            _logger.warning(
                "Testimonials: website %s has received %s in the last hour, so its open form asks the visitors to try "
                "again later. The limit is in the settings of the website.", self.id, count)
        return True
