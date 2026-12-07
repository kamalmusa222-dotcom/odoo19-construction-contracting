from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

FINAL_STATES = ('approved', 'invoiced')


class ContractingCertificateMixin(models.AbstractModel):
    """Shared logic of progress certificates (owner progress invoices and
    subcontractor bills): previous / current / cumulative work, retention,
    advance recovery, approval workflow and invoice generation."""
    _name = 'contracting.certificate.mixin'
    _description = 'Progress Certificate (abstract)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    # Subclasses define: line_ids, the contract field, and the hooks below.
    _sequence_code = None
    _contract_field = None
    _report_xmlid = None

    name = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    number = fields.Integer(string='Certificate No.', readonly=True, copy=False)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    period_from = fields.Date(string='Period From')
    period_to = fields.Date(string='Period To')
    company_id = fields.Many2one('res.company')  # redefined as related by each model
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('approved', 'Approved'),
        ('invoiced', 'Invoiced'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False)
    notes = fields.Html()

    retention_percent = fields.Float(string='Retention (%)')
    advance_recovery_percent = fields.Float(string='Advance Recovery (%)')
    advance_balance = fields.Monetary(
        string='Advance Not Yet Recovered', readonly=True, copy=False,
        help='Advance balance before this certificate, refreshed while it is in draft.')
    other_deduction = fields.Monetary(string='Other Deductions')
    other_deduction_note = fields.Char(string='Deduction Reason')

    gross_previous = fields.Monetary(string='Previous Work', compute='_compute_amounts', store=True)
    gross_current = fields.Monetary(string='Work This Period', compute='_compute_amounts', store=True,
                                    tracking=True)
    gross_cumulative = fields.Monetary(string='Cumulative Work', compute='_compute_amounts', store=True)
    retention_amount = fields.Monetary(string='Retention', compute='_compute_amounts', store=True)
    advance_recovery = fields.Monetary(string='Advance Recovery', compute='_compute_amounts', store=True)
    net_amount = fields.Monetary(string='Net Amount', compute='_compute_amounts', store=True,
                                 tracking=True)

    move_id = fields.Many2one('account.move', string='Invoice', readonly=True, copy=False)
    payment_state = fields.Selection(related='move_id.payment_state', string='Payment Status')
    approved_by_id = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    approval_date = fields.Date(readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------
    def _get_contract(self):
        return self[self._contract_field]

    def _get_project(self):
        raise NotImplementedError

    def _get_advance_amount(self):
        raise NotImplementedError

    def _source_lines(self):
        """Contract lines this certificate measures (BOQ or subcontract lines)."""
        raise NotImplementedError

    def _prepare_certificate_line(self, source):
        raise NotImplementedError

    def _prepare_move_vals(self):
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('line_ids.previous_amount', 'line_ids.current_amount', 'retention_percent',
                 'advance_recovery_percent', 'advance_balance', 'other_deduction')
    def _compute_amounts(self):
        for cert in self:
            currency = cert.currency_id or self.env.company.currency_id
            cert.gross_previous = sum(cert.line_ids.mapped('previous_amount'))
            cert.gross_current = sum(cert.line_ids.mapped('current_amount'))
            cert.gross_cumulative = cert.gross_previous + cert.gross_current
            cert.retention_amount = currency.round(cert.gross_current * cert.retention_percent / 100)
            recovery = currency.round(cert.gross_current * cert.advance_recovery_percent / 100)
            cert.advance_recovery = max(0.0, min(recovery, cert.advance_balance))
            cert.net_amount = (cert.gross_current - cert.retention_amount - cert.advance_recovery
                               - cert.other_deduction)

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(self._sequence_code) or _('New')
        records = super().create(vals_list)
        for cert in records:
            cert._check_single_open()
            cert.number = self.search_count([
                (self._contract_field, '=', cert._get_contract().id),
                ('state', '!=', 'cancel'), ('id', '<', cert.id)]) + 1
            if not cert.line_ids:
                cert.action_load_lines()
            else:
                cert._refresh_previous()
        return records

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(cert.state not in ('draft', 'cancel') for cert in self):
            raise UserError(_('Only draft or cancelled certificates can be deleted.'))

    def _check_single_open(self):
        for cert in self:
            others = self.search_count([
                (self._contract_field, '=', cert._get_contract().id),
                ('state', 'in', ('draft', 'submitted')), ('id', '!=', cert.id)])
            if others:
                raise ValidationError(_(
                    'Another certificate of %s is still in draft or submitted: approve or cancel it first.',
                    cert._get_contract().display_name))

    def _previous_certificates(self):
        self.ensure_one()
        domain = [(self._contract_field, '=', self._get_contract().id), ('state', 'in', FINAL_STATES)]
        if self.id:
            domain.append(('id', '!=', self.id))
        return self.search(domain)

    def _refresh_previous(self):
        """Recompute previous quantities and advance balance from approved certificates."""
        for cert in self.filtered(lambda c: c.state == 'draft'):
            previous = cert._previous_certificates()
            done = {}
            for line in previous.line_ids:
                key = line._source_key()
                done[key] = done.get(key, 0.0) + line.current_qty
            for line in cert.line_ids:
                source = line._source_record()
                line.write({
                    'previous_qty': done.get(line._source_key(), 0.0),
                    'contract_qty': source.quantity if source else line.contract_qty,
                    'unit_price': source.unit_price if source else line.unit_price,
                })
            cert.advance_balance = max(
                0.0, cert._get_advance_amount() - sum(previous.mapped('advance_recovery')))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_load_lines(self):
        for cert in self:
            if cert.state != 'draft':
                raise UserError(_('Lines can only be loaded on a draft certificate.'))
            existing = {line._source_key() for line in cert.line_ids}
            new_lines = [(0, 0, cert._prepare_certificate_line(src))
                         for src in cert._source_lines() if (src._name, src.id) not in existing]
            if new_lines:
                cert.write({'line_ids': new_lines})
            cert._refresh_previous()

    def action_refresh(self):
        self._refresh_previous()

    def _check_quantities(self):
        for cert in self:
            if float_is_zero(cert.gross_current, precision_rounding=cert.currency_id.rounding):
                raise UserError(_('Certificate %s has no work this period.', cert.name))
            for line in cert.line_ids:
                if float_compare(line.cumulative_qty, line.contract_qty, precision_digits=4) > 0:
                    raise ValidationError(_(
                        'Line "%(line)s": the cumulative quantity (%(cum)s) exceeds the contract '
                        'quantity (%(qty)s). Issue a variation order first.',
                        line=line.name, cum=line.cumulative_qty, qty=line.contract_qty))
            if float_compare(cert.net_amount, 0.0, precision_rounding=cert.currency_id.rounding) < 0:
                raise ValidationError(_('The net amount of certificate %s cannot be negative.', cert.name))

    def action_submit(self):
        self._refresh_previous()
        self._check_quantities()
        self.write({'state': 'submitted'})

    def action_approve(self):
        to_approve = self.filtered(lambda c: c.state in ('draft', 'submitted'))
        to_approve.filtered(lambda c: c.state == 'draft')._refresh_previous()
        to_approve._check_quantities()
        to_approve.write({'state': 'approved', 'approved_by_id': self.env.uid,
                          'approval_date': fields.Date.context_today(self)})

    def action_cancel(self):
        for cert in self:
            if cert.move_id and cert.move_id.state != 'cancel':
                raise UserError(_('Cancel the invoice %s first.', cert.move_id.display_name))
            later = self.search([(self._contract_field, '=', cert._get_contract().id),
                                 ('state', 'in', FINAL_STATES), ('number', '>', cert.number)])
            if later and cert.state in FINAL_STATES:
                raise UserError(_('Later certificates are already approved: cancel them first.'))
        self.write({'state': 'cancel', 'move_id': False})

    def action_draft(self):
        for cert in self:
            if cert.state == 'invoiced' and cert.move_id.state != 'cancel':
                raise UserError(_('Cancel the invoice %s first.', cert.move_id.display_name))
        self.write({'state': 'draft', 'approved_by_id': False, 'approval_date': False})
        self._check_single_open()
        self._refresh_previous()

    def action_create_invoice(self):
        for cert in self:
            if cert.state != 'approved':
                raise UserError(_('Only approved certificates can be invoiced.'))
            cert.move_id = self.env['account.move'].create(cert._prepare_move_vals())
            cert.state = 'invoiced'
        if len(self) == 1:
            return self.action_view_invoice()
        return True

    def action_view_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
        }

    def action_print(self):
        return self.env.ref(self._report_xmlid).report_action(self)

    # ------------------------------------------------------------------
    # Invoice helpers
    # ------------------------------------------------------------------
    def _deduction_line(self, label, amount, account):
        return (0, 0, {
            'name': label,
            'quantity': 1,
            'price_unit': -amount,
            'account_id': account.id,
            'tax_ids': [(6, 0, [])],
        })

    def _prepare_common_move_vals(self, move_type, partner, taxes, work_account, retention_account_field,
                                  retention_label, advance_account_field, advance_label, cost_type=False):
        self.ensure_one()
        project = self._get_project()
        company = self.company_id
        distribution = project._analytic_distribution()
        lines = []
        for line in self.line_ids.filtered(lambda cl: not float_is_zero(cl.current_qty, precision_digits=6)):
            vals = {
                'name': line.name,
                'quantity': line.current_qty,
                'price_unit': line.unit_price,
                'product_uom_id': line.uom_id.id,
                'tax_ids': [(6, 0, taxes.ids)],
                'analytic_distribution': distribution,
                'contracting_cost_type': cost_type,
            }
            if work_account:
                vals['account_id'] = work_account.id
            lines.append((0, 0, vals))
        rounding = self.currency_id.rounding
        if not float_is_zero(self.retention_amount, precision_rounding=rounding):
            account = company[retention_account_field]
            if not account:
                raise UserError(_('Set the "%s" in Contracting settings first.', retention_label))
            lines.append(self._deduction_line(
                _('Retention %(pct)s%% - %(ref)s', pct=self.retention_percent, ref=self.name),
                self.retention_amount, account))
        if not float_is_zero(self.advance_recovery, precision_rounding=rounding):
            account = company[advance_account_field]
            if not account:
                raise UserError(_('Set the "%s" in Contracting settings first.', advance_label))
            lines.append(self._deduction_line(_('Advance recovery - %s', self.name),
                                              self.advance_recovery, account))
        if not float_is_zero(self.other_deduction, precision_rounding=rounding):
            vals = self._deduction_line(self.other_deduction_note or _('Other deductions'),
                                        self.other_deduction, work_account)[2]
            if not work_account:
                vals.pop('account_id')
            lines.append((0, 0, vals))
        return {
            'move_type': move_type,
            'partner_id': partner.id,
            'company_id': company.id,
            'invoice_date': self.date if move_type == 'out_invoice' else False,
            'invoice_origin': self.name,
            'ref': _('Certificate %(no)s - %(project)s', no=self.number, project=project.display_name),
            'contracting_project_id': project.id,
            'invoice_line_ids': lines,
        }


