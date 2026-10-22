import logging
import math

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Points worse than this are kept (they show where the phone was) but not counted in the distance.
MAX_ACCURACY = 100
# Old tracks keep about this many points per trip.
THIN_TO = 300


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


class MobileTripPoint(models.Model):
    """GPS positions of trips: many rows, few columns, written in batches with plain SQL.

    No create/write dates, no chatter, no computed fields: a batch of the app is
    one INSERT. The live map reads the trip summary, never this table.
    """
    _name = 'mobile.trip.point'
    _description = 'Trip Position'
    _log_access = False
    _order = 'trip_id, recorded_at'

    trip_id = fields.Many2one('mobile.trip', required=True, ondelete='cascade')
    recorded_at = fields.Datetime(required=True)
    latitude = fields.Float(digits=(10, 7), required=True)
    longitude = fields.Float(digits=(10, 7), required=True)
    accuracy = fields.Float(help='Metres')
    speed = fields.Float(help='km/h')

    # Odoo 20 declares indexes on the model (tools.create_index is no longer part of odoo.tools).
    _trip_time_idx = models.Index('(trip_id, recorded_at)')

    def init(self):
        # BRIN: tiny index for the time range scans of the clean-up (rows arrive roughly in time order).
        self.env.cr.execute(f"CREATE INDEX IF NOT EXISTS mobile_trip_point_time_brin ON {self._table} USING brin (recorded_at)")

    @api.model
    def _insert_batch(self, trip, points):
        """Store points [(recorded_at, lat, lng, accuracy, speed)] sorted by time and update the trip summary.

        Points older than the trip's last one (a batch sent twice, after a retry) are left out.
        Returns the number of points stored.
        """
        last_at = trip.last_point_at
        fresh = sorted((p for p in points if not last_at or p[0] > last_at), key=lambda p: p[0])
        if not fresh:
            return 0
        self.env.cr.execute(
            f"""INSERT INTO {self._table} (trip_id, recorded_at, latitude, longitude, accuracy, speed)
                SELECT %s, * FROM unnest(%s::timestamp[], %s::float8[], %s::float8[], %s::float8[], %s::float8[])""",
            [trip.id, [p[0] for p in fresh], [p[1] for p in fresh], [p[2] for p in fresh],
             [p[3] for p in fresh], [p[4] for p in fresh]])
        distance = 0.0
        previous = (trip.last_latitude, trip.last_longitude) if trip.point_count else None
        for _at, lat, lng, accuracy, _speed in fresh:
            if accuracy and accuracy > MAX_ACCURACY:
                continue
            if previous:
                distance += haversine_km(previous[0], previous[1], lat, lng)
            previous = (lat, lng)
        last = fresh[-1]
        # Summary in SQL too: no ORM write (tracking, write_date) for every batch.
        self.env.cr.execute(
            """UPDATE mobile_trip SET last_point_at = %s, last_latitude = %s, last_longitude = %s, last_speed = %s,
                      distance_km = COALESCE(distance_km, 0) + %s, point_count = COALESCE(point_count, 0) + %s
                WHERE id = %s""",
            [last[0], last[1], last[2], last[4] or 0, distance, len(fresh), trip.id])
        trip.invalidate_recordset(['last_point_at', 'last_latitude', 'last_longitude', 'last_speed',
                                   'distance_km', 'point_count'])
        return len(fresh)

    @api.model
    def _cron_thin_tracks(self):
        """Tracks of trips that ended before the retention period keep about THIN_TO points each.

        Enough to draw the road taken; first and last points are always kept.
        """
        days = int(self.env['ir.config_parameter'].sudo().get_param('mobile_delivery_tracking.retention_days') or 0)
        if days <= 0:
            return
        self.env.cr.execute(
            f"""WITH old AS (
                    SELECT id FROM mobile_trip
                     WHERE state IN ('done', 'cancel') AND ended_at < now() at time zone 'utc' - %s * interval '1 day'
                       AND point_count > %s),
                ranked AS (
                    SELECT p.id, p.trip_id, row_number() OVER w AS n, count(*) OVER (PARTITION BY p.trip_id) AS total
                      FROM {self._table} p JOIN old ON old.id = p.trip_id
                    WINDOW w AS (PARTITION BY p.trip_id ORDER BY p.recorded_at))
                DELETE FROM {self._table} WHERE id IN (
                    SELECT id FROM ranked
                     WHERE n > 1 AND n < total AND (n - 1) %% GREATEST(ceil(total::float / %s)::int, 1) <> 0)
                RETURNING trip_id""",
            [days, THIN_TO, THIN_TO])
        trips = {row[0] for row in self.env.cr.fetchall()}
        if trips:
            self.env.cr.execute(
                f"""UPDATE mobile_trip t SET point_count = (SELECT count(*) FROM {self._table} WHERE trip_id = t.id)
                     WHERE id = ANY(%s)""", [list(trips)])
            _logger.info('Thinned out the tracks of %s old trips', len(trips))
