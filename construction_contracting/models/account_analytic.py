from odoo import api, fields, models

from .contracting_config import COST_TYPES


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'

    contracting_project_ids = fields.One2many('contracting.project', 'analytic_account_id')


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    contracting_project_id = fields.Many2one(
        'contracting.project', string='Contracting Project', compute='_compute_contracting_project_id',
        store=True, index=True)
    contracting_cost_type = fields.Selection(COST_TYPES, string='Project Cost Type', index=True)

    @api.depends('account_id', 'account_id.contracting_project_ids')
    def _compute_contracting_project_id(self):
        for line in self:
            line.contracting_project_id = line.account_id.contracting_project_ids[:1]
