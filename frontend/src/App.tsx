
import { useEffect, useState } from "react";
import "./App.css";

const API =
  (import.meta.env.VITE_API_URL as string)?.replace(/\/$/, "") ||
  "http://127.0.0.1:8000";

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
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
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
      setMessage("Could not load incidents. Check that the backend is running.");
    }
  }

  useEffect(() => {
    fetch(`${API}/api/health`)
      .then((response) => {
        if (!response.ok) throw new Error("Backend unavailable");
        return response.json();
      })
      .then((data) =>
        setBackend(data.status === "healthy" ? "Connected" : "Unavailable")
      )
      .catch(() => setBackend("Offline"));

    loadIncidents();
  }, []);

  async function handleVideo(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;

    setLoading(true);
    setMessage("Analyzing video. Please wait...");
    setFramesChecked(null);
    setPeopleDetected(null);
    setZoneEvents(null);

    const formData = new FormData();
    formData.append("file", file);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 90000);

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
          `Server returned status ${response.status}. The video may have exceeded hosting processing limits.`
        );
      }

      if (!response.ok) {
        throw new Error(data.detail || "Video analysis failed");
      }

      setFramesChecked(data.frames_checked);
      setPeopleDetected(data.person_detections);
      setZoneEvents(data.restricted_zone_events);
      setMessage("Video analysis completed successfully.");
      await loadIncidents();
    } catch (error) {
      clearTimeout(timeoutId);
      if (error instanceof DOMException && error.name === "AbortError") {
        setMessage(
          "Video analysis timed out. Try uploading a shorter video clip (under 15-20 seconds)."
        );
      } else {
        setMessage(
          error instanceof Error ? error.message : "Could not analyze video."
        );
      }
    } finally {
      setLoading(false);
      event.target.value = "";
    }
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <h2>🛡 SafeSight AI</h2>
        <p>WORKPLACE SAFETY</p>
        <div className="nav active">▦ Overview</div>
        <div className="nav">◉ Zone Monitoring</div>
        <div className="nav">▤ Incident Reports</div>
        <div className="nav">▥ Analytics</div>
        <div className="system">
          BACKEND STATUS<br />
          <strong>{backend}</strong>
        </div>
      </aside>

      <main className="content">
        <header className="topbar">
          <span>SAFETY INTELLIGENCE / Overview</span>
          <span className="live">
            ● {backend === "Connected" ? "SYSTEM ONLINE" : "CHECK SYSTEM"}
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
            <small>Records in SQLite</small>
          </article>
          <article className="stat">
            <p>Zones Monitored</p>
            <h2>01</h2>
            <small>Restricted Zone A</small>
          </article>
          <article className="stat">
            <p>People Detections</p>
            <h2>{peopleDetected ?? "—"}</h2>
            <small>From latest video analysis</small>
          </article>
          <article className="stat">
            <p>Backend</p>
            <h2 className="green">{backend}</h2>
            <small>FastAPI connection</small>
          </article>
        </section>

        <section className="panel">
          <h2>Video Safety Analysis</h2>
          <p>Select a short video containing people to analyze it.</p>
          <label className="upload">
            {loading ? "Analyzing video..." : "Choose video and run AI detection"}
            <input
              type="file"
              accept="video/mp4,video/avi,video/quicktime,video/x-matroska,.mkv"
              onChange={handleVideo}
              disabled={loading}
            />
          </label>

          {message && <p role="status">{message}</p>}

          {framesChecked !== null && (
            <div className="analysis-results">
              <p>Frames checked: <strong>{framesChecked}</strong></p>
              <p>Person detections: <strong>{peopleDetected}</strong></p>
              <p>Restricted-zone events: <strong>{zoneEvents}</strong></p>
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
