from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .contracting_config import COST_TYPES


class ContractingVariationOrder(models.Model):
    _name = 'contracting.variation.order'
    _description = 'Variation Order'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    project_id = fields.Many2one('contracting.project', required=True, index=True, check_company=True,
                                 tracking=True)
    partner_id = fields.Many2one(related='project_id.partner_id', store=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    currency_id = fields.Many2one(related='project_id.currency_id')
    title = fields.Char(string='Subject', required=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    reason = fields.Selection([
        ('owner', 'Owner Request'),
        ('design', 'Design Change'),
        ('site', 'Site Condition'),
        ('omission', 'Omission'),
        ('other', 'Other'),
    ], default='owner', required=True)
    time_extension_days = fields.Integer(string='Time Extension (days)')
    description = fields.Html()
    line_ids = fields.One2many('contracting.variation.order.line', 'variation_id', copy=True)
    amount_total = fields.Monetary(compute='_compute_amount_total', store=True, tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ], default='draft', tracking=True, copy=False)
    approved_by_id = fields.Many2one('res.users', readonly=True, copy=False)
    approval_date = fields.Date(readonly=True, copy=False)

    @api.depends('line_ids.amount')
    def _compute_amount_total(self):
        for vo in self:
            vo.amount_total = sum(vo.line_ids.mapped('amount'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('contracting.variation.order') or _('New')
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(vo.state == 'approved' for vo in self):
            raise UserError(_('Approved variation orders cannot be deleted.'))

    def action_submit(self):
        for vo in self:
            if not vo.line_ids:
                raise UserError(_('Add at least one line to variation order %s.', vo.name))
        self.write({'state': 'submitted'})

    def action_approve(self):
        for vo in self.filtered(lambda v: v.state in ('draft', 'submitted')):
            vo._apply_to_boq()
            if vo.time_extension_days and vo.project_id.date_end:
                vo.project_id.date_end = fields.Date.add(vo.project_id.date_end,
                                                         days=vo.time_extension_days)
            vo.write({'state': 'approved', 'approved_by_id': self.env.uid,
                      'approval_date': fields.Date.context_today(self)})

    def action_reject(self):
        self.filtered(lambda v: v.state != 'approved').write({'state': 'rejected'})

    def action_draft(self):
        self.filtered(lambda v: v.state == 'rejected').write({'state': 'draft'})

    def _apply_to_boq(self):
        self.ensure_one()
        section = False
        for line in self.line_ids:
            if line.boq_line_id:
                new_qty = line.boq_line_id.quantity + line.quantity
                if new_qty < line.boq_line_id.executed_qty:
                    raise ValidationError(_(
                        'Item "%(item)s" cannot be reduced below its certified quantity (%(qty)s).',
                        item=line.boq_line_id.display_name, qty=line.boq_line_id.executed_qty))
                line.boq_line_id.quantity = new_qty
                continue
            if line.quantity < 0:
                raise ValidationError(_('A negative quantity needs an existing BOQ item to reduce.'))
            if not section:
                section = self.env['contracting.boq.line'].create({
                    'project_id': self.project_id.id,
                    'display_type': 'line_section',
                    'name': _('Variation %(ref)s - %(title)s', ref=self.name, title=self.title),
                    'sequence': 10000 + self.id,
                    'variation_id': self.id,
                })
            line.boq_line_id = self.env['contracting.boq.line'].create({
                'project_id': self.project_id.id,
                'sequence': 10000 + self.id,
                'code': line.code,
                'name': line.name,
                'product_id': line.product_id.id,
                'uom_id': line.uom_id.id,
                'cost_type': line.cost_type,
                'quantity': line.quantity,
                'unit_price': line.unit_price,
                'unit_cost': line.unit_cost,
                'variation_id': self.id,
            })


class ContractingVariationOrderLine(models.Model):
    _name = 'contracting.variation.order.line'
    _description = 'Variation Order Line'
    _order = 'variation_id, sequence, id'

    variation_id = fields.Many2one('contracting.variation.order', required=True, ondelete='cascade')
    project_id = fields.Many2one(related='variation_id.project_id')
    currency_id = fields.Many2one(related='variation_id.currency_id')
    sequence = fields.Integer(default=10)
    boq_line_id = fields.Many2one(
        'contracting.boq.line', string='Existing BOQ Item',
        domain="[('project_id', '=', project_id), ('display_type', '=', False)]",
        help='Leave empty to add a new item. Set it to change the quantity of an existing item '
             '(negative quantity = omission).')
    code = fields.Char(string='Item No.')
    name = fields.Text(string='Description', required=True)
    product_id = fields.Many2one('product.product')
    uom_id = fields.Many2one('uom.uom', string='Unit')
    cost_type = fields.Selection(COST_TYPES, default='material')
    quantity = fields.Float(digits='Product Unit', default=1.0)
    unit_price = fields.Monetary(string='Unit Rate')
    unit_cost = fields.Monetary(string='Estimated Unit Cost')
    amount = fields.Monetary(compute='_compute_amount', store=True)

    @api.depends('quantity', 'unit_price')
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.unit_price

    @api.onchange('boq_line_id')
    def _onchange_boq_line_id(self):
        boq = self.boq_line_id
        if boq:
            self.update({'code': boq.code, 'name': boq.name, 'product_id': boq.product_id,
                         'uom_id': boq.uom_id, 'cost_type': boq.cost_type,
                         'unit_price': boq.unit_price, 'unit_cost': boq.unit_cost})

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id and not self.boq_line_id:
            self.name = self.name or self.product_id.display_name
            self.uom_id = self.product_id.uom_id
            self.unit_cost = self.product_id.standard_price
            self.cost_type = self.product_id.contracting_cost_type or self.cost_type
