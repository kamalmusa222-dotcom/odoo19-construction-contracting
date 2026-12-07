from odoo import api, fields, models

from .contracting_config import COST_TYPES


class ContractingBoqLine(models.Model):
    _name = 'contracting.boq.line'
    _description = 'Bill of Quantities Item'
    _order = 'project_id, sequence, id'
    _rec_names_search = ['code', 'name']

    project_id = fields.Many2one('contracting.project', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    currency_id = fields.Many2one(related='project_id.currency_id')
    sequence = fields.Integer(default=10)
    display_type = fields.Selection([('line_section', 'Section'), ('line_note', 'Note')], default=False)
    code = fields.Char(string='Item No.')
    name = fields.Text(string='Description', required=True)
    product_id = fields.Many2one('product.product', string='Product')
    uom_id = fields.Many2one('uom.uom', string='Unit')
    cost_type = fields.Selection(COST_TYPES, default='material')
    quantity = fields.Float(string='Quantity', digits='Product Unit', default=1.0)
    unit_price = fields.Monetary(string='Unit Rate')
    amount = fields.Monetary(compute='_compute_amounts', store=True)
    unit_cost = fields.Monetary(string='Estimated Unit Cost')
    estimated_cost = fields.Monetary(compute='_compute_amounts', store=True)
    margin = fields.Float(string='Margin (%)', compute='_compute_amounts', store=True, aggregator='avg')
    variation_id = fields.Many2one('contracting.variation.order', string='From Variation', readonly=True,
                                   ondelete='set null')

    executed_qty = fields.Float(string='Certified Qty', digits='Product Unit',
                                compute='_compute_executed', store=True)
    executed_amount = fields.Monetary(string='Certified Value', compute='_compute_executed', store=True)
    executed_percent = fields.Float(string='Progress (%)', compute='_compute_executed', store=True,
                                    aggregator='avg')
    remaining_qty = fields.Float(string='Remaining Qty', digits='Product Unit',
                                 compute='_compute_executed', store=True)
    certificate_line_ids = fields.One2many('contracting.progress.invoice.line', 'boq_line_id')

    _qty_check = models.Constraint('CHECK(display_type IS NOT NULL OR quantity >= 0)',
                                   'BOQ quantities cannot be negative.')

    @api.depends('quantity', 'unit_price', 'unit_cost', 'display_type')
    def _compute_amounts(self):
        for line in self:
            if line.display_type:
                line.amount = line.estimated_cost = line.margin = 0.0
                continue
            line.amount = line.quantity * line.unit_price
            line.estimated_cost = line.quantity * line.unit_cost
            line.margin = (line.amount - line.estimated_cost) / line.amount * 100 if line.amount else 0.0

    @api.depends('quantity', 'unit_price', 'certificate_line_ids.current_qty',
                 'certificate_line_ids.invoice_id.state')
    def _compute_executed(self):
        for line in self:
            done = line.certificate_line_ids.filtered(
                lambda cl: cl.invoice_id.state in ('approved', 'invoiced'))
            line.executed_qty = sum(done.mapped('current_qty'))
            line.executed_amount = line.executed_qty * line.unit_price
            line.executed_percent = (line.executed_qty / line.quantity * 100) if line.quantity else 0.0
            line.remaining_qty = line.quantity - line.executed_qty

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.name = self.name or self.product_id.display_name
            self.uom_id = self.product_id.uom_id
            self.unit_cost = self.product_id.standard_price
            self.cost_type = self.product_id.contracting_cost_type or self.cost_type
            if not self.unit_price:
                self.unit_price = self.product_id.lst_price

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for line in self:
            label = (line.name or '').splitlines()[0] if line.name else ''
            line.display_name = f'{line.code} - {label}' if line.code else label
