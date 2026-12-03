import os
import platform
import sys
import time
from datetime import datetime

from flask import Blueprint, current_app, jsonify
from sqlalchemy import inspect, text

from app.extensions import db
from app.services import error_log
from app.utils.auth_decorators import require_permission

admin_diagnostics_bp = Blueprint("admin_diagnostics", __name__, url_prefix="/api/admin/diagnostics")

_STARTED = time.time()

# Only whether each setting is filled in. The values themselves are never sent.
SETTINGS = [
    ("SECRET_KEY", "Login signing key", True),
    ("DB_HOST", "Database host", True),
    ("DB_PASSWORD", "Database password", True),
    ("DB_SSL_CA", "Database SSL certificate", False),
    ("FRONTEND_URL", "Website address used in emails", True),
    ("MAILJET_API_KEY", "Mailjet email key", False),
    ("MAILJET_API_SECRET", "Mailjet email secret", False),
    ("RESEND_API_KEY", "Resend email key", False),
    ("PAYMONGO_SECRET_KEY", "PayMongo payment key", False),
    ("PAYMONGO_WEBHOOK_SECRET", "PayMongo webhook secret", False),
    ("GOOGLE_CLIENT_ID", "Google sign-in", False),
    ("TURNSTILE_SECRET_KEY", "Cloudflare Turnstile", False),
]


def _database_ok():
    try:
        started = time.perf_counter()
        db.session.execute(text("SELECT 1"))
        return "ok", round((time.perf_counter() - started) * 1000)
    except Exception:  # noqa: BLE001
        db.session.rollback()
        return "unreachable", None


@admin_diagnostics_bp.get("/health")
@require_permission("diagnostics")
def health():
    """Server and database health. Returns no customer, payment, or security data."""
    database, _ = _database_ok()
    return jsonify({"status": "ok" if database == "ok" else "degraded", "database": database,
                    "serverTime": datetime.utcnow().isoformat()})


@admin_diagnostics_bp.get("/report")
@require_permission("diagnostics")
def report():
    """One technical report: server, database, configuration and table structure.
    It holds names and counts only. No customer, order, payment or admin-security data."""
    database, latency = _database_ok()

    settings = [{"key": key, "label": label, "set": bool(os.environ.get(key)), "required": required}
                for key, label, required in SETTINGS]
    config = current_app.config
    options = {
        "emailProvider": config.get("EMAIL_PROVIDER"),
        "paymentDemoMode": os.environ.get("PAYMENT_DEMO_MODE", ""),
        "adminOtpRequired": bool(config.get("ADMIN_OTP_REQUIRED")),
        "adminIdleMinutes": config.get("ADMIN_IDLE_MINUTES"),
    }

    tables, problems = [], []
    if database == "ok":
        try:
            inspector = inspect(db.engine)
            existing = set(inspector.get_table_names())
            for table in db.metadata.sorted_tables:
                if table.name not in existing:
                    problems.append({"table": table.name, "kind": "missing_table",
                                     "detail": "The table does not exist in the database."})
                    continue
                actual = {c["name"]: c for c in inspector.get_columns(table.name)}
                wanted = {c.name for c in table.columns}
                for name in sorted(wanted - set(actual)):
                    problems.append({"table": table.name, "kind": "missing_column", "column": name,
                                     "detail": "The code expects this column but the database lacks it."})
                for name, col in actual.items():
                    # This is the kind of leftover that made service requests fail with error 1364.
                    if name not in wanted and not col["nullable"] and col.get("default") is None \
                            and not col.get("autoincrement"):
                        problems.append({"table": table.name, "kind": "required_leftover", "column": name,
                                         "detail": "Old required column the code no longer fills in. "
                                                   "Inserts into this table will fail."})
                tables.append({"name": table.name, "columns": len(actual)})
        except Exception as error:  # noqa: BLE001
            db.session.rollback()
            problems.append({"table": "-", "kind": "check_failed", "detail": type(error).__name__})

    missing_required = [s["label"] for s in settings if s["required"] and not s["set"]]
    status = "ok"
    if database != "ok":
        status = "down"
    elif problems or missing_required:
        status = "attention"

    return jsonify({
        "status": status,
        "serverTime": datetime.utcnow().isoformat(),
        "uptimeSeconds": int(time.time() - _STARTED),
        "python": sys.version.split()[0],
        "platform": platform.system(),
        "database": {"status": database, "latencyMs": latency, "dialect": db.engine.dialect.name,
                     "tables": tables},
        "settings": settings,
        "options": options,
        "problems": problems,
    })


@admin_diagnostics_bp.get("/errors")
@require_permission("diagnostics")
def recent_errors():
    """Recent server errors with personal details removed. Empty again after a server restart."""
    return jsonify({"errors": error_log.recent()})


@admin_diagnostics_bp.post("/errors/clear")
@require_permission("diagnostics")
def clear_errors():
    error_log.clear()
    return jsonify({"ok": True})
