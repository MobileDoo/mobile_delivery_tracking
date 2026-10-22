from datetime import timedelta

from odoo import api, fields, models

END_REASONS = [
    ('manual', 'The driver switched it off'),
    ('trip_finished', 'The trip ended'),
    ('logout', 'The driver signed out'),
    ('max_hours', 'Time limit reached'),
    ('permission', 'Location permission withdrawn'),
    ('replaced', 'Another trip started sharing'),
    ('admin', 'Closed by an administrator'),
]
# What the phone may report itself; the others are decided by the server.
PHONE_REASONS = ('manual', 'logout', 'permission', 'max_hours')


class MobileTripShare(models.Model):
    """A session of location sharing: the driver switched it on, so the server accepts positions.

    Without an open session of the driver for the trip, no position is stored. The rows are also
    the record of who shared what, when, and how it ended.
    """
    _name = 'mobile.trip.share'
    _description = 'Location Sharing Session'
    _order = 'started_at desc, id desc'

    trip_id = fields.Many2one('mobile.trip', required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', string='Driver', required=True, index=True)
    started_at = fields.Datetime(required=True, default=fields.Datetime.now, readonly=True)
    ended_at = fields.Datetime(readonly=True)
    active_session = fields.Boolean(string='Open', compute='_compute_active_session', store=True, index=True)
    end_reason = fields.Selection(END_REASONS, readonly=True)
    profile = fields.Selection([('eco', 'Battery saver'), ('balanced', 'Balanced'), ('precise', 'Precise')],
                               required=True, default='balanced')
    interval = fields.Integer(string='Position every (seconds)')
    distance = fields.Integer(string='or every (metres)')
    upload_interval = fields.Integer(string='Send every (seconds)')
    consent_version = fields.Integer(help='Version of the consent text the driver accepted before sharing.')

    @api.depends('ended_at')
    def _compute_active_session(self):
        for share in self:
            share.active_session = not share.ended_at

    def _close(self, reason):
        """End the open sessions of these records; returns how many were open."""
        opened = self.filtered(lambda s: not s.ended_at)
        if opened:
            opened.write({'ended_at': fields.Datetime.now(), 'end_reason': reason})
        return len(opened)

    @api.model
    def _open_for(self, trip, user=None):
        return self.search([('trip_id', '=', trip.id), ('user_id', '=', (user or self.env.user).id),
                            ('ended_at', '=', False)], limit=1)

    @api.model
    def _cron_close_stale(self):
        """Close sessions past the time limit, or of a trip that is not on the road anymore."""
        limit = self.env['mobile.trip.service']._tracking_settings()['max_hours']
        stale = self.search([('ended_at', '=', False)]).filtered(
            lambda s: s.trip_id.state != 'running' or s.started_at + timedelta(hours=limit) < fields.Datetime.now())
        for share in stale:
            share._close('trip_finished' if share.trip_id.state != 'running' else 'max_hours')
        return len(stale)


class MobileTrip(models.Model):
    _inherit = 'mobile.trip'

    share_ids = fields.One2many('mobile.trip.share', 'trip_id', string='Location sharing')
    sharing = fields.Boolean(compute='_compute_sharing', search='_search_sharing',
                             help='The driver is sharing the position of this trip right now.')

    def _compute_sharing(self):
        opened = {share.trip_id.id for share in self.env['mobile.trip.share'].sudo().search(
            [('trip_id', 'in', self.ids), ('ended_at', '=', False)])}
        for trip in self:
            trip.sharing = trip.id in opened

    def _search_sharing(self, operator, value):
        opened = self.env['mobile.trip.share'].sudo().search([('ended_at', '=', False)]).trip_id.ids
        # Odoo may hand over ('in', [True]) for ('=', True): look at what is searched, not at the spelling.
        wants_sharing = any(value) if isinstance(value, (list, tuple, set)) else bool(value)
        if operator in ('!=', 'not in'):
            wants_sharing = not wants_sharing
        return [('id', 'in' if wants_sharing else 'not in', opened)]

    def write(self, vals):
        result = super().write(vals)
        # The trip left the road (finished, cancelled, back to planned): nobody shares its position anymore.
        if vals.get('state') and vals['state'] != 'running':
            self.env['mobile.trip.share'].sudo().search(
                [('trip_id', 'in', self.ids), ('ended_at', '=', False)])._close('trip_finished')
        return result


class ResUsers(models.Model):
    _inherit = 'res.users'

    mobile_tracking_consent_at = fields.Datetime(string='Location consent given at', readonly=True, copy=False)
    mobile_tracking_consent_version = fields.Integer(string='Location consent version', readonly=True, copy=False)
