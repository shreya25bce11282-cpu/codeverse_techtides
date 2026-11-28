"""
AEGIS-Eco Camera Node (v2)
==========================
Counts people with YOLOv8-Nano and posts the count to the backend.

What changed from v1
--------------------
* NEVER reports "0 people" just because YOLO was asleep. While asleep it still
  runs YOLO at a low rate (every ASLEEP_CHECK_SECONDS) so a person sitting
  still is found even though they trigger no motion.
* Awake: YOLO runs at ~AWAKE_FPS frames/second, not on every camera frame.
* The posted number is the MEDIAN of the last few YOLO readings, so one bad
  frame can't flip the room empty.
* Detection settings can be tuned from .env (YOLO_IMGSZ, YOLO_CONF, AWAKE_FPS).
  Defaults match v1 (imgsz 640, confidence 0.25). On a slow Pi, YOLO_IMGSZ=320
  is much faster but may miss people who are far from the camera.
* Sends the X-API-Key header the backend now requires.
* Frames live only in memory. Nothing is ever written to disk.

Settings come from .env (see .env.example) or the environment.
"""

import os
import statistics
import time
from collections import deque

import cv2
import requests
from dotenv import load_dotenv
from ultralytics import YOLO

load_dotenv()

API_URL = os.getenv("API_URL", "http://127.0.0.1:5000/api/sensor-update")
API_KEY = os.getenv("API_KEY", "")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))

POST_INTERVAL = 2.0          # seconds between posts to the backend
AWAKE_FPS = float(os.getenv("AWAKE_FPS", "4"))   # YOLO rate while someone is (or may be) there
ASLEEP_CHECK_SECONDS = 5.0   # YOLO rate while the room looks empty
YOLO_SLEEP_DELAY = 15.0      # seconds of zero people before going "asleep"
MOTION_PIXELS = 3000         # changed pixels that wake YOLO immediately
SMOOTH_WINDOW = 3            # median over this many YOLO readings
YOLO_IMGSZ = int(os.getenv("YOLO_IMGSZ", "640"))     # 640 = v1 default
YOLO_CONF = float(os.getenv("YOLO_CONF", "0.25"))    # 0.25 = v1 default


class FrameSource:
    """Where frames come from. (A network-camera source is added in step 6.)"""

    def __init__(self):
        self.cap = cv2.VideoCapture(CAMERA_INDEX)
        if not self.cap.isOpened():
            raise RuntimeError("Could not open the camera.")

    def read(self):
        ok, frame = self.cap.read()
        return frame if ok else None

    def close(self):
        self.cap.release()


def motion_score(prev_gray, gray):
    diff = cv2.absdiff(prev_gray, gray)
    _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
    return cv2.countNonZero(thresh)


def main():
    print("Loading YOLOv8 Nano model...")
    model = YOLO("yolov8n.pt")

    print("Opening camera...")
    source = FrameSource()

    recent = deque(maxlen=SMOOTH_WINDOW)   # last few YOLO headcounts
    is_awake = False
    last_person_time = time.time()
    last_yolo_time = 0.0
    last_post_time = 0.0
    prev_gray = None

    print("Camera active. Running motion gate + low-rate YOLO checks.")
    while True:
        frame = source.read()
        if frame is None:
            time.sleep(0.5)
            continue

        now = time.time()
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (21, 21), 0)
        moved = prev_gray is not None and motion_score(prev_gray, gray) > MOTION_PIXELS
        prev_gray = gray

        # Decide whether to run YOLO on THIS frame.
        if is_awake:
            run_yolo = (now - last_yolo_time) >= 1.0 / AWAKE_FPS
        else:
            run_yolo = moved or (now - last_yolo_time) >= ASLEEP_CHECK_SECONDS

        if run_yolo:
            results = model(frame, classes=[0], imgsz=YOLO_IMGSZ, conf=YOLO_CONF, verbose=False)
            count = len(results[0].boxes)
            last_yolo_time = now
            recent.append(count)

            if count > 0:
                last_person_time = now
                if not is_awake:
                    print(f"[WAKE] {count} person(s) found")
                is_awake = True
            elif is_awake and (now - last_person_time) > YOLO_SLEEP_DELAY:
                print(f"[SLEEP] nobody for {YOLO_SLEEP_DELAY:.0f}s - low-rate checks only")
                is_awake = False

        # Post the smoothed count. We only post once we have a real YOLO
        # reading, so "asleep" never fakes a zero.
        if recent and (now - last_post_time) >= POST_INTERVAL:
            smoothed = int(statistics.median(recent))
            try:
                r = requests.post(API_URL, json={"occupant_count": smoothed},
                                  headers=HEADERS, timeout=2)
                tag = "awake" if is_awake else "asleep"
                print(f"--> {tag}: sent {smoothed} (last readings {list(recent)}) [{r.status_code}]")
            except Exception as e:
                print(f"post failed: {e}")
            last_post_time = now

        # Don't spin the CPU on a fast camera.
        time.sleep(0.03)


if __name__ == "__main__":
    main()