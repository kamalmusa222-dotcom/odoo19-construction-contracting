from odoo import _, api, fields, models


class ContractingEquipment(models.Model):
    _name = 'contracting.equipment'
    _description = 'Construction Equipment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(string='Asset Code')
    category = fields.Selection([
        ('earthmoving', 'Earthmoving'),
        ('lifting', 'Lifting & Cranes'),
        ('concrete', 'Concrete'),
        ('transport', 'Transport'),
        ('generator', 'Power & Generators'),
        ('tools', 'Tools'),
        ('other', 'Other'),
    ], default='earthmoving', required=True)
    ownership = fields.Selection([('owned', 'Owned'), ('rented', 'Rented')], default='owned', required=True,
                                 tracking=True)
    vendor_id = fields.Many2one('res.partner', string='Rental Vendor', check_company=True)
    hourly_cost = fields.Monetary(string='Hourly Cost', tracking=True,
                                  help='Cost per operating hour charged to projects.')
    plate_number = fields.Char(string='Plate / Serial No.')
    project_id = fields.Many2one('contracting.project', string='Current Project', tracking=True,
                                 check_company=True)
    operator_id = fields.Many2one('hr.employee', string='Default Operator', check_company=True)
    state = fields.Selection([
        ('available', 'Available'),
        ('in_use', 'In Use'),
        ('maintenance', 'Under Maintenance'),
        ('retired', 'Retired'),
    ], default='available', tracking=True, required=True)
    next_maintenance_date = fields.Date(tracking=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True)
    image_128 = fields.Image(max_width=128, max_height=128)
    log_ids = fields.One2many('contracting.equipment.log', 'equipment_id')
    total_hours = fields.Float(compute='_compute_usage')
    total_cost = fields.Monetary(compute='_compute_usage')

    def _compute_usage(self):
        data = {
            equipment.id: (hours, cost)
            for equipment, hours, cost in self.env['contracting.equipment.log']._read_group(
                [('equipment_id', 'in', self.ids), ('report_id.state', '=', 'confirmed')],
                ['equipment_id'], ['hours:sum', 'cost:sum'])
        }
        for equipment in self:
            equipment.total_hours, equipment.total_cost = data.get(equipment.id, (0.0, 0.0))

    def action_view_logs(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Equipment Usage'),
            'res_model': 'contracting.equipment.log',
            'view_mode': 'list,pivot,graph',
            'domain': [('equipment_id', '=', self.id)],
        }

    @api.model
    def _cron_maintenance_reminder(self):
        today = fields.Date.context_today(self)
        due = self.search([('next_maintenance_date', '<=', fields.Date.add(today, days=3)),
                           ('state', '!=', 'retired')])
        for equipment in due:
            user = equipment.project_id.manager_id or self.env.user
            if not equipment.activity_ids.filtered(lambda a: a.user_id == user):
                equipment.activity_schedule(
                    'mail.mail_activity_data_todo', date_deadline=equipment.next_maintenance_date,
                    user_id=user.id, summary=_('Maintenance due for %s', equipment.name))


class ContractingEquipmentLog(models.Model):
    _name = 'contracting.equipment.log'
    _description = 'Equipment Usage'
    _order = 'date desc, id desc'

    report_id = fields.Many2one('contracting.daily.report', string='Daily Report', required=True,
                                ondelete='cascade', index=True)
    project_id = fields.Many2one(related='report_id.project_id', store=True)
    date = fields.Date(related='report_id.date', store=True)
    company_id = fields.Many2one(related='report_id.company_id', store=True)
    currency_id = fields.Many2one(related='report_id.currency_id')
    equipment_id = fields.Many2one('contracting.equipment', required=True)
    operator_id = fields.Many2one('hr.employee', string='Operator')
    hours = fields.Float(string='Operating Hours', default=8.0)
    idle_hours = fields.Float(string='Idle Hours')
    hourly_cost = fields.Monetary(compute='_compute_hourly_cost', store=True, readonly=False,
                                  precompute=True)
    cost = fields.Monetary(compute='_compute_cost', store=True)
    note = fields.Char(string='Work Done')
    analytic_line_id = fields.Many2one('account.analytic.line', readonly=True, copy=False)

    @api.depends('equipment_id')
    def _compute_hourly_cost(self):
        for log in self:
            log.hourly_cost = log.equipment_id.hourly_cost

    @api.depends('hours', 'hourly_cost')
    def _compute_cost(self):
        for log in self:
            log.cost = log.hours * log.hourly_cost

    @api.onchange('equipment_id')
    def _onchange_equipment_id(self):
        if self.equipment_id.operator_id and not self.operator_id:
            self.operator_id = self.equipment_id.operator_id
