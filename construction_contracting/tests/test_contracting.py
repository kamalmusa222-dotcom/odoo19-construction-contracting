from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestContracting(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Account = cls.env['account.account']

        def account(code, name, account_type):
            return Account.create({'code': code, 'name': name, 'account_type': account_type,
                                   'company_ids': [Command.link(cls.company.id)]})

        cls.company.write({
            'contracting_retention_receivable_account_id': account('CC1101', 'Retention receivable', 'asset_current').id,
            'contracting_retention_payable_account_id': account('CC2101', 'Retention payable', 'liability_current').id,
            'contracting_advance_received_account_id': account('CC2102', 'Customer advances', 'liability_current').id,
            'contracting_advance_paid_account_id': account('CC1102', 'Subcontractor advances', 'asset_current').id,
        })
        cls.owner = cls.env['res.partner'].create({'name': 'Owner Co'})
        cls.sub_partner = cls.env['res.partner'].create({'name': 'Sub Co'})
        cls.uom_unit = cls.env.ref('uom.product_uom_unit')
        cls.project = cls.env['contracting.project'].create({
            'name': 'Test Tower',
            'partner_id': cls.owner.id,
            'contract_amount': 100000,
            'retention_percent': 10,
            'advance_amount': 10000,
            'advance_recovery_percent': 20,
            'tax_ids': [Command.clear()],
            'boq_line_ids': [
                Command.create({'display_type': 'line_section', 'name': 'Concrete'}),
                Command.create({'code': '1.1', 'name': 'Footings', 'quantity': 100, 'unit_price': 600,
                                'unit_cost': 400, 'cost_type': 'material', 'uom_id': cls.uom_unit.id}),
                Command.create({'code': '1.2', 'name': 'Columns', 'quantity': 50, 'unit_price': 800,
                                'unit_cost': 500, 'cost_type': 'labor', 'uom_id': cls.uom_unit.id}),
            ],
        })
        cls.footings, cls.columns = cls.project.boq_line_ids.filtered(lambda l: not l.display_type)

    def _certificate(self, quantities):
        cert = self.env['contracting.progress.invoice'].create({'project_id': self.project.id})
        for line in cert.line_ids:
            line.current_qty = quantities.get(line.boq_line_id.code, 0.0)
        return cert

    def test_project_setup(self):
        self.assertTrue(self.project.code)
        self.assertTrue(self.project.analytic_account_id)
        self.assertEqual(self.project.boq_amount, 100 * 600 + 50 * 800)
        self.assertEqual(self.project.estimated_cost, 100 * 400 + 50 * 500)
        self.assertEqual(self.project.revised_amount, 100000)

    def test_certificates_and_invoice(self):
        cert1 = self._certificate({'1.1': 40, '1.2': 10})
        self.assertEqual(len(cert1.line_ids), 2, 'sections are not certified')
        self.assertEqual(cert1.gross_current, 40 * 600 + 10 * 800)  # 32,000
        self.assertEqual(cert1.retention_amount, 3200)
        self.assertEqual(cert1.advance_recovery, 6400)
        self.assertEqual(cert1.net_amount, 32000 - 3200 - 6400)

        with self.assertRaises(ValidationError):
            self.env['contracting.progress.invoice'].create({'project_id': self.project.id})

        cert1.action_submit()
        cert1.action_approve()
        self.assertEqual(self.footings.executed_qty, 40)
        cert1.action_create_invoice()
        move = cert1.move_id
        self.assertEqual(cert1.state, 'invoiced')
        self.assertEqual(move.move_type, 'out_invoice')
        self.assertAlmostEqual(move.amount_untaxed, cert1.net_amount)
        move.action_post()
        self.assertEqual(self.project.retention_held, 3200)

        # Second certificate: previous quantities and advance cap
        cert2 = self._certificate({'1.1': 60, '1.2': 40})
        line = cert2.line_ids.filtered(lambda l: l.boq_line_id == self.footings)
        self.assertEqual(line.previous_qty, 40)
        self.assertEqual(line.cumulative_qty, 100)
        self.assertEqual(cert2.gross_previous, 32000)
        self.assertEqual(cert2.gross_current, 60 * 600 + 40 * 800)
        self.assertEqual(cert2.advance_balance, 10000 - 6400)
        self.assertEqual(cert2.advance_recovery, 3600, 'recovery is capped at the advance balance')
        cert2.action_approve()
        self.assertEqual(self.project.certified_amount, 100000)
        self.assertEqual(self.project.progress, 100)

        # Cancelling the invoice sends the certificate back to approved
        move.button_draft()
        move.button_cancel()
        self.assertEqual(cert1.state, 'approved')

    def test_overrun_blocked(self):
        cert = self._certificate({'1.1': 120})
        with self.assertRaises(ValidationError):
            cert.action_submit()

    def test_cumulative_percent_entry(self):
        cert = self._certificate({})
        line = cert.line_ids.filtered(lambda l: l.boq_line_id == self.columns)
        line.cumulative_percent = 50
        self.assertEqual(line.current_qty, 25)

    def test_variation_order(self):
        vo = self.env['contracting.variation.order'].create({
            'project_id': self.project.id,
            'title': 'Extra slab',
            'time_extension_days': 10,
            'line_ids': [
                Command.create({'name': 'Slab', 'quantity': 10, 'unit_price': 1000, 'unit_cost': 700}),
                Command.create({'name': 'Less columns', 'boq_line_id': self.columns.id,
                                'quantity': -5, 'unit_price': 800}),
            ],
        })
        self.project.date_start = fields.Date.today()
        self.project.date_end = fields.Date.add(fields.Date.today(), days=100)
        vo.action_submit()
        vo.action_approve()
        self.assertEqual(vo.amount_total, 10000 - 4000)
        self.assertEqual(self.project.variation_amount, 6000)
        self.assertEqual(self.project.revised_amount, 106000)
        self.assertEqual(self.columns.quantity, 45)
        self.assertTrue(self.project.boq_line_ids.filtered(lambda l: l.name == 'Slab'))
        self.assertEqual(self.project.date_end, fields.Date.add(fields.Date.today(), days=110))

    def test_advance_and_retention_release(self):
        self.project.action_create_advance_invoice()
        self.assertEqual(self.project.advance_move_id.amount_untaxed, 10000)
        with self.assertRaises(UserError):
            self.project.action_create_advance_invoice()
        with self.assertRaises(UserError):
            self.project.action_release_retention()

    def test_subcontract_bill(self):
        sub = self.env['contracting.subcontract'].create({
            'project_id': self.project.id,
            'partner_id': self.sub_partner.id,
            'title': 'Formwork',
            'retention_percent': 5,
            'tax_ids': [Command.clear()],
            'line_ids': [Command.create({'name': 'Formwork', 'quantity': 100, 'unit_price': 50})],
        })
        sub.action_confirm()
        sub.action_new_bill()
        bill = sub.bill_ids
        bill.line_ids.current_qty = 30
        self.assertEqual(bill.gross_current, 1500)
        self.assertEqual(bill.retention_amount, 75)
        bill.action_approve()
        bill.action_create_invoice()
        self.assertEqual(bill.move_id.move_type, 'in_invoice')
        bill.move_id.action_post()
        self.assertEqual(self.project.cost_subcontract, 1500)
        self.assertEqual(sub.progress, 30)

    def test_daily_report_costs(self):
        trade = self.env['contracting.labor.trade'].create({'name': 'Test trade', 'hourly_rate': 10})
        equipment = self.env['contracting.equipment'].create({'name': 'Loader', 'hourly_cost': 100})
        report = self.env['contracting.daily.report'].create({
            'project_id': self.project.id,
            'labor_line_ids': [Command.create({'trade_id': trade.id, 'workers': 5, 'hours': 8})],
            'equipment_line_ids': [Command.create({'equipment_id': equipment.id, 'hours': 6})],
        })
        self.assertEqual(report.labor_cost, 400)
        self.assertEqual(report.equipment_cost, 600)
        report.action_confirm()
        self.assertEqual(self.project.cost_labor, 400)
        self.assertEqual(self.project.cost_equipment, 600)
        self.assertEqual(equipment.project_id, self.project)
        self.env.flush_all()
        rows = self.env['contracting.cost.report'].search([('project_id', '=', self.project.id)])
        labor = rows.filtered(lambda r: r.cost_type == 'labor')
        self.assertEqual(labor.budget, 50 * 500)
        self.assertEqual(labor.actual, 400)
        report.action_draft()
        self.assertEqual(self.project.cost_labor, 0)

    def test_dashboard(self):
        data = self.env['contracting.project'].get_dashboard_data()
        self.assertIn('kpis', data)
        self.assertTrue(any(p['id'] == self.project.id for p in data['projects']))

    def test_forms(self):
        """Drive the main forms through their views (onchanges, modifiers)."""
        from odoo.tests import Form
        with Form(self.env['contracting.project']) as f:
            f.name = 'Form Project'
            f.partner_id = self.owner
            with f.boq_line_ids.new() as line:
                line.name = 'Item'
                line.quantity = 2
                line.unit_price = 10
        project = f.record
        self.assertEqual(project.boq_amount, 20)

        with Form(self.env['contracting.progress.invoice']) as f:
            f.project_id = project
        cert = f.record
        self.assertEqual(len(cert.line_ids), 1)
        with Form(cert) as f:
            with f.line_ids.edit(0) as line:
                line.current_qty = 1
        self.assertEqual(cert.gross_current, 10)

        with Form(self.env['contracting.variation.order']) as f:
            f.project_id = project
            f.title = 'VO'
            with f.line_ids.new() as line:
                line.name = 'New'
                line.quantity = 1
                line.unit_price = 5
        with Form(self.env['contracting.material.request']) as f:
            f.project_id = project
            with f.line_ids.new() as line:
                line.product_id = self.env['product.product'].create({'name': 'Cement', 'is_storable': True})
                line.quantity = 3
        with Form(self.env['contracting.daily.report']) as f:
            f.project_id = project
            with f.labor_line_ids.new() as line:
                line.workers = 2
                line.hourly_rate = 3
        with Form(self.env['contracting.subcontract']) as f:
            f.project_id = project
            f.partner_id = self.sub_partner
            f.title = 'Sub'
            with f.line_ids.new() as line:
                line.name = 'Work'
                line.unit_price = 4
        with Form(self.env['contracting.equipment']) as f:
            f.name = 'Crane'

    def test_material_request_flow(self):
        vendor = self.env['res.partner'].create({'name': 'Cement Supplier'})
        product = self.env['product.product'].create({
            'name': 'Cement bag', 'is_storable': True, 'standard_price': 20,
            'seller_ids': [Command.create({'partner_id': vendor.id, 'price': 18})],
        })
        warehouse = self.project.warehouse_id
        self.assertTrue(self.project.location_id, 'site location created with the project')
        self.env['stock.quant']._update_available_quantity(product, warehouse.lot_stock_id, 100)
        request = self.env['contracting.material.request'].create({
            'project_id': self.project.id,
            'line_ids': [Command.create({'product_id': product.id, 'quantity': 30})],
        })
        request.action_submit()
        request.action_approve()

        request.action_create_rfq()
        order = request.purchase_ids
        self.assertEqual(order.partner_id, vendor)
        self.assertEqual(order.contracting_project_id, self.project)
        self.assertEqual(order.order_line.analytic_distribution,
                         {str(self.project.analytic_account_id.id): 100})
        self.assertEqual(request.line_ids.qty_to_order, 0)
        with self.assertRaises(UserError):
            request.action_create_rfq()

        request.action_create_transfer()
        picking = request.picking_ids
        self.assertEqual(picking.location_dest_id, self.project.location_id)
        picking.move_ids.quantity = 30
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(request.line_ids.qty_issued, 30)
        self.assertEqual(self.project.cost_material, 30 * 20)

    def test_site_engineer_access(self):
        user = self.env['res.users'].create({
            'name': 'Site Eng', 'login': 'site_eng_test',
            'group_ids': [Command.set([self.env.ref('construction_contracting.group_contracting_site').id])],
        })
        other = self.env['contracting.project'].create({'name': 'Hidden', 'partner_id': self.owner.id})
        self.project.member_ids = [Command.link(user.id)]
        Project = self.env['contracting.project'].with_user(user)
        self.assertEqual(Project.search([]), self.project, 'site engineers only see their projects')
        self.assertNotIn(other, Project.search([]))
        # fields shown to them in kanban/form must not raise access errors
        Project.browse(self.project.id).read(['progress', 'time_progress', 'schedule_status',
                                              'material_request_count', 'daily_report_count'])
        Project.get_views([(False, 'form'), (False, 'kanban'), (False, 'list')])
        report = self.env['contracting.daily.report'].with_user(user).create({
            'project_id': self.project.id,
            'labor_line_ids': [Command.create({'workers': 2, 'hours': 8, 'hourly_rate': 5})],
        })
        report.action_confirm()
        self.assertEqual(self.project.cost_labor, 80)
