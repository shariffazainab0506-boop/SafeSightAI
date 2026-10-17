import os
import sqlite3
import tempfile
from datetime import datetime, timezone

import cv2
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from ultralytics import YOLO

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "safesight.db")
MODEL_PATH = os.path.join(BASE_DIR, "yolov8n.pt")

# Database Configuration:
# When DATABASE_URL is set (e.g. Supabase PostgreSQL in production on Render),
# the app uses PostgreSQL. If DATABASE_URL is omitted or blank, it falls back
# to local SQLite (safesight.db).
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
IS_POSTGRES = bool(DATABASE_URL and DATABASE_URL.startswith(("postgres://", "postgresql://")))
if IS_POSTGRES and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)


def get_db_connection():
    if IS_POSTGRES:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        conn = psycopg2.connect(DATABASE_URL, connect_timeout=10)
        return conn, "postgres"
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn, "sqlite"


def init_db():
    try:
        conn, engine = get_db_connection()
    except Exception as e:
        print(f"[SafeSight Warning] Database connection failed on startup: {e}")
        return False

    try:
        if engine == "postgres":
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS incidents (
                        id SERIAL PRIMARY KEY,
                        timestamp TEXT NOT NULL,
                        event TEXT NOT NULL,
                        zone TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        source TEXT NOT NULL
                    )
                """)
            conn.commit()
        else:
            with conn:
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
        return True
    except Exception as e:
        print(f"[SafeSight Warning] Table initialization failed: {e}")
        return False
    finally:
        conn.close()


def fetch_incidents(limit: int = 100):
    try:
        conn, engine = get_db_connection()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection error: {e}")

    try:
        if engine == "postgres":
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT id, timestamp, event, zone, confidence, source FROM incidents ORDER BY id DESC LIMIT %s",
                    (limit,),
                )
                return [dict(row) for row in cur.fetchall()]
        else:
            with conn:
                rows = conn.execute(
                    "SELECT * FROM incidents ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_all_incidents():
    try:
        conn, engine = get_db_connection()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection error: {e}")

    try:
        if engine == "postgres":
            with conn.cursor() as cur:
                cur.execute("DELETE FROM incidents")
            conn.commit()
        else:
            with conn:
                conn.execute("DELETE FROM incidents")
    finally:
        conn.close()


def insert_incidents(incidents_list):
    if not incidents_list:
        return
    try:
        conn, engine = get_db_connection()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection error: {e}")

    try:
        if engine == "postgres":
            with conn.cursor() as cur:
                for inc in incidents_list:
                    cur.execute(
                        """INSERT INTO incidents (timestamp, event, zone, confidence, source)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (
                            inc["timestamp"],
                            inc["event"],
                            inc["zone"],
                            inc["confidence"],
                            inc["source"],
                        ),
                    )
            conn.commit()
        else:
            with conn:
                for inc in incidents_list:
                    conn.execute(
                        """INSERT INTO incidents (timestamp, event, zone, confidence, source)
                           VALUES (?, ?, ?, ?, ?)""",
                        (
                            inc["timestamp"],
                            inc["event"],
                            inc["zone"],
                            inc["confidence"],
                            inc["source"],
                        ),
                    )
    finally:
        conn.close()


app = FastAPI(title="SafeSight AI")

# CORS Configuration:
# Supports local development, custom FRONTEND_URL, and production Vercel domains.
raw_origins = os.getenv("FRONTEND_URL", "").strip()
allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://safe-sight-ai-psi.vercel.app",
]
if raw_origins:
    for origin in raw_origins.split(","):
        cleaned = origin.strip().rstrip("/")
        if cleaned and cleaned not in allowed_origins:
            allowed_origins.append(cleaned)

allow_all = "*" in allowed_origins or os.getenv("ALLOW_ALL_CORS", "").lower() == "true"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all else allowed_origins,
    allow_origin_regex=None if allow_all else r"https:\/\/.*\.vercel\.app",
    allow_credentials=not allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)

model = None


def get_model():
    global model
    if model is None:
        try:
            import torch
            torch.set_num_threads(1)
        except Exception:
            pass
        if os.path.exists(MODEL_PATH):
            model = YOLO(MODEL_PATH)
        else:
            model = YOLO("yolov8n.pt")
    return model


@app.on_event("startup")
def startup_event():
    init_db()
    # Preload YOLO model and warm up into memory so the first request doesn't suffer cold-load delay
    try:
        import torch
        torch.set_num_threads(1)
        m = get_model()
        # Warmup single dummy inference to initialize weights and graph
        import numpy as np
        m.predict(np.zeros((64, 64, 3), dtype=np.uint8), classes=[0], conf=0.35, imgsz=256, verbose=False)
        print("[SafeSight] Model preloaded and single-thread execution configured.")
    except Exception as e:
        print(f"[SafeSight Warning] Startup model preload failed: {e}")


