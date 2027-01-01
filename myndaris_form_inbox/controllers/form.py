import json
import logging

from odoo.http import request

from odoo.addons.website.controllers.form import WebsiteForm

_logger = logging.getLogger(__name__)


class FormInboxWebsiteForm(WebsiteForm):

    def _handle_website_form(self, model_name, **kwargs):
        response = super()._handle_website_form(model_name, **kwargs)
        record_id = self._get_form_inbox_record_id(response)
        if record_id:
            # The form has already done its job: a problem with the copy must not show an error to
            # the visitor, who would send the message again.
            try:
                with request.env.cr.savepoint():
                    # sudo: visitors cannot read or create the messages of the inbox.
                    request.env['myndaris.form.inbox.message'].sudo()._store_submission(
                        request.env.website,
                        model_name,
                        record_id,
                        kwargs,
                        page_url=request.httprequest.referrer or '',
                        host=request.httprequest.host,
                        address=request.httprequest.remote_addr or '',
                        tz=request.cookies.get('tz') or '',
                    )
            except Exception:
                _logger.exception("A website form was sent, but its copy could not be saved in the inbox")
        return response

    def _get_form_inbox_record_id(self, response):
        """Return the id of the record that the form has created, if it was accepted."""
        try:
            content = json.loads(response)
        except (TypeError, ValueError):
            return False
        return content.get('id') if isinstance(content, dict) else False
