from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class ContractingMaterialRequest(models.Model):
    _name = 'contracting.material.request'
    _description = 'Site Material Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', default=lambda self: _('New'), copy=False, readonly=True)
    project_id = fields.Many2one('contracting.project', required=True, index=True, check_company=True,
                                 tracking=True, domain="[('is_closed', '=', False)]")
    company_id = fields.Many2one(related='project_id.company_id', store=True)
    requested_by_id = fields.Many2one('res.users', string='Requested By', default=lambda self: self.env.user,
                                      required=True)
    date = fields.Date(string='Request Date', default=fields.Date.context_today, required=True)
    date_required = fields.Date(string='Required By')
    priority = fields.Selection([('0', 'Normal'), ('1', 'Urgent')], default='0')
    notes = fields.Text()
    line_ids = fields.One2many('contracting.material.request.line', 'request_id', copy=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Waiting Approval'),
        ('approved', 'Approved'),
        ('done', 'Done'),
        ('rejected', 'Rejected'),
    ], default='draft', tracking=True, copy=False)
    purchase_ids = fields.Many2many('purchase.order', compute='_compute_documents', string='Purchase Orders')
    picking_ids = fields.One2many('stock.picking', 'contracting_material_request_id', string='Transfers')
    purchase_count = fields.Integer(compute='_compute_documents')
    picking_count = fields.Integer(compute='_compute_documents')

    @api.depends('line_ids.purchase_line_ids', 'picking_ids')
    def _compute_documents(self):
        for request in self:
            request.purchase_ids = request.line_ids.purchase_line_ids.order_id
            request.purchase_count = len(request.purchase_ids)
            request.picking_count = len(request.picking_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('contracting.material.request') or _('New')
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(req.state not in ('draft', 'rejected') for req in self):
            raise UserError(_('Only draft or rejected requests can be deleted.'))

    def action_submit(self):
        for request in self:
            if not request.line_ids:
                raise UserError(_('Add the requested materials first.'))
        self.write({'state': 'submitted'})
        for request in self:
            if request.project_id.manager_id:
                request.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=request.project_id.manager_id.id,
                    summary=_('Approve material request %s', request.name))

    def action_approve(self):
        self.write({'state': 'approved'})
        self.activity_feedback(['mail.mail_activity_data_todo'])

    def action_reject(self):
        self.write({'state': 'rejected'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_done(self):
        self.write({'state': 'done'})

    def action_create_rfq(self):
        """Create one RFQ per vendor for the quantities not yet ordered."""
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_('The request must be approved first.'))
        by_vendor = defaultdict(lambda: self.env['contracting.material.request.line'])
        for line in self.line_ids:
            if float_compare(line.qty_to_order, 0.0, precision_rounding=line.uom_id.rounding or 0.01) <= 0:
                continue
            vendor = line.partner_id or line.product_id._select_seller(
                quantity=line.qty_to_order, uom_id=line.uom_id).partner_id
            if not vendor:
                raise UserError(_('Set a vendor on the line for "%s".', line.product_id.display_name))
            by_vendor[vendor] |= line
        if not by_vendor:
            raise UserError(_('Everything on this request has already been ordered.'))
        project = self.project_id
        distribution = project._analytic_distribution()
        orders = self.env['purchase.order']
        for vendor, lines in by_vendor.items():
            order_vals = {
                'partner_id': vendor.id,
                'company_id': self.company_id.id,
                'origin': self.name,
                'contracting_project_id': project.id,
                'date_planned': self.date_required or fields.Datetime.now(),
                'order_line': [(0, 0, {
                    'product_id': line.product_id.id,
                    'name': line.description or line.product_id.display_name,
                    'product_qty': line.qty_to_order,
                    'product_uom_id': line.uom_id.id,
                    'analytic_distribution': distribution,
                    'contracting_request_line_id': line.id,
                }) for line in lines],
            }
            if project.warehouse_id.in_type_id:
                order_vals['picking_type_id'] = project.warehouse_id.in_type_id.id
            orders |= self.env['purchase.order'].create(order_vals)
        return self._open_records(orders, _('Requests for Quotation'))

    def action_create_transfer(self):
        """Internal transfer from the supplying warehouse to the site location."""
        self.ensure_one()
        if self.state not in ('approved', 'done'):
            raise UserError(_('The request must be approved first.'))
        project = self.project_id
        project._ensure_site_location()
        warehouse = project.warehouse_id
        if not (warehouse and warehouse.int_type_id and project.location_id):
            raise UserError(_('Set the supplying warehouse of the project first.'))
        lines = self.line_ids.filtered(lambda line: line.product_id.is_storable or line.product_id.type == 'consu')
        moves = []
        for line in lines:
            qty = line.quantity - line.qty_issued
            if float_compare(qty, 0.0, precision_rounding=line.uom_id.rounding or 0.01) > 0:
                moves.append((0, 0, {
                    'product_id': line.product_id.id,
                    'product_uom_qty': qty,
                    'product_uom': line.uom_id.id,
                    'location_id': warehouse.lot_stock_id.id,
                    'location_dest_id': project.location_id.id,
                    'contracting_request_line_id': line.id,
                }))
        if not moves:
            raise UserError(_('Everything on this request has already been sent to the site.'))
        picking = self.env['stock.picking'].create({
            'picking_type_id': warehouse.int_type_id.id,
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': project.location_id.id,
            'origin': self.name,
            'contracting_project_id': project.id,
            'contracting_material_request_id': self.id,
            'move_ids': moves,
        })
        picking.action_confirm()
        return self._open_records(picking, _('Site Transfers'))

    def _open_records(self, records, name):
        action = {'type': 'ir.actions.act_window', 'name': name, 'res_model': records._name}
        if len(records) == 1:
            action.update(view_mode='form', res_id=records.id)
        else:
            action.update(view_mode='list,form', domain=[('id', 'in', records.ids)])
        return action

    def action_view_purchases(self):
        self.ensure_one()
        return self._open_records(self.purchase_ids, _('Purchase Orders'))

    def action_view_pickings(self):
        self.ensure_one()
        return self._open_records(self.picking_ids, _('Site Transfers'))


class ContractingMaterialRequestLine(models.Model):
    _name = 'contracting.material.request.line'
    _description = 'Site Material Request Line'
    _order = 'request_id, sequence, id'

    request_id = fields.Many2one('contracting.material.request', required=True, ondelete='cascade',
                                 index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', required=True, domain="[('purchase_ok', '=', True)]")
    description = fields.Char()
    quantity = fields.Float(digits='Product Unit', default=1.0, required=True)
    uom_id = fields.Many2one('uom.uom', string='Unit', required=True,
                             compute='_compute_uom_id', store=True, readonly=False, precompute=True)
    partner_id = fields.Many2one('res.partner', string='Vendor')
    boq_line_id = fields.Many2one('contracting.boq.line', string='BOQ Item',
                                  domain="[('project_id', '=', parent.project_id), ('display_type', '=', False)]")
    purchase_line_ids = fields.One2many('purchase.order.line', 'contracting_request_line_id')
    move_ids = fields.One2many('stock.move', 'contracting_request_line_id')
    qty_ordered = fields.Float(digits='Product Unit', compute='_compute_quantities')
    qty_to_order = fields.Float(digits='Product Unit', compute='_compute_quantities')
    qty_issued = fields.Float(string='Qty Sent to Site', digits='Product Unit',
                              compute='_compute_quantities')
    qty_available = fields.Float(string='On Hand', related='product_id.qty_available')

    @api.depends('product_id')
    def _compute_uom_id(self):
        for line in self:
            line.uom_id = line.product_id.uom_id or line.uom_id

    @api.depends('quantity', 'purchase_line_ids.product_qty', 'purchase_line_ids.state',
                 'move_ids.state', 'move_ids.quantity')
    def _compute_quantities(self):
        for line in self:
            ordered = sum(
                pol.product_uom_id._compute_quantity(pol.product_qty, line.uom_id)
                for pol in line.purchase_line_ids if pol.state != 'cancel')
            issued = sum(
                move.product_uom._compute_quantity(move.quantity, line.uom_id)
                for move in line.move_ids if move.state == 'done')
            line.qty_ordered = ordered
            line.qty_to_order = max(line.quantity - ordered, 0.0)
            line.qty_issued = issued
