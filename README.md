# Mobile Delivery Tracking (`mobile_delivery_tracking`)

Trips of drivers with the MobileDoo app: GPS track sent in batches, delivery stops, live map.

Odoo addon for [MobileDoo](https://github.com/MobileDoo), the mobile app for Odoo. This branch (`20.0`) is for **Odoo 20**; every supported Odoo version has its own branch with the same addon name.

## Installation

Requires [`mobile_connector`](https://github.com/MobileDoo/mobile_connector) (same branch).

Add this repository to `addons_path` (the addon is the `mobile_delivery_tracking/` folder at the root) and install `mobile_delivery_tracking` from *Apps*, or:

```bash
odoo -d <database> -i mobile_delivery_tracking --stop-after-init
```

## License

LGPL-3 - see [LICENSE](LICENSE).
