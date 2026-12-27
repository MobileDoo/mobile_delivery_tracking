import hashlib
import json
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.binary import BinaryBytes

from odoo.addons.mobile_connector.controllers.utils import MobileApiError

from .mobile_trip import write_checked
from .mobile_trip_point import haversine_km
from .mobile_trip_proof import PROOF_RULES, sniff
from .mobile_trip_share import PHONE_REASONS

MAX_POINTS = 500
# (interval s, distance m, upload interval s) of each profile, and the lowest / highest value a driver can end up with.
PROFILE_DEFAULTS = {'eco': (120, 200, 300), 'balanced': (30, 50, 120), 'precise': (10, 20, 60)}
LIMITS = {'interval': (5, 600), 'distance': (5, 1000), 'upload_interval': (30, 900)}
# Points of a finished trip still sent by the phone (offline queue) are accepted for this long.
LATE_POINTS = timedelta(hours=12)
PHOTO_MAX_BYTES = 10 * 1024 * 1024
# A fix good enough, and a vehicle that (almost) stands still, to say it has arrived.
ARRIVE_MAX_ACCURACY = 60  # metres
ARRIVE_MAX_SPEED = 10  # km/h


class MobileTripService(models.AbstractModel):
    """What the driver's app reads and does: today's trips, start/finish, stops, batches of positions."""
    _name = 'mobile.trip.service'
    _description = 'Mobile Trip Service'

    @api.model
    def _tracking_settings(self):
        """Settings of Settings > Mobile > Delivery Tracking, each number kept inside its limits."""
        icp = self.env['ir.config_parameter'].sudo()

        def number(key, default):
            try:
                return max(int(icp.get_param(f'mobile_delivery_tracking.{key}') or default), 1)
            except ValueError:
                return default

        def flag(key, default):
            value = icp.get_param(f'mobile_delivery_tracking.{key}')
            return default if value in (None, '') else value not in ('0', 'False', 'false')

        limits = {name: (number(f'min_{name}', low), max(number(f'max_{name}', high), number(f'min_{name}', low)))
                  for name, (low, high) in LIMITS.items()}
        profiles = {}
        for profile, defaults in PROFILE_DEFAULTS.items():
            prefix = '' if profile == 'balanced' else f'{profile}_'  # "balanced" keeps the keys of 1.x
            profiles[profile] = {name: min(max(number(prefix + name, default), limits[name][0]), limits[name][1])
                                 for name, default in zip(LIMITS, defaults)}
        default = icp.get_param('mobile_delivery_tracking.profile') or 'balanced'
        return {
            'policy': 'off' if icp.get_param('mobile_delivery_tracking.policy') == 'off' else 'optional',
            'reminder': flag('reminder', True),
            'max_hours': number('max_hours', 14),
            'profile': default if default in profiles else 'balanced',
            'can_choose': flag('profile_choice', True),
            'profiles': profiles,
        }

    @api.model
    def _effective_profile(self, requested=None):
        """The profile the phone runs with: the driver's choice if allowed, else the default one; always inside the limits."""
        settings = self._tracking_settings()
        profile = requested if settings['can_choose'] and requested in settings['profiles'] else settings['profile']
        return dict(settings['profiles'][profile], profile=profile)

    @api.model
    def _default_consent_text(self, hours, days):
        """What the driver reads before sharing (translated); the administrator can replace it in the settings."""
        return _(
            "Share my location\n\n"
            "When you switch sharing on during a trip, this app sends the position of your phone (where it is, how precise it is, "
            "how fast it moves) to your company's Odoo, as often as the profile you choose says. It stops when you switch it off, "
            "when the trip ends, when you sign out, or after %(hours)s hours.\n\n"
            "The dispatchers of your company see it on the live map to follow the deliveries. Detailed positions are kept %(days)s days, "
            "then reduced to a rough track.\n\n"
            "Nothing is sent when sharing is off or when you have no trip on the road. You can switch it off at any time on the trip screen.",
            hours=hours, days=days)

    @api.model
    def _consent_data(self):
        """The consent text the driver must accept before sharing, and whether this user did."""
        icp = self.env['ir.config_parameter'].sudo()
        try:
            version = max(int(icp.get_param('mobile_delivery_tracking.consent_version') or 1), 1)
        except ValueError:
            version = 1
        settings = self._tracking_settings()
        text = (icp.get_param('mobile_delivery_tracking.consent_text') or '').strip() or self._default_consent_text(
            settings['max_hours'], int(icp.get_param('mobile_delivery_tracking.retention_days') or 90))
        user = self.env.user.sudo()
        return {
            'version': version,
            'text': text,
            'accepted': user.mobile_tracking_consent_version == version and bool(user.mobile_tracking_consent_at),
        }

    @api.model
    def _proof_limits(self):
        """How many photos / videos a stop takes, and how big a video may be (Settings > Mobile > Delivery Tracking)."""
        icp = self.env['ir.config_parameter'].sudo()

        def number(key, default):
            try:
                return max(int(icp.get_param(f'mobile_delivery_tracking.{key}') or default), 1)
            except ValueError:
                return default
        return {
            'max_photos': number('max_photos', 5),
            'max_videos': number('max_videos', 2),
            'max_video_seconds': number('max_video_seconds', 30),
            'max_video_mb': number('max_video_mb', 50),
        }

    @api.model
    def _tracking_config(self):
        """What the app needs to offer sharing: the policy, the profiles, the consent. interval/distance/upload_interval
        are the values of the default profile (what 1.x apps read)."""
        settings = self._tracking_settings()
        default = settings['profiles'][settings['profile']]
        return {
            'interval': default['interval'],
            'distance': default['distance'],
            'upload_interval': default['upload_interval'],
            'policy': settings['policy'],
            'reminder': settings['reminder'],
            'max_hours': settings['max_hours'],
            'profile': settings['profile'],
            'can_choose': settings['can_choose'],
            'profiles': settings['profiles'],
            'consent': self._consent_data(),
            'proof': self._proof_limits(),
        }

    @api.model
    def _my_trips(self):
        """The driver's trips to work on: on the road, planned (today or late), finished today."""
        today = fields.Date.context_today(self)
        return self.env['mobile.trip'].search([
            ('driver_id', '=', self.env.uid),
            '|', ('state', '=', 'running'),
            '|', '&', ('state', '=', 'draft'), ('date', '<=', today),
            '&', ('state', 'in', ('done', 'cancel')), ('date', '=', today),
        ], order='date, id')

    @api.model
    def _version(self):
        trips = self._my_trips()
        rows = [(t.id, str(t.write_date), [(s.id, str(s.write_date)) for s in t.stop_ids]) for t in trips]
        return hashlib.sha1(json.dumps([str(fields.Date.context_today(self)), rows]).encode()).hexdigest()[:16]

    @api.model
    def _sharing_data(self, share):
        if not share:
            return False
        return {
            'since': fields.Datetime.to_string(share.started_at),
            'profile': share.profile,
            'interval': share.interval,
            'distance': share.distance,
            'upload_interval': share.upload_interval,
            'expires_at': fields.Datetime.to_string(share.started_at + timedelta(hours=self._tracking_settings()['max_hours'])),
        }

    @api.model
    def _next_stop_data(self, trip):
        stop = trip.stop_ids.filtered(lambda s: s.state in ('pending', 'arrived'))[:1]
        return {'id': stop.id, 'name': stop.name, 'address': stop.address or False} if stop else False

    @api.model
    def _trip_data(self, trip, stops=True, share=None):
        if share is None:
            share = self.env['mobile.trip.share']._open_for(trip)
        data = {
            'id': trip.id,
            'name': trip.name,
            'date': fields.Date.to_string(trip.date),
            'state': trip.state,
            'vehicle': trip.vehicle or False,
            'note': trip.note or False,
            'started_at': fields.Datetime.to_string(trip.started_at) if trip.started_at else False,
            'ended_at': fields.Datetime.to_string(trip.ended_at) if trip.ended_at else False,
            'distance_km': round(trip.distance_km, 2),
            'stop_count': trip.stop_count,
            'stop_done_count': trip.stop_done_count,
            'sharing': self._sharing_data(share),
            # What the driver heads for: the list shows it, so the card says more than the code of the trip.
            'next_stop': self._next_stop_data(trip),
        }
        if stops:
            data['stops'] = [{
                'id': stop.id,
                'name': stop.name,
                'address': stop.address or False,
                'phone': stop.phone or False,
                'latitude': stop.latitude or False,
                'longitude': stop.longitude or False,
                'state': stop.state,
                'arrived_at': fields.Datetime.to_string(stop.arrived_at) if stop.arrived_at else False,
                'done_at': fields.Datetime.to_string(stop.done_at) if stop.done_at else False,
                'note': stop.note or False,
                'proof_rule': stop._proof_rule(),
                'proof_missing': stop._proof_missing(),
                'proofs': [{
                    'id': proof.id,
                    'kind': proof.kind,
                    'taken_at': fields.Datetime.to_string(proof.taken_at),
                    'size': proof.file_size,
                    'duration': proof.duration or False,
                } for proof in stop.proof_ids],
            } for stop in trip.stop_ids]
            data['tracking'] = self._tracking_config()
        return data

    @api.model
    def _get(self, trip_id):
        trip = self.env['mobile.trip'].browse(int(trip_id)).exists()
        # The app is for the driver: dispatchers follow trips in Odoo.
        if not trip or trip.driver_id != self.env.user:
            raise UserError(_('This trip is not yours.'))
        return trip

    @api.model
    def _list(self):
        trips = self._my_trips()
        shares = {share.trip_id.id: share for share in self.env['mobile.trip.share'].search(
            [('trip_id', 'in', trips.ids), ('user_id', '=', self.env.uid), ('ended_at', '=', False)])}
        return {'trips': [self._trip_data(t, stops=False, share=shares.get(t.id, self.env['mobile.trip.share']))
                          for t in trips], 'version': self._version()}

    @api.model
    def _start(self, trip_id):
        trip = self._get(trip_id)
        trip.action_start()
        return self._trip_data(trip)

    @api.model
    def _finish(self, trip_id):
        trip = self._get(trip_id)
        trip.action_finish()
        return self._trip_data(trip)

    @api.model
    def _set_stop(self, trip_id, stop_id, state, note=None):
        trip = self._get(trip_id)
        stop = trip.stop_ids.filtered(lambda s: s.id == int(stop_id))
        if not stop:
            raise UserError(_('This stop is not on the trip.'))
        if trip.state != 'running':
            raise UserError(_('Start the trip first.'))
        if state not in ('pending', 'arrived', 'done', 'failed'):
            raise UserError(_('Unknown stop state: %s', state))
        if state == 'failed' and not (note or '').strip():
            raise UserError(_('Say why it could not be delivered.'))
        if state == 'done' and stop._proof_missing():
            raise UserError(_('Add the proof of delivery first: %s.', dict(PROOF_RULES)[stop._proof_rule()].lower()))
        now = fields.Datetime.now()
        vals = {'state': state}
        if state == 'arrived':
            vals['arrived_at'] = now
        elif state in ('done', 'failed'):
            # Marked again (a note added after the delivery): the time of the delivery stays.
            vals['done_at'] = stop.done_at if stop.state == state and stop.done_at else now
            vals['arrived_at'] = stop.arrived_at or now
        else:
            vals.update(arrived_at=False, done_at=False)
        if note is not None:
            vals['note'] = note
        write_checked(stop, vals)  # state and times: the module writes them, not the driver
        return self._trip_data(trip)

    @api.model
    def _consent(self, version):
        """The driver accepted the consent text of this version (the app shows the current one)."""
        current = self._consent_data()['version']
        if int(version or 0) != current:
            raise MobileApiError('conflict', _('The text changed: read it again.'), status=409)
        self.env.user.sudo().write({'mobile_tracking_consent_at': fields.Datetime.now(),
                                    'mobile_tracking_consent_version': current})
        return {'consent': self._consent_data()}

    @api.model
    def _share_start(self, trip_id, profile=None):
        """Open a sharing session: from now on the server accepts positions of this trip from this driver."""
        trip = self._get(trip_id)
        settings = self._tracking_settings()
        if settings['policy'] == 'off':
            raise UserError(_('Location sharing is switched off by your company.'))
        if trip.state != 'running':
            raise UserError(_('Start the trip first.'))
        consent = self._consent_data()
        if not consent['accepted']:
            raise UserError(_('Accept the location sharing text first.'))
        shares = self.env['mobile.trip.share'].sudo()
        existing = shares._open_for(trip)
        # Another open session of this driver (an older trip, a second phone) ends: one position stream per driver.
        shares.search([('user_id', '=', self.env.uid), ('ended_at', '=', False), ('id', '!=', existing.id)])._close('replaced')
        values = self._effective_profile(profile)
        if existing:
            existing.write({key: values[key] for key in ('profile', 'interval', 'distance', 'upload_interval')})
            share = existing
        else:
            share = shares.create(dict(
                {key: values[key] for key in ('profile', 'interval', 'distance', 'upload_interval')},
                trip_id=trip.id, user_id=self.env.uid, consent_version=consent['version']))
        return self._trip_data(trip, share=share)

    @api.model
    def _share_stop(self, trip_id, reason='manual'):
        trip = self._get(trip_id)
        share = self.env['mobile.trip.share'].sudo()._open_for(trip)
        share._close(reason if reason in PHONE_REASONS else 'manual')
        return self._trip_data(trip)

    @api.model
    def _add_proof(self, trip_id, stop_id, data, client_id, kind=None, taken_at=None, latitude=None, longitude=None,
                   duration=None, file_name=None):
        """Keep a photo or a video of a delivery; sending the same `client_id` again returns the trip unchanged."""
        trip = self._get(trip_id)
        stop = trip.stop_ids.filtered(lambda s: s.id == int(stop_id))
        if not stop:
            raise UserError(_('This stop is not on the trip.'))
        # On the road, or just finished (the phone sends what it kept offline).
        if trip.state == 'draft' or (trip.state in ('done', 'cancel')
                                     and (trip.ended_at or datetime.min) + LATE_POINTS < fields.Datetime.now()):
            raise UserError(_('Start the trip first.'))
        client_id = str(client_id or '').strip()[:64]
        if not client_id:
            raise UserError(_('Send a client_id: it makes a second try harmless.'))
        proofs = self.env['mobile.trip.stop.proof'].sudo()
        if proofs.search_count([('stop_id', '=', stop.id), ('client_id', '=', client_id)]):
            return self._trip_data(trip)
        found = sniff(data) if data else None
        if not found:
            raise UserError(_('This file is not a photo (JPEG, PNG, WebP) or a video (MP4, MOV).'))
        real_kind, mimetype = found
        if kind and kind != real_kind:
            raise UserError(_('The file is a %(real)s, not a %(asked)s.', real=real_kind, asked=kind))
        limits = self._proof_limits()
        if real_kind == 'video':
            if len(data) > limits['max_video_mb'] * 1024 * 1024:
                raise UserError(_('The video is too big: at most %s MB.', limits['max_video_mb']))
            try:
                length = float(duration or 0)
            except (TypeError, ValueError):
                length = 0.0
            if length > limits['max_video_seconds'] + 1:  # a second of slack: phones round
                raise UserError(_('The video is too long: at most %s seconds.', limits['max_video_seconds']))
        elif len(data) > PHOTO_MAX_BYTES:
            raise UserError(_('The photo is too big: at most %s MB.', PHOTO_MAX_BYTES // (1024 * 1024)))
        count = proofs.search_count([('stop_id', '=', stop.id), ('kind', '=', real_kind)])
        if count >= limits['max_photos' if real_kind == 'photo' else 'max_videos']:
            raise UserError(_('This stop already has the photos it can take.') if real_kind == 'photo'
                            else _('This stop already has the videos it can take.'))
        values = {
            'stop_id': stop.id, 'kind': real_kind, 'file': BinaryBytes(data), 'mimetype': mimetype,
            'file_size': len(data), 'client_id': client_id, 'user_id': self.env.uid,
            'file_name': (file_name or f'{trip.name}-{stop.id}-{client_id}').replace('/', '_')[:100],
            'duration': length if real_kind == 'video' else 0.0,
        }
        if real_kind == 'video' and '.' not in values['file_name']:
            values['file_name'] += '.mp4' if mimetype == 'video/mp4' else '.mov'
        try:
            moment = datetime.utcfromtimestamp(float(taken_at)) if taken_at else None
        except (TypeError, ValueError, OverflowError, OSError):
            moment = None
        if moment and moment <= fields.Datetime.now() + timedelta(minutes=5):
            values['taken_at'] = moment
        try:
            lat, lng = float(latitude), float(longitude)
            if -90 <= lat <= 90 and -180 <= lng <= 180 and (lat or lng):
                values.update(latitude=lat, longitude=lng)
        except (TypeError, ValueError):
            pass
        proofs.create(values)
        return self._trip_data(trip)

    @api.model
    def _add_points(self, trip_id, points):
        """A batch from the phone: [[unix seconds, lat, lng, accuracy m, speed km/h], ...]."""
        if not isinstance(points, list) or len(points) > MAX_POINTS:
            raise UserError(_('Send at most %s positions at a time.', MAX_POINTS))
        trip = self.env['mobile.trip'].browse(int(trip_id)).exists()
        if not trip or trip.driver_id != self.env.user:
            return {'stored': 0, 'closed': True}  # deleted or reassigned: the phone drops these points
        trip = trip.sudo()
        # The server is the gate: positions are kept only inside a sharing session the driver opened.
        share = self.env['mobile.trip.share'].sudo()._open_for(trip)
        if share and share.started_at + timedelta(hours=self._tracking_settings()['max_hours']) < fields.Datetime.now():
            share._close('max_hours')
            share = share.browse()
        if not share or trip.state != 'running':
            # A trip finished less than LATE_POINTS ago still takes the queue the phone could not send before the end,
            # but only from a session that was open when the trip ended.
            late = self.env['mobile.trip.share'].sudo().search(
                [('trip_id', '=', trip.id), ('user_id', '=', self.env.uid), ('ended_at', '!=', False)],
                order='ended_at desc', limit=1)
            if not (late and trip.state in ('done', 'cancel') and late.end_reason == 'trip_finished'):
                return {'stored': 0, 'closed': True}
        if trip.state == 'draft' or (trip.state in ('done', 'cancel')
                                     and (trip.ended_at or datetime.min) + LATE_POINTS < fields.Datetime.now()):
            return {'stored': 0, 'closed': True}
        parsed, until = [], (trip.ended_at or datetime.max)
        for point in points:
            try:
                at = datetime.utcfromtimestamp(float(point[0]))
                lat, lng = float(point[1]), float(point[2])
                accuracy = float(point[3]) if len(point) > 3 and point[3] is not None else None
                speed = float(point[4]) if len(point) > 4 and point[4] is not None else None
            except (TypeError, ValueError, IndexError, OverflowError, OSError):
                continue
            if -90 <= lat <= 90 and -180 <= lng <= 180 and (lat or lng) and at <= until:
                parsed.append((at, lat, lng, accuracy, speed))
        stored = self.env['mobile.trip.point'].sudo()._insert_batch(trip, parsed)
        if stored and trip.state == 'running':
            self._auto_arrive(trip, parsed)
        return {'stored': stored, 'closed': trip.state != 'running'}

    @api.model
    def _auto_arrive(self, trip, points):
        """The vehicle stopped next to a stop still "to do": mark it arrived, as the driver would (one tap less).

        Looks at the latest position of the batch only: close enough (the radius of the settings, 0 = off), a decent
        fix and almost standing still, so that driving past a customer does not count. Done in the background, with the
        screen off. Never touches a stop already arrived, delivered or not delivered.
        """
        try:
            radius = int(self.env['ir.config_parameter'].sudo().get_param('mobile_delivery_tracking.arrive_radius') or 100)
        except ValueError:
            radius = 100
        if radius <= 0 or not points:
            return False
        at, lat, lng, accuracy, speed = max(points, key=lambda p: p[0])
        if (accuracy is not None and accuracy > ARRIVE_MAX_ACCURACY) or (speed is not None and speed > ARRIVE_MAX_SPEED):
            return False
        nearest, best = None, radius
        for stop in trip.stop_ids.filtered(lambda s: s.state == 'pending' and (s.latitude or s.longitude)):
            metres = haversine_km(lat, lng, stop.latitude, stop.longitude) * 1000
            if metres <= best:
                nearest, best = stop, metres
        if not nearest:
            return False
        nearest.write({'state': 'arrived', 'arrived_at': at})
        return nearest