@app.get("/")
def home():
    return {"message": "SafeSight AI backend is running"}


@app.get("/api/health")
def health():
    db_ok = True
    db_err = None
    engine = "postgresql" if IS_POSTGRES else "sqlite"
    try:
        conn, _ = get_db_connection()
        conn.close()
    except Exception as e:
        db_ok = False
        db_err = str(e)

    return {
        "status": "healthy" if db_ok else "degraded",
        "project": "SafeSight AI",
        "database": engine,
        "database_connected": db_ok,
        "database_error": db_err,
        "version": "v1.2-optimized",
        "model_loaded": bool(model is not None),
    }


@app.get("/api/incidents")
def list_incidents():
    return fetch_incidents(100)


@app.delete("/api/incidents")
def clear_incidents():
    delete_all_incidents()
    return {"message": "Incident history cleared"}


def process_video_sync(temp_path: str, filename: str) -> dict:
    """Synchronous CPU-bound video processing executed in a threadpool to prevent blocking the async event loop."""
    cap = cv2.VideoCapture(temp_path)
    if not cap.isOpened():
        raise HTTPException(
            status_code=400,
            detail="Could not read this video. Try another MP4 file.",
        )

    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        detector = get_model()
        frames_checked = 0
        people_found = 0
        new_incidents = []

        # Cloud free-tier optimization:
        # On Render's shared 0.1 vCPU, deep learning inference on CPU must finish
        # well within Cloudflare proxy timeouts (<15s).
        # We sample up to 6 evenly distributed keyframes across the video using fast seeks.
        if total_frames > 0:
            num_samples = min(6, total_frames)
            if num_samples <= 1:
                target_indices = [0]
            else:
                target_indices = [int(i * (total_frames - 1) / (num_samples - 1)) for i in range(num_samples)]
            target_indices = sorted(list(set(target_indices)))

            for f_idx in target_indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue

                frames_checked += 1
                height, width = frame.shape[:2]

                # Demo restricted zone: rectangle in the middle-right of frame.
                zone_x1, zone_y1 = int(width * 0.40), int(height * 0.20)
                zone_x2, zone_y2 = int(width * 0.75), int(height * 0.85)

                results = detector.predict(
                    frame, classes=[0], conf=0.35, imgsz=256, verbose=False
                )

                for result in results:
                    if result.boxes is None:
                        continue
                    for box in result.boxes:
                        people_found += 1
                        x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                        confidence = float(box.conf[0])

                        # Ground position: bottom-center of bounding box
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
                                "source": filename or "uploaded video",
                            }
                            new_incidents.append(incident)
        else:
            # Fallback if frame count is unavailable from container headers
            frame_idx = 0
            while frames_checked < 6:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                if frame_idx % 15 == 0:
                    frames_checked += 1
                    height, width = frame.shape[:2]

                    zone_x1, zone_y1 = int(width * 0.40), int(height * 0.20)
                    zone_x2, zone_y2 = int(width * 0.75), int(height * 0.85)

                    results = detector.predict(
                        frame, classes=[0], conf=0.35, imgsz=256, verbose=False
                    )

                    for result in results:
                        if result.boxes is None:
                            continue
                        for box in result.boxes:
                            people_found += 1
                            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                            confidence = float(box.conf[0])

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
                                    "source": filename or "uploaded video",
                                }
                                new_incidents.append(incident)
                frame_idx += 1

        if frames_checked == 0:
            raise HTTPException(
                status_code=400,
                detail="No frames could be processed from this video.",
            )

        insert_incidents(new_incidents)

        return {
            "message": "Video analysis complete",
            "frames_checked": frames_checked,
            "person_detections": people_found,
            "restricted_zone_events": len(new_incidents),
            "incidents": new_incidents[:50],
            "zone_definition": "Middle-right demo rectangle",
        }
    finally:
        cap.release()


@app.post("/api/detect-video")
async def detect_video(file: UploadFile = File(...)):
    filename = (file.filename or "").lower()
    if not filename.endswith((".mp4", ".avi", ".mov", ".mkv")):
        raise HTTPException(
            status_code=400,
            detail="Upload an MP4, AVI, MOV or MKV video.",
        )

    suffix = os.path.splitext(filename)[1]
    temp_path = None

    try:
        # Stream upload in 1 MB chunks to prevent buffering large videos into RAM.
        MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB
        CHUNK_SIZE = 1024 * 1024  # 1 MB chunk
        total_bytes = 0

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
            temp_path = temp.name
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="Video must be 100 MB or smaller.",
                    )
                temp.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=400,
                detail="The uploaded video is empty.",
            )

        # Offload CPU-heavy inference to a threadpool so the main asyncio event loop never blocks
        result = await run_in_threadpool(process_video_sync, temp_path, file.filename or "video")
        return result

    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
        await file.close()
