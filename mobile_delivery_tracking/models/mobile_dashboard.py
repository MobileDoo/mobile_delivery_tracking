from odoo import _, api, models


class MobileDashboardService(models.AbstractModel):
    _inherit = 'mobile.dashboard.service'

    @api.model
    def _card_defs(self):
        return super()._card_defs() + [
            {'key': 'trips_running', 'section': 'stock', 'feature': 'trips', 'capability': 'dispatch',
             'build': '_card_trips_running'},
        ]

    @api.model
    def _card_trips_running(self):
        return self._count_card('mobile.trip', [('state', '=', 'running')], _('Trips on the road'), 'truck-fast',
                                'indigo')
