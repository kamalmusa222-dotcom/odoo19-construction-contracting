# Construction Contracting for Odoo 19

`construction_contracting` is a complete contracting module for Odoo 19 (Community), with an Arabic translation.

## Features

- **Projects**: kanban by stage, physical vs time progress, schedule status (on track / at risk / delayed). Each project gets its own analytic account and site stock location.
- **Bill of Quantities**: sections, notes and items with a selling rate, an estimated cost and a cost type (materials, labour, equipment, subcontracting, overheads).
- **Variation orders**: add items, change quantities (negative = omission), update the revised contract value and extend the completion date.
- **Owner progress invoices (interim payment certificates)**: previous, current and cumulative quantities, entered by quantity or percentage. Retention, capped advance-payment recovery and other deductions are applied, then a customer invoice is generated. Also covers advance-payment invoices and retention release.
- **Subcontractors**: agreements and progress bills that generate vendor bills, with advance and retention handling.
- **Site operations**: material requests turn into RFQs per vendor or internal transfers to the site. Includes an equipment register with maintenance reminders, and daily site reports (weather, manpower, equipment hours, HSE, photos).
- **Job costing**: actual costs come from analytic lines (vendor bills, site transfers, labour, equipment). A budget-vs-actual report breaks them down by cost type.
- **Dashboard** (OWL), PDF reports (payment certificate, project summary, daily report).
- **Security**: Site Engineer (own projects only), Project Engineer / QS, Manager (approvals, invoicing, settings), plus multi-company rules.

## Installation

1. Copy `construction_contracting` into your addons path.
2. Update the apps list and install **Construction Contracting**.
   Dependencies: `account`, `purchase_stock`, `hr`, `analytic`, `mail`.
3. Go to **Contracting → Configuration → Settings** and set the retention and advance-payment accounts. Use balance-sheet accounts, not receivable/payable types.

## Costing note

Storable products are charged to a project when they are transferred to its site location, not on the vendor bill, so they are never counted twice. Services and consumables are charged through vendor bills that carry the project's analytic account.

## Tests

```
odoo -d <test_db> -i construction_contracting --test-tags=/construction_contracting --stop-after-init
```

## License

LGPL-3
