{
    'name': 'Construction Contracting',
    'summary': 'Contracting projects: BOQ, variation orders, owner progress invoices, '
               'subcontractors, site materials, equipment, daily reports and job costing',
    'description': """
Construction Contracting
========================
* Projects with stages, site stock location and an analytic account per project
* Bill of Quantities (BOQ) with sections, selling price and estimated cost per cost type
* Variation orders that update the BOQ and the revised contract value
* Owner progress invoices (payment certificates): previous / current / cumulative
  quantities, retention, advance recovery, other deductions, customer invoice
* Advance-payment invoices and retention release
* Subcontract agreements and subcontractor progress bills (vendor bills)
* Site material requests to RFQs and internal transfers to the site
* Equipment register, daily site reports with labour and equipment costs
* Job costing on analytic accounting: budget vs actual by cost type
* Dashboard, PDF certificates and project summary report
    """,
    'version': '19.0.1.0.0',
    'category': 'Services/Construction',
    'author': 'Kamal',
    'license': 'LGPL-3',
    'depends': ['account', 'purchase_stock', 'hr', 'analytic', 'mail'],
    'data': [
        'security/construction_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/contracting_data.xml',
        'views/contracting_project_views.xml',
        'views/contracting_boq_views.xml',
        'views/contracting_variation_views.xml',
        'views/contracting_progress_invoice_views.xml',
        'views/contracting_subcontract_views.xml',
        'views/contracting_material_request_views.xml',
        'views/contracting_equipment_views.xml',
        'views/contracting_daily_report_views.xml',
        'views/contracting_cost_report_views.xml',
        'views/contracting_config_views.xml',
        'views/purchase_views.xml',
        'views/res_config_settings_views.xml',
        'report/certificate_report.xml',
        'report/project_summary_report.xml',
        'views/contracting_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_contracting/static/src/dashboard/*',
        ],
    },
    'installable': True,
    'application': True,
}
