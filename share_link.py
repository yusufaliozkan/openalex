"""Shareable links to search results, the same way the Geographic Bias Tool does it.

Short links (needs a database):  ?id=7a1a4224b5
    With a NEON_DATABASE_URL secret, each search's DOIs are saved in a small Postgres table
    under its ID as soon as results appear, and opening ?id=... looks them up.
Long links (no database needed): ?q=<compressed DOIs>&id=...
    Used when no database is set up or it can't be reached. The DOIs travel in the link.

The ID is a fingerprint of the DOIs: the same DOIs (in any order) always give the same ID.
Opening a link re-runs the search with current OpenAlex data (from cache, if recent).
Other parameters in the address (such as the open results tab) are left alone.
"""
import base64
import hashlib
import os
import re
import zlib

import streamlit as st

MAX_DECODED = 200_000
APP_URL = "https://openalex.streamlit.app"
ID_PATTERN = re.compile(r"[0-9a-f]{10}")
LINK_KEYS = ("id", "q")


def search_id(dois):
    return hashlib.sha256("\n".join(sorted(dois)).encode()).hexdigest()[:10]


def encode_dois(dois):
    return base64.urlsafe_b64encode(zlib.compress("\n".join(dois).encode(), 9)).decode().rstrip("=")


def decode_dois(token):
    try:
        data = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        d = zlib.decompressobj()
        raw = d.decompress(data, MAX_DECODED)
        if d.unconsumed_tail:
            return None
        return [line for line in raw.decode().split("\n") if line.strip()]
    except Exception:
        return None


# ── Database (Neon Postgres) ────────────────────────────────────────────────────

def _database_url():
    try:
        url = st.secrets.get("NEON_DATABASE_URL")
    except Exception:
        url = None
    url = url or os.environ.get("NEON_DATABASE_URL")
    if not url:
        return None
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url.strip())


@st.cache_resource(show_spinner=False)
def _engine(url):
    from sqlalchemy import create_engine, text
    engine = create_engine(url, pool_size=2, max_overflow=3, pool_pre_ping=True, pool_recycle=240,
                           connect_args={"connect_timeout": 10})
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS shared_searches (
                id          text PRIMARY KEY,
                dois        text NOT NULL,          -- one DOI per line
                n_dois      integer NOT NULL,
                created_at  timestamptz NOT NULL DEFAULT now(),
                last_opened timestamptz,
                open_count  integer NOT NULL DEFAULT 0
            )"""))
    return engine


def database_available():
    return _database_url() is not None


def _get_engine():
    url = _database_url()
    if not url:
        return None
    try:
        return _engine(url)
    except Exception:
        _engine.clear()
        return None


def save_search(dois):
    """Store the search and return its ID, or None if the database can't be used."""
    from sqlalchemy import text
    engine = _get_engine()
    if engine is None:
        return None
    sid, joined = search_id(dois), "\n".join(sorted(dois))
    try:
        with engine.begin() as conn:
            conn.execute(text("""INSERT INTO shared_searches (id, dois, n_dois) VALUES (:id, :dois, :n)
                                 ON CONFLICT (id) DO NOTHING"""), {"id": sid, "dois": joined, "n": len(dois)})
            stored = conn.execute(text("SELECT dois FROM shared_searches WHERE id = :id"),
                                  {"id": sid}).scalar_one_or_none()
    except Exception:
        return None
    return sid if stored == joined else None


def load_search(sid):
    """DOIs for a stored ID; None if there's no such search; ConnectionError if unreachable."""
    from sqlalchemy import text
    engine = _get_engine()
    if engine is None:
        raise ConnectionError("database unavailable")
    try:
        with engine.begin() as conn:
            row = conn.execute(text("""UPDATE shared_searches
                                          SET last_opened = now(), open_count = open_count + 1
                                        WHERE id = :id RETURNING dois"""), {"id": sid}).scalar_one_or_none()
    except Exception as e:
        raise ConnectionError(str(e))
    return None if row is None else [d for d in row.split("\n") if d]


# ── Page integration ────────────────────────────────────────────────────────────

def _saved_ids():
    return st.session_state.setdefault("_saved_share_ids", set())


def _set_link_params(params):
    """Point the address bar at this search, keeping other parameters (e.g. the tab)."""
    for k in LINK_KEYS:
        if k in st.query_params and k not in params:
            del st.query_params[k]
    for k, v in params.items():
        if st.query_params.get(k) != v:
            st.query_params[k] = v


def clear_link_params():
    for k in LINK_KEYS:
        if k in st.query_params:
            del st.query_params[k]


def load_shared_search(text_key, extra_state=None):
    """On the first run of a session opened from a shared link, fill in the DOIs and
    start the search. Shows a notice if the link can't be used."""
    flag = "_shared_link_loaded"
    if st.session_state.get(flag):
        return
    st.session_state[flag] = True
    qp = st.query_params
    if "q" in qp:
        dois = decode_dois(qp["q"])
        if not dois:
            st.warning("This shared link looks incomplete or damaged, so the search couldn't be loaded. "
                       "Ask for the link again, or enter the DOIs below.")
            return
    elif "id" in qp:
        sid = qp["id"].strip().lower()
        if not ID_PATTERN.fullmatch(sid):
            st.warning("This shared link isn't valid. Ask for the link again, or enter the DOIs below.")
            return
        try:
            dois = load_search(sid)
        except ConnectionError:
            st.warning("Shared searches can't be loaded right now. Please try the link again in a minute.")
            st.session_state[flag] = False
            return
        if dois is None:
            st.warning(f"No shared search with the ID **{sid}** was found. Check the link, or enter the DOIs below.")
            return
        _saved_ids().add(sid)
    else:
        return
    st.session_state[text_key] = "\n".join(dois)
    st.session_state["status_expanded"] = True
    for key, value in (extra_state or {}).items():
        st.session_state[key] = value


def _base_url():
    try:
        base = st.context.url.split("?")[0]
    except Exception:
        base = None
    return base or APP_URL


def share_box(dois):
    """The share link for this search, created straight away."""
    sid = search_id(dois)
    if database_available():
        saved = sid if sid in _saved_ids() else save_search(dois)
        if saved:
            _saved_ids().add(saved)
            _set_link_params({"id": saved})
            st.code(f"{_base_url()}?id={saved}", language=None)
            return sid
        st.caption("Short links aren't available right now, so here's a full link instead.")
    q = encode_dois(dois)
    _set_link_params({"q": q, "id": sid})
    st.code(f"{_base_url()}?q={q}&id={sid}", language=None, wrap_lines=True)
    return sid
