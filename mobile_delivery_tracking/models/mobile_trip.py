from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

DISPATCHER = 'mobile_delivery_tracking.group_dispatcher'
# The record of a trip (who drove, when, how far): written by the module (start, finish, the positions, the stops
# marked in the app), never by a driver directly, through the web or the API; a company may pay by these hours and
# kilometres. Dispatchers plan the trips and keep every right.
TRIP_LOCKED = {'name', 'driver_id', 'company_id', 'date', 'state', 'started_at', 'ended_at', 'last_latitude',
               'last_longitude', 'last_point_at', 'last_speed', 'distance_km', 'point_count'}
STOP_LOCKED = {'trip_id', 'state', 'arrived_at', 'done_at'}


def check_locked(records, vals, locked):
    """AccessError when a driver (not a dispatcher, not the module in sudo) writes a field of `locked`."""
    touched = locked.intersection(vals)
    if touched and not records.env.su and not records.env.user.has_group(DISPATCHER):
        names = ', '.join(sorted(records._fields[name].string for name in touched))
        raise AccessError(_('Only a dispatcher can change this on a trip: %s.', names))


def write_checked(records, vals):
    """Write fields the module keeps (see TRIP_LOCKED) on records the user may write: rules first, then sudo."""
    if hasattr(records, 'check_access'):
        records.check_access('write')
    else:  # Odoo 17
        records.check_access_rights('write')
        records.check_access_rule('write')
    records.sudo().write(vals)


class MobileTrip(models.Model):
    """A driver's trip: started and finished in the app, which records the track meanwhile."""
    _name = 'mobile.trip'
    _description = 'Trip'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    name = fields.Char(required=True, copy=False, readonly=True, default=lambda self: _('New'))
    driver_id = fields.Many2one('res.users', string='Driver', required=True, index=True, tracking=True,
                                default=lambda self: self.env.user,
                                domain=lambda self: [('all_group_ids', 'in', self.env.ref('mobile_delivery_tracking.group_driver').ids)])
    vehicle = fields.Char(help='Licence plate or name of the vehicle.')
    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    state = fields.Selection([
        ('draft', 'Planned'),
        ('running', 'On the road'),
        ('done', 'Finished'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, index=True, tracking=True)
    started_at = fields.Datetime(readonly=True)
    ended_at = fields.Datetime(readonly=True)
    note = fields.Text()
    stop_ids = fields.One2many('mobile.trip.stop', 'trip_id', string='Stops', copy=True)
    stop_count = fields.Integer(compute='_compute_stop_counts')
    stop_done_count = fields.Integer(compute='_compute_stop_counts')

    # Summary kept up to date by each batch of points (read by the live map, never the points).
    last_latitude = fields.Float(digits=(10, 7), readonly=True)
    last_longitude = fields.Float(digits=(10, 7), readonly=True)
    last_point_at = fields.Datetime(string='Last position at', readonly=True)
    last_speed = fields.Float(string='Last speed (km/h)', readonly=True)
    distance_km = fields.Float(string='Distance (km)', digits=(10, 2), readonly=True)
    point_count = fields.Integer(string='Positions', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('mobile.trip') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        check_locked(self, vals, TRIP_LOCKED)
        return super().write(vals)

    @api.depends('stop_ids.state')
    def _compute_stop_counts(self):
        for trip in self:
            trip.stop_count = len(trip.stop_ids)
            trip.stop_done_count = len(trip.stop_ids.filtered(lambda s: s.state in ('done', 'failed')))

    def action_start(self):
        for trip in self:
            if trip.state != 'draft':
                raise UserError(_('Trip %s is not planned anymore.', trip.name))
            running = self.search([('driver_id', '=', trip.driver_id.id), ('state', '=', 'running'), ('id', '!=', trip.id)], limit=1)
            if running:
                raise UserError(_('Finish trip %s first: one trip at a time.', running.name))
        write_checked(self, {'state': 'running', 'started_at': fields.Datetime.now()})

    def action_finish(self):
        if self.filtered(lambda t: t.state != 'running'):
            raise UserError(_('Only a trip on the road can be finished.'))
        write_checked(self, {'state': 'done', 'ended_at': fields.Datetime.now()})

    def action_cancel(self):
        if self.filtered(lambda t: t.state == 'done'):
            raise UserError(_('A finished trip cannot be cancelled.'))
        write_checked(self, {'state': 'cancel', 'ended_at': fields.Datetime.now()})

    def action_reset(self):
        self.write({'state': 'draft', 'started_at': False, 'ended_at': False})

    def action_open_map(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/mobile/tracking/map?trip={self.id}', 'target': 'new'}


class MobileTripStop(models.Model):
    """A place to deliver to: the driver marks it arrived / delivered / failed in the app."""
    _name = 'mobile.trip.stop'
    _description = 'Trip Stop'
    _order = 'trip_id, sequence, id'

    trip_id = fields.Many2one('mobile.trip', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    partner_id = fields.Many2one('res.partner', string='Customer')
    name = fields.Char(string='Place', compute='_compute_from_partner', store=True, readonly=False, required=True)
    address = fields.Char(compute='_compute_from_partner', store=True, readonly=False)
    phone = fields.Char(compute='_compute_from_partner', store=True, readonly=False)
    latitude = fields.Float(digits=(10, 7), compute='_compute_from_partner', store=True, readonly=False)
    longitude = fields.Float(digits=(10, 7), compute='_compute_from_partner', store=True, readonly=False)
    state = fields.Selection([
        ('pending', 'To do'),
        ('arrived', 'Arrived'),
        ('done', 'Delivered'),
        ('failed', 'Not delivered'),
    ], default='pending', required=True)
    arrived_at = fields.Datetime(readonly=True)
    done_at = fields.Datetime(string='Delivered at', readonly=True)
    note = fields.Text(help='What the driver noted: who received, why it failed...')

    def write(self, vals):
        check_locked(self, vals, STOP_LOCKED)
        return super().write(vals)

    @api.depends('partner_id')
    def _compute_from_partner(self):
        for stop in self:
            partner = stop.partner_id
            if not partner:
                stop.name = stop.name or False
                continue
            stop.name = partner.display_name
            stop.address = ', '.join(filter(None, [partner.street, partner.street2, partner.city,
                                                   partner.state_id.name, partner.country_id.name]))
            stop.phone = partner.mobile or partner.phone
            stop.latitude = partner.partner_latitude
            stop.longitude = partner.partner_longitude
