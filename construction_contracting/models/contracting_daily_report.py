from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ContractingDailyReport(models.Model):
    _name = 'contracting.daily.report'
    _description = 'Daily Site Report'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    project_id = fields.Many2one('contracting.project', required=True, index=True, check_company=True,
                                 domain="[('is_closed', '=', False)]")
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    currency_id = fields.Many2one(related='project_id.currency_id')
    date = fields.Date(default=fields.Date.context_today, required=True)
    user_id = fields.Many2one('res.users', string='Prepared By', default=lambda self: self.env.user)
    weather = fields.Selection([
        ('sunny', 'Sunny'),
        ('cloudy', 'Cloudy'),
        ('rainy', 'Rainy'),
        ('windy', 'Windy'),
        ('dusty', 'Dust Storm'),
        ('hot', 'Extreme Heat'),
    ], default='sunny')
    temperature = fields.Float(string='Temperature (°C)')
    work_stopped = fields.Boolean(string='Work Stopped')
    work_done = fields.Html(string='Work Carried Out')
    next_plan = fields.Html(string='Plan for Tomorrow')
    issues = fields.Text(string='Issues & Delays')
    safety_notes = fields.Text(string='Safety (HSE)')
    incident_count = fields.Integer(string='Safety Incidents')
    visitor_notes = fields.Text(string='Visitors & Instructions')
    labor_line_ids = fields.One2many('contracting.labor.line', 'report_id', string='Manpower', copy=True)
    equipment_line_ids = fields.One2many('contracting.equipment.log', 'report_id', string='Equipment',
                                         copy=True)
    attachment_ids = fields.Many2many('ir.attachment', string='Site Photos')
    total_workers = fields.Integer(compute='_compute_totals', store=True)
    total_man_hours = fields.Float(compute='_compute_totals', store=True)
    labor_cost = fields.Monetary(compute='_compute_totals', store=True)
    equipment_cost = fields.Monetary(compute='_compute_totals', store=True)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed')], default='draft',
                             tracking=True, copy=False)

    _project_date_uniq = models.Constraint('UNIQUE(project_id, date)',
                                           'There is already a daily report for this project and date.')

    @api.depends('labor_line_ids.workers', 'labor_line_ids.hours', 'labor_line_ids.cost',
                 'equipment_line_ids.cost')
    def _compute_totals(self):
        for report in self:
            report.total_workers = sum(report.labor_line_ids.mapped('workers'))
            report.total_man_hours = sum(line.workers * line.hours for line in report.labor_line_ids)
            report.labor_cost = sum(report.labor_line_ids.mapped('cost'))
            report.equipment_cost = sum(report.equipment_line_ids.mapped('cost'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('contracting.daily.report') or _('New')
        return super().create(vals_list)

    def copy_data(self, default=None):
        default = dict(default or {}, date=fields.Date.context_today(self))
        return super().copy_data(default=default)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(report.state == 'confirmed' for report in self):
            raise UserError(_('Reset confirmed reports to draft before deleting them.'))

    def action_confirm(self):
        AnalyticLine = self.env['account.analytic.line'].sudo()
        for report in self.filtered(lambda r: r.state == 'draft'):
            project = report.project_id
            project._ensure_analytic_account()
            base = {
                'date': report.date,
                'account_id': project.analytic_account_id.id,
                'company_id': report.company_id.id,
            }
            for line in report.labor_line_ids.filtered('cost'):
                line.analytic_line_id = AnalyticLine.create(dict(
                    base, name=_('%(ref)s - Labour: %(who)s', ref=report.name, who=line._label()),
                    amount=-line.cost, unit_amount=line.workers * line.hours,
                    contracting_cost_type='labor'))
            for log in report.equipment_line_ids.filtered('cost'):
                log.analytic_line_id = AnalyticLine.create(dict(
                    base, name=_('%(ref)s - Equipment: %(eq)s', ref=report.name, eq=log.equipment_id.name),
                    amount=-log.cost, unit_amount=log.hours, contracting_cost_type='equipment'))
                if log.equipment_id.project_id != project:
                    log.equipment_id.sudo().write({'project_id': project.id, 'state': 'in_use'})
            report.state = 'confirmed'

    def action_draft(self):
        for report in self.filtered(lambda r: r.state == 'confirmed'):
            lines = report.labor_line_ids.analytic_line_id | report.equipment_line_ids.analytic_line_id
            lines.sudo().unlink()
            report.state = 'draft'

    def action_print(self):
        return self.env.ref('construction_contracting.action_report_daily').report_action(self)


class ContractingLaborLine(models.Model):
    _name = 'contracting.labor.line'
    _description = 'Daily Manpower'
    _order = 'report_id, id'

    report_id = fields.Many2one('contracting.daily.report', required=True, ondelete='cascade', index=True)
    project_id = fields.Many2one(related='report_id.project_id', store=True)
    date = fields.Date(related='report_id.date', store=True)
    company_id = fields.Many2one(related='report_id.company_id', store=True)
    currency_id = fields.Many2one(related='report_id.currency_id')
    trade_id = fields.Many2one('contracting.labor.trade', string='Trade')
    employee_id = fields.Many2one('hr.employee', string='Employee',
                                  help='Leave empty to record a crew of the selected trade.')
    partner_id = fields.Many2one('res.partner', string='Labour Supplier',
                                 help='Subcontractor or manpower agency supplying the crew.')
    workers = fields.Integer(default=1)
    hours = fields.Float(string='Hours / Worker', default=8.0)
    overtime_hours = fields.Float(string='Overtime Hours')
    hourly_rate = fields.Monetary(compute='_compute_hourly_rate', store=True, readonly=False,
                                  precompute=True)
    cost = fields.Monetary(compute='_compute_cost', store=True)
    note = fields.Char(string='Activity')
    analytic_line_id = fields.Many2one('account.analytic.line', readonly=True, copy=False)

    @api.depends('trade_id', 'employee_id')
    def _compute_hourly_rate(self):
        for line in self:
            employee = line.employee_id.sudo()
            line.hourly_rate = (employee.contracting_hourly_rate if employee else 0.0) \
                or line.trade_id.hourly_rate

    @api.depends('workers', 'hours', 'overtime_hours', 'hourly_rate')
    def _compute_cost(self):
        for line in self:
            line.cost = line.workers * (line.hours + line.overtime_hours * 1.5) * line.hourly_rate

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            self.workers = 1
            self.trade_id = self.employee_id.sudo().contracting_trade_id or self.trade_id

    def _label(self):
        self.ensure_one()
        if self.employee_id:
            return self.employee_id.name
        return f'{self.trade_id.name or ""} x{self.workers}'
