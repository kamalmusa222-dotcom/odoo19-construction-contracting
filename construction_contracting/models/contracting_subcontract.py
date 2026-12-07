from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero


class ContractingSubcontract(models.Model):
    _name = 'contracting.subcontract'
    _description = 'Subcontract Agreement'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    title = fields.Char(string='Scope of Work', required=True, tracking=True)
    project_id = fields.Many2one('contracting.project', required=True, index=True, check_company=True,
                                 tracking=True)
    partner_id = fields.Many2one('res.partner', string='Subcontractor', required=True, tracking=True,
                                 check_company=True)
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    currency_id = fields.Many2one(related='project_id.currency_id')
    date = fields.Date(string='Agreement Date', default=fields.Date.context_today, required=True)
    date_start = fields.Date()
    date_end = fields.Date()
    retention_percent = fields.Float(string='Retention (%)',
                                     default=lambda self: self.env.company.contracting_retention_percent)
    advance_amount = fields.Monetary(string='Advance Payment')
    advance_recovery_percent = fields.Float(string='Advance Recovery (%)')
    tax_ids = fields.Many2many('account.tax', string='Bill Taxes', check_company=True,
                               domain="[('type_tax_use', '=', 'purchase')]",
                               default=lambda self: self.env.company.account_purchase_tax_id)
    terms = fields.Html(string='Terms & Conditions')
    line_ids = fields.One2many('contracting.subcontract.line', 'subcontract_id', copy=True)
    bill_ids = fields.One2many('contracting.subcontract.bill', 'subcontract_id')
    amount_total = fields.Monetary(string='Contract Value', compute='_compute_amounts', store=True,
                                   tracking=True)
    certified_amount = fields.Monetary(compute='_compute_progress')
    progress = fields.Float(string='Progress (%)', compute='_compute_progress')
    retention_held = fields.Monetary(compute='_compute_progress')
    bill_count = fields.Integer(compute='_compute_progress')
    advance_move_id = fields.Many2one('account.move', string='Advance Bill', readonly=True, copy=False)
    retention_move_id = fields.Many2one('account.move', string='Retention Release Bill', readonly=True,
                                        copy=False)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'In Progress'),
        ('done', 'Completed'),
        ('cancel', 'Cancelled'),
    ], default='draft', tracking=True, copy=False)

    @api.depends('line_ids.amount')
    def _compute_amounts(self):
        for sub in self:
            sub.amount_total = sum(sub.line_ids.mapped('amount'))

    def _compute_progress(self):
        for sub in self:
            bills = sub.bill_ids.filtered(lambda b: b.state in ('approved', 'invoiced'))
            sub.bill_count = len(sub.bill_ids)
            sub.certified_amount = sum(bills.mapped('gross_current'))
            sub.retention_held = sum(bills.filtered(lambda b: b.state == 'invoiced').mapped('retention_amount'))
            sub.progress = (sub.certified_amount / sub.amount_total * 100) if sub.amount_total else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('contracting.subcontract') or _('New')
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(sub.bill_ids or sub.state not in ('draft', 'cancel') for sub in self):
            raise UserError(_('Only draft subcontracts without bills can be deleted.'))

    def action_confirm(self):
        for sub in self:
            if not sub.line_ids:
                raise UserError(_('Add the subcontracted work items first.'))
        self.write({'state': 'confirmed'})

    def action_done(self):
        self.write({'state': 'done'})

    def action_cancel(self):
        if self.bill_ids.filtered(lambda b: b.state in ('approved', 'invoiced')):
            raise UserError(_('This subcontract has approved bills and cannot be cancelled.'))
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_view_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Subcontractor Bills'),
            'res_model': 'contracting.subcontract.bill',
            'view_mode': 'list,form',
            'domain': [('subcontract_id', '=', self.id)],
            'context': {'default_subcontract_id': self.id},
        }

    def action_new_bill(self):
        self.ensure_one()
        if self.state != 'confirmed':
            raise UserError(_('Confirm the subcontract before billing it.'))
        bill = self.env['contracting.subcontract.bill'].create({'subcontract_id': self.id})
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'contracting.subcontract.bill',
            'res_id': bill.id,
            'view_mode': 'form',
        }

    def _simple_bill(self, label, amount, account_field, account_label, taxes):
        account = self.company_id[account_field]
        if not account:
            raise UserError(_('Set the "%s" in Contracting settings first.', account_label))
        return self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'invoice_origin': self.name,
            'ref': label,
            'contracting_project_id': self.project_id.id,
            'invoice_line_ids': [(0, 0, {
                'name': label,
                'quantity': 1,
                'price_unit': amount,
                'account_id': account.id,
                'tax_ids': [(6, 0, taxes.ids)],
            })],
        })

    def action_create_advance_bill(self):
        self.ensure_one()
        if self.advance_move_id:
            raise UserError(_('An advance bill already exists for this subcontract.'))
        if float_is_zero(self.advance_amount, precision_rounding=self.currency_id.rounding):
            raise UserError(_('Set the advance payment amount first.'))
        self.advance_move_id = self._simple_bill(
            _('Advance payment - %s', self.name), self.advance_amount,
            'contracting_advance_paid_account_id', _('Subcontractor Advances Account'), self.tax_ids)
        return self.project_id._open_move(self.advance_move_id)

    def action_release_retention(self):
        self.ensure_one()
        if self.retention_move_id:
            raise UserError(_('The retention of this subcontract has already been released.'))
        if float_is_zero(self.retention_held, precision_rounding=self.currency_id.rounding):
            raise UserError(_('No retention is held on invoiced bills.'))
        self.retention_move_id = self._simple_bill(
            _('Retention release - %s', self.name), self.retention_held,
            'contracting_retention_payable_account_id', _('Retention Payable Account'),
            self.env['account.tax'])
        return self.project_id._open_move(self.retention_move_id)


