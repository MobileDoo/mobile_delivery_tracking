from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    mobile_tracking_policy = fields.Selection(
        [('optional', 'The driver decides'), ('off', 'Switched off')], string='Location sharing',
        config_parameter='mobile_delivery_tracking.policy', default='optional')
    mobile_tracking_reminder = fields.Boolean(
        string='Remind drivers on the road to share', config_parameter='mobile_delivery_tracking.reminder', default=True)
    mobile_tracking_max_hours = fields.Integer(
        string='Stop sharing after (hours)', config_parameter='mobile_delivery_tracking.max_hours', default=14)
    mobile_tracking_profile = fields.Selection(
        [('eco', 'Battery saver'), ('balanced', 'Balanced'), ('precise', 'Precise')], string='Default profile',
        config_parameter='mobile_delivery_tracking.profile', default='balanced')
    mobile_tracking_profile_choice = fields.Boolean(
        string='Drivers can choose the profile', config_parameter='mobile_delivery_tracking.profile_choice', default=True)

    # Balanced keeps the keys of the first version.
    mobile_tracking_interval = fields.Integer(
        string='Position every (seconds)', config_parameter='mobile_delivery_tracking.interval', default=30)
    mobile_tracking_distance = fields.Integer(
        string='or every (metres)', config_parameter='mobile_delivery_tracking.distance', default=50)
    mobile_tracking_upload_interval = fields.Integer(
        string='Send every (seconds)', config_parameter='mobile_delivery_tracking.upload_interval', default=120)
    mobile_tracking_eco_interval = fields.Integer(
        string='Battery saver: position every (seconds)', config_parameter='mobile_delivery_tracking.eco_interval', default=120)
    mobile_tracking_eco_distance = fields.Integer(
        string='Battery saver: or every (metres)', config_parameter='mobile_delivery_tracking.eco_distance', default=200)
    mobile_tracking_eco_upload_interval = fields.Integer(
        string='Battery saver: send every (seconds)', config_parameter='mobile_delivery_tracking.eco_upload_interval', default=300)
    mobile_tracking_precise_interval = fields.Integer(
        string='Precise: position every (seconds)', config_parameter='mobile_delivery_tracking.precise_interval', default=10)
    mobile_tracking_precise_distance = fields.Integer(
        string='Precise: or every (metres)', config_parameter='mobile_delivery_tracking.precise_distance', default=20)
    mobile_tracking_precise_upload_interval = fields.Integer(
        string='Precise: send every (seconds)', config_parameter='mobile_delivery_tracking.precise_upload_interval', default=60)

    mobile_tracking_min_interval = fields.Integer(
        string='Position every, at least (seconds)', config_parameter='mobile_delivery_tracking.min_interval', default=5)
    mobile_tracking_max_interval = fields.Integer(
        string='Position every, at most (seconds)', config_parameter='mobile_delivery_tracking.max_interval', default=600)
    mobile_tracking_min_distance = fields.Integer(
        string='Distance, at least (metres)', config_parameter='mobile_delivery_tracking.min_distance', default=5)
    mobile_tracking_max_distance = fields.Integer(
        string='Distance, at most (metres)', config_parameter='mobile_delivery_tracking.max_distance', default=1000)
    mobile_tracking_min_upload_interval = fields.Integer(
        string='Send every, at least (seconds)', config_parameter='mobile_delivery_tracking.min_upload_interval', default=30)
    mobile_tracking_max_upload_interval = fields.Integer(
        string='Send every, at most (seconds)', config_parameter='mobile_delivery_tracking.max_upload_interval', default=900)

    mobile_proof_requirement = fields.Selection(related='company_id.mobile_proof_requirement', readonly=False)
    mobile_proof_max_photos = fields.Integer(
        string='Photos per stop, at most', config_parameter='mobile_delivery_tracking.max_photos', default=5)
    mobile_proof_max_videos = fields.Integer(
        string='Videos per stop, at most', config_parameter='mobile_delivery_tracking.max_videos', default=2)
    mobile_proof_max_video_seconds = fields.Integer(
        string='Video length, at most (seconds)', config_parameter='mobile_delivery_tracking.max_video_seconds', default=30)
    mobile_proof_max_video_mb = fields.Integer(
        string='Video size, at most (MB)', config_parameter='mobile_delivery_tracking.max_video_mb', default=50,
        help='The reverse proxy in front of Odoo must accept uploads at least this big (nginx: client_max_body_size).')
    mobile_proof_photo_retention_days = fields.Integer(
        string='Keep photos (days)', config_parameter='mobile_delivery_tracking.photo_retention_days', default=365)
    mobile_proof_video_retention_days = fields.Integer(
        string='Keep videos (days)', config_parameter='mobile_delivery_tracking.video_retention_days', default=90)
    mobile_tracking_arrive_radius = fields.Integer(
        string='Arrived when within (metres)', config_parameter='mobile_delivery_tracking.arrive_radius', default=100,
        help='A stop "to do" becomes "arrived" when the vehicle, standing almost still, is this close to it. 0: never.')
    mobile_tracking_retention_days = fields.Integer(
        string='Keep full tracks (days)', config_parameter='mobile_delivery_tracking.retention_days', default=90)
    mobile_tracking_consent_text = fields.Char(
        string='Consent text', config_parameter='mobile_delivery_tracking.consent_text',
        help='Shown to the driver before the first sharing. Empty: the standard text. Changing it asks every driver again.')

    def set_values(self):
        icp = self.env['ir.config_parameter'].sudo()
        before = (icp.get_param('mobile_delivery_tracking.consent_text') or '').strip()
        super().set_values()
        if (icp.get_param('mobile_delivery_tracking.consent_text') or '').strip() != before:
            version = int(icp.get_param('mobile_delivery_tracking.consent_version') or 1)
            icp.set_param('mobile_delivery_tracking.consent_version', version + 1)
