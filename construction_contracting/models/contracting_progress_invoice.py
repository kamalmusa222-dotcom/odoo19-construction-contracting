from odoo import _, api, fields, models


class ContractingProgressInvoice(models.Model):
    _name = 'contracting.progress.invoice'
    _description = 'Owner Progress Invoice'
    _inherit = ['contracting.certificate.mixin']
    _sequence_code = 'contracting.progress.invoice'
    _contract_field = 'project_id'
    _report_xmlid = 'construction_contracting.action_report_progress_invoice'

    project_id = fields.Many2one('contracting.project', string='Project', required=True, index=True,
                                 check_company=True, tracking=True,
                                 domain="[('is_closed', '=', False)]")
    partner_id = fields.Many2one(related='project_id.partner_id', store=True, string='Project Owner')
    consultant_id = fields.Many2one(related='project_id.consultant_id')
    company_id = fields.Many2one(related='project_id.company_id', store=True, readonly=True)
    line_ids = fields.One2many('contracting.progress.invoice.line', 'invoice_id', string='Work Items',
                               copy=False)

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.project_id:
            self.retention_percent = self.project_id.retention_percent
            self.advance_recovery_percent = self.project_id.advance_recovery_percent

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            project = self.env['contracting.project'].browse(vals.get('project_id'))
            vals.setdefault('retention_percent', project.retention_percent)
            vals.setdefault('advance_recovery_percent', project.advance_recovery_percent)
        return super().create(vals_list)

    def _get_project(self):
        return self.project_id

    def _get_advance_amount(self):
        return self.project_id.advance_amount

    def _source_lines(self):
        return self.project_id.boq_line_ids.filtered(lambda line: not line.display_type)

    def _prepare_certificate_line(self, source):
        return {
            'boq_line_id': source.id,
            'sequence': source.sequence,
            'name': source.display_name,
            'uom_id': source.uom_id.id,
            'contract_qty': source.quantity,
            'unit_price': source.unit_price,
        }

    def _prepare_move_vals(self):
        return self._prepare_common_move_vals(
            'out_invoice', self.partner_id, self.project_id.tax_ids,
            self.company_id.contracting_income_account_id,
            'contracting_retention_receivable_account_id', _('Retention Receivable Account'),
            'contracting_advance_received_account_id', _('Customer Advances Account'))


class ContractingProgressInvoiceLine(models.Model):
    _name = 'contracting.progress.invoice.line'
    _description = 'Owner Progress Invoice Line'
    _inherit = ['contracting.certificate.line.mixin']
    _source_field = 'boq_line_id'

    invoice_id = fields.Many2one('contracting.progress.invoice', required=True, ondelete='cascade',
                                 index=True)
    currency_id = fields.Many2one(related='invoice_id.currency_id')
    boq_line_id = fields.Many2one('contracting.boq.line', string='BOQ Item', ondelete='restrict',
                                  index=True)
    code = fields.Char(related='boq_line_id.code', string='Item No.')
