import base64
import binascii

from odoo import fields, http
from odoo.http import request

from odoo.addons.mobile_connector.controllers.utils import MobileApiError, mobile_route, require_access


def _trip_id(payload, key='id'):
    try:
        return int(payload[key])
    except (KeyError, TypeError, ValueError):
        raise MobileApiError('bad_request', f'{key} is required')


class MobileTripController(http.Controller):
    """The driver's trips. Positions come in batches from the phone's background service."""

    @mobile_route('/mobile/api/v1/trips/list')
    def list(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._list()

    @mobile_route('/mobile/api/v1/trips/get')
    def get(self, payload):
        require_access('trips', 'drive')
        service = request.env['mobile.trip.service']
        return service._trip_data(service._get(_trip_id(payload)))

    @mobile_route('/mobile/api/v1/trips/start')
    def start(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._start(_trip_id(payload))

    @mobile_route('/mobile/api/v1/trips/finish')
    def finish(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._finish(_trip_id(payload))

    @mobile_route('/mobile/api/v1/trips/stop')
    def stop(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._set_stop(
            _trip_id(payload), _trip_id(payload, 'stop_id'), payload.get('state'), payload.get('note'))

    @mobile_route('/mobile/api/v1/trips/consent')
    def consent(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._consent(payload.get('version'))

    @mobile_route('/mobile/api/v1/trips/share/start')
    def share_start(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._share_start(_trip_id(payload, 'trip_id'), payload.get('profile'))

    @mobile_route('/mobile/api/v1/trips/share/stop')
    def share_stop(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._share_stop(_trip_id(payload, 'trip_id'), payload.get('reason') or 'manual')

    @mobile_route('/mobile/api/v1/trips/stop/proof')
    def proof(self, payload):
        """A photo as base64 (the phone compresses it to about 1 MB). Videos go to `/trips/stop/proof/upload`."""
        require_access('trips', 'drive')
        try:
            data = base64.b64decode(payload.get('data') or '', validate=True)
        except (binascii.Error, ValueError):
            raise MobileApiError('bad_request', 'data must be base64')
        return request.env['mobile.trip.service']._add_proof(
            _trip_id(payload, 'trip_id'), _trip_id(payload, 'stop_id'), data, payload.get('client_id'),
            kind=payload.get('kind'), taken_at=payload.get('taken_at'), latitude=payload.get('latitude'),
            longitude=payload.get('longitude'), file_name=payload.get('file_name'))

    @mobile_route('/mobile/api/v1/trips/stop/proof/upload', upload=True)
    def proof_upload(self, form):
        """The same as `/trips/stop/proof`, as multipart/form-data: the file is the part `file` (videos, up to the limit)."""
        require_access('trips', 'drive')
        upload = request.httprequest.files.get('file')
        if not upload:
            raise MobileApiError('bad_request', 'file is required')
        return request.env['mobile.trip.service']._add_proof(
            _trip_id(form, 'trip_id'), _trip_id(form, 'stop_id'), upload.read(), form.get('client_id'),
            kind=form.get('kind'), taken_at=form.get('taken_at'), latitude=form.get('latitude'),
            longitude=form.get('longitude'), duration=form.get('duration'), file_name=upload.filename)

    @mobile_route('/mobile/api/v1/trips/points')
    def points(self, payload):
        require_access('trips', 'drive')
        return request.env['mobile.trip.service']._add_points(_trip_id(payload, 'trip_id'), payload.get('points'))


class TrackingMapController(http.Controller):
    """Live map for dispatchers (OpenStreetMap), and the track of one trip."""

    @http.route('/mobile/tracking/map', type='http', auth='user')
    def map(self, trip=None, **kwargs):
        if not request.env.user.has_group('mobile_delivery_tracking.group_driver'):
            return request.not_found()
        return request.render('mobile_delivery_tracking.tracking_map', {
            'trip_id': int(trip) if trip and str(trip).isdigit() else 0,
        })

    @http.route('/mobile/tracking/map/data', type='http', auth='user')
    def map_data(self, trip=None, **kwargs):
        Trip = request.env['mobile.trip']
        if trip and str(trip).isdigit():
            record = Trip.browse(int(trip)).exists()
            record.check_access_rule('read')  # own trip, or a dispatcher
            points = request.env['mobile.trip.point'].search_read(
                [('trip_id', '=', record.id)], ['latitude', 'longitude', 'recorded_at'], order='recorded_at')
            data = {
                'trips': [self._summary(record)],
                'track': [[p['latitude'], p['longitude']] for p in points],
                'stops': [{'name': s.name, 'state': s.state, 'lat': s.latitude, 'lng': s.longitude}
                          for s in record.stop_ids if s.latitude or s.longitude],
            }
        else:
            # Live map: summary rows only, never the points.
            data = {'trips': [self._summary(t) for t in Trip.search([('state', '=', 'running')])]}
        return request.make_json_response(data)

    def _summary(self, trip):
        return {
            'id': trip.id, 'name': trip.name, 'driver': trip.driver_id.name, 'vehicle': trip.vehicle or '',
            'state': trip.state, 'lat': trip.last_latitude, 'lng': trip.last_longitude,
            'at': fields.Datetime.to_string(trip.last_point_at) if trip.last_point_at else None,
            'speed': round(trip.last_speed or 0), 'distance': round(trip.distance_km or 0, 1),
            'stops': f'{trip.stop_done_count}/{trip.stop_count}',
            'sharing': trip.sharing,
        }
