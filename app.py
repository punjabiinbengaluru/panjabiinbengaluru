"""
Panjabi in Bengaluru - Main Application Web Controller
---
Author: Core Engineering
Date: April 2026

This module serves as the primary route handler for the Panjabi in Bengaluru user and admin dashboard.
It connects to a MongoDB URI, manages session states natively, runs capacity logic via waitlisting scripts,
and controls both the public-facing front-end and the deeply authenticated backend admin-portal.

Do NOT modify deeply-nested database aggregation pipelines without cross-checking Admin Stats views.
"""

import os
import re
import string
import random
import secrets
import base64
import hashlib
import threading
from datetime import datetime, timezone, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, flash, session, g, Response, abort, send_from_directory, jsonify
from pymongo import MongoClient
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
from bson.objectid import ObjectId

try:
    from whitenoise import WhiteNoise
except ImportError:
    WhiteNoise = None

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "panjabi-in-bengaluru-secret-2024")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
_static_hash_cache = {}
_static_hash_lock = threading.Lock()


def _get_static_asset_hash(filename):
    """Return a short content hash for a file inside static/, cached by mtime."""
    if not filename:
        return None
    full_path = os.path.abspath(os.path.join(STATIC_DIR, filename))
    if not full_path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(full_path):
        return None
    try:
        mtime_ns = os.stat(full_path).st_mtime_ns
    except OSError:
        return None
    with _static_hash_lock:
        cached = _static_hash_cache.get(filename)
        if cached and cached[0] == mtime_ns:
            return cached[1]
    try:
        with open(full_path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()[:8]
    except OSError:
        return None
    with _static_hash_lock:
        _static_hash_cache[filename] = (mtime_ns, digest)
    return digest


@app.url_defaults
def add_static_asset_version(endpoint, values):
    """Append a content hash query parameter to static URLs to bust stale browser caches."""
    if endpoint == "static" and "filename" in values and "v" not in values:
        asset_hash = _get_static_asset_hash(values["filename"])
        if asset_hash:
            values["v"] = asset_hash


if WhiteNoise is not None:
    os.makedirs(STATIC_DIR, exist_ok=True)
    app.wsgi_app = WhiteNoise(
        app.wsgi_app,
        root=STATIC_DIR,
        prefix="static/",
        max_age=31536000,
    )

PUBLIC_SITE_URL = (
    os.environ.get("PUBLIC_SITE_URL", "https://www.punjabiinbengaluru.com")
    .replace("panjabiinbengaluru.com", "punjabiinbengaluru.com")
    .rstrip("/")
)


def build_public_url(endpoint, **values):
    """Build an absolute public URL on the configured punjabiinbengaluru.com domain."""
    path = url_for(endpoint, _external=False, **values)
    return f"{PUBLIC_SITE_URL}{path}"


@app.context_processor
def inject_domain():
    return dict(app_domain=PUBLIC_SITE_URL)

# ── MongoDB Atlas ────────────────────────────────────────────────────────────
MONGO_URI = os.environ.get("MONGO_URI", "")

_mongo_client = None
_mongo_lock = threading.Lock()
_indexes_ensured = False


def get_mongo_client():
    """Return a thread-safe singleton MongoClient with connection pooling."""
    global _mongo_client
    if _mongo_client is None:
        with _mongo_lock:
            if _mongo_client is None:
                _mongo_client = MongoClient(
                    MONGO_URI,
                    maxPoolSize=50,
                    minPoolSize=2,
                    maxIdleTimeMS=45000,
                    connectTimeoutMS=5000,
                    serverSelectionTimeoutMS=5000,
                )
    return _mongo_client


def ensure_indexes(db):
    """Create indexes idempotently to prevent full-collection scans under load."""
    index_specs = [
        (db["members"], "email", {"unique": True}),
        (db["members"], "username", {}),
        (db["members"], "account_status", {}),
        (db["members"], "approved_at", {}),
        (db["events"], [("status", 1), ("event_datetime", 1)], {}),
        (db["applications"], [("status", 1), ("submitted_at", -1)], {}),
        (db["applications"], "email", {}),
        (db["admins"], "email", {}),
        (db["whatsapp_invites"], "token", {}),
        (db["whatsapp_invites"], [("member_email", 1), ("created_at", -1)], {}),
        (db["event_screenshots"], [("event_id", 1), ("reg_id", 1)], {"unique": True}),
    ]
    for collection, keys, opts in index_specs:
        try:
            collection.create_index(keys, **opts)
        except Exception as exc:
            app.logger.debug(f"Skipping index {keys} on {collection.name}: {exc}")


def get_db():
    """Return the MembershipApplications database using a pooled singleton client."""
    global _indexes_ensured
    db = get_mongo_client()["MembershipApplications"]
    if not _indexes_ensured and MONGO_URI:
        with _mongo_lock:
            if not _indexes_ensured:
                ensure_indexes(db)
                _indexes_ensured = True
    return db


def parse_object_id(raw_id):
    """Safely parse a string into a BSON ObjectId, returning None if invalid."""
    try:
        return ObjectId(raw_id)
    except Exception:
        return None


def decode_data_uri(data_uri, default_mime="image/jpeg"):
    """Decode a base64 data URI (or raw base64 string) into (bytes, mimetype)."""
    if not data_uri:
        return None, default_mime
    mime = default_mime
    b64_payload = data_uri
    if isinstance(data_uri, str) and data_uri.startswith("data:") and ";base64," in data_uri:
        header, b64_payload = data_uri.split(";base64,", 1)
        mime = header[5:] or default_mime
    try:
        return base64.b64decode(b64_payload), mime
    except Exception:
        return None, mime


def read_image_upload_data_uri(file_storage, default_mime="image/jpeg"):
    """Encode an uploaded Werkzeug FileStorage image into a base64 data URI, or return None."""
    if not file_storage or not file_storage.filename:
        return None
    raw_bytes = file_storage.read()
    if not raw_bytes:
        return None
    mime = file_storage.mimetype or default_mime
    return f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('utf-8')}"


def get_banner_event_ids(db, query):
    """Return a set of string event IDs matching query that have a stored banner without fetching blobs."""
    try:
        cursor = db["events"].find(
            {
                **query,
                "$or": [
                    {"has_banner": True},
                    {"banner_data": {"$nin": [None, ""]}},
                    {"banner": {"$nin": [None, ""]}},
                ],
            },
            {"_id": 1},
        )
        return {str(doc["_id"]) for doc in cursor}
    except Exception:
        return set()


def event_has_payment_qr(db, event, event_oid):
    """Return True if an event stores a payment QR image without transferring base64 payloads."""
    if event.get("has_payment_qr") is True:
        return True
    if event.get("has_payment_qr") is False:
        return False
    try:
        return (
            db["events"].find_one(
                {"_id": event_oid, "payment_qr_data": {"$nin": [None, ""]}},
                {"_id": 1},
            )
            is not None
        )
    except Exception:
        return False


def get_event_screenshot_reg_ids(db, event_oid):
    """Return registration IDs that have a payment screenshot without transferring base64 payloads."""
    ids = set()
    try:
        for doc in db["event_screenshots"].find({"event_id": str(event_oid)}, {"reg_id": 1}):
            if doc.get("reg_id"):
                ids.add(doc["reg_id"])
    except Exception:
        pass
    try:
        pipeline = [
            {"$match": {"_id": event_oid}},
            {
                "$project": {
                    "screenshot_ids": {
                        "$map": {
                            "input": {
                                "$filter": {
                                    "input": {"$ifNull": ["$registrations", []]},
                                    "as": "r",
                                    "cond": {
                                        "$or": [
                                            {"$eq": ["$$r.has_payment_screenshot", True]},
                                            {
                                                "$and": [
                                                    {"$ne": ["$$r.payment_screenshot", None]},
                                                    {"$ne": ["$$r.payment_screenshot", ""]},
                                                ]
                                            },
                                        ]
                                    },
                                }
                            },
                            "as": "r",
                            "in": "$$r.id",
                        }
                    }
                }
            },
        ]
        result = list(db["events"].aggregate(pipeline))
        if result:
            ids.update(result[0].get("screenshot_ids") or [])
    except Exception:
        pass
    return ids


TEAM_MEMBERS = [
    {
        "name": "Mehakdeep Singh",
        "role": "Co-Founder",
        "bio": "Passionate about building bridges between Punjabis across India. Mehakdeep leads community strategy, events, and growth initiatives for Punjabi in Bengaluru.",
        "instagram": "https://www.instagram.com/mehak.shokar/",
        "instagram_handle": "@mehak.shokar",
        "initials": "MS",
    },
    {
        "name": "Karun Pabbi",
        "role": "Co-Founder",
        "bio": "A connector at heart, Karun drives operations, networking events, and career development programs to make every member's experience exceptional.",
        "instagram": "https://www.instagram.com/karunpabbi/",
        "instagram_handle": "@karunpabbi",
        "initials": "KP",
    },
    {
        "name": "Preet Sahota",
        "role": "Events Head",
        "bio": "The engine behind every unforgettable gathering, Preet curates and leads all events and meetups — bringing the community together one incredible experience at a time.",
        "initials": "PS",
    },
    {
        "name": "Karanbir Singh",
        "role": "Content Lead",
        "bio": "The creative force behind the brand, Karanbir shapes the visual identity, storytelling, and cultural vision of Punjabi in Bengaluru.",
        "initials": "KS",
    },
]

WHATSAPP_INVITE_MAX_USES = int(os.environ.get("WHATSAPP_INVITE_MAX_USES", 3))
EVENT_MEMBER_AUDIENCES = ["bronze", "silver", "gold", "diamond"]


def generate_temp_password(length=12):
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def canonical_phone_digits(phone):
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


def is_valid_contact_phone(phone):
    phone_clean = re.sub(r"[\s\-()]", "", (phone or "").strip())
    return bool(
        re.fullmatch(r"(\+91|91|0)?[6-9]\d{9}", phone_clean)
        or re.fullmatch(r"\+[1-9]\d{7,14}", phone_clean)
    )


def phones_match(phone_a, phone_b):
    norm_a = canonical_phone_digits(phone_a)
    norm_b = canonical_phone_digits(phone_b)
    return bool(norm_a and norm_b and norm_a == norm_b)


def mask_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 2:
        return "**********"
    last2 = digits[-2:]
    if (
        len(digits) == 10
        or (len(digits) == 12 and digits.startswith("91"))
        or (len(digits) == 11 and digits.startswith("0"))
    ):
        return f"+91 ********{last2}"
    prefix = "+" if str(phone or "").strip().startswith("+") else ""
    masked_len = max(4, len(digits) - 2)
    return f"{prefix}{'*' * masked_len}{last2}"


def mask_email(email):
    email = (email or "").strip()
    if "@" not in email:
        return "****"
    local, domain = email.split("@", 1)
    if len(local) <= 1:
        masked_local = "****"
    elif len(local) == 2:
        masked_local = f"****{local[-1]}"
    else:
        masked_local = f"****{local[-2:]}"
    return f"{masked_local}@{domain}"