class ContractingSubcontractLine(models.Model):
    _name = 'contracting.subcontract.line'
    _description = 'Subcontract Item'
    _order = 'subcontract_id, sequence, id'

    subcontract_id = fields.Many2one('contracting.subcontract', required=True, ondelete='cascade',
                                     index=True)
    project_id = fields.Many2one(related='subcontract_id.project_id')
    currency_id = fields.Many2one(related='subcontract_id.currency_id')
    sequence = fields.Integer(default=10)
    boq_line_id = fields.Many2one('contracting.boq.line', string='BOQ Item',
                                  domain="[('project_id', '=', project_id), ('display_type', '=', False)]")
    name = fields.Char(string='Description', required=True)
    uom_id = fields.Many2one('uom.uom', string='Unit')
    quantity = fields.Float(digits='Product Unit', default=1.0)
    unit_price = fields.Monetary(string='Unit Rate')
    amount = fields.Monetary(compute='_compute_amount', store=True)

    @api.depends('quantity', 'unit_price')
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.unit_price

    @api.onchange('boq_line_id')
    def _onchange_boq_line_id(self):
        if self.boq_line_id:
            self.name = self.boq_line_id.display_name
            self.uom_id = self.boq_line_id.uom_id
            self.quantity = self.boq_line_id.quantity
            self.unit_price = self.boq_line_id.unit_cost

    @api.depends('name')
    def _compute_display_name(self):
        for line in self:
            line.display_name = line.name or ''


class ContractingSubcontractBill(models.Model):
    _name = 'contracting.subcontract.bill'
    _description = 'Subcontractor Progress Bill'
    _inherit = ['contracting.certificate.mixin']
    _sequence_code = 'contracting.subcontract.bill'
    _contract_field = 'subcontract_id'
    _report_xmlid = 'construction_contracting.action_report_subcontract_bill'

    subcontract_id = fields.Many2one('contracting.subcontract', required=True, index=True,
                                     check_company=True, tracking=True,
                                     domain="[('state', '=', 'confirmed')]")
    project_id = fields.Many2one(related='subcontract_id.project_id', store=True)
    partner_id = fields.Many2one(related='subcontract_id.partner_id', store=True, string='Subcontractor')
    company_id = fields.Many2one(related='subcontract_id.company_id', store=True, readonly=True)
    line_ids = fields.One2many('contracting.subcontract.bill.line', 'bill_id', string='Work Items',
                               copy=False)

    @api.onchange('subcontract_id')
    def _onchange_subcontract_id(self):
        if self.subcontract_id:
            self.retention_percent = self.subcontract_id.retention_percent
            self.advance_recovery_percent = self.subcontract_id.advance_recovery_percent

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            sub = self.env['contracting.subcontract'].browse(vals.get('subcontract_id'))
            vals.setdefault('retention_percent', sub.retention_percent)
            vals.setdefault('advance_recovery_percent', sub.advance_recovery_percent)
        return super().create(vals_list)

    def _get_project(self):
        return self.subcontract_id.project_id

    def _get_advance_amount(self):
        return self.subcontract_id.advance_amount

    def _source_lines(self):
        return self.subcontract_id.line_ids

    def _prepare_certificate_line(self, source):
        return {
            'subcontract_line_id': source.id,
            'sequence': source.sequence,
            'name': source.name,
            'uom_id': source.uom_id.id,
            'contract_qty': source.quantity,
            'unit_price': source.unit_price,
        }

    def _prepare_move_vals(self):
        vals = self._prepare_common_move_vals(
            'in_invoice', self.partner_id, self.subcontract_id.tax_ids,
            self.company_id.contracting_subcontract_account_id,
            'contracting_retention_payable_account_id', _('Retention Payable Account'),
            'contracting_advance_paid_account_id', _('Subcontractor Advances Account'),
            cost_type='subcontract')
        vals['invoice_date'] = self.date
        return vals


class ContractingSubcontractBillLine(models.Model):
    _name = 'contracting.subcontract.bill.line'
    _description = 'Subcontractor Bill Line'
    _inherit = ['contracting.certificate.line.mixin']
    _source_field = 'subcontract_line_id'

    bill_id = fields.Many2one('contracting.subcontract.bill', required=True, ondelete='cascade', index=True)
    currency_id = fields.Many2one(related='bill_id.currency_id')
    subcontract_line_id = fields.Many2one('contracting.subcontract.line', string='Subcontract Item',
                                          ondelete='restrict')
