from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

from .contracting_config import COST_TYPES


class ContractingProject(models.Model):
    _name = 'contracting.project'
    _description = 'Contracting Project'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'priority desc, sequence, id desc'
    _check_company_auto = True

    # ------------------------------------------------------------------
    # Identification
    # ------------------------------------------------------------------
    name = fields.Char(string='Project Name', required=True, tracking=True)
    code = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    sequence = fields.Integer(default=10)
    priority = fields.Selection([('0', 'Normal'), ('1', 'Important')], default='0')
    color = fields.Integer()
    active = fields.Boolean(default=True)
    tag_ids = fields.Many2many('contracting.project.tag', string='Tags')
    project_type = fields.Selection([
        ('building', 'Buildings'),
        ('infrastructure', 'Infrastructure & Roads'),
        ('mep', 'MEP Works'),
        ('fitout', 'Fit-out & Finishing'),
        ('maintenance', 'Maintenance'),
        ('other', 'Other'),
    ], default='building', required=True, tracking=True)
    stage_id = fields.Many2one(
        'contracting.project.stage', string='Stage', tracking=True, index=True, copy=False,
        group_expand='_read_group_stage_ids', default=lambda self: self._default_stage())
    is_closed = fields.Boolean(related='stage_id.is_closed', store=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)

    # ------------------------------------------------------------------
    # Parties & site
    # ------------------------------------------------------------------
    partner_id = fields.Many2one('res.partner', string='Project Owner', required=True, tracking=True,
                                 check_company=True)
    consultant_id = fields.Many2one('res.partner', string='Consultant / Engineer', check_company=True)
    manager_id = fields.Many2one('res.users', string='Project Manager', tracking=True,
                                 default=lambda self: self.env.user)
    site_engineer_id = fields.Many2one('hr.employee', string='Site Engineer', check_company=True)
    member_ids = fields.Many2many('res.users', string='Team Members')
    site_address = fields.Char(string='Site Address')
    city = fields.Char()
    location_url = fields.Char(string='Map Link')
    contract_ref = fields.Char(string='Contract Number', tracking=True)
    description = fields.Html()

    # ------------------------------------------------------------------
    # Contract
    # ------------------------------------------------------------------
    date_contract = fields.Date(string='Contract Date', tracking=True)
    date_start = fields.Date(string='Start Date', tracking=True)
    date_end = fields.Date(string='Planned Completion', tracking=True)
    date_handover = fields.Date(string='Actual Handover', tracking=True)
    contract_amount = fields.Monetary(string='Original Contract Value', tracking=True)
    variation_amount = fields.Monetary(string='Approved Variations', compute='_compute_variation_amount',
                                       store=True)
    revised_amount = fields.Monetary(string='Revised Contract Value', compute='_compute_variation_amount',
                                     store=True)
    retention_percent = fields.Float(string='Retention (%)', tracking=True,
                                     default=lambda self: self.env.company.contracting_retention_percent)
    advance_amount = fields.Monetary(string='Advance Payment', tracking=True)
    advance_recovery_percent = fields.Float(
        string='Advance Recovery (%)', tracking=True,
        help='Share of each certificate\'s work value deducted to recover the advance payment.')
    tax_ids = fields.Many2many(
        'account.tax', string='Invoice Taxes', check_company=True,
        domain="[('type_tax_use', '=', 'sale')]",
        default=lambda self: self.env.company.account_sale_tax_id)
    defects_liability_months = fields.Integer(string='Defects Liability (months)', default=12)

    # ------------------------------------------------------------------
    # Links
    # ------------------------------------------------------------------
    analytic_account_id = fields.Many2one('account.analytic.account', string='Analytic Account',
                                          copy=False, check_company=True, ondelete='restrict')
    location_id = fields.Many2one('stock.location', string='Site Location', copy=False,
                                  check_company=True, ondelete='restrict',
                                  help='Stock location of the site. Transfers into it are charged to the project.')
    warehouse_id = fields.Many2one('stock.warehouse', string='Supplying Warehouse', check_company=True,
                                   default=lambda self: self.env['stock.warehouse'].search(
                                       [('company_id', '=', self.env.company.id)], limit=1))
    boq_line_ids = fields.One2many('contracting.boq.line', 'project_id', string='Bill of Quantities',
                                   copy=True)
    variation_ids = fields.One2many('contracting.variation.order', 'project_id')
    progress_invoice_ids = fields.One2many('contracting.progress.invoice', 'project_id')
    subcontract_ids = fields.One2many('contracting.subcontract', 'project_id')
    material_request_ids = fields.One2many('contracting.material.request', 'project_id')
    daily_report_ids = fields.One2many('contracting.daily.report', 'project_id')
    analytic_line_ids = fields.One2many('account.analytic.line', 'contracting_project_id',
                                        string='Cost Lines')
    advance_move_id = fields.Many2one('account.move', string='Advance Invoice', copy=False, readonly=True)
    retention_move_id = fields.Many2one('account.move', string='Retention Release Invoice', copy=False,
                                        readonly=True)

    # ------------------------------------------------------------------
    # Figures
    # ------------------------------------------------------------------
    boq_amount = fields.Monetary(string='BOQ Value', compute='_compute_boq', store=True)
    estimated_cost = fields.Monetary(string='Estimated Cost', compute='_compute_boq', store=True)
    estimated_margin = fields.Float(string='Estimated Margin (%)', compute='_compute_boq', store=True,
                                    aggregator='avg')
    certified_amount = fields.Monetary(string='Certified Work', compute='_compute_billing')
    invoiced_amount = fields.Monetary(string='Invoiced', compute='_compute_billing')
    collected_amount = fields.Monetary(string='Collected', compute='_compute_billing')
    retention_held = fields.Monetary(string='Retention Held', compute='_compute_billing')
    advance_recovered = fields.Monetary(string='Advance Recovered', compute='_compute_billing')
    actual_cost = fields.Monetary(string='Actual Cost', compute='_compute_costs')
    cost_material = fields.Monetary(string='Materials Cost', compute='_compute_costs')
    cost_labor = fields.Monetary(string='Labour Cost', compute='_compute_costs')
    cost_equipment = fields.Monetary(string='Equipment Cost', compute='_compute_costs')
    cost_subcontract = fields.Monetary(string='Subcontracting Cost', compute='_compute_costs')
    cost_overhead = fields.Monetary(string='Overheads Cost', compute='_compute_costs')
    profit_amount = fields.Monetary(string='Gross Profit', compute='_compute_costs',
                                    help='Certified work value minus actual cost.')
    budget_consumed = fields.Float(string='Budget Consumed (%)', compute='_compute_costs')
    progress = fields.Float(string='Physical Progress (%)', compute='_compute_billing',
                            help='Cumulative certified work value over the BOQ value.')
    time_progress = fields.Float(string='Time Elapsed (%)', compute='_compute_time_progress')
    schedule_status = fields.Selection([
        ('on_track', 'On Track'),
        ('at_risk', 'At Risk'),
        ('delayed', 'Delayed'),
        ('done', 'Completed'),
    ], compute='_compute_time_progress')

    variation_count = fields.Integer(compute='_compute_counts')
    progress_invoice_count = fields.Integer(compute='_compute_counts')
    subcontract_count = fields.Integer(compute='_compute_counts')
    material_request_count = fields.Integer(compute='_compute_counts')
    daily_report_count = fields.Integer(compute='_compute_counts')
    purchase_count = fields.Integer(compute='_compute_counts')
    picking_count = fields.Integer(compute='_compute_counts')
    move_count = fields.Integer(compute='_compute_counts')

    _code_uniq = models.Constraint('UNIQUE(code, company_id)', 'The project reference must be unique.')
    _dates_check = models.Constraint(
        'CHECK(date_end IS NULL OR date_start IS NULL OR date_end >= date_start)',
        'The planned completion date cannot be before the start date.')
    _percent_check = models.Constraint(
        'CHECK(retention_percent >= 0 AND retention_percent <= 100 '
        'AND advance_recovery_percent >= 0 AND advance_recovery_percent <= 100)',
        'Percentages must be between 0 and 100.')

    # ------------------------------------------------------------------
    # Defaults / ORM
    # ------------------------------------------------------------------
    def _default_stage(self):
        return self.env['contracting.project.stage'].search([], limit=1)

    @api.model
    def _read_group_stage_ids(self, stages, domain):
        return stages.search([], order=stages._order)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', _('New')) == _('New'):
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['code'] = self.env['ir.sequence'].with_company(company).next_by_code(
                    'contracting.project') or _('New')
        projects = super().create(vals_list)
        for project in projects:
            project._ensure_analytic_account()
            project._ensure_site_location()
        return projects

    def write(self, vals):
        res = super().write(vals)
        if 'name' in vals or 'partner_id' in vals:
            for project in self.filtered('analytic_account_id'):
                project.analytic_account_id.sudo().write({
                    'name': project.display_name,
                    'partner_id': project.partner_id.id,
                })
        return res

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for project in self:
            project.display_name = f'[{project.code}] {project.name}' if project.code else project.name

    @api.model
    def _search_display_name(self, operator, value):
        if operator in ('ilike', 'like', '=', '=like', '=ilike') and value:
            return ['|', ('code', operator, value), ('name', operator, value)]
        return super()._search_display_name(operator, value)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        return [dict(vals, name=_('%s (copy)', project.name)) for project, vals in zip(self, vals_list)]

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_documents(self):
        for project in self:
            if project.progress_invoice_ids or project.subcontract_ids or project.advance_move_id:
                raise UserError(_('Project %s has billing documents: archive it instead of deleting it.',
                                  project.display_name))

    def _ensure_analytic_account(self):
        self.ensure_one()
        if self.analytic_account_id:
            return
        plan, _other = self.env['account.analytic.plan']._get_all_plans()
        self.analytic_account_id = self.env['account.analytic.account'].sudo().create({
            'name': self.display_name,
            'code': self.code,
            'plan_id': plan.id,
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
        })

    def _ensure_site_location(self):
        self.ensure_one()
        if self.location_id:
            return
        warehouse = self.warehouse_id or self.env['stock.warehouse'].search(
            [('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            return
        self.location_id = self.env['stock.location'].sudo().create({
            'name': self.code or self.name,
            'usage': 'internal',
            'location_id': warehouse.view_location_id.id,
            'company_id': self.company_id.id,
        })

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('contract_amount', 'variation_ids.state', 'variation_ids.amount_total')
    def _compute_variation_amount(self):
        for project in self:
            approved = project.variation_ids.filtered(lambda v: v.state == 'approved')
            project.variation_amount = sum(approved.mapped('amount_total'))
            project.revised_amount = project.contract_amount + project.variation_amount

    @api.depends('boq_line_ids.amount', 'boq_line_ids.estimated_cost')
    def _compute_boq(self):
        for project in self:
            lines = project.boq_line_ids.filtered(lambda line: not line.display_type)
            project.boq_amount = sum(lines.mapped('amount'))
            project.estimated_cost = sum(lines.mapped('estimated_cost'))
            project.estimated_margin = (
                (project.boq_amount - project.estimated_cost) / project.boq_amount * 100
                if project.boq_amount else 0.0)

    @api.depends('boq_amount', 'revised_amount', 'progress_invoice_ids.state',
                 'progress_invoice_ids.gross_cumulative', 'progress_invoice_ids.retention_amount',
                 'progress_invoice_ids.advance_recovery', 'progress_invoice_ids.move_id.state',
                 'progress_invoice_ids.move_id.amount_residual', 'advance_move_id.state',
                 'advance_move_id.amount_residual', 'retention_move_id.state',
                 'retention_move_id.amount_residual')
    def _compute_billing(self):
        # sudo: site engineers see progress figures without access to billing documents
        for project in self:
            sproject = project.sudo()
            certs = sproject.progress_invoice_ids.filtered(lambda c: c.state in ('approved', 'invoiced'))
            last = certs.sorted('number')[-1:] if certs else certs
            project.certified_amount = last.gross_cumulative if last else 0.0
            invoiced = certs.filtered(lambda c: c.state == 'invoiced')
            project.retention_held = sum(invoiced.mapped('retention_amount'))
            project.advance_recovered = sum(certs.mapped('advance_recovery'))
            moves = (invoiced.move_id | sproject.advance_move_id | sproject.retention_move_id).filtered(
                lambda m: m.state == 'posted')
            project.invoiced_amount = sum(moves.mapped('amount_untaxed_signed'))
            project.collected_amount = sum(m.amount_total_signed - m.amount_residual_signed for m in moves)
            base = project.boq_amount or project.revised_amount
            project.progress = min(project.certified_amount / base * 100, 100.0) if base else 0.0

    def _cost_by_type(self):
        """Actual costs per project and cost type, read from analytic lines."""
        result = {project.id: dict.fromkeys(dict(COST_TYPES), 0.0) for project in self}
        if not self.ids:
            return result
        groups = self.env['account.analytic.line'].sudo()._read_group(
            [('contracting_project_id', 'in', self.ids), ('contracting_cost_type', '!=', False)],
            ['contracting_project_id', 'contracting_cost_type'], ['amount:sum'])
        for project, cost_type, amount in groups:
            result[project.id][cost_type] = -amount
        return result

    @api.depends('analytic_line_ids.amount', 'analytic_line_ids.contracting_cost_type',
                 'certified_amount', 'estimated_cost')
    def _compute_costs(self):
        costs = self._cost_by_type()
        for project in self:
            by_type = costs.get(project.id) or dict.fromkeys(dict(COST_TYPES), 0.0)
            project.cost_material = by_type['material']
            project.cost_labor = by_type['labor']
            project.cost_equipment = by_type['equipment']
            project.cost_subcontract = by_type['subcontract']
            project.cost_overhead = by_type['overhead']
            project.actual_cost = sum(by_type.values())
            project.profit_amount = project.certified_amount - project.actual_cost
            project.budget_consumed = (project.actual_cost / project.estimated_cost * 100
                                       if project.estimated_cost else 0.0)

    @api.depends('date_start', 'date_end', 'is_closed', 'progress')
    def _compute_time_progress(self):
        today = fields.Date.context_today(self)
        for project in self:
            if project.is_closed:
                project.time_progress = 100.0
                project.schedule_status = 'done'
                continue
            if not (project.date_start and project.date_end):
                project.time_progress = 0.0
                project.schedule_status = 'on_track'
                continue
            total = (project.date_end - project.date_start).days or 1
            elapsed = (today - project.date_start).days
            project.time_progress = max(0.0, min(elapsed / total * 100, 100.0))
            if today > project.date_end:
                project.schedule_status = 'delayed'
            elif project.time_progress - project.progress > 15:
                project.schedule_status = 'at_risk'
            else:
                project.schedule_status = 'on_track'

    def _compute_counts(self):
        def count(model, field='project_id'):
            data = dict(self.env[model].sudo()._read_group([(field, 'in', self.ids)], [field], ['__count']))
            return {rec.id: n for rec, n in data.items()}

        variations = count('contracting.variation.order')
        invoices = count('contracting.progress.invoice')
        subcontracts = count('contracting.subcontract')
        requests = count('contracting.material.request')
        reports = count('contracting.daily.report')
        purchases = count('purchase.order', 'contracting_project_id')
        pickings = count('stock.picking', 'contracting_project_id')
        for project in self:
            project.variation_count = variations.get(project.id, 0)
            project.progress_invoice_count = invoices.get(project.id, 0)
            project.subcontract_count = subcontracts.get(project.id, 0)
            project.material_request_count = requests.get(project.id, 0)
            project.daily_report_count = reports.get(project.id, 0)
            project.purchase_count = purchases.get(project.id, 0)
            project.picking_count = pickings.get(project.id, 0)
            project.move_count = len(project.sudo()._related_moves())

    def _related_moves(self):
        self.ensure_one()
        return (self.progress_invoice_ids.move_id | self.subcontract_ids.bill_ids.move_id
                | self.subcontract_ids.advance_move_id | self.subcontract_ids.retention_move_id
                | self.advance_move_id | self.retention_move_id)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _action_open(self, model, name, domain=None, context=None, views='list,form'):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'view_mode': views,
            'domain': domain or [('project_id', '=', self.id)],
            'context': dict({'default_project_id': self.id}, **(context or {})),
        }

    def action_view_boq(self):
        action = self._action_open('contracting.boq.line', _('Bill of Quantities'),
                                   domain=[('project_id', '=', self.id), ('display_type', '=', False)],
                                   views='list,pivot,graph')
        action['context']['search_default_group_cost_type'] = 0
        return action

    def action_view_variations(self):
        return self._action_open('contracting.variation.order', _('Variation Orders'))

    def action_view_progress_invoices(self):
        return self._action_open('contracting.progress.invoice', _('Progress Invoices'))

    def action_view_subcontracts(self):
        return self._action_open('contracting.subcontract', _('Subcontracts'))

    def action_view_material_requests(self):
        return self._action_open('contracting.material.request', _('Material Requests'))

    def action_view_daily_reports(self):
        return self._action_open('contracting.daily.report', _('Daily Site Reports'),
                                 views='list,form,calendar')

    def action_view_purchases(self):
        return self._action_open('purchase.order', _('Purchase Orders'),
                                 domain=[('contracting_project_id', '=', self.id)],
                                 context={'default_contracting_project_id': self.id})

    def action_view_pickings(self):
        return self._action_open('stock.picking', _('Site Transfers'),
                                 domain=[('contracting_project_id', '=', self.id)],
                                 context={'default_contracting_project_id': self.id})

    def action_view_moves(self):
        action = self._action_open('account.move', _('Invoices & Bills'),
                                   domain=[('id', 'in', self._related_moves().ids)], context={})
        action['context'] = {'create': False}
        return action

    def action_view_costs(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Cost Lines'),
            'res_model': 'account.analytic.line',
            'view_mode': 'list,pivot,graph',
            'domain': [('contracting_project_id', '=', self.id), ('contracting_cost_type', '!=', False)],
            'context': {'search_default_group_contracting_cost_type': 1, 'create': False},
        }

    def action_view_cost_analysis(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'construction_contracting.action_contracting_cost_report')
        action['domain'] = [('project_id', '=', self.id)]
        action['context'] = {}
        return action

    def _get_account(self, field, label):
        account = self.company_id[field]
        if not account:
            raise UserError(_('Set the "%s" in Contracting settings first.', label))
        return account

    def _analytic_distribution(self):
        self.ensure_one()
        self._ensure_analytic_account()
        return {str(self.analytic_account_id.id): 100}

    def action_create_advance_invoice(self):
        self.ensure_one()
        if self.advance_move_id:
            raise UserError(_('An advance invoice already exists for this project.'))
        if float_is_zero(self.advance_amount, precision_rounding=self.currency_id.rounding):
            raise UserError(_('Set the advance payment amount first.'))
        account = self._get_account('contracting_advance_received_account_id', _('Customer Advances Account'))
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'invoice_origin': self.code,
            'ref': _('Advance payment - %s', self.display_name),
            'contracting_project_id': self.id,
            'invoice_line_ids': [(0, 0, {
                'name': _('Advance payment for project %s', self.display_name),
                'quantity': 1,
                'price_unit': self.advance_amount,
                'account_id': account.id,
                'tax_ids': [(6, 0, self.tax_ids.ids)],
            })],
        })
        self.advance_move_id = move
        return self._open_move(move)

    def action_release_retention(self):
        self.ensure_one()
        if self.retention_move_id:
            raise UserError(_('The retention has already been invoiced for this project.'))
        if float_is_zero(self.retention_held, precision_rounding=self.currency_id.rounding):
            raise UserError(_('No retention is held on invoiced certificates.'))
        account = self._get_account('contracting_retention_receivable_account_id',
                                    _('Retention Receivable Account'))
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'invoice_origin': self.code,
            'ref': _('Retention release - %s', self.display_name),
            'contracting_project_id': self.id,
            'invoice_line_ids': [(0, 0, {
                'name': _('Release of retention for project %s', self.display_name),
                'quantity': 1,
                'price_unit': self.retention_held,
                'account_id': account.id,
            })],
        })
        self.retention_move_id = move
        return self._open_move(move)

    def _open_move(self, move):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
        }

    def action_print_summary(self):
        return self.env.ref('construction_contracting.action_report_project_summary').report_action(self)

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self):
        projects = self.search([('is_closed', '=', False)])
        all_projects = self.search([])
        currency = self.env.company.currency_id

        def pending(model, state):
            return self.env[model].search_count([('state', '=', state)])

        rows = []
        for project in projects.sorted(lambda p: (p.schedule_status != 'delayed', -p.revised_amount))[:15]:
            rows.append({
                'id': project.id,
                'name': project.display_name,
                'partner': project.partner_id.display_name,
                'stage': project.stage_id.name or '',
                'revised_amount': project.revised_amount,
                'progress': round(project.progress, 1),
                'time_progress': round(project.time_progress, 1),
                'budget_consumed': round(project.budget_consumed, 1),
                'actual_cost': project.actual_cost,
                'certified': project.certified_amount,
                'status': project.schedule_status,
            })
        costs = dict.fromkeys(dict(COST_TYPES), 0.0)
        for by_type in all_projects._cost_by_type().values():
            for key, value in by_type.items():
                costs[key] += value
        cost_labels = dict(self.env['account.analytic.line']._fields['contracting_cost_type']
                           ._description_selection(self.env))
        return {
            'currency': {'symbol': currency.symbol, 'position': currency.position,
                         'digits': currency.decimal_places},
            'kpis': {
                'active_projects': len(projects),
                'delayed_projects': len(projects.filtered(lambda p: p.schedule_status == 'delayed')),
                'contract_value': sum(projects.mapped('revised_amount')),
                'certified': sum(projects.mapped('certified_amount')),
                'invoiced': sum(all_projects.mapped('invoiced_amount')),
                'collected': sum(all_projects.mapped('collected_amount')),
                'actual_cost': sum(projects.mapped('actual_cost')),
                'retention_held': sum(all_projects.mapped('retention_held')),
            },
            'pending': {
                'certificates': pending('contracting.progress.invoice', 'submitted'),
                'variations': pending('contracting.variation.order', 'submitted'),
                'subcontract_bills': pending('contracting.subcontract.bill', 'submitted'),
                'material_requests': pending('contracting.material.request', 'submitted'),
            },
            'costs': [{'key': key, 'label': cost_labels.get(key, key), 'amount': amount}
                      for key, amount in costs.items()],
            'projects': rows,
        }
