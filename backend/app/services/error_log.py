"""A short in-memory list of recent server errors for the Developer's Diagnostics page.

Only a cleaned-up summary is kept: the error type, a message with personal details removed, the route,
and the place in the code. Request bodies, SQL parameters, emails, phone numbers and tokens are never
stored. The list lives in memory, so it is empty again after the server restarts or spins down."""
import re
import threading
import traceback
from collections import OrderedDict
from datetime import datetime

MAX_ENTRIES = 100
_lock = threading.Lock()
_entries = OrderedDict()  # signature -> entry

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
_LONG_TOKEN = re.compile(r"\b[A-Za-z0-9_\-]{28,}\b")
_DIGITS = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_PARAMS = re.compile(r"\[(SQL|parameters):.*", re.S | re.I)
_QUOTED = re.compile(r"'[^']{1,80}'")

# (pattern in the message, what it usually means and what to do)
HINTS = [
    (r"\(1364,", "A required column has no value. The table in the database still has an old NOT NULL column "
                 "that the code no longer fills in. The Table structure check above names it."),
    (r"\(1054,", "The code uses a column the database does not have. Check Table structure problems above."),
    (r"\(1146,", "The code uses a table the database does not have. Check Table structure problems above."),
    (r"\(1406,", "A value is longer than its column allows. Shorten the value or widen the column."),
    (r"\(1048,", "A required column received an empty value."),
    (r"\(1062,", "A duplicate value in a column that must be unique."),
    (r"\(1452,", "A foreign key points to a row that does not exist."),
    (r"\(2006,|\(2013,|\(2003,|gone away|Lost connection", "The database connection dropped or could not be reached. "
                 "On a free host this is often a sleeping database; retry, then check the database status."),
    (r"Timeout|timed out", "A slow external service or database call. Retry, then check the provider status."),
    (r"KeyError|TypeError|AttributeError|NoneType", "A code bug: the code received data in a shape it did not expect. "
                 "See the location column."),
]


def _clean(text, limit=300):
    text = _PARAMS.sub("", str(text or ""))
    text = _EMAIL.sub("[email]", text)
    text = _JWT.sub("[token]", text)
    text = _LONG_TOKEN.sub("[token]", text)
    text = _DIGITS.sub("[number]", text)
    text = " ".join(text.split())
    return text[:limit]


def _message_of(error):
    # For database errors the driver's own message (the .orig) is enough and holds no row data.
    inner = getattr(error, "orig", None)
    return _clean(inner if inner is not None else error)


def _location_of(error):
    try:
        frames = traceback.extract_tb(error.__traceback__)
    except Exception:  # noqa: BLE001
        return ""
    for frame in reversed(frames):
        name = frame.filename.replace("\\", "/")
        if "/app/" in name and "site-packages" not in name:
            return f"{name.split('/app/', 1)[1]}:{frame.lineno} in {frame.name}"
    return ""


def _hint_for(message, kind):
    haystack = f"{kind} {message}"
    for pattern, hint in HINTS:
        if re.search(pattern, haystack, re.I):
            return hint
    return ""


def record(error, method=None, path=None):
    """Remember one unhandled error. Never raises: logging must not break a request."""
    try:
        kind = type(getattr(error, "orig", None) or error).__name__
        message = _message_of(error)
        route = f"{method or ''} {(path or '').split('?')[0]}".strip()
        signature = (kind, message, route)
        now = datetime.utcnow().isoformat(timespec="seconds")
        with _lock:
            entry = _entries.pop(signature, None)
            if entry is None:
                entry = {"type": kind, "message": message, "route": route, "location": _location_of(error),
                         "hint": _hint_for(message, kind), "count": 0, "firstSeen": now}
            entry["count"] += 1
            entry["lastSeen"] = now
            _entries[signature] = entry
            while len(_entries) > MAX_ENTRIES:
                _entries.popitem(last=False)
    except Exception:  # noqa: BLE001
        pass


def recent():
    with _lock:
        return list(reversed(list(_entries.values())))


def clear():
    with _lock:
        _entries.clear()
