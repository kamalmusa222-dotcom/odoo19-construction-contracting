from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    contracting_project_id = fields.Many2one(
        'contracting.project', string='Contracting Project', index='btree_not_null',
        domain="[('company_id', '=', company_id)]", copy=False)

    @api.onchange('contracting_project_id')
    def _onchange_contracting_project_id(self):
        project = self.contracting_project_id
        if project:
            distribution = project._analytic_distribution()
            for line in self.order_line.filtered(lambda l: not l.display_type):
                line.analytic_distribution = distribution

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        if self.contracting_project_id:
            vals['contracting_project_id'] = self.contracting_project_id.id
        return vals

    def _prepare_picking(self):
        vals = super()._prepare_picking()
        if self.contracting_project_id:
            vals['contracting_project_id'] = self.contracting_project_id.id
        return vals


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    contracting_request_line_id = fields.Many2one('contracting.material.request.line',
                                                  string='Material Request Line', index='btree_not_null',
                                                  copy=False)

    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        for line in self:
            project = line.order_id.contracting_project_id
            if project and not line.display_type and project.analytic_account_id:
                line.analytic_distribution = {str(project.analytic_account_id.id): 100}
