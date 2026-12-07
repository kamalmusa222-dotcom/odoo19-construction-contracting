from odoo import fields, models

from .contracting_config import COST_TYPES


class AccountMove(models.Model):
    _inherit = 'account.move'

    contracting_project_id = fields.Many2one('contracting.project', string='Contracting Project',
                                             index='btree_not_null', copy=False)

    def button_cancel(self):
        res = super().button_cancel()
        self._contracting_sync_cancel()
        return res

    def _contracting_sync_cancel(self):
        """A cancelled invoice sends its certificate back to 'approved' so it can be re-invoiced."""
        cancelled = self.filtered(lambda m: m.state == 'cancel')
        if not cancelled:
            return
        for model in ('contracting.progress.invoice', 'contracting.subcontract.bill'):
            certs = self.env[model].search([('move_id', 'in', cancelled.ids), ('state', '=', 'invoiced')])
            certs.write({'state': 'approved', 'move_id': False})


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    contracting_cost_type = fields.Selection(COST_TYPES, string='Project Cost Type')

    def _prepare_analytic_distribution_line(self, distribution, account_ids, distribution_on_each_plan):
        vals = super()._prepare_analytic_distribution_line(distribution, account_ids, distribution_on_each_plan)
        # Storable products are costed when they are moved to the site location
        # (see stock.move), so their purchase is not counted a second time.
        if self.product_id.is_storable and not self.contracting_cost_type:
            return vals
        if self.move_id.is_purchase_document(include_receipts=True):
            vals['contracting_cost_type'] = (self.contracting_cost_type
                                             or self.product_id.contracting_cost_type or 'overhead')
        elif self.move_id.move_type == 'entry' and self.contracting_cost_type:
            vals['contracting_cost_type'] = self.contracting_cost_type
        return vals
