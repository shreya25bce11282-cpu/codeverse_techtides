<div align="center">

# AEGIS-Eco

**A privacy-first edge device that watches a room breathe, and only spends energy when someone's actually there.**

Built by **Team Techtides**.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-Backend-000000?logo=flask&logoColor=white)
![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-5-C51A4A?logo=raspberrypi&logoColor=white)
![YOLOv8](https://img.shields.io/badge/YOLOv8-Nano-00FFFF)
![License](https://img.shields.io/badge/license-unspecified-lightgrey)

</div>

---

## Table of contents

- [The problem](#the-problem)
- [The idea](#the-idea)
- [Screenshot](#screenshot)
- [How it thinks](#how-it-thinks)
- [Features](#features)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Running on the actual Raspberry Pi (kiosk mode)](#running-on-the-actual-raspberry-pi-kiosk-mode)
- [Wiring the hardware](#wiring-the-hardware)
- [Decision logic](#decision-logic)
- [Savings tracker](#savings-tracker)
- [API reference](#api-reference)
- [Configuration reference](#configuration-reference)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [Roadmap](#roadmap)
- [Future scope](#future-scope)
- [Contributing](#contributing)
- [Project history](#project-history)
- [License](#license)
- [Team Techtides](#team-techtides)

---

## The problem

Empty classrooms and offices burn electricity for hours because dumb PIR sensors either miss people sitting still (reading, in an exam) or can't tell the difference between 1 person and 40 — so buildings run fans, lights, and AC at one fixed setting no matter who's actually in the room.

## The idea

AEGIS-Eco watches a room with an on-device camera pipeline to know whether anyone is actually present, then switches lighting and a fan to match — entirely on the edge, with zero video ever leaving the room.

This repository holds the **backend brain, the occupancy-sensing node, and the web dashboard**: the Flask service that turns sensor readings into device decisions, the camera script that counts people, and the live console that lets admins watch it all happen.

---

## Screenshot

<img width="1192" height="851" alt="AEGIS-Eco dashboard" src="https://github.com/user-attachments/assets/a201a90e-277a-4687-ad62-b656b29b396a" />

*Live occupant count, indoor/outdoor temperature, humidity, a running ₹ savings estimate, an occupancy and power history chart, and per-device Force ON / Auto / Force OFF controls.*

---

## How it thinks

```
                                                   ┌─────────────┐
 Pi Camera ──► motion gate ──► YOLOv8n ──► occupant_count ──►│             │
 (camera_node.py: wakes on movement, keeps checking          │             │
  at a low rate even when the room looks empty)              │  Flask      │──► Relays
                                                               │  Brain      │    fan / light 1 / light 2
 BMP280 (indoor temp, on this Pi) ─────────────────────────►  │  (app.py)   │
                                                               │             │──► SQLite history
 OpenWeatherMap (outdoor temp + humidity) ─────────────────►  └─────────────┘
                                                                     │
                                                                     ▼  live, every second (SSE)
                                                          ┌────────────────────┐
                                                          │  Web Dashboard      │
                                                          │  live state, override,
                                                          │  history, ₹ savings │
                                                          └────────────────────┘
```

Two flowcharts from the original design pass, kept here for reference:

<table>
<tr>
<td><img src="Image/Flowchart_1.jpeg" alt="System flowchart 1" width="420"></td>
<td><img src="Image/Flowchart_2.jpeg" alt="System flowchart 2" width="420"></td>
</tr>
</table>

**Sensor-less by design, when it has to be:** every input has a mock/fallback path, so the whole system runs and shows real numbers on a laptop with zero hardware attached — useful for development, and for judges who want to see the logic work without wiring anything up.

---

## Features

- 📷 **On-edge occupancy counting** — a lightweight motion gate wakes a YOLOv8-Nano model when something moves in frame. While the room looks empty the model still runs every few seconds, so someone sitting perfectly still is found too.
- 🧮 **Smoothed headcount** — the count sent to the backend is the median of the last few detections, so one bad frame can't flip the room to empty.
- 🕒 **Occupancy grace window** — a room isn't declared "empty" the instant one frame misses a detection; a 16-second grace period smooths out blips from someone turning away or a brief occlusion.
- 🌡️ **Temperature-aware fan** — the fan runs only when the room is occupied *and* warm, with a 24–26°C hysteresis band so it doesn't chatter. The dashboard shows why it is on or off.
- 🛡️ **Sensor failsafe** — if the occupancy feed goes quiet for 10 seconds, the dashboard shows a warning banner and automatic devices fall back to OFF instead of holding a stale state.
- 🌤️ **Dual temperature sourcing** — a real indoor reading from a BMP280 and a real outdoor reading from a live weather API.
- 💡 **Occupancy-driven lights** — Light 1 follows occupancy; Light 2 only joins when two or more people are present.
- 🎛️ **Manual override with auto-revert** — force any device on or off from the dashboard; forcing something ON while the room is empty starts an auto-revert timer so nobody has to remember to switch it back.
- 💰 **Live ROI tracker** — a running ₹ estimate of money saved against a working-hours baseline (devices on 08:00–18:00, configurable), resettable on demand and kept across restarts.
- 📈 **History** — occupancy, temperatures, device states and estimated power are logged to SQLite and drawn as a chart on the dashboard.
- ⚡ **Live dashboard** — state is pushed to the browser every second over Server-Sent Events, with polling as a fallback.
- 🔑 **API key on write endpoints** — sensor updates, overrides and savings resets need an `X-API-Key` header (the kiosk on the Pi itself is exempt for override and reset).
- 🔒 **Zero-cloud** — everything runs on a local Flask server; no video or personal data ever leaves the device, and camera frames are never written to disk.
- 🧪 **Fully demoable without hardware** — every sensor has a graceful mock fallback, and `mock_sensor.py` can simulate an empty room, a packed room, a still person, people trickling in, or a camera that dies.
- 🖥️ **Kiosk-ready** — `launch.sh` boots the backend, the camera node, and a fullscreen Chromium dashboard automatically on Pi startup.

---

## Tech stack

| Layer | Technology |
|---|---|
| Core hardware | Raspberry Pi 5 |
| Indoor sensor | BMP280 (I2C) |
| Outdoor data | OpenWeatherMap API |
| Occupancy sensing | Pi Camera + OpenCV motion gate + YOLOv8-Nano (Ultralytics) |
| Backend | Python 3.11+, Flask |
| Storage | SQLite (standard library) |
| Live updates | Server-Sent Events |
| Frontend | HTML5, CSS3, vanilla JavaScript (no build step, no external chart library) |
| Actuation | Relay board (fan, light 1, light 2) via `gpiozero` |
| Kiosk display | Chromium in `--kiosk` mode, launched by `launch.sh` |

---

## Getting started

These steps run the backend + dashboard on any laptop, using mocked sensor data — no Pi or hardware required. **Python 3.11 or newer is required.**

### 1. Clone and install dependencies
```bash
git clone https://github.com/shreya25bce11282-cpu/codeverse_techtides.git
cd codeverse_techtides

python -m venv .venv
# Windows:   .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate

pip install flask requests python-dotenv
```
That is enough to run the backend, the dashboard and the mock sensor. To also run the real camera pipeline, or to install everything for the Pi, use:
```bash
pip install -r requirements.txt
```
> `requirements.txt` includes the Pi-only packages (`gpiozero`, `bmp280`, `smbus2`) and the camera-node packages (`ultralytics`, `opencv-python`). The hardware packages fail to *import* gracefully off the Pi — `app.py` catches that and drops into mock mode automatically.

### 2. Create your `.env`
```bash
# Mac/Linux
cp .env.example .env
# Windows
copy .env.example .env
```
Open `.env` and fill it in:
```
OPENWEATHER_API_KEY=your_key_here
API_KEY=a-long-random-string
```
- `OPENWEATHER_API_KEY` — get a free key at [openweathermap.org/api](https://openweathermap.org/api) (it can take up to an hour to activate). No key, or the API is unreachable? `app.py` mirrors outdoor temperature to the indoor reading instead of showing a stale or fake number, and the dashboard flags it clearly.
- `API_KEY` — a shared secret for the write endpoints. The camera node and `mock_sensor.py` read the same value from `.env` and send it automatically. Leave it empty only on a closed dev network; the backend prints a warning if it is empty.

`.env` is gitignored — never commit your real keys.

### 3. Set your location
In `app.py`, update:
```python
LATITUDE = 23.073212
LONGITUDE = 76.855446
```
to your room's actual coordinates, so the weather API reports the right local conditions.

### 4. Run the backend
```bash
python app.py
```
You should see:
```
Relay hardware mode: False
BMP280 hardware mode: False
```
That's expected on a laptop — it means the mock fallbacks kicked in correctly.

### 5. Feed it some occupancy data
In a **second terminal**, simulate people:
```bash
python mock_sensor.py                    # random occupancy
python mock_sensor.py packed --temp 29   # full room on a hot day
```

| Scenario | What it simulates |
|---|---|
| `random` (default) | 0–15 people, changing every reading |
| `empty` | Always 0 |
| `packed` | 25–40 people |
| `trickle_in` | People arrive one at a time, then everyone leaves |
| `still_person` | Exactly 1 person who never moves |
| `sensor_dies` | 3 people for 20 seconds, then the feed goes silent so you can watch the failsafe |

`--temp X` sets the simulated indoor temperature (°C) when no BMP280 is attached, and `--interval X` changes how often readings are posted.

...or, if you have a webcam and want the real pipeline:
```bash
python camera_node.py
```

### 6. Open the dashboard
```
http://127.0.0.1:5000
```
Open that address in a browser — don't double-click `dashboard.html`. The device rows and their buttons are built from live data sent by `app.py`, so the page is empty without the backend running.

### Try the safety features
```bash
python mock_sensor.py still_person --temp 29   # fan turns ON: "above 26°C"
python mock_sensor.py still_person --temp 25   # fan keeps its state: inside the 24–26°C buffer
python mock_sensor.py still_person --temp 22   # fan turns OFF: "below 24°C"
python mock_sensor.py sensor_dies              # after ~10 s the red banner appears and devices go OFF
```

---

## Running on the actual Raspberry Pi (kiosk mode)

`launch.sh` is meant to run automatically on Pi boot (e.g. via a desktop autostart entry or a systemd service). It:

1. Sets the display for graphical output
2. Activates a Python virtual environment with YOLO installed
3. Starts `app.py` in the background, logging to `backend_error.log`
4. Starts `camera_node.py` (via `libcamerify`, needed for the Pi's camera stack) in the background, logging to `camera_error.log`
5. Waits 10 seconds for both servers to come up
6. Launches Chromium fullscreen (`--kiosk`) pointed at the local dashboard

Before using it as-is, update the two hardcoded paths near the top to match your Pi:
```bash
cd /home/raspberrypi/smart_room                       # your project folder
source /home/raspberrypi/yolo_object/bin/activate      # your venv
```

Make it executable once:
```bash
chmod +x launch.sh
```

Also create the `.env` file in that project folder (see [Getting started](#2-create-your-env)) and run `pip install -r requirements.txt` inside the virtual environment.

The kiosk browser runs on the Pi itself (`127.0.0.1`), so the Force ON / Auto / Force OFF buttons on its screen work without an API key. Requests from other machines on the network are rejected unless they carry the key.

---

## Wiring the hardware

### BMP280 (indoor temperature, I2C)

| BMP280 pin | Pi pin |
|---|---|
| VCC | 3.3V |
| GND | GND |
| SCL | GPIO3 (pin 5) |
| SDA | GPIO2 (pin 3) |

Enable I2C first: `sudo raspi-config` → Interface Options → I2C → Enable → reboot.

No sensor wired up yet? No problem — `app.py` automatically falls back to a mock reading so development and testing aren't blocked.

### Relay board (fan, light 1, light 2)

| Device | GPIO pin (BCM) |
|---|---|
| Fan | 17 |
| Light 1 | 27 |
| Light 2 | 22 |

Most common relay boards (the cheap blue 1/2/4-channel modules) are **active-low**: the relay energizes when the GPIO pin goes LOW, not HIGH. `app.py` assumes this by default (`RELAY_ACTIVE_HIGH = False`). If your board is the opposite — appliance turns on exactly when you expect it to be off — flip that one line to `True` and restart.

No relay board wired up? Same story — every `set_relay()` call just prints `[MOCK RELAY] FAN -> ON` instead of touching GPIO, so the full decision logic and dashboard are demoable with zero hardware attached.

### Camera

The Pi Camera is read as camera index `0`. Set `CAMERA_INDEX` in `.env` to use a different one.

---

## Decision logic

| Device | Logic |
|---|---|
| **Fan** | Occupancy **and** temperature with hysteresis: ON when the room is occupied and the smoothed indoor temp is above `FAN_ON_TEMP` (26°C); OFF when empty or below `FAN_OFF_TEMP` (24°C); between the two it keeps its current state. The dashboard shows the reason. |
| **Light 1** | On whenever the room is occupied. |
| **Light 2** | On only when the room is occupied **and** 2+ people are present (deliberate occupancy scaling). |
| **Sensor failsafe** | If no occupancy update arrives for `STALE_SECONDS` (10s) the sensor counts as offline: the dashboard shows a warning and auto devices fall back to OFF. Manual overrides still work. |
| **Occupancy itself** | Not just the latest reading — if the sensor reports 0 people, the room is still treated as occupied for up to `OCCUPANCY_GRACE_SECONDS` (16s) after the last positive reading, so one bad frame doesn't flicker every device off and back on. |
| **Any device** | Can be force-overridden from the dashboard (on or off), and holds indefinitely — *except* a forced-ON device automatically starts a revert-to-auto countdown as soon as the room goes empty, so nobody has to remember to turn it back off. |

### How the camera node decides what to report

- A cheap frame-difference check runs on every camera frame. Enough changed pixels wake the model immediately.
- While **awake**, YOLO runs about 4 times per second. After 15 seconds with nobody detected it goes back to sleep.
- While **asleep**, YOLO still runs every 5 seconds, so a person sitting still is found without any movement.
- The number posted every 2 seconds is the **median of the last 3 detections**. Nothing is posted until the model has produced a real reading, so "asleep" never fakes a zero.
- Frames stay in memory and are discarded after counting.

---

## Savings tracker

The ₹ figure compares what the devices actually used with a realistic baseline:

- **Used** — each device's rated watts × the time it was actually ON.
- **Baseline** — the same devices left ON for the whole working-hours window every day (`BASELINE_START_HOUR` to `BASELINE_END_HOUR`, 08:00–18:00 by default, local time).
- **Saved** = baseline − used. It can dip below zero if devices run outside the window (for example someone forces a light on at 2 a.m.), because that energy was not in the baseline.

Totals are stored in SQLite, so a restart does not wipe them. The window is shown on the dashboard so anyone reading the number can see what it is measured against. Wattages are estimates (see [Known limitations](#known-limitations)).

---

## API reference

All endpoints are served by `app.py` on `http://127.0.0.1:5000`.

| Endpoint | Method | Purpose | Auth | Body |
|---|---|---|---|---|
| `/` | GET | Serves the dashboard | — | — |
| `/api/config` | GET | Static config the dashboard needs (thresholds, energy price, baseline window) | — | — |
| `/api/state` | GET | Full current state — occupancy, temps, device states, overrides, savings | — | — |
| `/api/stream` | GET | Server-Sent Events: the full state, pushed every second | — | — |
| `/api/history` | GET | Bucketed history for the chart (`?minutes=60`, up to 7 days) | — | — |
| `/api/sensor-update` | POST | Occupancy pipeline pushes the latest count here. With no BMP280 attached you may also send `indoor_temperature` to drive the simulated sensor | `X-API-Key` | `{"occupant_count": 7}` |
| `/api/override` | POST | Force a device on/off | `X-API-Key`, or the Pi itself | `{"device": "fan", "state": true, "duration_minutes": 30}` |
| `/api/override/cancel` | POST | Cancel an active override, hand control back to auto | `X-API-Key`, or the Pi itself | `{"device": "fan"}` |
| `/api/savings/reset` | POST | Zero out the savings counters and restart tracking from now | `X-API-Key`, or the Pi itself | — |

`device` must be one of `"fan"`, `"light_1"`, `"light_2"`.

If `API_KEY` is empty in `.env`, the auth checks are switched off (development only). A missing or wrong key returns `401`.

<details>
<summary>Example: <code>GET /api/state</code> response</summary>

```json
{
  "occupant_count": 7,
  "indoor_temperature": 27.9,
  "outdoor_temperature": 27.9,
  "humidity": 50.0,
  "weather_available": false,
  "power_w": 95.0,
  "smoothed_indoor_temperature": 27.6,
  "sensor_online": true,
  "fan_reason": "above 26°C",
  "fan_on": true,
  "light_1_on": true,
  "light_2_on": true,
  "last_occupancy_update": "2026-07-31T05:40:12.123456+00:00",
  "last_weather_update": null,
  "weather_error": "No OPENWEATHER_API_KEY found",
  "overrides": {
    "fan": { "active": false, "expires_at": null, "duration_minutes": null },
    "light_1": { "active": false, "expires_at": null, "duration_minutes": null },
    "light_2": { "active": false, "expires_at": null, "duration_minutes": null }
  },
  "savings": {
    "tracking_since": "2026-07-31T05:30:00.000000+00:00",
    "baseline_window": "08:00-18:00",
    "energy_used_kwh": 0.0052,
    "energy_baseline_kwh": 0.0086,
    "energy_saved_kwh": 0.0034,
    "cost_saved": 0.03
  }
}
```
</details>

---

## Configuration reference

### Settings in `.env`

Copy `.env.example` to `.env`. Everything here is optional except the keys you want to use.

| Variable | Default | What it controls |
|---|---|---|
| `OPENWEATHER_API_KEY` | — | Key for outdoor temperature and humidity |
| `API_KEY` | empty (open) | Shared secret for the write endpoints. Camera node and mock sensor send it automatically |
| `STALE_SECONDS` | `10` | Seconds without an occupancy update before the sensor counts as offline |
| `BASELINE_START_HOUR`, `BASELINE_END_HOUR` | `8`, `18` | Local-time window used as the savings baseline |
| `DB_PATH` | `history.db` | Where the SQLite file is stored |
| `CAMERA_INDEX` | `0` | Which camera `camera_node.py` opens |
| `YOLO_IMGSZ` | `640` | Detection image size. `320` is much faster on a slow Pi but may miss people who are far away |
| `YOLO_CONF` | `0.25` | Minimum detection confidence |
| `AWAKE_FPS` | `4` | How many times per second YOLO runs while someone is present |
| `API_URL` | `http://127.0.0.1:5000/api/sensor-update` | Where the camera node and mock sensor post counts |
| `FLASK_DEBUG` | `false` | Whether Flask runs with debug/auto-reload on — keep `false` off your own laptop |

### Constants at the top of `app.py`

| Constant | Default | What it controls |
|---|---|---|
| `LATITUDE`, `LONGITUDE` | Set to your location | Coordinates OpenWeatherMap reports on |
| `WEATHER_POLL_SECONDS` | `600` (10 min) | How often outdoor weather is refreshed |
| `TICK_SECONDS` | `2` | How often the control loop re-evaluates devices and updates savings |
| `OCCUPANCY_GRACE_SECONDS` | `16.0` | How long the room stays "occupied" after the last positive reading |
| `FAN_ON_TEMP`, `FAN_OFF_TEMP` | `26.0`, `24.0` | Fan hysteresis band (°C) |
| `TEMP_SMOOTHING_ALPHA` | `0.2` | How strongly the indoor temperature is smoothed before the fan uses it |
| `TEMP_DIFF_THRESHOLD` | `1.0` | Indoor/outdoor difference (°C) the dashboard treats as meaningful |
| `RELAY_PINS` | `{fan: 17, light_1: 27, light_2: 22}` | GPIO (BCM) pin per device |
| `RELAY_ACTIVE_HIGH` | `False` | Flip to `True` if your relay board is active-high |
| `APPLIANCE_WATTS` | `{fan: 75, light_1: 20, light_2: 20}` | Wattage assumptions used for the savings estimate — edit to match your real hardware |
| `ENERGY_PRICE_PER_KWH` | `8.0` | ₹/kWh used to convert savings into rupees |
| `LOG_INTERVAL_SECONDS` | `10` | How often a row is written to the history table |

---

## Project structure

```
.
├── app.py                       # Flask backend — state, decision logic, API, relay + BMP280 drivers
├── camera_node.py               # Occupancy pipeline: motion gate -> YOLOv8n -> POSTs to /api/sensor-update
├── mock_sensor.py               # Simulates occupancy data for dev/testing, no camera needed
├── storage.py                   # SQLite history + savings persistence
├── dashboard.html               # Live web console (single-file HTML/CSS/JS)
├── launch.sh                    # Pi boot script: starts backend + camera node + kiosk-mode Chromium
├── requirements.txt             # All Python dependencies (backend + camera node + hardware)
├── .env.example                 # Template for your keys and settings — copy to .env
├── .gitignore
├── Image/
│   ├── Flowchart_1.jpeg         # Design-phase system flowchart
│   └── Flowchart_2.jpeg         # Design-phase decision-flow flowchart
└── README.md
```

`history.db` (and its `-wal` / `-shm` files) is created next to `app.py` the first time it runs and is gitignored.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Dashboard shows no devices or buttons | Open `http://127.0.0.1:5000` with `app.py` running. Opening `dashboard.html` as a file shows an empty page. |
| Red "sensor offline" banner | The camera node or mock sensor isn't running, or can't reach the backend. Check that `API_KEY` is identical in the backend's and sender's `.env`, then restart both. |
| `401` from `/api/sensor-update` | Missing or wrong `X-API-Key`. Same fix as above. |
| `ImportError: cannot import name 'UTC'` | Python is older than 3.11. Install 3.11 or newer. |
| Lights or fan switch the wrong way round | Flip `RELAY_ACTIVE_HIGH` in `app.py`. |
| Indoor temperature never changes on a laptop | Expected without a BMP280 — the value is simulated. Use `mock_sensor.py --temp X` to move it. |
| Camera detection is too slow on the Pi | Set `YOLO_IMGSZ=320` in `.env`, or lower `AWAKE_FPS`. |
| Pi screen is blank after boot | Check `backend_error.log` and `camera_error.log`, and that the paths at the top of `launch.sh` match your folders. |
| Savings are slightly negative | Devices ran outside the baseline window. Adjust `BASELINE_START_HOUR` / `BASELINE_END_HOUR` in `.env`. |

---

## Known limitations

Being upfront about these now is a lot better than a judge or a new contributor finding them first:

- **Write endpoints use a single shared API key.** `/api/sensor-update` always needs the `X-API-Key` header; override and reset also accept requests from the Pi itself (the kiosk). It is a shared secret over plain HTTP — fine for a LAN demo, not a substitute for real auth + HTTPS.
- **Only savings and history are persisted.** They live in `history.db` (SQLite). Device and override state are in memory and reset on restart.
- **`camera_node.py`'s occupancy count is a headcount, not tracked identity** — it counts the people in the latest frame and smooths over the last three readings; it doesn't track individuals across frames or handle re-entry/occlusion beyond that smoothing and the grace window.
- **Appliance wattages are estimates, not measured values.** `APPLIANCE_WATTS` in `app.py` are reasonable placeholders — for an accurate ₹ savings figure, replace them with your actual hardware's rated (or better, measured) wattage.
- **The indoor sensor sits next to a warm Pi.** A BMP280 mounted close to the Pi will read a little high, which can switch the fan on earlier than the room needs. Mount it away from the board if you can.
- **Flask's dev server isn't production-grade.** `app.run(...)` is fine for a demo; a real deployment should sit behind a proper WSGI server (gunicorn, waitress) rather than Flask's built-in one.
- **Single room per instance.** State, relay pins, and the camera pipeline all assume one Flask process controls exactly one room. Multi-room would need either one Pi + one instance per room reporting to a central dashboard, or a refactor to key `state` by room ID.

---

## Roadmap

- [ ] Multi-room support with a central aggregating dashboard
- [ ] Swap placeholder `APPLIANCE_WATTS` for real measured values (or live current-sensor readings)
- [ ] Fault alerts (for example a Telegram message when the sensor goes offline)
- [ ] A systemd service in place of `launch.sh`

---

## Future scope

The roadmap above is near-term — things that make the current system correct and demo-ready. This section is the longer-term vision: where AEGIS-Eco could go if it grew past a single-room build.

- **Daylight-aware lighting and dimming** — a light sensor to keep lights off when the room is already bright, and PWM dimming of DC LED lighting scaled to headcount.
- **Real mmWave radar fusion** — pair the existing camera pipeline with an actual 24GHz radar module (breathing/micro-motion detection) so occupancy still works in low light, through partial camera occlusion, or when someone's sitting still enough that motion-gating alone would miss them.
- **Campus-scale deployment** — one Pi per room reporting into a central dashboard/database, so a facilities team can see every room's occupancy, energy use, and savings from a single screen instead of walking to each panel. Low-cost network cameras (such as an ESP32-CAM) could feed extra rooms.
- **Predictive control, not just reactive** — use historical occupancy patterns (e.g. "this lecture hall is always full 9–11am on Tuesdays") to pre-cool or pre-light a room slightly ahead of expected arrival, instead of reacting only after someone's already detected.
- **Integration with existing Building Management Systems (BMS)** — expose AEGIS-Eco's state over a standard protocol (e.g. MQTT, BACnet) so it can plug into whatever a building already runs, rather than only working standalone.
- **Mobile app / push notifications** — a lightweight companion app for facilities staff, so overriding a device or checking a room's status doesn't require being on the same network as the dashboard.
- **Solar/renewable-aware scheduling** — if a building has solar panels or time-of-use electricity pricing, shift discretionary loads (e.g. pre-cooling) toward periods of cheap/renewable power instead of only reacting to occupancy.
- **Fine-grained AC control** — reintroduce AC as a controlled device (it was part of an earlier iteration of this system) with proper compressor-safe minimum-off-time logic, once the occupancy-scaling approach is validated on fan/light alone.
- **Anomaly + fault detection** — flag a device that was commanded on/off but doesn't seem to be drawing power (via a current sensor), so a broken relay or bulb gets reported instead of silently failing.
- **Multi-tenant / SaaS packaging** — turn this from "one repo per deployment" into a proper multi-room, multi-building product with per-organization dashboards and auth, for institutions that want this across many sites at once.

---

## Contributing

This started as a hackathon build, but improvements are welcome.

1. Fork the repo and create a branch: `git checkout -b feature/your-idea`
2. Make your changes — if you touch `app.py`, sanity-check with `python -m py_compile app.py` and a quick manual run before opening a PR
3. Keep hardware-optional: any new sensor or actuator should follow the existing pattern of a try/except import with a mock fallback, so the project still runs on a laptop with nothing plugged in
4. Open a pull request describing what changed and why

---

## Project history

AEGIS-Eco began as a hackathon project (SOCF 2.0) with the camera-based occupancy pipeline, relay control and dashboard, and was extended for a later hackathon with temperature-aware fan control, the sensor failsafe, SQLite history, live updates and API-key protection. The commit history in this repository reflects when the files were added here, not when the earlier work was first written.

---

## License

No license has been specified for this repository yet. Until one is added, all rights are reserved by default — if you intend for others to reuse or build on this project, consider adding an [MIT](https://choosealicense.com/licenses/mit/) or [Apache 2.0](https://choosealicense.com/licenses/apache-2.0/) license (both are common, permissive choices for hackathon projects).

---

## Team Techtides

Built by Team Techtides.
