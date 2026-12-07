from odoo import fields, models

COST_TYPES = [
    ('material', 'Materials'),
    ('labor', 'Labour'),
    ('equipment', 'Equipment'),
    ('subcontract', 'Subcontracting'),
    ('overhead', 'Overheads'),
]


class ContractingProjectStage(models.Model):
    _name = 'contracting.project.stage'
    _description = 'Contracting Project Stage'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    fold = fields.Boolean(string='Folded in Kanban')
    is_closed = fields.Boolean(string='Closing Stage',
                               help='Projects in this stage are considered finished.')
    description = fields.Text(translate=True)


class ContractingProjectTag(models.Model):
    _name = 'contracting.project.tag'
    _description = 'Contracting Project Tag'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()

    _name_uniq = models.Constraint('UNIQUE(name)', 'This tag already exists.')


class ContractingLaborTrade(models.Model):
    _name = 'contracting.labor.trade'
    _description = 'Labour Trade'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    hourly_rate = fields.Monetary(help='Default cost of one worker-hour of this trade.')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True)
