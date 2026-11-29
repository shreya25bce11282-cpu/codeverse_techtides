"""
AEGIS-Eco Backend
==================
This is the "brain" of the system. It does three jobs:

1. Holds the current state of the room in memory (occupants, indoor temp,
   outdoor temp, humidity, what each device is doing).
2. Runs the decision logic (fan hysteresis + occupancy scaling) on a 
   background loop, and flips relays accordingly.
3. Serves the dashboard + a small JSON API so:
   - your radar/camera teammates' script pushes in occupant_count
   - the BMP280 (wired directly to THIS Pi) gives indoor temperature
   - a weather API gives outdoor temperature + humidity automatically
   - the frontend pulls state out to display it

Run it with:  python app.py
Then open:    http://127.0.0.1:5000
"""

import copy
import hmac
import json
import os
import random
import threading
import time
from datetime import datetime, timedelta, UTC
from functools import wraps

import requests
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context

from storage import Storage

load_dotenv()  # reads the .env file in this folder and loads it into the environment

app = Flask(__name__)

db = Storage(os.getenv("DB_PATH", "history.db"))
LOG_INTERVAL_SECONDS = 10   # how often a row is written to the history table

# ----------------------------------------------------------------------
# 0. WEATHER CONFIG (outdoor temperature + humidity)
# ----------------------------------------------------------------------
WEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")

LATITUDE = 23.073212    
LONGITUDE = 76.855446
WEATHER_POLL_SECONDS = 600  

WEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
WEATHER_PARAMS = {
    "lat": LATITUDE,
    "lon": LONGITUDE,
    "appid": WEATHER_API_KEY,
    "units": "metric",  
}

TEMP_DIFF_THRESHOLD = 1.0  # °C

# Fan hysteresis thresholds 
FAN_ON_TEMP = 20.0   # °C, fan switches on above this
FAN_OFF_TEMP = 15.0  # °C, fan switches off below this

# How long to keep treating the room as "occupied" after the sensor reports
# 0 people, before actually cutting fan/lights. The camera node posts a fresh
# occupant_count from a SINGLE frame every ~2s, so any one frame with a missed
# detection (motion blur, someone turning away, brief occlusion) would
# otherwise instantly read as "room empty" and flick the fan/lights off, then
# back on next frame. This grace window smooths that out.
OCCUPANCY_GRACE_SECONDS = 16.0

# The BMP280 gives a fresh, individually-noisy reading every control-loop tick
# (every TICK_SECONDS). A single noisy sample right at the FAN_ON_TEMP /
# FAN_OFF_TEMP edge (self-heating drift, a passing draft, sensor jitter) would
# otherwise be enough to flip the fan for a moment even though the room hasn't
# really changed temperature. TEMP_SMOOTHING_ALPHA controls an exponential
# moving average used ONLY for the fan decision (the dashboard still shows the
# live raw reading) -- lower alpha = smoother/slower to react, higher = snappier.
TEMP_SMOOTHING_ALPHA = 0.2

DEBUG_MODE = os.getenv("FLASK_DEBUG", "false").lower() == "true"

# --- v2: failsafe, security and savings-baseline settings --------------
# If no occupancy update arrives for this long, the sensor is treated as
# OFFLINE and every auto-controlled device falls back to OFF (safe state).
STALE_SECONDS = float(os.getenv("STALE_SECONDS", "10"))

# Savings are measured against a realistic baseline: "everything on during
# working hours" (local time), NOT "everything on 24/7".
BASELINE_START_HOUR = int(os.getenv("BASELINE_START_HOUR", "8"))   # inclusive
BASELINE_END_HOUR = int(os.getenv("BASELINE_END_HOUR", "18"))      # exclusive

# Shared secret for write endpoints. Leave empty to disable (dev only).
API_KEY = os.getenv("API_KEY", "")
LOCAL_ADDRS = ("127.0.0.1", "::1")


