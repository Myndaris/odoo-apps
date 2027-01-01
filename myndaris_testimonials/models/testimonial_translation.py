from odoo import api, fields, models


class TestimonialTranslation(models.Model):
    """ The translation of a testimonial, which the website always shows with a note and next to the original. """
    _name = 'myndaris.testimonial.translation'
    _description = "Testimonial Translation"
    _rec_name = 'lang'

    testimonial_id = fields.Many2one('myndaris.testimonial', required=True, index=True, ondelete='cascade')
    lang = fields.Selection(selection='_get_languages', string="Language", required=True)
    text = fields.Text(string="Translation", required=True)

    _sql_constraints = [
        ('lang_uniq', 'UNIQUE(testimonial_id, lang)', "There is already a translation into this language."),
    ]

    @api.model
    def _get_languages(self):
        return self.env['res.lang'].get_installed()
