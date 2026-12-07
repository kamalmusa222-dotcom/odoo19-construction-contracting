from odoo import fields, models

from .contracting_config import COST_TYPES


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    contracting_cost_type = fields.Selection(
        COST_TYPES, string='Project Cost Type', default='material',
        help='How purchases of this product are classified in project job costing.')
