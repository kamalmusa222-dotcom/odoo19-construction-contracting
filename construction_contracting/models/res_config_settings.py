from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    contracting_retention_percent = fields.Float(
        related='company_id.contracting_retention_percent', readonly=False)
    contracting_income_account_id = fields.Many2one(
        related='company_id.contracting_income_account_id', readonly=False)
    contracting_subcontract_account_id = fields.Many2one(
        related='company_id.contracting_subcontract_account_id', readonly=False)
    contracting_retention_receivable_account_id = fields.Many2one(
        related='company_id.contracting_retention_receivable_account_id', readonly=False)
    contracting_retention_payable_account_id = fields.Many2one(
        related='company_id.contracting_retention_payable_account_id', readonly=False)
    contracting_advance_received_account_id = fields.Many2one(
        related='company_id.contracting_advance_received_account_id', readonly=False)
    contracting_advance_paid_account_id = fields.Many2one(
        related='company_id.contracting_advance_paid_account_id', readonly=False)
