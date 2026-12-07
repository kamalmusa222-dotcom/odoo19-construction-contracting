from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    contracting_retention_percent = fields.Float(string='Default Retention (%)', default=10.0)
    contracting_income_account_id = fields.Many2one(
        'account.account', string='Contract Revenue Account', check_company=True,
        help='Income account for progress invoices. Empty: the sales journal default account.')
    contracting_subcontract_account_id = fields.Many2one(
        'account.account', string='Subcontracting Cost Account', check_company=True,
        help='Expense account for subcontractor bills. Empty: the purchase journal default account.')
    contracting_retention_receivable_account_id = fields.Many2one(
        'account.account', string='Retention Receivable Account', check_company=True,
        help='Current asset account holding the retention withheld by project owners.')
    contracting_retention_payable_account_id = fields.Many2one(
        'account.account', string='Retention Payable Account', check_company=True,
        help='Current liability account holding the retention withheld from subcontractors.')
    contracting_advance_received_account_id = fields.Many2one(
        'account.account', string='Customer Advances Account', check_company=True,
        help='Current liability account for advance payments received from project owners.')
    contracting_advance_paid_account_id = fields.Many2one(
        'account.account', string='Subcontractor Advances Account', check_company=True,
        help='Current asset account for advance payments made to subcontractors.')
