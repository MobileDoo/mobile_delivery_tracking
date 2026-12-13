{
    'name': 'Mobile Delivery Tracking',
    'version': '19.0.2.1.0',
    'summary': 'Trips of drivers with the MobileDoo app: GPS track sent in batches, delivery stops, live map',
    'description': """
Optional: install it only for companies that track their deliveries. Without it
the app and the server run none of this code.

* The driver starts a trip in the app; the phone records its position while the
  trip runs (more often when moving, GPS off when stopped) and sends it in batches.
* Points go to a lean table with one INSERT per batch (no ORM, no chatter), the
  trip keeps a summary (last position, distance) for the live map.
* Old tracks are thinned out after the retention period (Settings > Mobile).
""",
    'category': 'Inventory/Delivery',
    'author': 'MobileDoo',
    'license': 'LGPL-3',
    'website': 'https://mobiledoo.pages.dev/',
    'images': ['static/description/banner.png'],
    'depends': ['mobile_connector'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence.xml',
        'data/ir_config_parameter.xml',
        'data/ir_cron.xml',
        'views/mobile_trip_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
        'views/mobile_trip_proof_views.xml',
    ],
    'installable': True,
}
