from odoo import _, fields, models
from odoo.tools import float_is_zero


class StockLocation(models.Model):
    _inherit = 'stock.location'

    contracting_project_ids = fields.One2many('contracting.project', 'location_id')


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    contracting_project_id = fields.Many2one('contracting.project', string='Contracting Project',
                                             index='btree_not_null')
    contracting_material_request_id = fields.Many2one('contracting.material.request',
                                                      string='Material Request', index='btree_not_null')


class StockMove(models.Model):
    _inherit = 'stock.move'

    contracting_request_line_id = fields.Many2one('contracting.material.request.line',
                                                  index='btree_not_null', copy=False)
    contracting_analytic_line_id = fields.Many2one('account.analytic.line', copy=False, readonly=True)

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves._contracting_charge_site()
        return moves

    def _contracting_charge_site(self):
        """Materials moved into a site location are charged to the project; returns credit it."""
        AnalyticLine = self.env['account.analytic.line'].sudo()
        for move in self.filtered(lambda m: m.state == 'done' and not m.contracting_analytic_line_id):
            dest_project = move.location_dest_id.contracting_project_ids[:1]
            src_project = move.location_id.contracting_project_ids[:1]
            if dest_project == src_project:
                continue
            project, sign = (dest_project, -1) if dest_project else (src_project, 1)
            qty = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id)
            cost = qty * move.product_id.with_company(move.company_id).standard_price
            if float_is_zero(cost, precision_rounding=move.company_id.currency_id.rounding):
                continue
            project._ensure_analytic_account()
            move.contracting_analytic_line_id = AnalyticLine.create({
                'name': _('%(ref)s - %(product)s', ref=move.reference or move.picking_id.name or '',
                          product=move.product_id.display_name),
                'date': fields.Date.context_today(move),
                'account_id': project.analytic_account_id.id,
                'amount': sign * cost,
                'unit_amount': qty,
                'product_id': move.product_id.id,
                'product_uom_id': move.product_id.uom_id.id,
                'company_id': move.company_id.id,
                'contracting_cost_type': move.product_id.contracting_cost_type or 'material',
            })