class ContractingCertificateLineMixin(models.AbstractModel):
    _name = 'contracting.certificate.line.mixin'
    _description = 'Progress Certificate Line (abstract)'
    _order = 'sequence, id'

    _source_field = None

    sequence = fields.Integer(default=10)
    currency_id = fields.Many2one('res.currency')  # redefined as related by each model
    name = fields.Char(string='Description', required=True)
    uom_id = fields.Many2one('uom.uom', string='Unit')
    contract_qty = fields.Float(string='Contract Qty', digits='Product Unit', readonly=True)
    unit_price = fields.Monetary(string='Unit Rate', readonly=True)
    previous_qty = fields.Float(string='Previous Qty', digits='Product Unit', readonly=True)
    current_qty = fields.Float(string='Current Qty', digits='Product Unit')
    cumulative_qty = fields.Float(string='Cumulative Qty', digits='Product Unit',
                                  compute='_compute_line_amounts', store=True)
    # Own compute method: writing a computed field with an inverse protects every
    # field of the same compute method, which would freeze the amounts below.
    cumulative_percent = fields.Float(string='Cumulative (%)', compute='_compute_cumulative_percent',
                                      inverse='_inverse_cumulative_percent', store=True)
    previous_amount = fields.Monetary(compute='_compute_line_amounts', store=True)
    current_amount = fields.Monetary(compute='_compute_line_amounts', store=True)
    cumulative_amount = fields.Monetary(compute='_compute_line_amounts', store=True)

    @api.depends('previous_qty', 'current_qty', 'unit_price', 'contract_qty')
    def _compute_line_amounts(self):
        for line in self:
            line.cumulative_qty = line.previous_qty + line.current_qty
            line.previous_amount = line.previous_qty * line.unit_price
            line.current_amount = line.current_qty * line.unit_price
            line.cumulative_amount = line.cumulative_qty * line.unit_price

    @api.depends('previous_qty', 'current_qty', 'contract_qty')
    def _compute_cumulative_percent(self):
        for line in self:
            line.cumulative_percent = ((line.previous_qty + line.current_qty) / line.contract_qty * 100
                                       if line.contract_qty else 0.0)

    def _inverse_cumulative_percent(self):
        for line in self:
            if line.contract_qty:
                line.current_qty = line.contract_qty * line.cumulative_percent / 100 - line.previous_qty

    def _source_record(self):
        return self[self._source_field]

    def _source_key(self):
        source = self._source_record()
        return (source._name, source.id)
