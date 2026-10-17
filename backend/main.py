
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

import cv2
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from ultralytics import YOLO

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "safesight.db")
MODEL_PATH = os.path.join(BASE_DIR, "yolov8n.pt")

app = FastAPI(title="SafeSight AI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

model = None


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event TEXT NOT NULL,
                zone TEXT NOT NULL,
                confidence REAL NOT NULL,
                source TEXT NOT NULL
            )
        """)


init_db()


def get_model():
    global model
    if model is None:
        model = YOLO(MODEL_PATH)
    return model


@app.get("/")
def home():
    return {"message": "SafeSight AI backend is running"}


@app.get("/api/health")
def health():
    return {"status": "healthy", "project": "SafeSight AI"}


@app.get("/api/incidents")
def list_incidents():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM incidents ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return [dict(row) for row in rows]


@app.delete("/api/incidents")
def clear_incidents():
    with get_db() as conn:
        conn.execute("DELETE FROM incidents")
    return {"message": "Incident history cleared"}


@app.post("/api/detect-video")
async def detect_video(file: UploadFile = File(...)):
    filename = (file.filename or "").lower()
    if not filename.endswith((".mp4", ".avi", ".mov", ".mkv")):
        raise HTTPException(
            status_code=400,
            detail="Upload an MP4, AVI, MOV or MKV video."
        )

    suffix = os.path.splitext(filename)[1]
    temp_path = None
    cap = None

    try:
        # Limit uploads to 100 MB.
        content = await file.read(100 * 1024 * 1024 + 1)
        if len(content) > 100 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Video must be 100 MB or smaller.")
        if not content:
            raise HTTPException(status_code=400, detail="The uploaded video is empty.")

        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix
        ) as temp:
            temp.write(content)
            temp_path = temp.name

        detector = get_model()
        cap = cv2.VideoCapture(temp_path)

        if not cap.isOpened():
            raise HTTPException(
                status_code=400,
                detail="Could not read this video. Try another MP4 file."
            )

        frame_number = 0
        frames_checked = 0
        people_found = 0
        new_incidents = []
        max_frames = 600

        while frame_number < max_frames:
            ok, frame = cap.read()
            if not ok:
                break

            frame_number += 1

            # Process every fifth frame to reduce CPU load.
            if frame_number % 5 != 0:
                continue

            frames_checked += 1
            height, width = frame.shape[:2]

            # Demo restricted zone: rectangle in the middle-right of frame.
            zone_x1, zone_y1 = int(width * 0.40), int(height * 0.20)
            zone_x2, zone_y2 = int(width * 0.75), int(height * 0.85)

            results = detector.predict(
                frame, classes=[0], conf=0.40, imgsz=416, verbose=False
            )

            for result in results:
                if result.boxes is None:
                    continue

                for box in result.boxes:
                    people_found += 1
                    x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    confidence = float(box.conf[0])

                    # Use the bottom-center of the person box as the
                    # approximate ground position.
                    person_x = (x1 + x2) // 2
                    person_y = y2

                    if (
                        zone_x1 <= person_x <= zone_x2
                        and zone_y1 <= person_y <= zone_y2
                    ):
                        incident = {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "event": "Person detected in restricted zone",
                            "zone": "Restricted Zone A",
                            "confidence": round(confidence, 3),
                            "source": file.filename or "uploaded video",
                        }
                        new_incidents.append(incident)

        if frames_checked == 0:
            raise HTTPException(
                status_code=400,
                detail="No frames could be processed from this video."
            )

        cap.release()
        cap = None

        # Store at most one incident per processed frame, so repeated
        # detections are possible in this prototype.
        with get_db() as conn:
            for incident in new_incidents:
                conn.execute(
                    """INSERT INTO incidents
                    (timestamp, event, zone, confidence, source)
                    VALUES (?, ?, ?, ?, ?)""",
                    (
                        incident["timestamp"],
                        incident["event"],
                        incident["zone"],
                        incident["confidence"],
                        incident["source"],
                    ),
                )

        return {
            "message": "Video analysis complete",
            "frames_checked": frames_checked,
            "person_detections": people_found,
            "restricted_zone_events": len(new_incidents),
            "incidents": new_incidents[:50],
            "zone_definition": "Middle-right demo rectangle",
        }

    finally:
        if cap is not None:
            cap.release()
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
        await file.close()
