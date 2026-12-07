from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    contracting_trade_id = fields.Many2one('contracting.labor.trade', string='Trade', groups='hr.group_hr_user')
    contracting_hourly_rate = fields.Monetary(
        string='Site Hourly Cost', currency_field='currency_id', groups='hr.group_hr_user',
        help='Cost of one hour of this employee, charged to projects from daily site reports.')
