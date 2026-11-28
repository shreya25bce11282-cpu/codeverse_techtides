"""
Mock Occupancy Feeder
=====================
Run this in a SECOND terminal while app.py is running to simulate the
camera node, with no hardware at all:

    python mock_sensor.py                       # random occupancy
    python mock_sensor.py still_person          # 1 person who never moves
    python mock_sensor.py packed --temp 29      # full room, hot day
    python mock_sensor.py sensor_dies           # posts for 20 s, then stops

Scenarios
---------
random       0-15 people, changes every reading
empty        always 0
packed       25-40 people
trickle_in   people arrive one at a time, then everyone leaves
still_person exactly 1 person, forever (the "PIR can't see me" case)
sensor_dies  3 people for 20 s, then the script goes silent so you can watch
             the dashboard flag the sensor as offline and fall back to safe

--temp X     with no BMP280 attached, also sets the simulated indoor
             temperature (deg C) so you can trigger the fan hysteresis.
"""

import argparse
import os
import random
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()

API_URL = os.getenv("API_URL", "http://127.0.0.1:5000/api/sensor-update")
API_KEY = os.getenv("API_KEY", "")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

_trickle = {"n": 0, "dir": 1}


def next_count(scenario: str, elapsed: float):
    """Return the next occupant count, or None to stop sending."""
    if scenario == "empty":
        return 0
    if scenario == "packed":
        return random.randint(25, 40)
    if scenario == "still_person":
        return 1
    if scenario == "sensor_dies":
        return 3 if elapsed < 20 else None
    if scenario == "trickle_in":
        _trickle["n"] += _trickle["dir"]
        if _trickle["n"] >= 12:
            _trickle["dir"] = -1
        if _trickle["n"] <= 0:
            _trickle["dir"] = 1
        return _trickle["n"]
    return random.randint(0, 15)  # "random"


def main():
    p = argparse.ArgumentParser(description="Mock occupancy feeder")
    p.add_argument("scenario", nargs="?", default="random",
                   choices=["random", "empty", "packed", "trickle_in", "still_person", "sensor_dies"])
    p.add_argument("--temp", type=float, default=None, help="simulated indoor temp (deg C)")
    p.add_argument("--interval", type=float, default=2.0, help="seconds between posts")
    args = p.parse_args()

    print(f"Mock feed -> {API_URL} | scenario = {args.scenario} | temp = {args.temp}")
    start = time.time()
    while True:
        count = next_count(args.scenario, time.time() - start)
        if count is None:
            print("Scenario says: go silent now. Watch the dashboard failsafe kick in.")
            sys.exit(0)
        payload = {"occupant_count": count}
        if args.temp is not None:
            payload["indoor_temperature"] = args.temp
        try:
            r = requests.post(API_URL, json=payload, headers=HEADERS, timeout=2)
            print(f"sent -> {payload}  ({r.status_code})")
        except requests.exceptions.ConnectionError:
            print("Couldn't reach app.py -- is it running?")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()