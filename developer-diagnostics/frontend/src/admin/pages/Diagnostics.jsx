import { useEffect, useState } from "react";
import client from "../../api/client";

function uptime(seconds) {
  if (seconds == null) return "-";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

const STATUS_TEXT = { ok: "Healthy", attention: "Needs attention", down: "Database down" };

/** Technical health for developers: server, database, settings and table structure. Names and counts only. */
export default function Diagnostics() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [errors, setErrors] = useState([]);

  function load() {
    setLoading(true);
    client.get("/api/admin/diagnostics/report")
      .then((r) => { setData(r.data); setError(""); })
      .catch((err) => setError(err.response?.data?.error || "The report could not be loaded. The server may be waking up; try again in a minute."))
      .finally(() => setLoading(false));
    client.get("/api/admin/diagnostics/errors").then((r) => setErrors(r.data.errors)).catch(() => {});
  }

  function clearErrors() {
    client.post("/api/admin/diagnostics/errors/clear").then(() => setErrors([])).catch(() => {});
  }
  useEffect(load, []);

  return (
    <div>
      <div className="page-head">
        <div><h1>Diagnostics</h1><p>Server, database and configuration health. No customer, order or payment data is shown here.</p></div>
        <button type="button" className="btn btn-outline btn-sm" onClick={load} disabled={loading}>{loading ? "Checking..." : "Run checks again"}</button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {!data && !error && <p>Running checks...</p>}

      {data && (
        <>
          <div className="stat-grid">
            <div className="stat-box"><div className="label">Overall</div><div className="value">{STATUS_TEXT[data.status] || data.status}</div><div className="delta">{data.problems.length} structure problem{data.problems.length === 1 ? "" : "s"}</div></div>
            <div className="stat-box"><div className="label">Database</div><div className="value">{data.database.status === "ok" ? "Connected" : "Unreachable"}</div><div className="delta">{data.database.latencyMs != null ? `${data.database.latencyMs} ms` : "no response"} &middot; {data.database.dialect}</div></div>
            <div className="stat-box"><div className="label">Server uptime</div><div className="value">{uptime(data.uptimeSeconds)}</div><div className="delta">Python {data.python} &middot; {data.platform}</div></div>
            <div className="stat-box"><div className="label">Tables</div><div className="value">{data.database.tables.length}</div><div className="delta">checked against the code</div></div>
          </div>

          <h3>Table structure problems</h3>
          {data.problems.length === 0 ? (
            <div className="alert alert-success">Every table matches what the code expects.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Table</th><th>Column</th><th>Problem</th></tr></thead>
                <tbody>
                  {data.problems.map((p, i) => (
                    <tr key={i}><td>{p.table}</td><td>{p.column || "-"}</td><td>{p.detail}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3>Recent server errors</h3>
          {errors.length === 0 ? (
            <div className="alert alert-success">No errors recorded since the server last started.</div>
          ) : (
            <>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Last seen (UTC)</th><th>Times</th><th>Where</th><th>Error</th><th>Likely cause</th></tr></thead>
                  <tbody>
                    {errors.map((e, i) => (
                      <tr key={i}>
                        <td>{e.lastSeen.replace("T", " ")}</td>
                        <td>{e.count}</td>
                        <td>{e.route}{e.location && <><br /><small>{e.location}</small></>}</td>
                        <td><strong>{e.type}</strong><br /><small>{e.message}</small></td>
                        <td>{e.hint || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p><button type="button" className="btn btn-outline btn-sm" onClick={clearErrors}>Clear list</button>{" "}
                <small>Personal details are removed. The list resets when the server restarts or sleeps.</small></p>
            </>
          )}

          <h3>Configuration</h3>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Setting</th><th>Status</th></tr></thead>
              <tbody>
                {data.settings.map((s) => (
                  <tr key={s.key}>
                    <td>{s.label} <small>({s.key})</small></td>
                    <td><span className={`pill ${s.set ? "pill-approved" : s.required ? "pill-low" : "pill-pending"}`}>{s.set ? "Set" : s.required ? "Missing" : "Not set"}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            Email provider: <strong>{data.options.emailProvider}</strong> &middot; Payment demo mode: <strong>{data.options.paymentDemoMode || "off"}</strong> &middot;
            Admin sign-in code: <strong>{data.options.adminOtpRequired ? "required" : "off"}</strong> &middot; Idle timeout: <strong>{data.options.adminIdleMinutes} min</strong>
          </p>
          <p><small>Server time (UTC): {data.serverTime}</small></p>
        </>
      )}
    </div>
  );
}
