# Mobile Delivery Tracking

![Odoo 18.0](https://img.shields.io/badge/Odoo-18.0-714B67) ![License LGPL-3](https://img.shields.io/badge/license-LGPL--3-blue) ![Version 18.0.2.1.1](https://img.shields.io/badge/version-18.0.2.1.1-informational)

> Trips of drivers with the MobileDoo app: GPS track sent in batches, delivery stops, live map.

Odoo 18 addon of [MobileDoo](https://github.com/MobileDoo) (`mobile_delivery_tracking`).

## Overview

Delivery trips for drivers, with optional GPS tracking, proof of delivery and a live map for dispatchers. It is **optional**:
install it only for companies that track deliveries. Without it, neither the app nor the server runs any of this code.

## Features

- **Trips**: today's, late and finished trips of the driver; start and finish a trip (one running trip per driver); stops with states
  `arrived`, `done`, `failed` (a note is required) and `pending`.
- **Location sharing the driver chooses**: starting a trip shares nothing. The server stores positions **only while a sharing
  session is open** for that trip, after the driver accepted a versioned consent text.
- **Battery-aware profiles** (`eco`, `balanced`, `precise`): the phone records more often when moving and stops the GPS when stopped,
  and sends in batches.
- **Lean storage**: a batch of points is one `INSERT` into `mobile_trip_point` (no ORM, no chatter); the trip keeps a summary (last
  position, distance, point count) for the live map. Old tracks are thinned out after the retention period.
- **Auto "arrived"**: while sharing, a precise fix (accuracy <= 60 m, speed <= 10 km/h) within `arrive_radius` (default 100 m) of a
  pending stop marks it arrived.
- **Proof of delivery**: photos and videos per stop; a rule (`none`, `any`, `photo`, `video`, set by the company or per stop) can
  require proof before `done`. The file type is read from the **first bytes of the file**, not from the declared kind or MIME type.
- **Live map** for dispatchers on OpenStreetMap, inside Odoo.
- Management overview card `trips_running`.

## Requirements

| | |
|---|---|
| Odoo | 18.0 (Community or Enterprise) |
| MobileDoo addons | [`mobile_connector`](https://github.com/MobileDoo/mobile_connector/tree/18.0) (same branch) |
| Client | the [MobileDoo](https://github.com/MobileDoo) app for Android and iPhone |

This branch targets **Odoo 18** only; use the branch of your Odoo version.

## Installation

```bash
git clone --branch 18.0 https://github.com/MobileDoo/mobile_delivery_tracking.git
git clone --branch 18.0 https://github.com/MobileDoo/mobile_connector.git
# add the cloned folders to addons_path in odoo.conf, then:
odoo -d <database> -i mobile_delivery_tracking --stop-after-init
```

The addon is the `mobile_delivery_tracking/` folder at the root of the repository, so the repository folder itself can go on `addons_path`.

`mobile_delivery_tracking` is **not** installed automatically: install it from *Apps* where the company needs it.

To upgrade after pulling a newer version: `odoo -d <database> -u mobile_delivery_tracking --stop-after-init`.

### Full installation guide

Step by step, from the modules to the phones: server configuration, rights, home screens per role, push notifications and an acceptance checklist. [Installation guide](https://mobiledoo.pages.dev/install/) ([PDF](https://mobiledoo.pages.dev/install/MobileDoo-00-Installation-Guide.pdf)), also in Vietnamese: [Hướng dẫn cài đặt](https://mobiledoo.pages.dev/install/vi/).

### User guide

How each person uses the app day to day, one chapter per role (employees, managers, salespeople, warehouse, drivers, field service, factory). For `mobile_delivery_tracking`, read chapter **3.6 Delivery drivers**: [User guide](https://mobiledoo.pages.dev/guide/#s3-6) ([PDF](https://mobiledoo.pages.dev/guide/MobileDoo-User-Guide.pdf)), also in Vietnamese: [Hướng dẫn sử dụng](https://mobiledoo.pages.dev/guide/vi/) ([PDF](https://mobiledoo.pages.dev/guide/MobileDoo-Huong-dan-su-dung.pdf)).

### Video guides

Short videos of the web and the mobile app, with English and Vietnamese subtitles, in the YouTube playlist [MobileDoo User guide](https://www.youtube.com/watch?v=KxSjWSjO9VM&list=PLKy9BYKGzR5w).

## Get the app and the guides

| Android | iPhone | Video guides | User guide |
|---|---|---|---|
| ![QR code of MobileDoo on Google Play](mobile_delivery_tracking/static/description/google-play-qr.png) | ![QR code of MobileDoo on the App Store](mobile_delivery_tracking/static/description/app-store-qr.png) | ![QR code of the video guides on YouTube](mobile_delivery_tracking/static/description/youtube-qr.png) | ![QR code of the MobileDoo user guide](mobile_delivery_tracking/static/description/user-guide-qr.png) |
| [MobileDoo on Google Play](https://play.google.com/store/apps/details?id=com.mobiledoo&hl=en) | [MobileDoo on the App Store](https://apps.apple.com/app/id6825443302) | [Playlist on YouTube](https://www.youtube.com/watch?v=KxSjWSjO9VM&list=PLKy9BYKGzR5w) | [User guide](https://mobiledoo.pages.dev/guide/) |

Scan a code with the camera of the phone, or open its link.

Open the app, scan the QR code of *Settings › Mobile* in Odoo (or type the server address) and sign in with your Odoo account.

## How it works

| Endpoint | Purpose |
|---|---|
| `/trips/list`, `/trips/get` | Trips of the driver; trip with `stops` and `tracking` settings |
| `/trips/start`, `/trips/finish` | Start / finish a trip |
| `/trips/stop` | Set a stop state (`arrived`, `done`, `failed`, `pending`) |
| `/trips/consent` | Accept the current consent text version (`409` if the text changed) |
| `/trips/share/start`, `/trips/share/stop` | Open / close a sharing session (`reason`: `manual`, `logout`, `permission`, `max_hours`) |
| `/trips/points` | Batch `[[unix_s, lat, lng, accuracy_m, speed_kmh], ...]` (up to 500); returns `{stored, closed}` |
| `/trips/stop/proof`, `/trips/stop/proof/upload` | Proof as base64 JSON or `multipart/form-data` (video); idempotent per `client_id` |
| `/mobile/tracking/map`, `/mobile/tracking/map/data` | Live map (all running trips, or one with `?trip=<id>`) |

Points older than the last stored one (resent after a network failure) are ignored; points less accurate than 100 m are stored but not
counted in the distance. After a trip ends the server still accepts, for 12 hours, points recorded *before* the end (offline queue).
A session closes when the trip ends or is cancelled, after `max_hours` (default 14), when another trip of the driver starts sharing,
or through the hourly scheduled action.

Models: `mobile.trip`, `mobile.trip.stop`, `mobile.trip.point`, `mobile.trip.share`, `mobile.trip.stop.proof`, with
`mobile.trip.service` as the driver-facing service.

### Capabilities and groups

| Capability | Group | Can |
|---|---|---|
| `drive` | *Driver* (`mobile_delivery_tracking.group_driver`, implies internal user) | Work on own trips, share location, send proof |
| `dispatch` | *Dispatcher* (`group_dispatcher`, implies Driver) | See all trips, use the live map; also unlocks the management overview |

## Configuration

*Settings > Mobile > Delivery Tracking*:

| Parameter (`mobile_delivery_tracking.`) | Default | Meaning |
|---|---|---|
| `policy` | `optional` | `optional` or `off` (feature off for the company) |
| `reminder` | `True` | Remind drivers to share |
| `max_hours` | `14` | Maximum hours of one sharing session |
| `profile`, `profile_choice` | `balanced`, `True` | Default profile and whether drivers may choose |
| `interval`, `distance`, `upload_interval` | `30` s, `50` m, `120` s | Balanced profile |
| `eco_*`, `precise_*` | 120 s / 200 m / 300 s and 10 s / 20 m / 60 s | Battery saver and precise profiles (clamped to administrator limits) |
| `retention_days` | `90` | Keep the full track this long, then thin to about 300 points per trip |
| `arrive_radius` | `100` | Metres for auto "arrived" (`0` disables) |

The consent text is editable; changing it raises its version and drivers are asked again. Proof limits (defaults: 5 photos and 2 videos
per stop, video up to 30 s and 50 MB, photo up to 10 MB) and retention (photos 365 days, videos 90 days) are also in Settings.

Scheduled actions: thin old tracks (daily), close stale sharing sessions (hourly), delete expired proofs (daily).

**Reverse proxy**: allow request bodies at least as large as a video (nginx: `client_max_body_size 60m;` for 50 MB).

## Security

| Object | Driver | Dispatcher |
|---|---|---|
| `mobile.trip`, `mobile.trip.stop` | read, write own trips | full |
| `mobile.trip.point`, `mobile.trip.share`, `mobile.trip.stop.proof` | read own | read, delete |

Record rules limit drivers to **their own trips, stops, points, sessions and proofs** and every role to the allowed companies. The app
can only open the driver's own trips; dispatchers follow them in Odoo. Location is never collected without an accepted consent and an
open session, and the driver can stop at any time.

## Contributing

Issues and pull requests are welcome. Open pull requests against the branch of the Odoo version you are fixing (this one is `18.0`) and
keep the change inside the `mobile_delivery_tracking/` folder.

These repositories are published from MobileDoo's development repository, which remains the source of truth. A merged pull request is
taken back there, and the branches of the other Odoo versions are updated by the maintainers, so a fix is usually welcome even if you can
only test it on one version. `README.md` and `LICENSE` are generated at each release; changes to them are not carried back.

## License

LGPL-3: see [LICENSE](LICENSE).
