from odoo import fields, models, tools

from .contracting_config import COST_TYPES


class ContractingCostReport(models.Model):
    _name = 'contracting.cost.report'
    _description = 'Project Budget vs Actual'
    _auto = False
    _order = 'project_id, cost_type'

    project_id = fields.Many2one('contracting.project', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Project Owner', readonly=True)
    stage_id = fields.Many2one('contracting.project.stage', readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    cost_type = fields.Selection(COST_TYPES, readonly=True)
    budget = fields.Monetary(string='Budget', readonly=True)
    actual = fields.Monetary(string='Actual', readonly=True)
    variance = fields.Monetary(string='Variance', readonly=True, help='Budget minus actual.')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT row_number() OVER () AS id,
                       p.id AS project_id,
                       p.partner_id,
                       p.stage_id,
                       p.company_id,
                       c.currency_id,
                       x.cost_type,
                       SUM(x.budget) AS budget,
                       SUM(x.actual) AS actual,
                       SUM(x.budget) - SUM(x.actual) AS variance
                  FROM (
                        SELECT b.project_id, b.cost_type, b.estimated_cost AS budget, 0.0 AS actual
                          FROM contracting_boq_line b
                         WHERE b.display_type IS NULL AND b.cost_type IS NOT NULL
                        UNION ALL
                        SELECT l.contracting_project_id, l.contracting_cost_type, 0.0, -l.amount
                          FROM account_analytic_line l
                         WHERE l.contracting_project_id IS NOT NULL
                           AND l.contracting_cost_type IS NOT NULL
                       ) x
                  JOIN contracting_project p ON p.id = x.project_id
                  JOIN res_company c ON c.id = p.company_id
              GROUP BY p.id, p.partner_id, p.stage_id, p.company_id, c.currency_id, x.cost_type
            )
        """)
