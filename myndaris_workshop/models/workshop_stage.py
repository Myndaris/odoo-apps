from odoo import fields, models

STATES = [
    ('received', "Received"),
    ('diagnosis', "Diagnosis"),
    ('approval', "Waiting for Approval"),
    ('parts', "Waiting for Parts"),
    ('progress', "In Progress"),
    ('ready', "Ready"),
    ('delivered', "Delivered"),
]


class WorkshopStage(models.Model):
    _name = 'myndaris.workshop.stage'
    _description = "Workshop Stage"
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(
        selection=STATES,
        string="Meaning",
        required=True,
        default='progress',
        help="What Odoo does with the job orders of this stage. For example, a stage that means "
             "\"Ready\" sends the email to the customer, whatever its name is.",
    )
    fold = fields.Boolean(string="Folded in the Board")
