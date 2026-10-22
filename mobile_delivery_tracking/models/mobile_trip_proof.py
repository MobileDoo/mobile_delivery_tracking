import logging
from datetime import timedelta

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

PROOF_RULES = [
    ('none', 'Not required'),
    ('any', 'A photo or a video'),
    ('photo', 'A photo'),
    ('video', 'A video'),
]


def sniff(data):
    """What a file really is, from its first bytes (never from what the phone says): (kind, mimetype) or None."""
    head = bytes(data[:16])
    if head[:3] == b'\xff\xd8\xff':
        return 'photo', 'image/jpeg'
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'photo', 'image/png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'photo', 'image/webp'
    if head[4:8] == b'ftyp':
        # MP4 / QuickTime ("qt  "): what phones record. Browsers play MP4 (H.264); iPhone HEVC may need Safari.
        return 'video', 'video/quicktime' if head[8:12] == b'qt  ' else 'video/mp4'
    return None


class MobileTripStopProof(models.Model):
    """A photo or a video the driver took when delivering a stop: the proof of delivery."""
    _name = 'mobile.trip.stop.proof'
    _description = 'Delivery Proof'
    _order = 'stop_id, taken_at, id'

    stop_id = fields.Many2one('mobile.trip.stop', required=True, ondelete='cascade', index=True)
    trip_id = fields.Many2one(related='stop_id.trip_id', store=True, index=True)
    kind = fields.Selection([('photo', 'Photo'), ('video', 'Video')], required=True)
    # Stored in the filestore (an attachment), not in the table.
    file = fields.Binary(required=True, attachment=True)
    file_name = fields.Char()
    mimetype = fields.Char(readonly=True)
    file_size = fields.Integer(string='Size (bytes)', readonly=True)
    duration = fields.Float(string='Duration (s)', readonly=True, help='Videos only.')
    taken_at = fields.Datetime(required=True, default=fields.Datetime.now)
    latitude = fields.Float(digits=(10, 7), help='Where it was taken, when the phone knew (optional).')
    longitude = fields.Float(digits=(10, 7))
    located = fields.Boolean(compute='_compute_located')
    user_id = fields.Many2one('res.users', string='Taken by', default=lambda self: self.env.user)
    client_id = fields.Char(index=True, help='Chosen by the phone: sending the same file again changes nothing.')

    def init(self):
        self.env.cr.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS mobile_trip_stop_proof_client_uniq ON {self._table} (stop_id, client_id)"
            " WHERE client_id IS NOT NULL")

    @api.depends('latitude', 'longitude')
    def _compute_located(self):
        for proof in self:
            proof.located = bool(proof.latitude or proof.longitude)

    def action_open_file(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'target': 'new',
                'url': f'/web/content/{self._name}/{self.id}/file/{self.file_name or "proof"}'}

    @api.model
    def _cron_purge(self):
        """Delete the files older than the retention of their kind (Settings > Mobile > Delivery Tracking)."""
        icp = self.env['ir.config_parameter'].sudo()
        for kind, key, default in (('photo', 'photo_retention_days', 365), ('video', 'video_retention_days', 90)):
            try:
                days = int(icp.get_param(f'mobile_delivery_tracking.{key}') or default)
            except ValueError:
                days = default
            if days <= 0:
                continue
            old = self.search([('kind', '=', kind), ('taken_at', '<', fields.Datetime.now() - timedelta(days=days))])
            if old:
                _logger.info('Deleting %s delivery %ss older than %s days', len(old), kind, days)
                old.unlink()


class MobileTripStop(models.Model):
    _inherit = 'mobile.trip.stop'

    proof_ids = fields.One2many('mobile.trip.stop.proof', 'stop_id', string='Proofs of delivery')
    proof_count = fields.Integer(compute='_compute_proof_count', store=True)
    proof_rule = fields.Selection(
        [('default', 'Company setting')] + PROOF_RULES, string='Proof required', default='default', required=True,
        help='What the driver must add before marking this stop delivered. "Company setting": Settings > Mobile.')

    @api.depends('proof_ids')
    def _compute_proof_count(self):
        for stop in self:
            stop.proof_count = len(stop.proof_ids)

    def _proof_rule(self):
        """What the driver must add to deliver this stop: none, any, photo or video."""
        self.ensure_one()
        if self.proof_rule != 'default':
            return self.proof_rule
        return self.trip_id.company_id.mobile_proof_requirement or 'none'

    def _proof_missing(self):
        """True when the rule asks for a proof the stop does not have yet."""
        self.ensure_one()
        rule = self._proof_rule()
        kinds = set(self.proof_ids.mapped('kind'))
        return {'none': False, 'any': not kinds, 'photo': 'photo' not in kinds, 'video': 'video' not in kinds}[rule]


class MobileTrip(models.Model):
    _inherit = 'mobile.trip'

    proof_ids = fields.One2many('mobile.trip.stop.proof', 'trip_id', string='Proofs of delivery')


class ResCompany(models.Model):
    _inherit = 'res.company'

    mobile_proof_requirement = fields.Selection(
        PROOF_RULES, string='Proof of delivery', default='none', required=True,
        help='What drivers must add before marking a stop delivered. Each stop can ask for something else.')