def find_doc_by_email(collection, email):
    email = (email or "").strip()
    if not email:
        return None
    doc = collection.find_one({"email": email})
    if doc:
        return doc
    return collection.find_one(
        {"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}
    )


def get_account_phone(db, account, is_admin=False):
    if not account:
        return ""
    phone = (account.get("phone") or "").strip()
    if phone or not is_admin:
        return phone
    member = find_doc_by_email(db["members"], account.get("email", ""))
    return (member.get("phone") or "").strip() if member else ""


def resolve_and_sync_admin_phone(db, admin):
    """Return admin's phone number, syncing from a matching member record when empty."""
    if not admin:
        return ""
    phone = (admin.get("phone") or "").strip()
    if phone:
        return phone
    fallback_phone = get_account_phone(db, admin, is_admin=True)
    if fallback_phone and db is not None and "_id" in admin:
        db["admins"].update_one(
            {"_id": admin["_id"]}, {"$set": {"phone": fallback_phone}}
        )
        admin["phone"] = fallback_phone
    return fallback_phone


def get_master_admin_password():
    """Return configured master admin password fallback."""
    return os.environ.get("MASTER_ADMIN_PASSWORD", "pib_master@mk@11")


def find_account_by_phone(db, phone_input, is_admin=False):
    norm_target = canonical_phone_digits(phone_input)
    if not norm_target:
        return None
    collection_name = "admins" if is_admin else "members"
    projection = {"email": 1, "phone": 1, "account_status": 1, "paused_until": 1, "name": 1}
    if len(norm_target) >= 10:
        tail = norm_target[-10:]
        for doc in db[collection_name].find({"phone": {"$regex": re.escape(tail)}}, projection):
            if phones_match(doc.get("phone", ""), phone_input):
                return doc
    for doc in db[collection_name].find({}, projection):
        doc_phone = get_account_phone(db, doc, is_admin=is_admin)
        if phones_match(doc_phone, phone_input):
            return doc
    return None


def get_member_access_issue(member, db=None):
    if not member:
        return "Member account not found."

    if member.get("account_status") == "deleted":
        return "This account has been deleted by the admin team."

    now = datetime.now(timezone.utc)
    paused_until = member.get("paused_until")

    if paused_until and paused_until > now:
        paused_text = paused_until.strftime("%d %b %Y, %I:%M %p UTC")
        return f"This account is paused until {paused_text}. Please try again later."

    if paused_until and paused_until <= now:
        if db:
            db["members"].update_one(
                {"_id": member["_id"]},
                {
                    "$set": {"account_status": "active"},
                    "$unset": {"paused_until": "", "paused_reason": ""},
                },
            )
        return None

    if member.get("account_status") == "paused":
        return "This account is temporarily paused by the admin team."

    return None


def normalize_event_audiences(raw_audiences):
    audiences = []
    if not raw_audiences:
        return list(EVENT_MEMBER_AUDIENCES)

    for audience in raw_audiences:
        audience = (audience or "").strip().lower()
        if audience == "all":
            audiences.extend(EVENT_MEMBER_AUDIENCES)
        elif audience in EVENT_MEMBER_AUDIENCES or audience == "public":
            audiences.append(audience)

    unique_audiences = []
    for audience in audiences:
        if audience not in unique_audiences:
            unique_audiences.append(audience)

    return unique_audiences or (list(EVENT_MEMBER_AUDIENCES) + ["public"])


def event_audiences(event):
    audiences = event.get("audiences")
    if not audiences:
        return list(EVENT_MEMBER_AUDIENCES)
    return audiences


def event_is_public(event):
    return "public" in event_audiences(event)


def event_has_passed(event, reference_time=None):
    event_datetime = event.get("event_datetime")
    if not event_datetime:
        return False

    if reference_time is None:
        reference_time = datetime.now(timezone.utc)

    if event_datetime.tzinfo is None:
        event_datetime = event_datetime.replace(tzinfo=timezone.utc)

    return event_datetime < reference_time


def event_member_labels(event):
    audiences = event_audiences(event)
    labels = []
    for audience in EVENT_MEMBER_AUDIENCES:
        if audience in audiences:
            labels.append(audience.capitalize())
    if "public" in audiences:
        labels.append("Public")
    return labels or ["All Members"]


def registration_matches_member(reg, member_email):
    """Return True if a registration belongs to member_email directly or via silent member mapping."""
    target = (member_email or "").strip().lower()
    if not target or not reg:
        return False
    return (
        (reg.get("member_email") or "").strip().lower() == target
        or (reg.get("email") or "").strip().lower() == target
    )


def generate_qr_png_bytes(payload, box_size=10, border=3):
    """Generate a crisp black-on-white PNG byte buffer for the given QR payload."""
    import struct
    import zlib
    import qrcode

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix) * box_size

    rows = []
    for row in matrix:
        pixel_row = bytearray([0])
        for cell in row:
            val = 0 if cell else 255
            pixel_row.extend([val] * box_size)
        raw_row = bytes(pixel_row)
        for _ in range(box_size):
            rows.append(raw_row)
    raw_image = b"".join(rows)

    def _chunk(chunk_type, data):
        chunk = chunk_type + data
        return (
            struct.pack("!I", len(data))
            + chunk
            + struct.pack("!I", zlib.crc32(chunk) & 0xFFFFFFFF)
        )

    ihdr = struct.pack("!IIBBBBB", size, size, 8, 0, 0, 0, 0)
    idat = zlib.compress(raw_image, level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def ensure_registration_checkin_token(db, event_oid, reg):
    """Ensure an approved registration has a unique checkin_token stored in MongoDB."""
    token = (reg.get("checkin_token") or "").strip()
    if token:
        return token
    token = secrets.token_urlsafe(18)
    reg["checkin_token"] = token
    db["events"].update_one(
        {"_id": event_oid, "registrations.id": reg["id"]},
        {"$set": {"registrations.$.checkin_token": token}},
    )
    return token


def _extract_checkin_token(raw_value):
    """Extract the check-in token from a scanned QR URL, pass code, or raw token."""
    raw = (raw_value or "").strip()
    if not raw:
        return ""
    if "token=" in raw:
        from urllib.parse import urlparse, parse_qs

        parsed = urlparse(raw)
        qs_tokens = parse_qs(parsed.query).get("token")
        if qs_tokens and qs_tokens[0]:
            return qs_tokens[0].strip()
    return raw


def _mark_registration_checked_in(db, event_oid, reg, admin_email=None):
    """Mark an approved event registration checked in and record member attendance."""
    update_fields = {
        "registrations.$.checked_in": True,
        "registrations.$.checked_in_at": datetime.now(timezone.utc),
    }
    if admin_email:
        update_fields["registrations.$.checked_in_by"] = admin_email

    db["events"].update_one(
        {"_id": event_oid, "registrations.id": reg["id"]},
        {"$set": update_fields},
    )
    member_target = (reg.get("member_email") or reg.get("email") or "").strip()
    if member_target:
        db["members"].update_one(
            {"email": member_target},
            {"$addToSet": {"attended_events": str(event_oid)}},
        )


def _perform_qr_checkin(db, event_oid, event, raw_token, admin_email):
    """Validate token/pass code for an event registration and check the attendee in."""
    token = _extract_checkin_token(raw_token)
    if not token:
        return False, 400, "No QR token or pass code provided.", None

    token_upper = token.upper()
    reg = next(
        (
            r
            for r in event.get("registrations", [])
            if (r.get("checkin_token") and r.get("checkin_token") == token)
            or (len(token_upper) == 8 and (r.get("checkin_token") or "")[:8].upper() == token_upper)
            or r.get("id") == token
        ),
        None,
    )
    if not reg:
        return False, 404, "No matching registration pass found for this event.", None

    if reg.get("status") != "approved":
        return (
            False,
            400,
            f"Cannot check in {reg.get('name', 'attendee')}: status is '{reg.get('status')}'.",
            reg,
        )

    if reg.get("checked_in"):
        return (
            True,
            200,
            f"{reg.get('name', 'Attendee')} is already checked in.",
            {**reg, "already_checked_in": True},
        )

    _mark_registration_checked_in(db, event_oid, reg, admin_email=admin_email)
    return (
        True,
        200,
        f"Checked in {reg.get('name', 'Attendee')}!",
        {**reg, "checked_in": True, "already_checked_in": False},
    )


def populate_event_display_fields(event):
    """Populate date, time, date_str, time_str, and normalized is_paid on an event dict."""
    event_dt = event.get("event_datetime")
    if event_dt:
        event["date"] = event.get("date") or event_dt.strftime("%Y-%m-%d")
        event["time"] = event.get("time") or event_dt.strftime("%H:%M")
        event["date_str"] = event_dt.strftime("%d %b %Y")
        event["time_str"] = event_dt.strftime("%I:%M %p")
    else:
        event["date_str"] = event.get("date_str") or event.get("date") or "TBD"
        event["time_str"] = event.get("time_str") or event.get("time") or "TBD"

    if event.get("is_paid") is True:
        event["is_paid"] = "yes"
    elif event.get("is_paid") is False:
        event["is_paid"] = "no"
    return event


# ── Auth Decorator ───────────────────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        member_email = session.get("member_email")
        if not member_email:
            flash("Please log in to access the dashboard.", "error")
            return redirect(url_for("login"))

        db = get_db()
        member = find_doc_by_email(db["members"], member_email)
        access_issue = get_member_access_issue(member, db=db)
        if access_issue:
            session.clear()
            flash(access_issue, "error")
            return redirect(url_for("login"))

        g.current_member = member

        if member.get("is_first_login") and request.endpoint not in (
            "change_password",
            "logout",
        ):
            flash("Please set a new permanent password before continuing.", "error")
            return redirect(url_for("change_password"))

        return f(*args, **kwargs)

    return decorated_function


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "admin_email" not in session:
            return redirect(url_for("admin_login"))

        db = get_db()
        admin = find_doc_by_email(db["admins"], session["admin_email"])
        if not admin:
            session.pop("admin_email", None)
            session.pop("admin_name", None)
            session.pop("admin_roles", None)
            session.pop("admin_master_login", None)
            return redirect(url_for("admin_login"))

        g.current_admin = admin

        if (
            not session.get("admin_master_login")
            and admin.get("is_first_login")
            and request.endpoint not in ("admin_change_password", "admin_logout")
        ):
            flash(
                "Please set a new permanent password before continuing.", "error"
            )
            return redirect(url_for("admin_change_password"))

        if (
            not resolve_and_sync_admin_phone(db, admin)
            and request.endpoint
            not in ("admin_profile", "admin_change_password", "admin_logout")
        ):
            flash(
                "Please add your phone number to your admin profile before continuing.",
                "error",
            )
            return redirect(url_for("admin_profile"))

        return f(*args, **kwargs)

    return decorated_function


@app.after_request
def add_no_cache_headers(response):
    """Prevent browsers or proxies from caching auth redirects or portal pages."""
    if request.endpoint != "static" and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = (
            "private, no-store, no-cache, must-revalidate, max-age=0"
        )
    return response


def role_required(role_name):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            admin_roles = session.get("admin_roles", {})
            if not admin_roles.get("all_access") and not admin_roles.get(role_name):
                flash("You do not have permission to view that portal.", "error")
                return redirect(url_for("admin_dashboard"))
            return f(*args, **kwargs)

        return decorated_function

    return decorator


def _serve_static_asset(subdir, filename, mimetype):
    """Serve a root-level icon or manifest asset with public caching headers."""
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    target_dir = os.path.join(static_dir, subdir) if subdir else static_dir
    resp = send_from_directory(target_dir, filename, mimetype=mimetype, max_age=86400)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/favicon.ico")
def favicon():
    return _serve_static_asset("assets", "PIB_Monogram_Wine.svg", "image/svg+xml")


@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
@app.route("/apple-touch-icon-120x120.png")
@app.route("/apple-touch-icon-152x152.png")
@app.route("/apple-touch-icon-180x180.png")
def apple_touch_icon():
    return _serve_static_asset("assets", "apple-touch-icon.png", "image/png")


@app.route("/site.webmanifest")
def site_webmanifest():
    return _serve_static_asset("", "site.webmanifest", "application/manifest+json")


@app.route("/admin-portal/manifest.webmanifest")
def admin_manifest():
    return _serve_static_asset("", "admin.webmanifest", "application/manifest+json")


@app.route("/sw.js")
def service_worker():
    return _serve_static_asset("", "sw.js", "application/javascript")


def _get_vapid_keys(db):
    """Return (public_key_b64, private_key_pem, claim_email) from env or MongoDB app_settings."""
    claim_email = os.environ.get("VAPID_CLAIM_EMAIL", "mailto:info@punjabiinbengaluru.com").strip()
    if not claim_email.startswith("mailto:"):
        claim_email = f"mailto:{claim_email}"

    env_pub = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
    env_priv = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    if env_pub and env_priv:
        return env_pub, env_priv.replace("\\n", "\n"), claim_email

    doc = db["app_settings"].find_one({"_id": "vapid_keys"})
    if doc and doc.get("public_key") and doc.get("private_key"):
        return doc["public_key"], doc["private_key"], claim_email

    try:
        import base64
        from py_vapid import Vapid01
        from cryptography.hazmat.primitives import serialization

        vapid = Vapid01()
        vapid.generate_keys()
        raw_pub = vapid.public_key.public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        pub_b64 = base64.urlsafe_b64encode(raw_pub).rstrip(b"=").decode("ascii")
        priv_pem = vapid.private_pem().decode("ascii")
        db["app_settings"].update_one(
            {"_id": "vapid_keys"},
            {
                "$set": {
                    "public_key": pub_b64,
                    "private_key": priv_pem,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            upsert=True,
        )
        return pub_b64, priv_pem, claim_email
    except Exception as exc:
        app.logger.error("Failed to initialize VAPID keys: %s", exc)
        return None, None, claim_email


def send_new_event_push_notifications(db, event):
    """Send Web Push notifications to all subscribed users when an event is approved."""
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        app.logger.warning("pywebpush not installed; skipping push notifications.")
        return 0

    _, priv_key, claim_email = _get_vapid_keys(db)
    if not priv_key:
        return 0

    subs = list(db["push_subscriptions"].find({}))
    if not subs:
        return 0

    event_id = str(event["_id"])
    title = event.get("title", "New Event")
    date_part = event.get("date_str") or event.get("date") or ""
    loc_part = event.get("location") or ""
    body_parts = [p for p in (date_part, loc_part) if p]
    payload = json.dumps(
        {
            "title": f"New Event: {title}",
            "body": " • ".join(body_parts) if body_parts else "Tap to view details and register.",
            "url": url_for("event_details", event_id=event_id),
            "icon": "/static/assets/icon-192.png",
            "badge": "/static/assets/icon-192.png",
        }
    )

    sent = 0
    for sub in subs:
        subscription_info = {
            "endpoint": sub.get("endpoint"),
            "keys": sub.get("keys", {}),
        }
        if not subscription_info["endpoint"]:
            continue
        try:
            webpush(
                subscription_info=subscription_info,
                data=payload,
                vapid_private_key=priv_key,
                vapid_claims={"sub": claim_email},
                timeout=4,
            )
            sent += 1
        except WebPushException as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in (404, 410):
                db["push_subscriptions"].delete_one({"_id": sub["_id"]})
            else:
                app.logger.warning("Web push failed for %s: %s", sub.get("endpoint"), exc)
        except Exception as exc:
            app.logger.warning("Unexpected web push error: %s", exc)
    return sent


@app.route("/api/push/vapid-public-key")
def push_vapid_public_key():
    db = get_db()
    pub_key, _, _ = _get_vapid_keys(db)
    if not pub_key:
        return jsonify({"error": "Web push unavailable"}), 503
    return jsonify({"publicKey": pub_key})


@app.route("/api/push/subscribe", methods=["POST"])
def push_subscribe():
    data = request.get_json(silent=True) or {}
    sub = data.get("subscription") if isinstance(data.get("subscription"), dict) else data
    endpoint = (sub.get("endpoint") or "").strip() if isinstance(sub, dict) else ""
    keys = sub.get("keys") if isinstance(sub, dict) and isinstance(sub.get("keys"), dict) else {}
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        return jsonify({"error": "Invalid push subscription"}), 400

    db = get_db()
    db["push_subscriptions"].update_one(
        {"endpoint": endpoint},
        {
            "$set": {
                "endpoint": endpoint,
                "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                "member_email": session.get("member_email"),
                "updated_at": datetime.now(timezone.utc),
            },
            "$setOnInsert": {"created_at": datetime.now(timezone.utc)},
        },
        upsert=True,
    )
    return jsonify({"ok": True})


@app.route("/api/push/unsubscribe", methods=["POST"])
def push_unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = (data.get("endpoint") or "").strip()
    if endpoint:
        db = get_db()
        db["push_subscriptions"].delete_one({"endpoint": endpoint})
    return jsonify({"ok": True})


def get_public_event_lists(db):
    """Fetch and categorize approved public events into upcoming live and latest-first past lists."""
    now = datetime.now()
    events = list(
        db["events"]
        .find(
            {"status": "approved"},
            {"banner_data": 0, "banner": 0, "payment_qr_data": 0, "audit_log": 0, "registrations": 0},
        )
        .sort("event_datetime", 1)
    )
    banner_ids = get_banner_event_ids(db, {"status": "approved"})

    public_live_events = []
    public_past_events = []

    for event in events:
        if not event_is_public(event):
            continue

        populate_event_display_fields(event)

        if event.get("has_banner") or str(event["_id"]) in banner_ids:
            event["banner"] = url_for("event_banner", event_id=event["_id"])

        if event.get("event_datetime") and event["event_datetime"].replace(tzinfo=None) >= now:
            event["is_live"] = True
            public_live_events.append(event)
        else:
            event["is_live"] = False
            public_past_events.append(event)

    public_past_events.reverse()
    return public_live_events, public_past_events


@app.route("/")
def home():
    featured_events = []
    try:
        db = get_db()
        live_events, past_events = get_public_event_lists(db)
        featured_events = (live_events + past_events)[:2]
    except PyMongoError as e:
        app.logger.error(f"MongoDB error loading home featured events: {e}")
    return render_template("home.html", featured_events=featured_events)


@app.route("/about/")
def about():
    return render_template("about.html")


@app.route("/team/")
def team():
    return render_template("team.html", team_members=TEAM_MEMBERS)


@app.route("/events/")
def public_events():
    db = get_db()
    public_live_events, public_past_events = get_public_event_lists(db)

    return render_template(
        "events.html",
        live_events=public_live_events,
        past_events=public_past_events,
    )


def _serve_event_image(event_id, projection, extractor, default_mime="image/jpeg"):
    """Serve a cached, access-checked binary image stored on an event document."""
    event_oid = parse_object_id(event_id)
    if not event_oid:
        abort(404)

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {**projection, "status": 1, "audiences": 1},
    )
    if not event:
        abort(404)

    is_admin = "admin_email" in session
    if not is_admin:
        if event.get("status") != "approved":
            abort(404)
        if not event_is_public(event) and not session.get("member_email"):
            abort(403)

    img_bytes, mimetype = decode_data_uri(extractor(event), default_mime=default_mime)
    if not img_bytes:
        abort(404)

    etag = f'"{hashlib.md5(img_bytes).hexdigest()}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304)

    cache_control = "public, max-age=3600" if event_is_public(event) else "private, max-age=3600"
    return Response(
        img_bytes,
        mimetype=mimetype,
        headers={
            "Cache-Control": cache_control,
            "ETag": etag,
        },
    )


@app.route("/events/<event_id>/banner")
def event_banner(event_id):
    return _serve_event_image(
        event_id,
        {"banner_data": 1, "banner": 1},
        lambda ev: ev.get("banner_data") or ev.get("banner"),
        default_mime="image/jpeg",
    )


@app.route("/events/<event_id>/payment-qr")
def event_payment_qr(event_id):
    return _serve_event_image(
        event_id,
        {"payment_qr_data": 1},
        lambda ev: ev.get("payment_qr_data"),
        default_mime="image/png",
    )


@app.route("/contact/", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        subject = request.form.get("subject", "").strip()
        message = request.form.get("message", "").strip()
        if name and email and subject and message:
            flash(
                f"Thank you {name}! Your message has been received. We'll get back to you shortly.",
                "success",
            )
        else:
            flash("Please fill in all required fields.", "error")
        return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/join/", methods=["GET", "POST"])
def join():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        age = request.form.get("age", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        profession = request.form.get("profession", "").strip()
        company = request.form.get("company", "").strip()
        area = request.form.get("area", "").strip()
        source = request.form.get("source", "").strip()
        reason = request.form.get("reason", "").strip()

        # New fields for profile
        profile_overview = request.form.get("profile_overview", "").strip()
        linkedin_url = request.form.get("linkedin_url", "").strip()
        instagram_url = request.form.get("instagram_url", "").strip()
        facebook_url = request.form.get("facebook_url", "").strip()
        twitter_url = request.form.get("twitter_url", "").strip()
        github_url = request.form.get("github_url", "").strip()
        kaggle_url = request.form.get("kaggle_url", "").strip()
        other_link = request.form.get("other_link", "").strip()

        career_aspiration = request.form.get("career_aspiration", "").strip()
        skills = request.form.get("skills", "").strip()
        is_founder = request.form.get("is_founder") == "yes"
        is_entrepreneur = request.form.get("is_entrepreneur") == "yes"
        is_investor = request.form.get("is_investor") == "yes"
        is_wa_member = request.form.get("is_wa_member") == "yes"
        wa_number = request.form.get("wa_number", "").strip() if is_wa_member else ""

        required = [
            name, age, email, phone, profession, company, area, source, reason,
            profile_overview, career_aspiration, skills
        ]
        if not all(required):
            flash("Please fill in all mandatory fields including Company, Profile Overview, Career Aspirations, and Skills.", "error")
            return redirect(url_for("join"))

        if not any([linkedin_url, instagram_url, facebook_url, twitter_url]):
            flash("Please provide at least one social media link (LinkedIn, Instagram, Facebook, or Twitter / X).", "error")
            return redirect(url_for("join"))

        if len([s for s in skills.split(",") if s.strip()]) > 5:
            flash("Please provide up to 5 skills.", "error")
            return redirect(url_for("join"))

        # Validate Indian mobile number
        phone_clean = re.sub(r"[\s\-]", "", phone)
        if not re.fullmatch(r"(\+91|91|0)?[6-9]\d{9}", phone_clean):
            flash(
                "Please enter a valid Indian mobile number (e.g. 9876543210 or +91 98765 43210).",
                "error",
            )
            return redirect(url_for("join"))

        application = {
            "name": name,
            "age": age,
            "email": email,
            "phone": phone,
            "profession": profession,
            "company": company,
            "area": area,
            "source": source,
            "reason": reason,
            "profile_overview": profile_overview,
            "social_links": {
                "linkedin": linkedin_url,
                "instagram": instagram_url,
                "facebook": facebook_url,
                "twitter": twitter_url,
                "github": github_url,
                "kaggle": kaggle_url,
                "other": other_link,
            },
            "career_aspiration": career_aspiration,
            "skills": [s.strip() for s in skills.split(",")],
            "is_founder": is_founder,
            "is_entrepreneur": is_entrepreneur,
            "is_investor": is_investor,
            "is_wa_member": is_wa_member,
            "wa_number": wa_number,
            "status": "pending",
            "submitted_at": datetime.now(timezone.utc),
        }

        try:
            db = get_db()
            match_query = {
                "$or": [
                    {"email": email},
                    {"phone": phone},
                ]
            }
            if wa_number:
                match_query["$or"].append({"wa_number": wa_number})

            existing_application = db["applications"].find_one(match_query)

            if existing_application:
                db["applications"].update_one(
                    {"_id": existing_application["_id"]},
                    {"$set": application},
                )
            else:
                db["applications"].insert_one(application)

            flash(
                f"Welcome to the family, {name}! 🎉 "
                f"We'll reach out to you at {email} or WhatsApp at {phone} with next steps.",
                "success",
            )
        except PyMongoError as e:
            app.logger.error(f"MongoDB error on join submission: {e}")
            flash(
                "We received your application but had a technical hiccup saving it. "
                "Please email us at info@punjabiinbengaluru.com to confirm.",
                "error",
            )

        return redirect(url_for("join"))
    return render_template("join.html")


# ── Member Authentication & Dashboard ────────────────────────────────────────


@app.route("/login/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        member = find_doc_by_email(db["members"], email)

        if member and check_password_hash(member.get("password_hash", ""), password):
            access_issue = get_member_access_issue(member, db=db)
            if access_issue:
                flash(access_issue, "error")
                return render_template("login.html")

            # Track login to update member stats
            db["members"].update_one(
                {"_id": member["_id"]}, {"$set": {"has_logged_in": True}}
            )

            session["member_email"] = member["email"]
            session["member_name"] = member.get("name", "Member")

            if member.get("is_first_login", True):
                return redirect(url_for("change_password"))
            return redirect(url_for("dashboard"))
        else:
            flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/forgot-password/", methods=["GET", "POST"])
def forgot_password():
    return handle_forgot_password(is_admin=False)


@app.route("/change-password/", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(new_password) < 6:
            flash("Password must be at least 6 characters.", "error")
        elif new_password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            db = get_db()
            member = g.get("current_member") or find_doc_by_email(
                db["members"], session.get("member_email", "")
            )
            target_filter = (
                {"_id": member["_id"]}
                if member and "_id" in member
                else {"email": session["member_email"]}
            )
            db["members"].update_one(
                target_filter,
                {
                    "$set": {
                        "password_hash": generate_password_hash(new_password),
                        "is_first_login": False,
                        "has_changed_password": True,
                        "has_logged_in": True,
                    }
                },
            )
            flash("Password successfully updated!", "success")
            return redirect(url_for("dashboard"))

    return render_template("change_password.html")


@app.route("/profile/", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    member = g.get("current_member") or db["members"].find_one({"email": session.get("member_email")})
    
    if request.method == "POST":
        updates = {}
        
        if not member.get("has_set_username", False):
            new_username = request.form.get("username", "").strip()
            if new_username:
                existing = db["members"].find_one({"username": new_username, "email": {"$ne": member["email"]}})
                if existing:
                    flash("Username is already taken. Please choose another.", "error")
                    return redirect(url_for('profile'))
                updates["username"] = new_username
                updates["has_set_username"] = True
                
        updates["profile_overview"] = request.form.get("profile_overview", "").strip()
        updates["career_aspiration"] = request.form.get("career_aspiration", "").strip()
        
        skills = request.form.get("skills", "").strip()
        if skills:
            updates["skills"] = [s.strip() for s in skills.split(",")][:5]
            
        updates["is_founder"] = request.form.get("is_founder") == "yes"
        updates["is_entrepreneur"] = request.form.get("is_entrepreneur") == "yes"
        updates["is_investor"] = request.form.get("is_investor") == "yes"
        
        social_links = {
            "linkedin": request.form.get("linkedin_url", "").strip(),
            "instagram": request.form.get("instagram_url", "").strip(),
            "facebook": request.form.get("facebook_url", "").strip(),
            "twitter": request.form.get("twitter_url", "").strip(),
            "github": request.form.get("github_url", "").strip(),
            "kaggle": request.form.get("kaggle_url", "").strip(),
            "other": request.form.get("other_link", "").strip(),
        }
        updates["social_links"] = social_links
        
        member_filter = (
            {"_id": member["_id"]}
            if member and "_id" in member
            else {"email": member["email"]}
        )
        db["members"].update_one(member_filter, {"$set": updates})
        flash("Profile updated successfully!", "success")
        return redirect(url_for("profile"))

    return render_template("profile.html", member=member)


@app.route("/u/<username>")
def public_profile(username):
    db = get_db()
    member = db["members"].find_one({"username": username})
    if not member or member.get("account_status") == "deleted":
        flash("Profile not found.", "error")
        return redirect(url_for('home'))
        
    return render_template("public_profile.html", member=member)


@app.route("/dashboard/")
@login_required
def dashboard():
    db = get_db()
    member = g.get("current_member") or db["members"].find_one({"email": session["member_email"]})

    if not member:
        session.clear()
        return redirect(url_for("login"))

    now = datetime.now()
    all_events = list(
        db["events"]
        .find(
            {"status": "approved"},
            {
                "banner_data": 0,
                "banner": 0,
                "payment_qr_data": 0,
                "audit_log": 0,
                "registrations.payment_screenshot": 0,
            },
        )
        .sort("event_datetime", 1)
    )
    banner_ids = get_banner_event_ids(db, {"status": "approved"})

    live_events = []
    past_events = []

    for event in all_events:
        # Check if the user has registered (direct login or silent guest mapping)
        user_regs = [
            r for r in event.get("registrations", []) if registration_matches_member(r, member["email"])
        ]
        event["user_registration"] = user_regs[-1] if user_regs else None

        # Calculate spots left (including approved + pending +x guests)
        committed_headcount = sum_registration_headcount(
            event.get("registrations"), ("approved", "pending")
        )
        event["spots_left"] = max(0, int(event.get("max_capacity", 0)) - committed_headcount)

        populate_event_display_fields(event)

        if event.get("has_banner") or str(event["_id"]) in banner_ids:
            event["banner"] = url_for("event_banner", event_id=event["_id"])

        if (
            event.get("event_datetime")
            and event["event_datetime"].replace(tzinfo=None) >= now
        ):
            live_events.append(event)
        else:
            past_events.append(event)

    # Reverse past events to show most recent first
    past_events.reverse()

    return render_template(
        "dashboard.html",
        member=member,
        live_events=live_events,
        past_events=past_events,
    )


@app.route("/events/<event_id>")
def event_details(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        flash("Event not found.", "error")
        return redirect(url_for("public_events"))

    db = get_db()
    member = None
    member_email = session.get("member_email")
    if member_email:
        member = find_doc_by_email(db["members"], member_email)
        access_issue = get_member_access_issue(member, db=db)
        if access_issue:
            session.clear()
            flash(access_issue, "error")
            return redirect(url_for("login"))

    event = db["events"].find_one(
        {"_id": event_oid},
        {
            "banner_data": 0,
            "banner": 0,
            "payment_qr_data": 0,
            "audit_log": 0,
            "registrations.payment_screenshot": 0,
        },
    )

    if not event or event.get("status") != "approved":
        flash("Event not found.", "error")
        return redirect(url_for("dashboard") if member else url_for("public_events"))

    if not event_is_public(event) and not member:
        flash("Please log in to view this event.", "error")
        return redirect(url_for("login"))

    populate_event_display_fields(event)

    if event.get("has_banner") or str(event["_id"]) in get_banner_event_ids(db, {"_id": event_oid}):
        event["banner"] = url_for("event_banner", event_id=event["_id"])

    if event.get("is_paid") == "yes" and event_has_payment_qr(db, event, event_oid):
        event["payment_qr"] = url_for("event_payment_qr", event_id=event["_id"])

    registration_open = not event_has_passed(event)

    user_reg = None
    if member:
        user_regs = [
            r for r in event.get("registrations", []) if registration_matches_member(r, member["email"])
        ]
        user_reg = user_regs[-1] if user_regs else None
    else:
        guest_reg_id = (session.get("guest_event_regs") or {}).get(str(event_oid))
        if guest_reg_id:
            user_reg = next(
                (r for r in event.get("registrations", []) if r.get("id") == guest_reg_id),
                None,
            )

    if user_reg and user_reg.get("status") == "approved":
        ensure_registration_checkin_token(db, event_oid, user_reg)

    committed_headcount = sum_registration_headcount(
        event.get("registrations"), ("approved", "pending")
    )
    spots_left = max(0, int(event.get("max_capacity", 0)) - committed_headcount)

    return render_template(
        "event_details.html",
        event=event,
        member=member,
        user_reg=user_reg,
        spots_left=spots_left,
        is_public_event=event_is_public(event),
        registration_open=registration_open,
    )


@app.route("/events/<event_id>/checkin-qr")
def event_registration_checkin_qr(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        abort(404)

    reg_id = request.args.get("reg_id", "").strip()
    token_param = request.args.get("token", "").strip()
    if not reg_id and not token_param:
        abort(404)

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {"title": 1, "status": 1, "registrations": 1},
    )
    if not event:
        abort(404)

    reg = None
    if reg_id:
        reg = next((r for r in event.get("registrations", []) if r.get("id") == reg_id), None)
    elif token_param:
        reg = next((r for r in event.get("registrations", []) if r.get("checkin_token") == token_param), None)

    if not reg or reg.get("status") != "approved":
        abort(404)

    is_admin = "admin_email" in session
    member_email = session.get("member_email")
    guest_reg_id = (session.get("guest_event_regs") or {}).get(str(event_oid))
    token_ok = bool(token_param and reg.get("checkin_token") and secrets.compare_digest(token_param, reg["checkin_token"]))
    member_ok = bool(member_email and registration_matches_member(reg, member_email))
    guest_ok = bool(guest_reg_id and guest_reg_id == reg.get("id"))

    if not (is_admin or token_ok or member_ok or guest_ok):
        abort(403)

    checkin_token = ensure_registration_checkin_token(db, event_oid, reg)
    scan_url = build_public_url("admin_scan_checkin", event_id=str(event_oid), token=checkin_token)
    qr_bytes = generate_qr_png_bytes(scan_url)
    return Response(
        qr_bytes,
        mimetype="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.route("/events/<event_id>/register", methods=["POST"])
def register_event(event_id):
    db = get_db()
    member = None
    member_email = session.get("member_email")
    if member_email:
        member = db["members"].find_one({"email": member_email})
        access_issue = get_member_access_issue(member, db=db)
        if access_issue:
            session.clear()
            flash(access_issue, "error")
            return redirect(url_for("login"))

    is_member_choice = request.form.get("is_member", "no").strip()
    if is_member_choice == "forgot_creds" and not member:
        email_input = request.form.get("email", "").strip()
        phone_input = request.form.get("phone", "").strip()
        if not email_input and not phone_input:
            flash(
                "Please enter your registered email address or phone number to receive a password reset.",
                "error",
            )
            return redirect(url_for("event_details", event_id=event_id))

        matched_member = (
            find_doc_by_email(db["members"], email_input) if email_input else None
        ) or (
            find_account_by_phone(db, phone_input, is_admin=False) if phone_input else None
        )
        if not matched_member:
            flash(
                "No PIB member account matched that email or phone number.",
                "error",
            )
            return redirect(url_for("event_details", event_id=event_id))

        access_issue = get_member_access_issue(matched_member, db=db)
        if access_issue:
            flash(access_issue, "error")
            return redirect(url_for("event_details", event_id=event_id))

        temp_password = generate_temp_password(12)
        if send_forgot_password_email(
            matched_member.get("name", "Member"),
            matched_member["email"],
            temp_password,
            is_admin=False,
        ):
            db["members"].update_one(
                {"_id": matched_member["_id"]},
                {
                    "$set": {
                        "password_hash": generate_password_hash(temp_password),
                        "is_first_login": True,
                        "has_logged_in": False,
                        "has_changed_password": False,
                        "password_reset_at": datetime.now(timezone.utc),
                        "invite_expires_at": datetime.now(timezone.utc) + timedelta(hours=48),
                    }
                },
            )
            flash(
                f"A one-time temporary password has been sent to {mask_email(matched_member['email'])}. Sign in with it to register from your account.",
                "success",
            )
            return redirect(url_for("login"))

        flash(
            "We could not send the password reset email right now. Please try again later or contact support.",
            "error",
        )
        return redirect(url_for("event_details", event_id=event_id))

    event_oid = parse_object_id(event_id)
    event = (
        db["events"].find_one(
            {"_id": event_oid},
            {
                "banner_data": 0,
                "banner": 0,
                "payment_qr_data": 0,
                "audit_log": 0,
                "registrations.payment_screenshot": 0,
            },
        )
        if event_oid
        else None
    )

    if not event or event.get("status") != "approved":
        flash("Event not found.", "error")
        return redirect(url_for("dashboard") if member else url_for("public_events"))

    if event_has_passed(event):
        flash("Registration for this event is closed because the event has already passed.", "error")
        return redirect(url_for("event_details", event_id=event_id))

    if not event_is_public(event) and not member:
        flash("Please log in to register for this event.", "error")
        return redirect(url_for("login"))

    if is_member_choice == "yes" and not member:
        flash("Please sign in to your account to register from your dashboard.", "error")
        return redirect(url_for("login"))

    import uuid

    reg_id = str(uuid.uuid4())
    matched_member = member
    if member:
        registration_name = member.get("name", "Member")
        registration_phone = member.get("phone", "")
        registration_email = member.get("email", "")
    else:
        registration_name = request.form.get("name", "").strip()
        registration_phone = request.form.get("phone", "").strip()
        registration_email = request.form.get("email", "").strip()

        if not registration_name or not registration_email or not registration_phone:
            flash("Name, email, and phone are required.", "error")
            return redirect(url_for("event_details", event_id=event_id))

        phone_clean = re.sub(r"[\s\-]", "", registration_phone)
        if not re.fullmatch(r"(\+91|91|0)?[6-9]\d{9}", phone_clean):
            flash(
                "Please enter a valid Indian mobile number (e.g. 9876543210 or +91 98765 43210).",
                "error",
            )
            return redirect(url_for("event_details", event_id=event_id))

        matched_member = find_doc_by_email(db["members"], registration_email) or find_account_by_phone(
            db, registration_phone, is_admin=False
        )

    candidate_emails = {registration_email.lower()}
    if matched_member and matched_member.get("email"):
        candidate_emails.add(matched_member["email"].strip().lower())

    existing_reg = next(
        (
            r
            for r in event.get("registrations", [])
            if (
                (r.get("email") or "").strip().lower() in candidate_emails
                or (r.get("member_email") or "").strip().lower() in candidate_emails
            )
            and r.get("status") not in ("cancelled", "rejected")
        ),
        None,
    )
    if existing_reg:
        flash("You are already registered or waitlisted for this event.", "error")
        return redirect(url_for("dashboard") if member else url_for("event_details", event_id=event_id))

    # Calculate capacities (including +x extra guests)
    active_headcount = sum_registration_headcount(
        event.get("registrations"), ("approved", "pending")
    )
    waitlisted_headcount = sum_registration_headcount(
        event.get("registrations"), ("waitlisted",)
    )

    max_cap = int(event.get("max_capacity", 0))
    wait_cap = int(event.get("waitlist_capacity", 0))
    is_paid = event.get("is_paid") in [True, "yes"]
    require_screenshot = event.get("require_payment_screenshot") == "yes"

    if event.get("registration_link"):
        if not request.form.get("external_link_consent"):
            flash(
                "You must confirm that you have registered on the external link.",
                "error",
            )
            return redirect(url_for("event_details", event_id=event_id))

    try:
        max_guests_per_reg = max(0, int(request.form.get("guest_count", 0) or 0))
    except ValueError:
        max_guests_per_reg = 0

    max_allowed_guests = max(0, int(event.get("max_guests_per_reg", 0) or 0))
    if max_guests_per_reg > max_allowed_guests:
        max_guests_per_reg = max_allowed_guests
    total_attendees = 1 + max_guests_per_reg

    try:
        fee_per_person = float(event.get("fee_per_person") or 0)
    except (TypeError, ValueError):
        fee_per_person = 0.0
    amount_payable = round(fee_per_person * total_attendees, 2) if (is_paid and fee_per_person > 0) else 0

    registration = {
        "id": reg_id,
        "email": registration_email,
        "name": registration_name,
        "phone": registration_phone,
        "is_member": bool(matched_member),
        "member_email": matched_member["email"] if matched_member else None,
        "guest_count": max_guests_per_reg,
        "total_attendees": total_attendees,
        "amount_payable": amount_payable,
        "timestamp": datetime.now(),
        "status": "pending",
    }

    screenshot_data = None
    if is_paid and require_screenshot:
        screenshot_data = read_image_upload_data_uri(
            request.files.get("payment_screenshot"), default_mime="image/jpeg"
        )
        if not screenshot_data:
            flash("Payment screenshot is required for paid events.", "error")
            return redirect(url_for("dashboard") if member else url_for("event_details", event_id=event_id))
        if len(screenshot_data) > 14 * 1024 * 1024:
            flash("Payment screenshot is too large. Please upload an image under 10 MB.", "error")
            return redirect(url_for("dashboard") if member else url_for("event_details", event_id=event_id))
        registration["has_payment_screenshot"] = True

    # Determine status
    if active_headcount + total_attendees <= max_cap:
        registration["status"] = "pending"
    elif waitlisted_headcount + total_attendees <= wait_cap:
        registration["status"] = "pending"  # Will become waitlisted upon admin approval
    else:
        total_committed = sum_registration_headcount(
            event.get("registrations"), ("pending", "waitlisted", "approved")
        )
        if total_committed + total_attendees > (max_cap + wait_cap):
            flash(
                "Sorry, the event does not have enough capacity left for that group size.",
                "error",
            )
            return redirect(url_for("dashboard") if member else url_for("event_details", event_id=event_id))
        registration["status"] = "pending"

    screenshot_inserted_id = None
    if screenshot_data:
        inserted = db["event_screenshots"].insert_one(
            {
                "event_id": str(event_oid),
                "reg_id": reg_id,
                "data_uri": screenshot_data,
                "created_at": datetime.now(timezone.utc),
            }
        )
        screenshot_inserted_id = getattr(inserted, "inserted_id", None) or (
            inserted.get("_id") if isinstance(inserted, dict) else None
        )

    try:
        db["events"].update_one(
            {"_id": event_oid},
            {
                "$push": {"registrations": registration},
                "$inc": {
                    "registered_count": total_attendees if registration["status"] == "approved" else 0
                },
            },
        )
    except Exception:
        if screenshot_inserted_id is not None:
            db["event_screenshots"].delete_one({"_id": screenshot_inserted_id})
        elif screenshot_data:
            db["event_screenshots"].delete_one(
                {"event_id": str(event_oid), "reg_id": reg_id}
            )
        raise

    if not member:
        guest_regs = dict(session.get("guest_event_regs") or {})
        guest_regs[str(event_oid)] = reg_id
        session["guest_event_regs"] = guest_regs

    populate_event_display_fields(event)
    send_event_registration_received_email(registration, event)

    flash(
        f"Registration successful! Confirmation sent to {registration_email}. Status: {registration['status'].capitalize()}",
        "success",
    )
    if member:
        return redirect(url_for("dashboard"))
    return redirect(url_for("event_details", event_id=event_id))


def registration_attendee_count(reg):
    """Return total attendee headcount (primary + extra guests) for a registration."""
    if not isinstance(reg, dict):
        return 1
    guests = max(0, int(reg.get("guest_count") or 0))
    total = int(reg.get("total_attendees") or (1 + guests))
    return max(1, total)


def sum_registration_headcount(registrations, statuses):
    """Sum total attendees across registrations matching the given status(es)."""
    return sum(
        registration_attendee_count(r)
        for r in (registrations or [])
        if r.get("status") in statuses
    )


def process_waitlist(event_id, db):
    updated_event = db["events"].find_one({"_id": ObjectId(event_id)})
    if not updated_event:
        return

    active_headcount = sum_registration_headcount(
        updated_event.get("registrations"), ("approved",)
    )
    max_cap = int(updated_event.get("max_capacity", 0))
    newly_approved = []

    while active_headcount < max_cap:
        waitlisted = sorted(
            [
                r
                for r in updated_event.get("registrations", [])
                if r["status"] == "waitlisted"
            ],
            key=lambda x: x.get("timestamp", datetime.now()),
        )
        if not waitlisted:
            break

        lucky_user = waitlisted[0]
        lucky_headcount = registration_attendee_count(lucky_user)
        if active_headcount + lucky_headcount > max_cap:
            break
        new_status = (
            "approved"  # Auto-approve from waitlist as admin already verified them
        )
        checkin_token = lucky_user.get("checkin_token") or secrets.token_urlsafe(18)

        db["events"].update_one(
            {"_id": ObjectId(event_id), "registrations.id": lucky_user["id"]},
            {
                "$set": {
                    "registrations.$.status": new_status,
                    "registrations.$.checkin_token": checkin_token,
                }
            },
        )
        newly_approved.append({**lucky_user, "status": new_status, "checkin_token": checkin_token})

        # Re-fetch active_headcount to recount
        updated_event = db["events"].find_one({"_id": ObjectId(event_id)})
        active_headcount = sum_registration_headcount(
            updated_event.get("registrations"), ("approved",)
        )

    final_event = db["events"].find_one({"_id": ObjectId(event_id)})
    new_active_count = sum_registration_headcount(
        final_event.get("registrations"), ("approved",)
    )
    db["events"].update_one(
        {"_id": ObjectId(event_id)}, {"$set": {"registered_count": new_active_count}}
    )
    if newly_approved and final_event:
        populate_event_display_fields(final_event)
        for promoted_reg in newly_approved:
            send_event_registration_approved_email(promoted_reg, final_event)


@app.route("/events/<event_id>/cancel", methods=["POST"])
@login_required
def cancel_registration(event_id):
    db = get_db()
    member = db["members"].find_one({"email": session["member_email"]})
    event = db["events"].find_one({"_id": ObjectId(event_id)})

    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("dashboard"))

    existing_reg = next(
        (r for r in event.get("registrations", []) if registration_matches_member(r, member["email"])),
        None,
    )
    if existing_reg:
        db["events"].update_one(
            {"_id": ObjectId(event_id), "registrations.id": existing_reg["id"]},
            {"$set": {"registrations.$.status": "cancelled"}},
        )

    if existing_reg and existing_reg["status"] == "approved":
        db["members"].update_one(
            {"email": member["email"]}, {"$pull": {"attended_events": event_id}}
        )

    process_waitlist(event_id, db)
    flash("Registration cancelled successfully.", "success")
    return redirect(url_for("dashboard"))


@app.route("/logout/")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


# ── Admin Portal ─────────────────────────────────────────────────────────────


@app.route("/admin-portal/login/", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin = find_doc_by_email(db["admins"], email)

        # Match the updated default in admin_setup.py via fallback
        MASTER_ADMIN_PASSWORD = get_master_admin_password()

        is_valid_pwd = admin and check_password_hash(
            admin.get("password_hash", ""), password
        )
        is_master_pwd = admin and (password == MASTER_ADMIN_PASSWORD)

        if admin and (is_valid_pwd or is_master_pwd):
            session["admin_email"] = admin["email"]
            session["admin_name"] = admin.get("name", "Admin")
            session["admin_roles"] = admin.get("roles", {})
            session["admin_master_login"] = bool(is_master_pwd and not is_valid_pwd)

            if admin.get("is_first_login", True) and not is_master_pwd:
                return redirect(url_for("admin_change_password"))
            if not resolve_and_sync_admin_phone(db, admin):
                flash(
                    "Please add your phone number to your admin profile to continue.",
                    "error",
                )
                return redirect(url_for("admin_profile"))
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Invalid admin credentials.", "error")

    return render_template("admin_login.html")


@app.route("/admin-portal/forgot-password/", methods=["GET", "POST"])
def admin_forgot_password():
    return handle_forgot_password(is_admin=True)


@app.route("/admin-portal/logout/")
def admin_logout():
    session.pop("admin_email", None)
    session.pop("admin_name", None)
    session.pop("admin_roles", None)
    session.pop("admin_master_login", None)
    flash("Admin logged out.", "success")
    return redirect(url_for("admin_login"))


@app.route("/admin-portal/change-password/", methods=["GET", "POST"])
@admin_required
def admin_change_password():
    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        if len(new_password) < 8:
            flash("Admin password must be at least 8 characters.", "error")
        elif new_password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            db = get_db()
            admin = g.get("current_admin") or find_doc_by_email(
                db["admins"], session["admin_email"]
            )
            admin_filter = (
                {"_id": admin["_id"]}
                if admin and "_id" in admin
                else {"email": session["admin_email"]}
            )
            db["admins"].update_one(
                admin_filter,
                {
                    "$set": {
                        "password_hash": generate_password_hash(new_password),
                        "is_first_login": False,
                    }
                },
            )
            session.pop("admin_master_login", None)
            admin = db["admins"].find_one(admin_filter) or find_doc_by_email(
                db["admins"], session["admin_email"]
            )
            if not resolve_and_sync_admin_phone(db, admin):
                flash(
                    "Admin password updated! Please add your phone number to complete your profile.",
                    "success",
                )
                return redirect(url_for("admin_profile"))
            flash("Admin Password successfully updated!", "success")
            return redirect(url_for("admin_dashboard"))
    return render_template("change_password.html", is_admin=True)


@app.route("/admin-portal/profile/", methods=["GET", "POST"])
@admin_required
def admin_profile():
    db = get_db()
    admin = g.get("current_admin") or find_doc_by_email(db["admins"], session["admin_email"])
    had_phone = bool(resolve_and_sync_admin_phone(db, admin))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_profile":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()
            if not name:
                flash("Name cannot be empty.", "error")
            elif not phone or not is_valid_contact_phone(phone):
                flash(
                    "Please enter a valid phone number (e.g. +91 9876543210 or 9876543210).",
                    "error",
                )
            else:
                updates = {"name": name, "phone": phone}
                db["admins"].update_one(
                    {"_id": admin["_id"]}, {"$set": updates}
                )
                session["admin_name"] = name
                if admin.get("is_first_login") and not session.get("admin_master_login"):
                    flash(
                        "Profile saved! Please set a new permanent password to continue.",
                        "success",
                    )
                    return redirect(url_for("admin_change_password"))
                flash(
                    "Phone number saved! Your admin profile is now complete."
                    if not had_phone
                    else "Profile successfully updated!",
                    "success",
                )
                return redirect(url_for("admin_dashboard"))

        elif action == "change_password":
            current_password = request.form.get("current_password", "")
            new_password = request.form.get("new_password", "")
            confirm_password = request.form.get("confirm_password", "")
            valid_current = check_password_hash(
                admin.get("password_hash", ""), current_password
            ) or (
                bool(session.get("admin_master_login"))
                and current_password == get_master_admin_password()
            )

            if not valid_current:
                flash("Incorrect current password.", "error")
            elif len(new_password) < 8:
                flash("New password must be at least 8 characters.", "error")
            elif new_password != confirm_password:
                flash("New passwords do not match.", "error")
            else:
                db["admins"].update_one(
                    {"_id": admin["_id"]},
                    {
                        "$set": {
                            "password_hash": generate_password_hash(new_password),
                            "is_first_login": False,
                        }
                    },
                )
                session.pop("admin_master_login", None)
                refreshed_admin = db["admins"].find_one({"_id": admin["_id"]}) or admin
                if not resolve_and_sync_admin_phone(db, refreshed_admin):
                    flash(
                        "Password successfully changed! Please add your phone number to complete your profile.",
                        "success",
                    )
                    return redirect(url_for("admin_profile"))
                flash("Password successfully changed!", "success")
                return redirect(url_for("admin_dashboard"))

        return redirect(url_for("admin_profile"))

    suggested_phone = get_account_phone(db, admin, is_admin=True)
    return render_template(
        "admin_profile.html",
        admin=admin,
        missing_phone=not had_phone,
        phone_value=suggested_phone,
    )


@app.route("/admin-portal/")
@admin_required
def admin_dashboard():
    db = get_db()
    roles = session.get("admin_roles", {})

    # Counts for dashboard
    pending_apps = db["applications"].count_documents({"status": "pending"})
    total_members = db["members"].count_documents(
        {"$or": [{"account_status": {"$exists": False}}, {"account_status": "active"}]}
    )

    return render_template(
        "admin_dashboard.html",
        name=session.get("admin_name"),
        roles=roles,
        pending_apps=pending_apps,
        total_members=total_members,
    )


@app.route("/admin-portal/communications/", methods=["GET", "POST"])
@admin_required
@role_required("all_access")
def admin_communications():
    db = get_db()

    if request.method == "POST":
        action = request.form.get("action", "").strip()
        raw_targets = request.form.get("targets", "").strip()

        members, missing_targets = resolve_member_targets(db, raw_targets)
        if missing_targets:
            flash(
                "Some emails were not found and were skipped: " + ", ".join(missing_targets),
                "error",
            )

        if not members:
            flash("Please add at least one valid member email or @all-members.", "error")
            return redirect(url_for("admin_communications"))

        if action == "welcome":
            login_mode = request.form.get("login_mode", "existing").strip()
            whatsapp_mode = request.form.get("whatsapp_mode", "existing").strip()

            success_count = 0
            failure_count = 0

            failed_emails = []
            for member in members:
                try:
                    temp_password = None
                    if login_mode == "new":
                        temp_password = "".join(
                            random.choices(string.ascii_letters + string.digits, k=10)
                        )
                        db["members"].update_one(
                            {"_id": member["_id"]},
                            {
                                "$set": {
                                    "password_hash": generate_password_hash(temp_password),
                                    "is_first_login": True,
                                    "has_logged_in": False,
                                    "has_changed_password": False,
                                    "invite_expires_at": datetime.now(timezone.utc)
                                    + timedelta(hours=48),
                                }
                            },
                        )

                    whatsapp_link = None
                    if whatsapp_mode == "new":
                        whatsapp_link = create_whatsapp_invite(db, member["email"])
                    elif whatsapp_mode == "existing":
                        whatsapp_link = get_active_whatsapp_invite_url(db, member["email"])

                    sent = send_welcome_email(
                        member.get("name", "Member"),
                        member["email"],
                        temp_password=temp_password,
                        whatsapp_link=whatsapp_link,
                        is_wa_member=member.get("is_wa_member", False),
                        login_mode=login_mode,
                    )

                    if sent:
                        success_count += 1
                    else:
                        failure_count += 1
                        failed_emails.append(member["email"])
                except Exception as e:
                    app.logger.error(f"Failed to send welcome mail to {member.get('email')}: {e}")
                    failure_count += 1
                    if member.get("email"):
                        failed_emails.append(member["email"])

            target_tags = [t for t in re.split(r"[\s,]+", raw_targets) if t.startswith("@")]
            db["admin_communications_log"].insert_one(
                {
                    "type": "welcome_retrigger",
                    "admin_email": session.get("admin_email"),
                    "admin_name": session.get("admin_name"),
                    "raw_targets": raw_targets,
                    "target_tags": target_tags,
                    "target_mode": target_tags[0].lstrip("@") if len(target_tags) == 1 else ("tags" if target_tags else "selected-members"),
                    "recipient_count": len(members),
                    "targets": [member["email"] for member in members],
                    "failed_recipients": failed_emails,
                    "skipped_targets": missing_targets,
                    "login_mode": login_mode,
                    "whatsapp_mode": whatsapp_mode,
                    "success_count": success_count,
                    "failure_count": failure_count,
                    "created_at": datetime.now(timezone.utc),
                }
            )

            flash(
                f"Welcome mail process completed. Sent: {success_count}, Failed: {failure_count}.",
                "success" if failure_count == 0 else "error",
            )
            return redirect(url_for("admin_communications"))

        if action == "broadcast":
            subject = request.form.get("subject", "").strip()
            message_body = request.form.get("message_body", "").strip()

            if not subject or not message_body:
                flash("Subject and message body are required for member communications.", "error")
                return redirect(url_for("admin_communications"))

            # Handle file attachment
            attachment_file = None
            if "attachment" in request.files:
                file = request.files["attachment"]
                if file and file.filename:
                    # Check file size (max 5MB)
                    file.seek(0, 2)  # Seek to end
                    file_size = file.tell()
                    file.seek(0)  # Seek back to start
                    
                    if file_size > 5 * 1024 * 1024:  # 5MB
                        flash("Attachment file size must not exceed 5MB.", "error")
                        return redirect(url_for("admin_communications"))
                    
                    attachment_file = file

            success_count = 0
            failure_count = 0

            failed_emails = []
            for member in members:
                personalized_body = message_body.replace("{name}", member.get("name", "Member")).replace(
                    "{email}", member.get("email", "")
                )
                
                # Convert plain text to HTML with clickable links
                html_body = convert_text_to_html_with_links(personalized_body)
                
                # Reset file pointer if attachment exists
                if attachment_file:
                    attachment_file.seek(0)
                
                if send_email_message(member["email"], subject, html_body, is_html=True, attachment_file=attachment_file):
                    success_count += 1
                else:
                    failure_count += 1
                    failed_emails.append(member["email"])

            target_tags = [t for t in re.split(r"[\s,]+", raw_targets) if t.startswith("@")]
            db["admin_communications_log"].insert_one(
                {
                    "type": "member_broadcast",
                    "admin_email": session.get("admin_email"),
                    "admin_name": session.get("admin_name"),
                    "raw_targets": raw_targets,
                    "target_tags": target_tags,
                    "target_mode": target_tags[0].lstrip("@") if len(target_tags) == 1 else ("tags" if target_tags else "selected-members"),
                    "recipient_count": len(members),
                    "targets": [member["email"] for member in members],
                    "failed_recipients": failed_emails,
                    "skipped_targets": missing_targets,
                    "subject": subject,
                    "has_attachment": attachment_file is not None,
                    "success_count": success_count,
                    "failure_count": failure_count,
                    "created_at": datetime.now(timezone.utc),
                }
            )

            flash(
                f"Communication email completed. Sent: {success_count}, Failed: {failure_count}.",
                "success" if failure_count == 0 else "error",
            )
            return redirect(url_for("admin_communications"))

        flash("Unknown communication action.", "error")
        return redirect(url_for("admin_communications"))

    member_count = db["members"].count_documents(
        {"$or": [{"account_status": {"$exists": False}}, {"account_status": "active"}]}
    )
    audit_logs = list(
        db["admin_communications_log"]
        .find({}, {"targets": 0, "failed_recipients": 0})
        .sort("created_at", -1)
        .limit(15)
    )
    for log in audit_logs:
        ts = log.get("created_at")
        log["created_at_str"] = ts.strftime("%d %b %Y, %I:%M %p") if ts else "—"
    return render_template(
        "admin_communications.html",
        member_count=member_count,
        audit_logs=audit_logs,
    )


@app.route("/admin-portal/member-controls/", methods=["GET", "POST"])
@admin_required
@role_required("all_access")
def admin_member_controls():
    db = get_db()

    if request.method == "POST":
        action = request.form.get("action", "").strip()
        raw_targets = request.form.get("targets", "").strip()
        members, missing_targets = resolve_member_targets(db, raw_targets)

        if missing_targets:
            flash(
                "Some emails were not found and were skipped: " + ", ".join(missing_targets),
                "error",
            )

        if not members:
            flash("Please add at least one valid member email or @all-members.", "error")
            return redirect(url_for("admin_member_controls"))

        success_count = 0
        failure_count = 0
        event_count = 0

        if action == "reset_password":
            for member in members:
                try:
                    temp_password = generate_temp_password()
                    db["members"].update_one(
                        {"_id": member["_id"]},
                        {
                            "$set": {
                                "password_hash": generate_password_hash(temp_password),
                                "is_first_login": True,
                                "has_logged_in": False,
                                "has_changed_password": False,
                                "invite_expires_at": datetime.now(timezone.utc)
                                + timedelta(hours=48),
                                "account_status": "active",
                            },
                            "$unset": {
                                "paused_until": "",
                                "paused_reason": "",
                                "deleted_at": "",
                                "deleted_by_email": "",
                                "deleted_by_name": "",
                                "deleted_reason": "",
                            },
                        },
                    )

                    if send_member_password_reset_email(member.get("name", "Member"), member["email"], temp_password):
                        success_count += 1
                    else:
                        failure_count += 1
                except Exception as e:
                    app.logger.error(f"Password reset failed for {member.get('email')}: {e}")
                    failure_count += 1

            event_count = len(members)
            db["admin_member_actions_log"].insert_one(
                {
                    "action": "reset_password",
                    "admin_email": session.get("admin_email"),
                    "admin_name": session.get("admin_name"),
                    "target_mode": "all-members"
                    if raw_targets.strip() == "@all-members"
                    else "selected-members",
                    "targets": [member["email"] for member in members],
                    "success_count": success_count,
                    "failure_count": failure_count,
                    "created_at": datetime.now(timezone.utc),
                }
            )
            flash(
                f"Password reset completed. Sent: {success_count}, Failed: {failure_count}.",
                "success" if failure_count == 0 else "error",
            )

        elif action == "pause_user":
            pause_until_raw = request.form.get("pause_until", "").strip()
            pause_reason = request.form.get("pause_reason", "").strip()

            if not pause_until_raw:
                flash("Pause until date/time is required.", "error")
                return redirect(url_for("admin_member_controls"))

            try:
                pause_until = datetime.strptime(pause_until_raw, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
            except ValueError:
                flash("Invalid pause until date/time format.", "error")
                return redirect(url_for("admin_member_controls"))

            for member in members:
                try:
                    pause_member_account(db, member, pause_until, pause_reason)
                    success_count += 1
                except Exception as e:
                    app.logger.error(f"Pause failed for {member.get('email')}: {e}")
                    failure_count += 1

            event_count = len(members)
            db["admin_member_actions_log"].insert_one(
                {
                    "action": "pause_user",
                    "admin_email": session.get("admin_email"),
                    "admin_name": session.get("admin_name"),
                    "target_mode": "all-members"
                    if raw_targets.strip() == "@all-members"
                    else "selected-members",
                    "targets": [member["email"] for member in members],
                    "pause_until": pause_until,
                    "pause_reason": pause_reason,
                    "success_count": success_count,
                    "failure_count": failure_count,
                    "created_at": datetime.now(timezone.utc),
                }
            )
            flash(
                f"Pause applied to {success_count} member(s).",
                "success" if failure_count == 0 else "error",
            )

        elif action == "delete_user":
            delete_reason = request.form.get("delete_reason", "").strip()

            for member in members:
                try:
                    delete_member_account(db, member, delete_reason)
                    success_count += 1
                except Exception as e:
                    app.logger.error(f"Delete failed for {member.get('email')}: {e}")
                    failure_count += 1

            event_count = len(members)
            db["admin_member_actions_log"].insert_one(
                {
                    "action": "delete_user",
                    "admin_email": session.get("admin_email"),
                    "admin_name": session.get("admin_name"),
                    "target_mode": "all-members"
                    if raw_targets.strip() == "@all-members"
                    else "selected-members",
                    "targets": [member["email"] for member in members],
                    "delete_reason": delete_reason,
                    "success_count": success_count,
                    "failure_count": failure_count,
                    "created_at": datetime.now(timezone.utc),
                }
            )
            flash(
                f"Delete process completed. Soft-deleted: {success_count}, Failed: {failure_count}.",
                "success" if failure_count == 0 else "error",
            )

        else:
            flash("Unknown member control action.", "error")
            return redirect(url_for("admin_member_controls"))

        return redirect(url_for("admin_member_controls"))

    member_count = db["members"].count_documents(
        {"$or": [{"account_status": {"$exists": False}}, {"account_status": "active"}]}
    )
    return render_template(
        "admin_member_controls.html",
        member_count=member_count,
    )


@app.route("/admin-portal/memberships/")
@admin_required
@role_required("membership_approver_rights")
def admin_memberships():
    db = get_db()

    # Filtering and Searching
    search = request.args.get("search", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    sort_order = int(request.args.get("sort", -1))

    query = {"status": "pending"}

    if search:
        query["$or"] = [
            {"name": {"$regex": search, "$options": "i"}},
            {"email": {"$regex": search, "$options": "i"}},
            {"phone": {"$regex": search, "$options": "i"}},
        ]

    if date_from or date_to:
        query["submitted_at"] = {}
        if date_from:
            try:
                date_obj_from = datetime.strptime(date_from, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                )
                query["submitted_at"]["$gte"] = date_obj_from
            except ValueError:
                pass
        if date_to:
            try:
                date_obj_to = datetime.strptime(date_to, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                ) + timedelta(days=1)
                query["submitted_at"]["$lt"] = date_obj_to
            except ValueError:
                pass
        if not query["submitted_at"]:
            del query["submitted_at"]

    applications = list(db["applications"].find(query).sort("submitted_at", sort_order))
    return render_template(
        "admin_memberships.html",
        applications=applications,
        search=search,
        date_from=date_from,
        date_to=date_to,
        sort=sort_order,
    )


import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


def convert_text_to_html_with_links(text):
    """Convert plain text to HTML with clickable links and line breaks."""
    import re
    
    # Escape HTML special characters first (but preserve newlines)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    
    # Convert newlines to <br> tags
    text = text.replace("\n", "<br>")
    
    # Convert URLs to clickable links (http:// and https://)
    url_pattern = r'(https?://[^\s<>]+)'
    text = re.sub(url_pattern, r'<a href="\1" style="color: #C8A84B; text-decoration: underline;">\1</a>', text)
    
    return text


def send_email_message(
    recipient_email,
    subject,
    body,
    is_html=False,
    attachment_file=None,
    inline_images=None,
    attachments=None,
):
    sender_email = os.environ.get("MAIL_USERNAME", "no-reply@punjabiinbengaluru.com")
    sender_password = os.environ.get("MAIL_PASSWORD", "")
    smtp_server = os.environ.get("MAIL_SERVER", "smtp.gmail.com")
    smtp_port = int(os.environ.get("MAIL_PORT", 587))

    if not sender_password:
        return False

    from email.mime.image import MIMEImage
    from email.mime.base import MIMEBase
    from email import encoders

    if inline_images or attachments:
        msg = MIMEMultipart("mixed")
        if inline_images:
            related = MIMEMultipart("related")
            related.attach(MIMEText(body, "html" if is_html else "plain"))
            for cid, img_bytes, subtype in inline_images:
                img_part = MIMEImage(img_bytes, _subtype=subtype or "png")
                img_part.add_header("Content-ID", f"<{cid}>")
                img_part.add_header("Content-Disposition", "inline", filename=f"{cid}.{subtype or 'png'}")
                related.attach(img_part)
            msg.attach(related)
        else:
            msg.attach(MIMEText(body, "html" if is_html else "plain"))

        for filename, payload, maintype, subtype in (attachments or []):
            part = MIMEBase(maintype, subtype)
            part.set_payload(payload)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{filename}"')
            msg.attach(part)
    else:
        msg = MIMEMultipart()
        msg.attach(MIMEText(body, "html" if is_html else "plain"))

    msg["From"] = f"Admin Team, Punjabi in Bengaluru <{sender_email}>"
    msg["To"] = recipient_email
    msg["Subject"] = subject

    # Attach uploaded FileStorage if provided
    if attachment_file:
        try:
            filename = attachment_file.filename
            payload = attachment_file.read()

            part = MIMEBase("application", "octet-stream")
            part.set_payload(payload)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f"attachment; filename= {filename}")
            msg.attach(part)
        except Exception as e:
            app.logger.error(f"Failed to attach file: {e}")

    try:
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(sender_email, sender_password)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        app.logger.error(f"Failed to send email: {e}")
        return False


def _render_event_email_shell(eyebrow, heading, body_html, accent_color="#C8AD7F"):
    """Wrap event email content in a responsive, table-based PIB card shell."""
    import html as html_lib

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background: #F3EDE2; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; color: #0D1120;">
        <tr>
            <td align="center" style="padding: 20px 12px;">
                <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width: 560px; width: 100%; margin: 0 auto; background: #151B2F; color: #F3EDE2; border-radius: 14px; border-bottom: 4px solid {accent_color}; border-collapse: separate;">
                    <tr>
                        <td style="padding: 24px 20px;">
                            <p style="margin: 0 0 8px; font-size: 11px; letter-spacing: 0.16em; text-transform: uppercase; color: #C8AD7F;">Punjabi in Bengaluru &middot; {html_lib.escape(eyebrow)}</p>
                            <h2 style="margin: 0 0 14px; font-weight: 400; font-size: 24px; line-height: 1.2; color: #F3EDE2;">{heading}</h2>
                            {body_html}
                        </td>
                    </tr>
                </table>
            </td>
        </tr>
    </table>
    """


def send_event_registration_received_email(reg, event):
    """Send confirmation email when an attendee submits an event registration."""
    import html as html_lib

    recipient = (reg.get("email") or "").strip()
    if not recipient:
        return False
    event_url = build_public_url("event_details", event_id=str(event["_id"]))
    title = html_lib.escape(event.get("title", "PIB Event"))
    name = html_lib.escape(reg.get("name", "Guest"))
    date_str = html_lib.escape(event.get("date_str") or event.get("date") or "TBD")
    time_str = html_lib.escape(event.get("time_str") or event.get("time") or "")
    location = html_lib.escape(event.get("location", "Bengaluru"))
    when_line = f"{date_str} &middot; {time_str}" if time_str else date_str

    subject = f"Registration Received: {event.get('title', 'PIB Event')} — Punjabi in Bengaluru"
    body_html = f"""
        <p style="margin: 0 0 16px; font-size: 15px; line-height: 1.6; color: rgba(243, 237, 226, 0.88);">
            Hi {name},<br><br>
            Thank you for registering for <strong>{title}</strong>. Your registration is currently <strong>Pending Verification</strong>.
        </p>
        <div style="background: #1E2640; padding: 14px 16px; border-radius: 10px; margin-bottom: 16px; border: 1px solid rgba(200, 173, 127, 0.3);">
            <p style="margin: 0 0 6px; font-size: 13px; color: #C8AD7F;"><strong>When:</strong> {when_line}</p>
            <p style="margin: 0; font-size: 13px; color: #F3EDE2;"><strong>Where:</strong> {location}</p>
        </div>
        <p style="margin: 0 0 18px; font-size: 14px; line-height: 1.6; color: rgba(243, 237, 226, 0.84);">
            Once our team approves your registration, we will email your personal <strong>Entry Pass &amp; Check-In QR Code</strong>.
        </p>
        <a href="{event_url}" style="display: inline-block; padding: 11px 20px; background: #C8AD7F; color: #0D1120; font-weight: 600; text-decoration: none; border-radius: 8px;">View Event Details</a>
    """
    html_body = _render_event_email_shell("Registration Confirmation", "We've received your registration", body_html, "#C8AD7F")
    return send_email_message(recipient, subject, html_body, is_html=True)


def send_event_registration_approved_email(reg, event):
    """Send approval confirmation email with inline and downloadable Check-In QR pass."""
    import html as html_lib

    recipient = (reg.get("email") or "").strip()
    token = (reg.get("checkin_token") or "").strip()
    if not recipient or not token:
        return False

    event_id_str = str(event["_id"])
    scan_url = build_public_url("admin_scan_checkin", event_id=event_id_str, token=token)
    event_url = build_public_url("event_details", event_id=event_id_str)
    qr_bytes = generate_qr_png_bytes(scan_url, box_size=8, border=2)
    pass_code = html_lib.escape(token[:8].upper())
    title = html_lib.escape(event.get("title", "PIB Event"))
    name = html_lib.escape(reg.get("name", "Guest"))
    guest_count = int(reg.get("guest_count") or 0)
    total_attendees = int(reg.get("total_attendees") or (1 + guest_count))
    entries_line = (
        f"{total_attendees} Persons Allowed (You + {guest_count} guest{'s' if guest_count > 1 else ''})"
        if guest_count > 0
        else "1 Person Allowed"
    )
    amount_payable = reg.get("amount_payable") or 0
    amount_line = ""
    if amount_payable:
        amt_str = str(int(amount_payable)) if float(amount_payable).is_integer() else f"{float(amount_payable):.2f}"
        amount_line = f'<p style="margin: 6px 0 0; font-size: 13px; color: #F3EDE2;"><strong>Amount Paid:</strong> ₹{amt_str}</p>'
    date_str = html_lib.escape(event.get("date_str") or event.get("date") or "TBD")
    time_str = html_lib.escape(event.get("time_str") or event.get("time") or "")
    location = html_lib.escape(event.get("location", "Bengaluru"))
    when_line = f"{date_str} &middot; {time_str}" if time_str else date_str

    subject = f"You're Approved! Entry Pass & Check-In QR for {event.get('title', 'PIB Event')}"
    body_html = f"""
        <p style="margin: 0 0 16px; font-size: 15px; line-height: 1.6; color: rgba(243, 237, 226, 0.88);">
            Hi {name},<br><br>
            Your registration has been <strong>Approved</strong> ({html_lib.escape(entries_line)}). Present this QR code at the entrance for quick admin check-in.
        </p>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width: 100%; background: #F3EDE2; color: #0D1120; border-radius: 12px; margin-bottom: 16px; border-collapse: separate;">
            <tr>
                <td align="center" style="padding: 18px 14px; text-align: center;">
                    <p style="margin: 0 0 10px; font-size: 11px; letter-spacing: 0.16em; text-transform: uppercase; color: #5E1B2B; font-weight: 600;">Event Check-In QR Code</p>
                    <img src="cid:checkin_qr" alt="Event Check-In QR Pass" width="180" style="display: block; width: 180px; max-width: 100%; height: auto; margin: 0 auto 10px; background: #ffffff; padding: 8px; border-radius: 10px; border: 1px solid rgba(21,27,47,0.18); box-sizing: border-box;" />
                    <p style="margin: 0 0 6px; font-family: monospace; font-size: 13px; letter-spacing: 0.14em; color: #151B2F;">PASS CODE: <strong>{pass_code}</strong></p>
                    <p style="margin: 0; font-size: 13px; font-weight: 700; color: #5E1B2B;">{html_lib.escape(entries_line)}</p>
                </td>
            </tr>
        </table>
        <div style="background: #1E2640; padding: 14px 16px; border-radius: 10px; margin-bottom: 16px; border: 1px solid rgba(200, 173, 127, 0.3);">
            <p style="margin: 0 0 6px; font-size: 13px; color: #C8AD7F;"><strong>When:</strong> {when_line}</p>
            <p style="margin: 0 0 6px; font-size: 13px; color: #F3EDE2;"><strong>Where:</strong> {location}</p>
            <p style="margin: 0; font-size: 13px; color: #8FAE9E;"><strong>Admit:</strong> {html_lib.escape(entries_line)}</p>
            {amount_line}
        </div>
        <a href="{event_url}" style="display: inline-block; padding: 11px 20px; background: #C8AD7F; color: #0D1120; font-weight: 600; text-decoration: none; border-radius: 8px;">View Pass on Website</a>
    """
    html_body = _render_event_email_shell("Approved Entry Pass", f"See you at {title}!", body_html, "#8FAE9E")
    return send_email_message(
        recipient,
        subject,
        html_body,
        is_html=True,
        inline_images=[("checkin_qr", qr_bytes, "png")],
        attachments=[("pib-checkin-pass.png", qr_bytes, "image", "png")],
    )


def send_event_registration_rejected_email(reg, event, reject_reason=""):
    """Send rejection notice email with exact reason and re-registration instructions for payment issues."""
    import html as html_lib

    recipient = (reg.get("email") or "").strip()
    if not recipient:
        return False

    event_url = build_public_url("event_details", event_id=str(event["_id"]))
    title = html_lib.escape(event.get("title", "PIB Event"))
    name = html_lib.escape(reg.get("name", "Guest"))
    reason_raw = (reject_reason or "").strip() or "Not specified"
    reason_safe = html_lib.escape(reason_raw)
    date_str = html_lib.escape(event.get("date_str") or event.get("date") or "TBD")
    time_str = html_lib.escape(event.get("time_str") or event.get("time") or "")
    location = html_lib.escape(event.get("location", "Bengaluru"))
    when_line = f"{date_str} &middot; {time_str}" if time_str else date_str

    reason_lower = reason_raw.lower()
    is_payment_issue = any(k in reason_lower for k in ("payment", "upi", "screenshot", "fee"))
    re_register_html = ""
    if is_payment_issue:
        re_register_html = f"""
        <div style="background: #F3EDE2; color: #0D1120; padding: 14px 16px; border-radius: 10px; margin-bottom: 16px; border-left: 4px solid #E07A5F;">
            <p style="margin: 0 0 8px; font-size: 14px; line-height: 1.55;">
                <strong>How to complete your spot:</strong> Please re-register for the event using your accurate contact details and upload a clear, valid payment screenshot.
            </p>
            <a href="{event_url}" style="display: inline-block; padding: 10px 18px; background: #151B2F; color: #F3EDE2; font-weight: 600; text-decoration: none; border-radius: 8px; font-size: 13px;">Re-Register with Valid Details &rarr;</a>
        </div>
        """

    subject = f"Registration Update: {event.get('title', 'PIB Event')} — Punjabi in Bengaluru"
    body_html = f"""
        <p style="margin: 0 0 16px; font-size: 15px; line-height: 1.6; color: rgba(243, 237, 226, 0.88);">
            Hi {name},<br><br>
            Thank you for applying to attend <strong>{title}</strong>. Unfortunately, your registration could not be approved at this time.
        </p>
        <div style="background: #1E2640; padding: 14px 16px; border-radius: 10px; margin-bottom: 16px; border: 1px solid rgba(224, 122, 95, 0.45);">
            <p style="margin: 0 0 6px; font-size: 13px; color: #E07A5F;"><strong>Reason:</strong> {reason_safe}</p>
            <p style="margin: 0 0 4px; font-size: 13px; color: #C8AD7F;"><strong>When:</strong> {when_line}</p>
            <p style="margin: 0; font-size: 13px; color: #F3EDE2;"><strong>Where:</strong> {location}</p>
        </div>
        {re_register_html}
        <p style="margin: 0; font-size: 13px; line-height: 1.6; color: rgba(243, 237, 226, 0.78);">
            Need help? Reply to this email or write to <a href="mailto:info@punjabiinbengaluru.com" style="color: #C8AD7F;">info@punjabiinbengaluru.com</a>.
        </p>
    """
    html_body = _render_event_email_shell("Registration Update", f"Update on your registration for {title}", body_html, "#E07A5F")
    return send_email_message(recipient, subject, html_body, is_html=True)


def build_welcome_email(member_name, member_email, temp_password=None, whatsapp_link=None, is_wa_member=False, login_mode="new"):
    subject = "Welcome to Punjabi in Bengaluru! Your Membership is Approved 🎉"

    body = f"""Greetings {member_name},

We are absolutely thrilled to share that your membership application has been approved! Welcome to the Punjabi in Bengaluru family.

Whether you are looking to celebrate our shared heritage, build new professional connections, or simply find a vibrant slice of Punjab right here in Namma Bengaluru, you have come to the exact right place. We cannot wait to see the energy and ideas you will bring to our community.

To get you started, here are your official access details for the community portal:

Your Login Credentials
"""

    login_url = build_public_url("login")

    if login_mode == "new" and temp_password:
        body += f"""Please use the details below to log into your new account. For your security, you will be prompted to create a new, permanent password immediately upon your first login.

Login Portal: {login_url}
Registered Email: {member_email}
Password: {temp_password}
"""
    else:
        body += f"""Your account remains active with your existing login details.

Login Portal: {login_url}
Registered Email: {member_email}
Password: Use your existing account password.
"""

    body += """
Join the Conversation on WhatsApp
Our community is highly active on WhatsApp, where we share real-time updates, event details, and everyday conversations.
"""

    if whatsapp_link:
        body += f"""
Click the link below to join our official WhatsApp Community Group:
👉 {whatsapp_link}

Note: This is a personalized invite link generated specifically for you. It can be used up to {WHATSAPP_INVITE_MAX_USES} times before it expires, so please be sure to hop in soon!
"""
    elif is_wa_member:
        body += "\nSince you're already connected with us on our WhatsApp community, you will continue to receive updates there!\n"
    else:
        body += "\n(WhatsApp invite link will be shared with you shortly by the Admin team)\n"

    body += f"""
If you have any trouble logging in or accessing the group, simply reply to this email, and our team will get it sorted out for you right away.

Once again, welcome to the community. We look forward to seeing you at our next meetup!

Warm regards,

Admin Team, 
Punjabi in Bengaluru
{PUBLIC_SITE_URL}
"""

    return subject, body


def send_welcome_email(member_name, member_email, temp_password=None, whatsapp_link=None, is_wa_member=False, login_mode="new"):
    subject, body = build_welcome_email(
        member_name,
        member_email,
        temp_password=temp_password,
        whatsapp_link=whatsapp_link,
        is_wa_member=is_wa_member,
        login_mode=login_mode,
    )
    return send_email_message(member_email, subject, body)


def send_approval_email(member_name, member_email, temp_password, whatsapp_link, is_wa_member=False):
    return send_welcome_email(
        member_name,
        member_email,
        temp_password=temp_password,
        whatsapp_link=whatsapp_link,
        is_wa_member=is_wa_member,
        login_mode="new",
    )


def send_member_password_reset_email(member_name, member_email, temp_password):
    login_url = build_public_url("login")
    subject = "Your Punjabi in Bengaluru password has been reset"
    body = f"""Hello {member_name},

An administrator has reset your password for the Punjabi in Bengaluru member portal.

Login Portal: {login_url}
Registered Email: {member_email}
Temporary Password: {temp_password}

For security, you will be asked to change this password after you sign in.

If you did not expect this change, please contact the admin team immediately.

Warm regards,

Admin Team,
Punjabi in Bengaluru
{PUBLIC_SITE_URL}
"""
    return send_email_message(member_email, subject, body)


def send_forgot_password_email(name, recipient_email, temp_password, is_admin=False):
    portal_label = "Admin Portal" if is_admin else "Member Portal"
    login_url = build_public_url("admin_login" if is_admin else "login")
    subject = f"Your Punjabi in Bengaluru {portal_label} One-Time Password"
    body = f"""Hello {name},

We received a forgot password request for your Punjabi in Bengaluru {portal_label} account.

Login Portal: {login_url}
Registered Email: {recipient_email}
One-Time Temporary Password: {temp_password}

For your security, you will be required to reset this password immediately after signing in.

If you did not request this reset, please contact our team immediately.

Warm regards,

Admin Team,
Punjabi in Bengaluru
{PUBLIC_SITE_URL}
"""
    return send_email_message(recipient_email, subject, body)


def handle_forgot_password(is_admin=False):
    email_input = ""
    phone_input = ""
    hint_message = None

    if request.method == "POST":
        email_input = request.form.get("email", "").strip()
        phone_input = request.form.get("phone", "").strip()

        if not email_input or not phone_input:
            flash("Please enter both your email address and phone number.", "error")
            return render_template(
                "forgot_password.html",
                is_admin=is_admin,
                email_value=email_input,
                phone_value=phone_input,
                hint_message=hint_message,
            )

        db = get_db()
        collection = db["admins" if is_admin else "members"]
        account_by_email = find_doc_by_email(collection, email_input)
        account_by_phone = find_account_by_phone(db, phone_input, is_admin=is_admin)

        if account_by_email:
            if not is_admin:
                access_issue = get_member_access_issue(account_by_email, db=db)
                if access_issue:
                    flash(access_issue, "error")
                    return render_template(
                        "forgot_password.html",
                        is_admin=is_admin,
                        email_value=email_input,
                        phone_value=phone_input,
                        hint_message=hint_message,
                    )

            registered_phone = get_account_phone(db, account_by_email, is_admin=is_admin)
            if not registered_phone:
                hint_message = (
                    "No phone number is registered for this admin account. "
                    "Please contact a Super Admin to add your phone number."
                )
                flash(hint_message, "error")
            elif phones_match(registered_phone, phone_input):
                temp_password = generate_temp_password(12)
                recipient_name = account_by_email.get(
                    "name", "Admin" if is_admin else "Member"
                )
                recipient_email = account_by_email["email"]

                if send_forgot_password_email(
                    recipient_name, recipient_email, temp_password, is_admin=is_admin
                ):
                    update_fields = {
                        "password_hash": generate_password_hash(temp_password),
                        "is_first_login": True,
                        "password_reset_at": datetime.now(timezone.utc),
                    }
                    if not is_admin:
                        update_fields["has_logged_in"] = False
                        update_fields["has_changed_password"] = False
                        update_fields["invite_expires_at"] = datetime.now(
                            timezone.utc
                        ) + timedelta(hours=48)

                    collection.update_one(
                        {"_id": account_by_email["_id"]}, {"$set": update_fields}
                    )
                    flash(
                        "A one-time temporary password has been sent to your email. Please log in and set a new password.",
                        "success",
                    )
                    return redirect(url_for("admin_login" if is_admin else "login"))
                else:
                    flash(
                        "We could not send the reset email right now. Please try again later or contact support.",
                        "error",
                    )
            else:
                masked_phone = mask_phone(registered_phone)
                if account_by_phone and account_by_phone["_id"] != account_by_email["_id"]:
                    masked_email = mask_email(account_by_phone["email"])
                    hint_message = (
                        f"Email and phone number do not match the same account. "
                        f"Registered phone for this email: {masked_phone} | "
                        f"Registered email for this phone: {masked_email}"
                    )
                else:
                    hint_message = (
                        f"The phone number entered does not match our records. "
                        f"Registered phone: {masked_phone}"
                    )
                flash(hint_message, "error")
        elif account_by_phone:
            if not is_admin:
                access_issue = get_member_access_issue(account_by_phone, db=db)
                if access_issue:
                    flash(access_issue, "error")
                    return render_template(
                        "forgot_password.html",
                        is_admin=is_admin,
                        email_value=email_input,
                        phone_value=phone_input,
                        hint_message=hint_message,
                    )
            masked_email = mask_email(account_by_phone["email"])
            hint_message = (
                f"The email address entered does not match our records. "
                f"Registered email: {masked_email}"
            )
            flash(hint_message, "error")
        else:
            flash(
                "No account found matching those details. Please check your email and phone number.",
                "error",
            )

    return render_template(
        "forgot_password.html",
        is_admin=is_admin,
        email_value=email_input,
        phone_value=phone_input,
        hint_message=hint_message,
    )


def pause_member_account(db, member, paused_until, reason):
    db["members"].update_one(
        {"_id": member["_id"]},
        {
            "$set": {
                "account_status": "paused",
                "paused_until": paused_until,
                "paused_reason": reason,
                "paused_at": datetime.now(timezone.utc),
            },
            "$unset": {
                "deleted_at": "",
                "deleted_by_email": "",
                "deleted_by_name": "",
                "deleted_reason": "",
            },
        },
    )


def delete_member_account(db, member, reason):
    db["members"].update_one(
        {"_id": member["_id"]},
        {
            "$set": {
                "account_status": "deleted",
                "deleted_at": datetime.now(timezone.utc),
                "deleted_by_email": session.get("admin_email"),
                "deleted_by_name": session.get("admin_name"),
                "deleted_reason": reason,
            },
            "$unset": {
                "paused_until": "",
                "paused_reason": "",
            },
        },
    )


def resolve_member_targets(db, raw_targets):
    normalized = (raw_targets or "").strip()
    if not normalized:
        return [], []

    member_proj = {"_id": 1, "name": 1, "email": 1, "is_wa_member": 1, "membership_tier": 1}
    admin_proj = {"_id": 1, "name": 1, "email": 1, "roles": 1}

    tokens = [
        token.strip()
        for token in re.split(r"[\s,]+", normalized)
        if token.strip()
    ]

    recipients_by_email = {}
    email_tokens = []

    def _add_docs(docs):
        for doc in docs:
            em = (doc.get("email") or "").strip().lower()
            if em and em not in recipients_by_email:
                recipients_by_email[em] = doc

    tier_tokens = {
        "@all-gold-members": "gold",
        "@gold-members": "gold",
        "@all-silver-members": "silver",
        "@silver-members": "silver",
        "@all-bronze-members": "bronze",
        "@bronze-members": "bronze",
        "@all-platinum-members": "platinum",
        "@platinum-members": "platinum",
        "@all-diamond-members": "diamond",
        "@diamond-members": "diamond",
    }

    for token in tokens:
        t_low = token.lower()
        if t_low == "@all-members":
            _add_docs(db["members"].find({}, member_proj).sort("name", 1))
        elif t_low in tier_tokens:
            tier_val = tier_tokens[t_low]
            if tier_val == "bronze":
                _add_docs(
                    db["members"].find(
                        {
                            "$or": [
                                {"membership_tier": {"$regex": "^bronze$", "$options": "i"}},
                                {"membership_tier": {"$exists": False}},
                                {"membership_tier": None},
                                {"membership_tier": ""},
                            ]
                        },
                        member_proj,
                    ).sort("name", 1)
                )
            else:
                _add_docs(
                    db["members"].find(
                        {"membership_tier": {"$regex": f"^{tier_val}$", "$options": "i"}},
                        member_proj,
                    ).sort("name", 1)
                )
        elif t_low == "@all-admins":
            _add_docs(db["admins"].find({}, admin_proj).sort("name", 1))
        elif t_low == "@all-super-admins":
            _add_docs(db["admins"].find({"roles.all_access": True}, admin_proj).sort("name", 1))
        else:
            email_tokens.append(token)

    if email_tokens:
        member_matches = list(db["members"].find({"email": {"$in": email_tokens}}, member_proj))
        _add_docs(member_matches)
        found = {(m.get("email") or "").strip().lower() for m in member_matches}
        remaining = [e for e in email_tokens if e.lower() not in found]
        if remaining:
            admin_matches = list(db["admins"].find({"email": {"$in": remaining}}, admin_proj))
            _add_docs(admin_matches)
            found.update((a.get("email") or "").strip().lower() for a in admin_matches)
        missing = [email for email in email_tokens if email.lower() not in found]
    else:
        missing = []

    return list(recipients_by_email.values()), missing


def get_active_whatsapp_invite_url(db, member_email):
    invite = db["whatsapp_invites"].find_one(
        {
            "member_email": member_email,
            "$and": [
                {"$or": [{"used": {"$ne": True}}, {"used": {"$exists": False}}]},
                {
                    "$or": [
                        {"uses_count": {"$lt": WHATSAPP_INVITE_MAX_USES}},
                        {"uses_count": {"$exists": False}},
                    ]
                },
            ],
        },
        sort=[("created_at", -1)],
    )

    if not invite:
        return None

    return build_public_url("whatsapp_invite", token=invite["token"])


def create_whatsapp_invite(db, member_email):
    token = secrets.token_urlsafe(16)
    db["whatsapp_invites"].insert_one(
        {
            "token": token,
            "application_id": None,
            "member_email": member_email,
            "used": False,
            "uses_count": 0,
            "max_uses": WHATSAPP_INVITE_MAX_USES,
            "created_at": datetime.now(timezone.utc),
        }
    )
    return build_public_url("whatsapp_invite", token=token)


@app.route("/admin-portal/memberships/<app_id>/<action>", methods=["POST"])
@admin_required
@role_required("membership_approver_rights")
def process_membership(app_id, action):
    from bson.objectid import ObjectId

    db = get_db()
    app_doc = db["applications"].find_one({"_id": ObjectId(app_id)})

    def _redirect_with_filters():
        """Redirect back to admin memberships while preserving active filter inputs."""
        redirect_kwargs = {}
        for key in ("search", "date_from", "date_to", "sort"):
            val = request.form.get(key, "").strip()
            if val:
                redirect_kwargs[key] = val
        return redirect(url_for("admin_memberships", **redirect_kwargs))

    if not app_doc:
        flash("Application not found.", "error")
        return _redirect_with_filters()

    if action == "approve":
        send_wa_invite = request.form.get("send_wa_invite")
        random_pwd = "".join(random.choices(string.ascii_letters + string.digits, k=10))

        member_data = {
            "email": app_doc["email"],
            "username": f"user_{str(app_doc['_id'])[:8]}", # Base fallback
            "has_set_username": False,
            "password_hash": generate_password_hash(random_pwd),
            "name": app_doc["name"],
            "phone": app_doc["phone"],
            "profile_overview": app_doc.get("profile_overview", ""),
            "social_links": app_doc.get("social_links", {}),
            "career_aspiration": app_doc.get("career_aspiration", ""),
            "skills": app_doc.get("skills", []),
            "is_founder": app_doc.get("is_founder", False),
            "is_entrepreneur": app_doc.get("is_entrepreneur", False),
            "is_investor": app_doc.get("is_investor", False),
            "is_wa_member": app_doc.get("is_wa_member", False),
            "wa_number": app_doc.get("wa_number", ""),
            "profession": app_doc.get("profession", ""),
            "company": app_doc.get("company", ""),
            "area": app_doc.get("area", ""),
            "membership_tier": "Bronze",
            "active_score": 0,
            "attended_events": [],
            "is_first_login": True,
            "invite_expires_at": datetime.now(timezone.utc) + timedelta(hours=48),
            "has_logged_in": False,
            "has_changed_password": False,
            "has_joined_whatsapp": False,
            "approved_at": datetime.now(timezone.utc),
            "approved_by_email": session.get("admin_email"),
            "approved_by_name": session.get("admin_name"),
        }

        try:
            db["members"].insert_one(member_data)
            db["applications"].update_one(
                {"_id": ObjectId(app_id)}, {"$set": {"status": "approved"}}
            )

            invite_url = None
            if send_wa_invite:
                token = secrets.token_urlsafe(16)
                db["whatsapp_invites"].insert_one(
                    {
                        "token": token,
                        "application_id": app_id,
                        "member_email": app_doc["email"],
                        "used": False,
                        "uses_count": 0,
                        "max_uses": WHATSAPP_INVITE_MAX_USES,
                        "created_at": datetime.now(timezone.utc),
                    }
                )
                invite_url = build_public_url("whatsapp_invite", token=token)

            email_sent = send_approval_email(
                app_doc["name"], 
                app_doc["email"], 
                random_pwd, 
                invite_url, 
                is_wa_member=app_doc.get("is_wa_member", False)
            )

            if email_sent:
                flash(f"Approved! Welcome email sent to {app_doc['name']}.", "success")
            else:
                flash(
                    f"Approved! Member created, but failed to send email (check SMTP info). Password is {random_pwd}",
                    "success",
                )

        except Exception as e:
            flash("Error creating member. Perhaps email already exists?", "error")

    elif action == "reject":
        db["applications"].update_one(
            {"_id": ObjectId(app_id)}, {"$set": {"status": "rejected"}}
        )
        # [Future Scope] Send Rejection Email
        flash(
            f"Application rejected. (Simulated Polite Rejection Email sent to {app_doc['email']})",
            "success",
        )

    return _redirect_with_filters()


@app.route("/admin-portal/events/", methods=["GET", "POST"])
@admin_required
@role_required("broadcasting_rights")
def admin_events():
    db = get_db()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        date_input = request.form.get("date", "").strip()
        time_input = request.form.get("time", "").strip()
        location = request.form.get("location", "").strip()
        description = request.form.get("description", "").strip()
        registration_link = request.form.get("registration_link", "").strip()
        event_audience_selection = normalize_event_audiences(
            request.form.getlist("audiences")
        )
        is_paid = request.form.get("is_paid") == "yes"
        require_payment_screenshot = request.form.get(
            "require_payment_screenshot", "no"
        )
        fees_details = request.form.get("fees_details", "").strip() if is_paid else ""
        payment_details = (
            request.form.get("payment_details", "").strip() if is_paid else ""
        )

        try:
            max_capacity = int(request.form.get("max_capacity") or 0)
            waitlist_capacity = int(request.form.get("waitlist_capacity") or 0)
            max_guests_per_reg = max(0, int(request.form.get("max_guests_per_reg") or 0))
        except ValueError:
            max_capacity = 0
            waitlist_capacity = 0
            max_guests_per_reg = 0

        try:
            fee_per_person = max(0.0, float(request.form.get("fee_per_person") or 0)) if is_paid else 0.0
        except ValueError:
            fee_per_person = 0.0

        try:
            # Parse HTML5 date and time formats
            event_datetime = datetime.strptime(
                f"{date_input} {time_input}", "%Y-%m-%d %H:%M"
            ).replace(tzinfo=timezone.utc)
        except ValueError:
            flash("Invalid date or time format.", "error")
            return redirect(url_for("admin_events"))

        banner_data = read_image_upload_data_uri(request.files.get("banner"), default_mime="image/jpeg")
        payment_qr_data = (
            read_image_upload_data_uri(request.files.get("payment_qr"), default_mime="image/png")
            if is_paid
            else None
        )

        event_doc = {
            "title": title,
            "event_datetime": event_datetime,  # Storing as proper datetime object
            "date": date_input,
            "time": time_input,
            "date_str": event_datetime.strftime("%d %b %Y"),
            "time_str": event_datetime.strftime("%I:%M %p"),
            "location": location,
            "description": description,
            "registration_link": registration_link,
            "audiences": event_audience_selection,
            "is_paid": is_paid,
            "require_payment_screenshot": require_payment_screenshot,
            "fees_details": fees_details,
            "payment_details": payment_details,
            "payment_qr_data": payment_qr_data,
            "has_payment_qr": bool(payment_qr_data),
            "max_capacity": max_capacity,
            "waitlist_capacity": waitlist_capacity,
            "max_guests_per_reg": max_guests_per_reg,
            "fee_per_person": fee_per_person,
            "banner_data": banner_data,
            "has_banner": bool(banner_data),
            "status": "pending_approval",  # Needs approval from another admin
            "hosted_by": session["admin_email"],
            "created_at": datetime.now(timezone.utc),
            "registered_count": 0,
            "waitlist_count": 0,
            "audit_log": [
                {
                    "action": "created",
                    "admin_email": session["admin_email"],
                    "timestamp": datetime.now(timezone.utc),
                }
            ],
        }
        db["events"].insert_one(event_doc)
        flash("Event proposed and awaiting approval.", "success")
        return redirect(url_for("admin_events"))

    events = list(
        db["events"]
        .find({}, {"banner_data": 0, "banner": 0, "payment_qr_data": 0, "registrations": 0, "audit_log": 0})
        .sort("event_datetime", -1)
    )
    for ev in events:
        populate_event_display_fields(ev)
    return render_template(
        "admin_events.html", events=events, admin_email=session["admin_email"]
    )


@app.route("/admin-portal/events/<event_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_event(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {"banner_data": 0, "banner": 0, "payment_qr_data": 0, "registrations": 0, "audit_log": 0},
    )

    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    if event.get("has_banner") or str(event["_id"]) in get_banner_event_ids(db, {"_id": event_oid}):
        event["has_banner"] = True

    if event_has_payment_qr(db, event, event_oid):
        event["has_payment_qr"] = True

    if request.method == "POST":
        update_data = {
            "title": request.form.get("title"),
            "date": request.form.get("date"),
            "time": request.form.get("time"),
            "location": request.form.get("location"),
            "registration_link": request.form.get("registration_link"),
            "description": request.form.get("description"),
            "max_capacity": int(request.form.get("max_capacity", 0)),
            "waitlist_capacity": int(request.form.get("waitlist_capacity", 0)),
            "max_guests_per_reg": max(0, int(request.form.get("max_guests_per_reg") or 0)),
            "fee_per_person": max(0.0, float(request.form.get("fee_per_person") or 0)) if request.form.get("is_paid") == "yes" else 0.0,
            "audiences": normalize_event_audiences(request.form.getlist("audiences")),
            "is_paid": request.form.get("is_paid"),
            "require_payment_screenshot": request.form.get(
                "require_payment_screenshot", "no"
            ),
            "fees_details": request.form.get("fees_details", ""),
            "payment_details": request.form.get("payment_details", ""),
        }

        banner_data = read_image_upload_data_uri(request.files.get("banner"), default_mime="image/jpeg")
        if banner_data:
            update_data["banner_data"] = banner_data
            update_data["banner"] = banner_data
            update_data["has_banner"] = True

        payment_qr_data = read_image_upload_data_uri(request.files.get("payment_qr"), default_mime="image/png")
        if request.form.get("remove_payment_qr") == "yes":
            update_data["payment_qr_data"] = None
            update_data["has_payment_qr"] = False
        elif payment_qr_data:
            update_data["payment_qr_data"] = payment_qr_data
            update_data["has_payment_qr"] = True

        try:
            dt_str = f"{update_data['date']} {update_data['time']}"
            update_data["event_datetime"] = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
            update_data["date_str"] = update_data["event_datetime"].strftime("%d %b %Y")
            update_data["time_str"] = update_data["event_datetime"].strftime("%I:%M %p")
        except Exception:
            pass

        db["events"].update_one(
            {"_id": event_oid},
            {
                "$set": update_data,
                "$push": {
                    "audit_log": {
                        "action": "edited",
                        "admin_email": session["admin_email"],
                        "timestamp": datetime.now(timezone.utc),
                    }
                },
            },
        )
        flash("Event updated successfully.", "success")
        return redirect(url_for("admin_events"))

    return render_template("admin_event_edit.html", event=event)


@app.route("/admin-portal/events/<event_id>/approve", methods=["POST"])
@admin_required
@role_required("broadcasting_rights")
def approve_event(event_id):
    from bson.objectid import ObjectId

    db = get_db()
    event = db["events"].find_one({"_id": ObjectId(event_id)})

    if event and event["hosted_by"] != session["admin_email"]:
        db["events"].update_one(
            {"_id": ObjectId(event_id)},
            {
                "$set": {"status": "approved"},
                "$push": {
                    "audit_log": {
                        "action": "approved",
                        "admin_email": session["admin_email"],
                        "timestamp": datetime.now(timezone.utc),
                    }
                },
            },
        )
        send_new_event_push_notifications(db, event)
        flash("Event approved and is now live!", "success")
    else:
        flash("Cannot approve your own event, or event not found.", "error")

    return redirect(url_for("admin_events"))


@app.route("/admin-portal/events/<event_id>/request_delete", methods=["POST"])
@admin_required
def request_delete_event(event_id):
    from bson.objectid import ObjectId

    db = get_db()
    event = db["events"].find_one({"_id": ObjectId(event_id)})

    if event:
        db["events"].update_one(
            {"_id": ObjectId(event_id)},
            {
                "$set": {
                    "status": "pending_deletion",
                    "deletion_requested_by": session["admin_email"],
                },
                "$push": {
                    "audit_log": {
                        "action": "deletion_requested",
                        "admin_email": session["admin_email"],
                        "timestamp": datetime.now(timezone.utc),
                    }
                },
            },
        )
        flash(
            "Deletion requested! Another admin must approve to permanently delete it.",
            "success",
        )
    return redirect(url_for("admin_events"))


@app.route("/admin-portal/events/<event_id>/approve_delete", methods=["POST"])
@admin_required
@role_required("broadcasting_rights")
def approve_delete_event(event_id):
    from bson.objectid import ObjectId

    db = get_db()
    event = db["events"].find_one({"_id": ObjectId(event_id)})

    if event and event.get("deletion_requested_by") != session["admin_email"]:
        db["events"].update_one(
            {"_id": ObjectId(event_id)},
            {
                "$set": {"status": "deleted"},
                "$push": {
                    "audit_log": {
                        "action": "deleted",
                        "admin_email": session["admin_email"],
                        "timestamp": datetime.now(timezone.utc),
                    }
                },
            },
        )
        flash("Event has been permanently deleted.", "success")
    else:
        flash(
            "Cannot approve deletion of your own request, or event not found.", "error"
        )

    return redirect(url_for("admin_events"))


@app.route("/admin-portal/events/<event_id>/audit_log")
@admin_required
def event_audit_log(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid}, {"title": 1, "status": 1, "audit_log": 1}
    )
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    return render_template("admin_event_audit.html", event=event)


@app.route("/admin-portal/events/<event_id>/registrations/<reg_id>/screenshot")
@admin_required
@role_required("broadcasting_rights")
def admin_registration_screenshot(event_id, reg_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        abort(404)

    db = get_db()
    screenshot_doc = db["event_screenshots"].find_one(
        {"event_id": str(event_oid), "reg_id": reg_id},
        {"data_uri": 1},
    )
    data_uri = screenshot_doc.get("data_uri") if screenshot_doc else None
    if not data_uri:
        event = db["events"].find_one(
            {"_id": event_oid, "registrations.id": reg_id},
            {"registrations.$": 1},
        )
        if not event or not event.get("registrations"):
            abort(404)
        data_uri = event["registrations"][0].get("payment_screenshot")

    img_bytes, mimetype = decode_data_uri(data_uri)
    if not img_bytes:
        abort(404)

    return Response(
        img_bytes,
        mimetype=mimetype,
        headers={"Cache-Control": "private, max-age=300"},
    )


@app.route("/admin-portal/events/<event_id>/registrations", methods=["GET", "POST"])
@admin_required
@role_required("broadcasting_rights")
def admin_event_registrations(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {
            "banner_data": 0,
            "banner": 0,
            "payment_qr_data": 0,
            "audit_log": 0,
            "registrations.payment_screenshot": 0,
        },
    )
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    if request.method == "POST":
        action = request.form.get("action")
        reg_id = request.form.get("reg_id")

        # update the status of the specific registration
        if action in ["approve", "reject"]:
            current_reg = next(
                (r for r in event.get("registrations", []) if r["id"] == reg_id), None
            )

            if action == "approve":
                active_headcount = sum_registration_headcount(
                    event.get("registrations"), ("approved",)
                )
                max_cap = int(event.get("max_capacity", 0))
                wait_cap = int(event.get("waitlist_capacity", 0))
                waitlisted_headcount = sum_registration_headcount(
                    event.get("registrations"), ("waitlisted",)
                )
                reg_headcount = registration_attendee_count(current_reg)

                # Check capacity before approving (including +x guests)
                if active_headcount + reg_headcount <= max_cap:
                    new_status = "approved"
                elif waitlisted_headcount + reg_headcount <= wait_cap:
                    new_status = "waitlisted"
                else:
                    flash(
                        "Both event capacity and waitlist are full. Cannot approve further.",
                        "error",
                    )
                    return redirect(
                        url_for("admin_event_registrations", event_id=event_id)
                    )

                reg_updates = {"registrations.$.status": new_status}
                checkin_token = (current_reg or {}).get("checkin_token")
                if new_status == "approved":
                    checkin_token = checkin_token or secrets.token_urlsafe(18)
                    reg_updates["registrations.$.checkin_token"] = checkin_token

                db["events"].update_one(
                    {"_id": ObjectId(event_id), "registrations.id": reg_id},
                    {"$set": reg_updates},
                )
            else:
                new_status = "rejected"
                reject_reason = request.form.get("reject_reason", "")
                if reject_reason == "Other":
                    reject_reason = request.form.get("other_reject_reason", "Other")

                db["events"].update_one(
                    {"_id": ObjectId(event_id), "registrations.id": reg_id},
                    {
                        "$set": {
                            "registrations.$.status": new_status,
                            "registrations.$.rejection_reason": reject_reason,
                        }
                    },
                )

            # If rejected, remove from attended events if previously approved
            if action == "reject":
                if current_reg:
                    member_target = (current_reg.get("member_email") or current_reg.get("email") or "").strip()
                    if member_target:
                        db["members"].update_one(
                            {"email": member_target},
                            {"$pull": {"attended_events": event_id}},
                        )

            # Recompute spaces and process waitlist natively
            process_waitlist(event_id, db)

            if action == "approve" and new_status == "approved" and current_reg:
                populate_event_display_fields(event)
                send_event_registration_approved_email(
                    {**current_reg, "status": "approved", "checkin_token": checkin_token},
                    event,
                )
            elif action == "reject" and current_reg:
                populate_event_display_fields(event)
                send_event_registration_rejected_email(
                    {**current_reg, "status": "rejected"},
                    event,
                    reject_reason,
                )

            flash(f"Registration {new_status} successfully.", "success")

        elif action == "update_guests":
            if not (session.get("admin_roles") or {}).get("all_access"):
                flash("Only super admins can edit +x guest counts.", "error")
                return redirect(url_for("admin_event_registrations", event_id=event_id))

            current_reg = next(
                (r for r in event.get("registrations", []) if r["id"] == reg_id), None
            )
            if current_reg:
                try:
                    new_guest_count = max(0, int(request.form.get("guest_count", 0) or 0))
                except ValueError:
                    new_guest_count = 0
                total_attendees = 1 + new_guest_count

                raw_amt = (request.form.get("amount_payable") or "").strip()
                if raw_amt != "":
                    try:
                        new_amount = max(0.0, float(raw_amt))
                    except ValueError:
                        new_amount = float(current_reg.get("amount_payable") or 0)
                else:
                    try:
                        unit_fee = float(event.get("fee_per_person") or 0)
                    except (TypeError, ValueError):
                        unit_fee = 0.0
                    new_amount = round(unit_fee * total_attendees, 2) if unit_fee > 0 else float(current_reg.get("amount_payable") or 0)

                db["events"].update_one(
                    {"_id": ObjectId(event_id), "registrations.id": reg_id},
                    {
                        "$set": {
                            "registrations.$.guest_count": new_guest_count,
                            "registrations.$.total_attendees": total_attendees,
                            "registrations.$.amount_payable": new_amount,
                        },
                        "$push": {
                            "audit_log": {
                                "action": f"update_guests: {current_reg.get('email')} -> +{new_guest_count} ({total_attendees} total, ₹{new_amount})",
                                "admin_email": session.get("admin_email"),
                                "timestamp": datetime.now(timezone.utc),
                            }
                        },
                    },
                )
                flash(
                    f"Updated {current_reg.get('name', 'attendee')} to {total_attendees} entries (+{new_guest_count}).",
                    "success",
                )
                process_waitlist(event_id, db)

        elif action == "resend_approval":
            current_reg = next(
                (r for r in event.get("registrations", []) if r["id"] == reg_id), None
            )
            if current_reg and current_reg.get("status") == "approved":
                checkin_token = ensure_registration_checkin_token(db, event_oid, current_reg)
                populate_event_display_fields(event)
                sent = send_event_registration_approved_email(
                    {**current_reg, "checkin_token": checkin_token},
                    event,
                )
                if sent:
                    db["events"].update_one(
                        {"_id": ObjectId(event_id)},
                        {
                            "$push": {
                                "audit_log": {
                                    "action": f"resend_approval: {current_reg.get('email')}",
                                    "admin_email": session.get("admin_email"),
                                    "timestamp": datetime.now(timezone.utc),
                                }
                            }
                        },
                    )
                    flash(
                        f"Approval email & QR pass resent to {current_reg.get('email', 'attendee')}.",
                        "success",
                    )
                else:
                    flash("Failed to resend approval email. Check mail settings.", "error")
            else:
                flash("Only approved registrations can receive an approval QR pass.", "error")

        elif action == "check_in":
            current_reg = next(
                (r for r in event.get("registrations", []) if r["id"] == reg_id), None
            )
            if current_reg and current_reg.get("status") == "approved":
                _mark_registration_checked_in(
                    db, event_oid, current_reg, admin_email=session.get("admin_email")
                )
                flash("Member checked in successfully.", "success")

        elif action == "reset":
            current_reg = next(
                (r for r in event.get("registrations", []) if r["id"] == reg_id), None
            )
            reset_reason = request.form.get("reset_reason", "No reason provided")
            if current_reg:
                # Remove the registration document entirely from array so they can apply again
                db["events"].update_one(
                    {"_id": ObjectId(event_id)},
                    {"$pull": {"registrations": {"id": reg_id}}},
                )
                # optionally log the reset
                db["events"].update_one(
                    {"_id": ObjectId(event_id)},
                    {
                        "$push": {
                            "audit_log": {
                                "action": f"reset_registration: {current_reg.get('email')} - {reset_reason}",
                                "admin_email": session.get("admin_email"),
                                "timestamp": datetime.now(timezone.utc),
                            }
                        }
                    },
                )
                flash("Member registration flow reset successfully.", "success")
                process_waitlist(event_id, db)

        return redirect(url_for("admin_event_registrations", event_id=event_id))

    populate_event_display_fields(event)
    registrations = sorted(
        event.get("registrations", []),
        key=lambda r: (
            r.get("timestamp").replace(tzinfo=None)
            if isinstance(r.get("timestamp"), datetime)
            else datetime.min
        ),
    )
    approved_headcount = sum_registration_headcount(registrations, ("approved",))
    pending_headcount = sum_registration_headcount(registrations, ("pending",))
    waitlisted_headcount = sum_registration_headcount(registrations, ("waitlisted",))
    checked_in_headcount = sum(
        registration_attendee_count(r) for r in registrations if r.get("checked_in")
    )
    if event.get("registered_count") != approved_headcount:
        db["events"].update_one(
            {"_id": event_oid}, {"$set": {"registered_count": approved_headcount}}
        )
        event["registered_count"] = approved_headcount

    screenshot_ids = get_event_screenshot_reg_ids(db, event_oid)
    for reg in registrations:
        reg["has_screenshot"] = bool(
            reg.get("has_payment_screenshot") or reg.get("id") in screenshot_ids
        )
    return render_template(
        "admin_event_registrations.html",
        event=event,
        registrations=registrations,
        pending_headcount=pending_headcount,
        waitlisted_headcount=waitlisted_headcount,
        checked_in_headcount=checked_in_headcount,
    )


@app.route("/admin-portal/events/<event_id>/scan-checkin", methods=["GET", "POST"])
@admin_required
@role_required("broadcasting_rights")
def admin_scan_checkin(event_id):
    event_oid = parse_object_id(event_id)
    if not event_oid:
        if request.is_json:
            return jsonify({"ok": False, "message": "Event not found."}), 404
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {
            "banner_data": 0,
            "banner": 0,
            "payment_qr_data": 0,
            "audit_log": 0,
            "registrations.payment_screenshot": 0,
        },
    )
    if not event:
        if request.is_json:
            return jsonify({"ok": False, "message": "Event not found."}), 404
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    populate_event_display_fields(event)

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        raw_token = payload.get("token") or request.form.get("token", "")
        ok, status_code, message, reg = _perform_qr_checkin(
            db, event_oid, event, raw_token, session.get("admin_email")
        )
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
            guest_count = int(reg.get("guest_count", 0) or 0) if reg else 0
            total_members = int(reg.get("total_attendees") or (1 + guest_count)) if reg else 0
            return (
                jsonify(
                    {
                        "ok": ok,
                        "message": message,
                        "reg_id": reg.get("id") if reg else None,
                        "name": reg.get("name") if reg else None,
                        "phone": reg.get("phone") if reg else None,
                        "email": reg.get("email") if reg else None,
                        "guest_count": guest_count,
                        "total_members": total_members,
                        "is_paid": event.get("is_paid") in (True, "yes"),
                        "amount_payable": reg.get("amount_payable", 0) if reg else 0,
                        "fees_details": event.get("fees_details", ""),
                        "has_payment_screenshot": bool(reg.get("has_payment_screenshot")) if reg else False,
                        "status": reg.get("status") if reg else None,
                        "already_checked_in": bool(reg.get("already_checked_in")) if reg else False,
                    }
                ),
                status_code,
            )
        flash(message, "success" if ok else "error")
        return redirect(url_for("admin_event_registrations", event_id=event_id))

    token = _extract_checkin_token(request.args.get("token", ""))
    token_upper = token.upper()
    matched_reg = next(
        (
            r
            for r in event.get("registrations", [])
            if (r.get("checkin_token") and r.get("checkin_token") == token)
            or (len(token_upper) == 8 and (r.get("checkin_token") or "")[:8].upper() == token_upper)
            or r.get("id") == token
        ),
        None,
    )
    return render_template(
        "admin_scan_checkin.html",
        event=event,
        reg=matched_reg,
        token=token,
    )


@app.route("/admin-portal/events/<event_id>/export")
@admin_required
@role_required("broadcasting_rights")
def export_event_csv(event_id):
    import csv
    from io import StringIO

    event_oid = parse_object_id(event_id)
    if not event_oid:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    db = get_db()
    event = db["events"].find_one(
        {"_id": event_oid},
        {
            "is_paid": 1,
            "registrations.id": 1,
            "registrations.name": 1,
            "registrations.email": 1,
            "registrations.phone": 1,
            "registrations.status": 1,
            "registrations.timestamp": 1,
            "registrations.has_payment_screenshot": 1,
        },
    )
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_events"))

    screenshot_ids = get_event_screenshot_reg_ids(db, event_oid)
    si = StringIO()
    cw = csv.writer(si)

    # Write Header
    cw.writerow(
        [
            "Name",
            "Email",
            "Phone",
            "Status",
            "Timestamp",
            "Is Paid App",
            "Has Screenshot",
        ]
    )

    registrations = event.get("registrations", [])
    for reg in registrations:
        has_screenshot = (
            "Yes"
            if (reg.get("has_payment_screenshot") or reg.get("id") in screenshot_ids)
            else "No"
        )
        ts = reg.get("timestamp")
        ts_str = ts.strftime("%Y-%m-%d %H:%M:%S") if ts else "N/A"

        cw.writerow(
            [
                reg.get("name", ""),
                reg.get("email", ""),
                reg.get("phone", ""),
                reg.get("status", ""),
                ts_str,
                event.get("is_paid", "no"),
                has_screenshot,
            ]
        )

    output = si.getvalue()

    return Response(
        output,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment;filename=event_{event_id}_registrations.csv"
        },
    )


@app.route("/admin-portal/manage-admins/", methods=["GET", "POST"])
@admin_required
@role_required("all_access")
def manage_admins():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action", "create")

        if action == "create":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            temp_password = request.form.get("password", "")

            roles = {
                "all_access": request.form.get("all_access") == "on",
                "membership_approver_rights": request.form.get(
                    "membership_approver_rights"
                )
                == "on",
                "broadcasting_rights": request.form.get("broadcasting_rights") == "on",
            }

            if not name or not email or not phone or not temp_password:
                flash("Name, Email, Phone Number, and Password are required.", "error")
            elif not is_valid_contact_phone(phone):
                flash(
                    "Please enter a valid phone number (e.g. +91 9876543210 or 9876543210).",
                    "error",
                )
            else:
                existing = find_doc_by_email(db["admins"], email)
                if existing:
                    flash("An admin with this email already exists.", "error")
                else:
                    new_admin = {
                        "email": email,
                        "name": name,
                        "phone": phone,
                        "password_hash": generate_password_hash(temp_password),
                        "is_first_login": True,
                        "roles": roles,
                    }
                    try:
                        db["admins"].insert_one(new_admin)
                        flash(
                            f"Admin {name} created successfully! Please share their credentials.",
                            "success",
                        )
                    except Exception as e:
                        flash(
                            "Failed to create admin due to a database error.", "error"
                        )

        elif action == "update_phone":
            admin_id = request.form.get("admin_id")
            phone = request.form.get("phone", "").strip()
            from bson.objectid import ObjectId

            if not phone or not is_valid_contact_phone(phone):
                flash(
                    "Please enter a valid phone number (e.g. +91 9876543210 or 9876543210).",
                    "error",
                )
            else:
                db["admins"].update_one(
                    {"_id": ObjectId(admin_id)}, {"$set": {"phone": phone}}
                )
                flash("Admin phone number updated successfully.", "success")

        elif action == "delete":
            admin_id = request.form.get("admin_id")
            from bson.objectid import ObjectId

            target_admin = db["admins"].find_one({"_id": ObjectId(admin_id)})
            if target_admin and target_admin["email"] == session["admin_email"]:
                flash("You cannot delete your own admin account.", "error")
            else:
                db["admins"].delete_one({"_id": ObjectId(admin_id)})
                if target_admin:
                    flash(
                        f"Admin {target_admin.get('name', 'Account')} securely deleted.",
                        "success",
                    )

        return redirect(url_for("manage_admins"))

    admins = list(db["admins"].find().sort("name", 1))
    return render_template(
        "manage_admins.html",
        admins=admins,
        current_admin_email=session.get("admin_email"),
    )


@app.route("/admin-portal/stats/")
@admin_required
def admin_stats():
    db = get_db()

    # Sorting and basic filtering
    sort_order = int(request.args.get("sort", -1))

    members = list(
        db["members"]
        .find(
            {},
            {
                "name": 1,
                "email": 1,
                "phone": 1,
                "approved_at": 1,
                "approved_by_name": 1,
                "approved_by_email": 1,
                "has_logged_in": 1,
                "has_changed_password": 1,
                "has_joined_whatsapp": 1,
                "attended_events": 1,
            },
        )
        .sort("approved_at", sort_order)
    )

    missing_emails = [
        m.get("email", "")
        for m in members
        if (not m.get("approved_at") or not m.get("approved_by_name")) and m.get("email")
    ]
    app_by_email = {}
    if missing_emails:
        for app_doc in db["applications"].find(
            {"email": {"$in": missing_emails}}, {"email": 1}
        ):
            app_by_email[app_doc["email"]] = app_doc

    for member in members:
        if not member.get("approved_at") or not member.get("approved_by_name"):
            app_doc = app_by_email.get(member.get("email", ""))
            if app_doc and "_id" in app_doc:
                member["approved_at"] = (
                    member.get("approved_at") or app_doc["_id"].generation_time
                )
                member["approved_by_name"] = (
                    member.get("approved_by_name") or "Admin / Legacy"
                )
            else:
                member["approved_at"] = (
                    member.get("approved_at") or member["_id"].generation_time
                )
                member["approved_by_name"] = (
                    member.get("approved_by_name") or "Admin / Legacy"
                )

    return render_template("admin_stats.html", members=members, sort=sort_order)


@app.route("/invite/<token>")
def whatsapp_invite(token):
    db = get_db()
    invite = db["whatsapp_invites"].find_one({"token": token})

    if not invite:
        return render_template(
            "invite_error.html",
            message="Invalid invite link. Please contact the admin.",
        )

    max_uses = int(invite.get("max_uses", WHATSAPP_INVITE_MAX_USES))
    uses_count = invite.get("uses_count")

    if uses_count is None:
        if invite.get("used"):
            return render_template(
                "invite_error.html",
                message=f"This invite link has already expired after {max_uses} uses. Please contact the admin for a fresh link.",
            )
        uses_count = 0

    if int(uses_count) >= max_uses:
        return render_template(
            "invite_error.html",
            message=f"This invite link has already expired after {max_uses} uses. Please contact the admin for a fresh link.",
        )

    now = datetime.now(timezone.utc)
    updated_invite = db["whatsapp_invites"].find_one_and_update(
        {
            "_id": invite["_id"],
            "$and": [
                {"$or": [{"used": {"$ne": True}}, {"used": {"$exists": False}}]},
                {
                    "$or": [
                        {"uses_count": {"$lt": max_uses}},
                        {"uses_count": {"$exists": False}},
                    ]
                },
            ],
        },
        {
            "$inc": {"uses_count": 1},
            "$set": {"last_used_at": now},
        },
        return_document=ReturnDocument.AFTER,
    )

    if not updated_invite:
        return render_template(
            "invite_error.html",
            message=f"This invite link has already expired after {max_uses} uses. Please contact the admin for a fresh link.",
        )

    if int(updated_invite.get("uses_count", 0)) >= max_uses:
        db["whatsapp_invites"].update_one(
            {"_id": updated_invite["_id"]},
            {"$set": {"used": True, "used_at": now, "expired_at": now}},
        )

    # Also update member stats to indicate they clicked link
    db["members"].update_one(
        {"email": invite.get("member_email")}, {"$set": {"has_joined_whatsapp": True}}
    )

    # Grab the actual, static WA group link from environment variables (fallback if not set)
    actual_wa_link = os.environ.get(
        "WHATSAPP_COMMUNITY_LINK", "https://chat.whatsapp.com/ReplaceWithActualLink"
    )
    return redirect(actual_wa_link)


if __name__ == "__main__":
    app.run(debug=True)
