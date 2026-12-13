from odoo import _, api, models


class MobileApi(models.AbstractModel):
    _inherit = 'mobile.api'

    @api.model
    def _mobile_features(self):
        return super()._mobile_features() + ['trips']

    @api.model
    def _mobile_access(self):
        access = super()._mobile_access()
        user = self.env.user
        capabilities = {
            'drive': user.has_group('mobile_delivery_tracking.group_driver'),
            'dispatch': user.has_group('mobile_delivery_tracking.group_dispatcher'),
        }
        if any(capabilities.values()):
            access['trips'] = capabilities
            if capabilities['dispatch']:
                access.setdefault('dashboard', {})['view'] = True  # the overview shows what they can manage
        return access

    @api.model
    def _mobile_list_versions(self, keys):
        versions = super()._mobile_list_versions(keys)
        if 'trips.mine' in keys and self._mobile_can('trips', 'drive'):
            versions['trips.mine'] = self.env['mobile.trip.service']._version()
        return versions

    @api.model
    def _mobile_home_tiles(self):
        return super()._mobile_home_tiles() + [
            {'key': 'trips', 'label': _('My trips'), 'feature': 'trips', 'capability': 'drive', 'sequence': 25},
        ]

    @api.model
    def _mobile_home_shortcuts(self):
        return super()._mobile_home_shortcuts() + [
            {'key': 'trips', 'label': _('My trips'), 'feature': 'trips', 'capability': 'drive'},
        ]

    @api.model
    def _mobile_home_tabs(self):
        return super()._mobile_home_tabs() + [
            {'key': 'trips', 'label': _('Trips'), 'feature': 'trips', 'capability': 'drive', 'sequence': 25},
        ]
