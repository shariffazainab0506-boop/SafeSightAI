import { useEffect, useState } from "react";
import "./App.css";

const API =
  (import.meta.env.VITE_API_URL as string)?.replace(/\/$/, "") ||
  (import.meta.env.DEV
    ? "http://127.0.0.1:8000"
    : "https://safesightai-ifi9.onrender.com");

type Incident = {
  id: number;
  timestamp: string;
  event: string;
  zone: string;
  confidence: number;
  source: string;
};

function App() {
  const [backend, setBackend] = useState("Checking...");
  const [dbEngine, setDbEngine] = useState<string>("database");
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [messageType, setMessageType] = useState<"info" | "success" | "error" | "">("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [framesChecked, setFramesChecked] = useState<number | null>(null);
  const [peopleDetected, setPeopleDetected] = useState<number | null>(null);
  const [zoneEvents, setZoneEvents] = useState<number | null>(null);

  async function loadIncidents() {
    try {
      const response = await fetch(`${API}/api/incidents`);
      if (!response.ok) throw new Error("Could not load incidents");
      const data = await response.json();
      setIncidents(data);
    } catch {
      setMessageType("error");
      setMessage("Could not load incidents. Check that the backend is running.");
    }
  }

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let isMounted = true;

    function checkHealth() {
      fetch(`${API}/api/health`)
        .then((response) => {
          if (!response.ok) throw new Error("Backend unavailable");
          return response.json();
        })
        .then((data) => {
          if (!isMounted) return;
          setBackend(data.status === "healthy" ? "Connected" : "Unavailable");
          if (data.database) {
            setDbEngine(data.database === "postgresql" ? "PostgreSQL" : "SQLite");
          }
        })
        .catch(() => {
          if (!isMounted) return;
          setBackend("Connecting...");
          // Retry every 5 seconds to wake up free Render container if it was sleeping
          timer = setTimeout(checkHealth, 5000);
        });
    }

    checkHealth();
    loadIncidents();

    return () => {
      isMounted = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  async function handleFileSelect(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;

    // Reset native input so choosing the same file again still fires onChange
    event.target.value = "";

    // 1. Client-side File Size Validation (100 MB max)
    const MAX_SIZE_MB = 100;
    if (file.size > MAX_SIZE_MB * 1024 * 1024) {
      setMessageType("error");
      setMessage(
        `Selected video is ${(file.size / (1024 * 1024)).toFixed(1)} MB. The maximum upload size is ${MAX_SIZE_MB} MB. Please choose a smaller or lower-resolution video clip.`
      );
      setSelectedFile(null);
      return;
    }

    if (file.size === 0) {
      setMessageType("error");
      setMessage("The selected video file is empty (0 bytes). Please choose a valid video.");
      setSelectedFile(null);
      return;
    }

    // 2. Client-side File Format Validation (supporting desktop and mobile extensions/MIME)
    const validExtensions = [".mp4", ".mov", ".webm", ".avi", ".mkv", ".m4v", ".3gp"];
    const fileName = (file.name || "").toLowerCase();
    const hasValidExt = validExtensions.some((ext) => fileName.endsWith(ext));
    const hasValidMime = file.type.startsWith("video/") || file.type === "";

    if (!hasValidExt && !hasValidMime) {
      setMessageType("error");
      setMessage(
        "Unsupported video format. Please select an MP4, MOV, WebM, AVI, or MKV video recording."
      );
      setSelectedFile(null);
      return;
    }

    setSelectedFile(file);
    await uploadAndAnalyze(file);
  }

  async function uploadAndAnalyze(file: File) {
    if (backend === "Connecting..." || backend === "Checking...") {
      setMessageType("info");
      setMessage(
        "Cloud backend is currently waking up from sleep mode (Render free tier). Please wait a few seconds until SYSTEM ONLINE appears before uploading."
      );
      return;
    }

    setLoading(true);
    setMessageType("info");
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    setMessage(
      `Uploading & analyzing "${file.name}" (${sizeMb} MB)... SafeSight AI is evaluating keyframes.`
    );
    setFramesChecked(null);
    setPeopleDetected(null);
    setZoneEvents(null);

    const formData = new FormData();
    formData.append("file", file);

    const controller = new AbortController();
    // 120-second timeout to accommodate mobile network upload latency
    const timeoutId = setTimeout(() => controller.abort(), 120000);

    try {
      const response = await fetch(`${API}/api/detect-video`, {
        method: "POST",
        body: formData,
        signal: controller.signal,
      });
      clearTimeout(timeoutId);

      let data: any;
      try {
        data = await response.json();
      } catch {
        throw new Error(
          `Server returned HTTP ${response.status}. The upload may have been interrupted or exceeded cloud memory limits.`
        );
      }

      if (!response.ok) {
        throw new Error(data.detail || "Video analysis failed on server.");
      }

      setFramesChecked(data.frames_checked);
      setPeopleDetected(data.person_detections);
      setZoneEvents(data.restricted_zone_events);
      setMessageType("success");
      setMessage(
        `Analysis complete! Scanned ${data.frames_checked} keyframes: ${data.person_detections} people detected, ${data.restricted_zone_events} safety zone event(s) recorded.`
      );
      await loadIncidents();
    } catch (error) {
      clearTimeout(timeoutId);
      setMessageType("error");
      if (error instanceof DOMException && error.name === "AbortError") {
        setMessage(
          "Upload or analysis timed out. On mobile data, try a shorter or compressed video clip (under 25 MB) or connect to Wi-Fi."
        );
      } else if (
        error instanceof Error &&
        (error.message.includes("Failed to fetch") ||
          error.message.includes("NetworkError") ||
          error.message.includes("Load failed"))
      ) {
        setMessage(
          "Connection failed (Failed to fetch). This typically happens when the video file is too large for mobile upload, or the server is waking up from sleep. Please check that Backend Status shows Connected, use a video under 50 MB, and tap again."
        );
      } else {
        setMessage(
          error instanceof Error ? error.message : "Could not analyze video."
        );
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <h2>🛡 SafeSight AI</h2>
          <p className="sidebar-tag">WORKPLACE SAFETY</p>
        </div>
        <nav className="sidebar-nav">
          <div className="nav active">▦ Overview</div>
          <div className="nav">◉ Zone Monitoring</div>
          <div className="nav">▤ Incident Reports</div>
          <div className="nav">▥ Analytics</div>
        </nav>
        <div className="system">
          BACKEND STATUS<br />
          <strong>{backend}</strong>
        </div>
      </aside>

      <main className="content">
        <header className="topbar">
          <span className="breadcrumb">SAFETY INTELLIGENCE / Overview</span>
          <span className={`live ${backend === "Connected" ? "" : "warning"}`}>
            ● {backend === "Connected" ? "SYSTEM ONLINE" : backend === "Connecting..." ? "SERVER WAKING UP..." : "CHECK SYSTEM"}
          </span>
        </header>

        <section className="heading">
          <h1>Safety Overview</h1>
          <p>AI-powered workplace safety and restricted-zone monitoring.</p>
        </section>

        <section className="stats">
          <article className="stat">
            <p>Saved Incidents</p>
            <h2>{incidents.length}</h2>
            <small>Stored in {dbEngine}</small>
          </article>
          <article className="stat">
            <p>Zones Monitored</p>
            <h2>01</h2>
            <small>Restricted Zone A</small>
          </article>
          <article className="stat">
            <p>People Detections</p>
            <h2>{peopleDetected ?? "—"}</h2>
            <small>From latest analysis</small>
          </article>
          <article className="stat">
            <p>Backend</p>
            <h2 className="green">{backend}</h2>
            <small>FastAPI + YOLOv8n</small>
          </article>
        </section>

        <section className="panel">
          <h2>Video Safety Analysis</h2>
          <p>Select or record a video on mobile or desktop to run AI restricted-zone detection.</p>

          <div className="upload-container">
            <input
              id="video-upload-input"
              type="file"
              accept="video/*,.mp4,.mov,.webm,.avi,.mkv,.m4v,.3gp"
              onChange={handleFileSelect}
              disabled={loading}
              className="file-input-hidden"
            />
            <button
              type="button"
              className="upload-action-btn"
              onClick={() => document.getElementById("video-upload-input")?.click()}
              disabled={loading}
            >
              {loading ? (
                <>
                  <span className="spinner"></span>
                  Analyzing video with AI...
                </>
              ) : (
                <>📹 Choose or Record Video</>
              )}
            </button>
            <p className="upload-hint">
              Supports MP4, MOV (iPhone), WebM (Android), AVI, MKV (up to 100 MB). Any duration supported.
            </p>
            {selectedFile && !loading && (
              <p className="selected-file-badge">
                Selected: <strong>{selectedFile.name}</strong> ({(selectedFile.size / (1024 * 1024)).toFixed(1)} MB)
              </p>
            )}
          </div>

          {message && (
            <div className={`status-banner ${messageType}`} role="status">
              {message}
            </div>
          )}

          {framesChecked !== null && (
            <div className="analysis-results">
              <div className="result-metric">
                <span className="metric-label">Frames Checked</span>
                <span className="metric-val">{framesChecked}</span>
              </div>
              <div className="result-metric">
                <span className="metric-label">Person Detections</span>
                <span className="metric-val">{peopleDetected}</span>
              </div>
              <div className="result-metric">
                <span className="metric-label">Restricted-Zone Events</span>
                <span className={`metric-val ${zoneEvents && zoneEvents > 0 ? "warning" : "ok"}`}>
                  {zoneEvents}
                </span>
              </div>
            </div>
          )}
        </section>

        <section className="panel">
          <h2>Recent Safety Events</h2>
          {incidents.length === 0 ? (
            <p>No saved incidents yet. Upload a video to begin.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>TIME</th>
                    <th>ZONE</th>
                    <th>EVENT</th>
                    <th>CONFIDENCE</th>
                    <th>SOURCE</th>
                  </tr>
                </thead>
                <tbody>
                  {incidents.map((incident) => (
                    <tr key={incident.id}>
                      <td>{new Date(incident.timestamp).toLocaleString()}</td>
                      <td>{incident.zone}</td>
                      <td>{incident.event}</td>
                      <td>{(incident.confidence * 100).toFixed(1)}%</td>
                      <td>{incident.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <button
            className="refresh-button"
            onClick={() => {
              setMessage("");
              loadIncidents();
            }}
          >
            Refresh incidents
          </button>
        </section>

        <footer>SafeSight AI | Workplace Safety Prototype</footer>
      </main>
    </div>
  );
}

export default App;