def require_api_key(allow_local: bool = False):
    """Protect a POST route with the X-API-Key header.

    allow_local=True lets the kiosk browser on the Pi itself (127.0.0.1) use
    the route without a key, so the on-screen Force ON/OFF buttons still work.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not API_KEY:
                return fn(*args, **kwargs)  # security disabled (dev mode)
            if allow_local and request.remote_addr in LOCAL_ADDRS:
                return fn(*args, **kwargs)
            sent = request.headers.get("X-API-Key", "")
            if not hmac.compare_digest(sent, API_KEY):
                return jsonify({"ok": False, "error": "missing or wrong X-API-Key"}), 401
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ----------------------------------------------------------------------
# 1. RELAY CONTROL LAYER
# ----------------------------------------------------------------------
# Updated relay pins for Fan, Light 1, and Light 2. Adjust pins as needed!
RELAY_PINS = {"fan": 17, "light_1": 27, "light_2": 22}

# Most common relay boards (the cheap blue 1/2/4-channel modules) are
# ACTIVE-LOW: the relay energizes (appliance ON) when the GPIO pin goes LOW,
# not HIGH. If your board is the opposite (appliance turns ON when you
# expect OFF, after this fix), flip this one line to True and restart.
RELAY_ACTIVE_HIGH = False

try:
    from gpiozero import OutputDevice
    _relays = {
        name: OutputDevice(pin, active_high=RELAY_ACTIVE_HIGH, initial_value=False)
        for name, pin in RELAY_PINS.items()
    }
    HARDWARE_MODE = True
except Exception:
    _relays = {}
    HARDWARE_MODE = False


def set_relay(device: str, on: bool):
    if HARDWARE_MODE:
        if on:
            _relays[device].on()
        else:
            _relays[device].off()
    else:
        print(f"[MOCK RELAY] {device.upper()} -> {'ON' if on else 'OFF'}")


# ----------------------------------------------------------------------
# 2. INDOOR TEMPERATURE SENSOR (BMP280)
# ----------------------------------------------------------------------
try:
    from smbus2 import SMBus
    from bmp280 import BMP280
    _bmp_bus = SMBus(1)
    _bmp280 = BMP280(i2c_dev=_bmp_bus)
    BMP_HARDWARE_MODE = True
except Exception:
    _bmp280 = None
    BMP_HARDWARE_MODE = False


# Without a BMP280 the "sensor" is simulated. It holds a steady value (plus a
# little noise) that you can change through /api/sensor-update, so you can
# demo the fan hysteresis on purpose instead of waiting for random luck.
_mock_indoor_temp = 25.0


def read_indoor_temperature() -> float:
    if BMP_HARDWARE_MODE:
        return round(_bmp280.get_temperature(), 1)
    return round(_mock_indoor_temp + random.uniform(-0.15, 0.15), 1)


# ----------------------------------------------------------------------
# 3. SHARED STATE
# ----------------------------------------------------------------------
state_lock = threading.Lock()

state = {
    "occupant_count": 0,
    "indoor_temperature": 25.0,   
    "outdoor_temperature": 25.0,  
    "humidity": 50.0,             
    "weather_available": False,   
    "power_w": 0.0,               # estimated draw of everything that's ON right now
    "smoothed_indoor_temperature": 25.0,
    "sensor_online": False,       # False => failsafe active, devices forced to safe state
    "fan_reason": "waiting for sensor",
    "fan_on": False,
    "light_1_on": False,
    "light_2_on": False,
    "last_occupancy_update": None,  
    "last_weather_update": None,    
    "weather_error": None,          
    "overrides": {
        "fan": {"active": False, "expires_at": None, "duration_minutes": None},
        "light_1": {"active": False, "expires_at": None, "duration_minutes": None},
        "light_2": {"active": False, "expires_at": None, "duration_minutes": None},
    },
    "savings": {
        "tracking_since": datetime.now(UTC).isoformat(),
        "energy_used_kwh": 0.0,
        "energy_baseline_kwh": 0.0,   
        "energy_saved_kwh": 0.0,
        "cost_saved": 0.0,
        "baseline_window": f"{BASELINE_START_HOUR:02d}:00-{BASELINE_END_HOUR:02d}:00",
    },
}

_last_occupancy_dt = None  # datetime of the last accepted occupancy update


def snapshot():
    """A consistent copy of the state. Call while holding state_lock."""
    return copy.deepcopy(state)


# ----------------------------------------------------------------------
# 4. WEATHER POLLING LOOP 
# ----------------------------------------------------------------------
def fetch_weather():
    if not WEATHER_API_KEY:
        with state_lock:
            state["weather_error"] = "No OPENWEATHER_API_KEY found"
            state["weather_available"] = False
        print("[WEATHER] No API key loaded")
        return

    try:
        resp = requests.get(WEATHER_URL, params=WEATHER_PARAMS, timeout=5)
        resp.raise_for_status()
        data = resp.json()

        with state_lock:
            state["outdoor_temperature"] = float(data["main"]["temp"])
            state["humidity"] = float(data["main"]["humidity"])
            state["last_weather_update"] = datetime.now(UTC).isoformat()
            state["weather_error"] = None
            state["weather_available"] = True

    except Exception as e:
        with state_lock:
            state["weather_error"] = str(e)
            state["weather_available"] = False


def weather_loop():
    while True:
        fetch_weather()
        time.sleep(WEATHER_POLL_SECONDS)


# ----------------------------------------------------------------------
# 4b. SAVINGS TRACKER
# ----------------------------------------------------------------------
# used     = energy the devices ACTUALLY drew (ON time x rated watts).
# baseline = what the same devices would have used if they had simply been
#            left ON for the whole working-hours window every day.
# saved    = baseline - used. It can go negative if devices run outside the
#            window (e.g. someone forces a light on at 2 am) -- that's honest.
APPLIANCE_WATTS = {"fan": 75, "light_1": 20, "light_2": 20}
ENERGY_PRICE_PER_KWH = 8.0
TICK_SECONDS = 2

_used_wh = 0.0
_baseline_wh = 0.0


def update_savings(dt: float):
    """Add dt seconds of consumption. Call while holding state_lock."""
    global _used_wh, _baseline_wh

    watts_now = sum(w for dev, w in APPLIANCE_WATTS.items() if state[f"{dev}_on"])
    state["power_w"] = watts_now
    _used_wh += watts_now * dt / 3600

    if BASELINE_START_HOUR <= datetime.now().hour < BASELINE_END_HOUR:
        _baseline_wh += sum(APPLIANCE_WATTS.values()) * dt / 3600

    used_kwh = _used_wh / 1000
    baseline_kwh = _baseline_wh / 1000
    saved_kwh = baseline_kwh - used_kwh

    sv = state["savings"]
    sv["energy_used_kwh"] = round(used_kwh, 4)
    sv["energy_baseline_kwh"] = round(baseline_kwh, 4)
    sv["energy_saved_kwh"] = round(saved_kwh, 4)
    sv["cost_saved"] = round(saved_kwh * ENERGY_PRICE_PER_KWH, 2)


def reset_savings():
    global _used_wh, _baseline_wh
    _used_wh = 0.0
    _baseline_wh = 0.0
    state["savings"] = {
        "tracking_since": datetime.now(UTC).isoformat(),
        "energy_used_kwh": 0.0,
        "energy_baseline_kwh": 0.0,
        "energy_saved_kwh": 0.0,
        "cost_saved": 0.0,
        "baseline_window": f"{BASELINE_START_HOUR:02d}:00-{BASELINE_END_HOUR:02d}:00",
    }
    persist_savings()


def persist_savings():
    """Write the savings totals to SQLite. Call while holding state_lock."""
    db.kv_set_many({
        "used_wh": _used_wh,
        "baseline_wh": _baseline_wh,
        "tracking_since": state["savings"]["tracking_since"],
    })


def load_persisted_savings():
    """Restore savings after a restart."""
    global _used_wh, _baseline_wh
    _used_wh = float(db.kv_get("used_wh", 0.0))
    _baseline_wh = float(db.kv_get("baseline_wh", 0.0))
    since = db.kv_get("tracking_since")
    if since:
        state["savings"]["tracking_since"] = since
    update_savings(0)   # refresh the displayed numbers from the restored totals


# ----------------------------------------------------------------------
# 5. DECISION LOGIC ("the brain")
# ----------------------------------------------------------------------
def _device_on(device: str) -> bool:
    return state[f"{device}_on"]


_last_occupied_at = None       # wall-clock time we last saw occupant_count > 0
_smoothed_indoor_temp = None   # EMA of indoor temp, used only for fan decisions


def control_loop():
    global _last_occupied_at, _smoothed_indoor_temp
    last_tick = time.monotonic()
    last_log = 0.0

    while True:
        indoor_temp = read_indoor_temperature()
        mono_now = time.monotonic()
        dt = min(mono_now - last_tick, 5.0)   # real elapsed time, capped
        last_tick = mono_now

        with state_lock:
            state["indoor_temperature"] = indoor_temp

            if _smoothed_indoor_temp is None:
                _smoothed_indoor_temp = indoor_temp
            else:
                _smoothed_indoor_temp += TEMP_SMOOTHING_ALPHA * (indoor_temp - _smoothed_indoor_temp)
            state["smoothed_indoor_temperature"] = round(_smoothed_indoor_temp, 2)

            if not state["weather_available"]:
                state["outdoor_temperature"] = indoor_temp

            now = datetime.now(UTC)

            # ---- FAILSAFE: is the occupancy sensor still alive? -------------
            sensor_online = (
                _last_occupancy_dt is not None
                and (now - _last_occupancy_dt).total_seconds() <= STALE_SECONDS
            )
            state["sensor_online"] = sensor_online

            raw_occupied = sensor_online and state["occupant_count"] > 0

            if raw_occupied:
                _last_occupied_at = now
                occupied = True
            elif not sensor_online:
                # No trustworthy data: do NOT hold devices on via the grace window.
                _last_occupied_at = None
                occupied = False
            elif _last_occupied_at is not None and (now - _last_occupied_at) < timedelta(seconds=OCCUPANCY_GRACE_SECONDS):
                occupied = True   # sensor says 0 but someone was here a moment ago
            else:
                occupied = False

            # ---- Override auto-revert logic ---------------------------------
            for dev_name, ov in state["overrides"].items():
                if not ov["active"]:
                    continue

                on_now = _device_on(dev_name)

                if occupied and not on_now:
                    if ov["expires_at"] is not None:
                        ov["expires_at"] = None

                elif not occupied and on_now:
                    if ov["expires_at"] is None:
                        minutes = ov.get("duration_minutes") or 30
                        ov["expires_at"] = (now + timedelta(minutes=minutes)).isoformat()

                if ov["expires_at"] is not None and now >= datetime.fromisoformat(ov["expires_at"]):
                    ov["active"] = False
                    ov["expires_at"] = None
                    ov["duration_minutes"] = None

            current_count = state["occupant_count"]

            # ---- LIGHT 1: on whenever the room is occupied ------------------
            if not state["overrides"]["light_1"]["active"]:
                new_light_1_state = occupied
                if new_light_1_state != state["light_1_on"]:
                    state["light_1_on"] = new_light_1_state
                    set_relay("light_1", new_light_1_state)

            # ---- LIGHT 2: only when 2+ people are present -------------------
            if not state["overrides"]["light_2"]["active"]:
                new_light_2_state = occupied and (current_count >= 2)
                if new_light_2_state != state["light_2_on"]:
                    state["light_2_on"] = new_light_2_state
                    set_relay("light_2", new_light_2_state)

            # ---- FAN: occupancy AND temperature, with hysteresis ------------
            #   occupied and smoothed temp > FAN_ON_TEMP   -> ON
            #   empty, or smoothed temp < FAN_OFF_TEMP     -> OFF
            #   in between (24-26 C)                       -> keep current state
            if not state["overrides"]["fan"]["active"]:
                if not sensor_online:
                    new_fan_state, reason = False, "sensor offline - failsafe"
                elif not occupied:
                    new_fan_state, reason = False, "room empty"
                elif _smoothed_indoor_temp > FAN_ON_TEMP:
                    new_fan_state, reason = True, f"above {FAN_ON_TEMP:g}\u00b0C"
                elif _smoothed_indoor_temp < FAN_OFF_TEMP:
                    new_fan_state, reason = False, f"below {FAN_OFF_TEMP:g}\u00b0C"
                else:
                    new_fan_state = state["fan_on"]
                    reason = f"holding ({FAN_OFF_TEMP:g}-{FAN_ON_TEMP:g}\u00b0C buffer)"
                state["fan_reason"] = reason
                if new_fan_state != state["fan_on"]:
                    state["fan_on"] = new_fan_state
                    set_relay("fan", new_fan_state)
            else:
                state["fan_reason"] = "manual override"

            update_savings(dt)

            if mono_now - last_log >= LOG_INTERVAL_SECONDS:
                last_log = mono_now
                db.insert_reading({
                    "occupants": state["occupant_count"],
                    "indoor": state["indoor_temperature"],
                    "outdoor": state["outdoor_temperature"],
                    "fan": state["fan_on"],
                    "light_1": state["light_1_on"],
                    "light_2": state["light_2_on"],
                    "power_w": state["power_w"],
                    "saved_kwh": state["savings"]["energy_saved_kwh"],
                })
                persist_savings()

        time.sleep(TICK_SECONDS)


# ----------------------------------------------------------------------
# 6. API ROUTES
# ----------------------------------------------------------------------
@app.route("/")
def dashboard():
    return send_from_directory(".", "dashboard.html")


@app.route("/api/config", methods=["GET"])
def get_config():
    return jsonify({
        "fan_on_temp": FAN_ON_TEMP,
        "fan_off_temp": FAN_OFF_TEMP,
        "temp_diff_threshold": TEMP_DIFF_THRESHOLD,
        "energy_price_per_kwh": ENERGY_PRICE_PER_KWH,
        "stale_seconds": STALE_SECONDS,
        "baseline_window": f"{BASELINE_START_HOUR:02d}:00-{BASELINE_END_HOUR:02d}:00",
    })


@app.route("/api/state", methods=["GET"])
def get_state():
    with state_lock:
        return jsonify(snapshot())


STREAM_INTERVAL_SECONDS = 1.0


@app.route("/api/stream")
def stream():
    """Server-Sent Events: the full state is pushed to the browser every second."""
    def generate():
        while True:
            with state_lock:
                payload = json.dumps(snapshot())
            yield f"data: {payload}\n\n"
            time.sleep(STREAM_INTERVAL_SECONDS)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/history", methods=["GET"])
def get_history():
    try:
        minutes = max(1, min(int(request.args.get("minutes", 60)), 60 * 24 * 7))
    except ValueError:
        return jsonify({"ok": False, "error": "minutes must be a whole number"}), 400
    return jsonify({"minutes": minutes, "points": db.history(minutes)})


@app.route("/api/sensor-update", methods=["POST"])
@require_api_key()
def sensor_update():
    global _last_occupancy_dt, _mock_indoor_temp
    data = request.get_json(silent=True)
    if not data or "occupant_count" not in data:
        return jsonify({"ok": False, "error": "expected a JSON body with 'occupant_count'"}), 400

    try:
        occupant_count = int(data["occupant_count"])
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "occupant_count must be a whole number"}), 400

    if occupant_count < 0:
        return jsonify({"ok": False, "error": "occupant_count can't be negative"}), 400

    # Demo/testing only: with no BMP280 attached you may also push a temperature.
    new_mock_temp = None
    if "indoor_temperature" in data and not BMP_HARDWARE_MODE:
        try:
            new_mock_temp = float(data["indoor_temperature"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "indoor_temperature must be a number"}), 400

    with state_lock:
        state["occupant_count"] = occupant_count
        _last_occupancy_dt = datetime.now(UTC)
        state["last_occupancy_update"] = _last_occupancy_dt.isoformat()
        if new_mock_temp is not None:
            _mock_indoor_temp = new_mock_temp
        return jsonify({"ok": True, "state": snapshot()})


@app.route("/api/override", methods=["POST"])
@require_api_key(allow_local=True)
def override():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"ok": False, "error": "expected a JSON body"}), 400

    device = data.get("device")
    if device not in RELAY_PINS:
        return jsonify({"ok": False, "error": f"device must be one of {list(RELAY_PINS)}"}), 400

    desired_state = bool(data.get("state", False))

    try:
        duration = int(data.get("duration_minutes", 30))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "duration_minutes must be a whole number"}), 400

    if duration <= 0:
        return jsonify({"ok": False, "error": "duration_minutes must be positive"}), 400

    with state_lock:
        # No expiry is set here on purpose. Manual overrides (on OR off) hold
        # indefinitely until the user flips the device again or hits "Auto".
        # The control loop is the only place that ever starts a countdown,
        # and it only does that for a forced-ON device once the room goes
        # unoccupied (an energy-saving auto-revert) — never for forced-OFF.
        state["overrides"][device] = {
            "active": True,
            "expires_at": None,
            "duration_minutes": duration,
        }

        if device == "fan":
            state["fan_on"] = desired_state
        elif device == "light_1":
            state["light_1_on"] = desired_state
        elif device == "light_2":
            state["light_2_on"] = desired_state

        set_relay(device, desired_state)
        return jsonify({"ok": True, "state": snapshot()})


@app.route("/api/override/cancel", methods=["POST"])
@require_api_key(allow_local=True)
def cancel_override():
    data = request.get_json(silent=True)
    device = data.get("device") if data else None
    if device not in RELAY_PINS:
        return jsonify({"ok": False, "error": f"device must be one of {list(RELAY_PINS)}"}), 400

    with state_lock:
        state["overrides"][device] = {"active": False, "expires_at": None, "duration_minutes": None}
        return jsonify({"ok": True, "state": snapshot()})


@app.route("/api/savings/reset", methods=["POST"])
@require_api_key(allow_local=True)
def savings_reset():
    with state_lock:
        reset_savings()
        return jsonify({"ok": True, "state": snapshot()})


# ----------------------------------------------------------------------
# 7. START EVERYTHING
# ----------------------------------------------------------------------
if __name__ == "__main__":
    print(f"Relay hardware mode: {HARDWARE_MODE}")
    print(f"BMP280 hardware mode: {BMP_HARDWARE_MODE}")
    if DEBUG_MODE:
        print("[WARNING] Flask debug mode is ON")
    if not API_KEY:
        print("[WARNING] API_KEY is not set - write endpoints are open (dev mode)")
    with state_lock:
        load_persisted_savings()
    threading.Thread(target=control_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    app.run(debug=DEBUG_MODE, host="0.0.0.0", port=5000)
