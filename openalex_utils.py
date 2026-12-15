"""Fetching works from OpenAlex and turning them into tidy tables.

Speed: DOIs are looked up 50 per request with several requests at once (the old code sent
20 per request, one after another, with a one-second pause between them), and results are
cached for a day, so reruns, shared links and repeat searches don't hit the API again.

OpenAlex has required an API key since February 2026. Without one the tool still works:
batch (list) calls use a small daily budget, and once OpenAlex says it is spent the tool
switches to single lookups, which are free but slower. Add a free key from
openalex.org/settings/api to the app's secrets as OPENALEX_API_KEY = "...".
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests
import streamlit as st

API = "https://api.openalex.org"
BATCH_SIZE = 50
MAX_WORKERS = 8
CACHE_TTL = 60 * 60 * 24
MAILTO = "y.ozkan@imperial.ac.uk"


# ── API access ──────────────────────────────────────────────────────────────────

def _secret(name):
    try:
        value = st.secrets.get(name)
    except Exception:          # no secrets file
        value = None
    return value or os.environ.get(name)


def _params(**extra):
    params = {k: v for k, v in extra.items() if v is not None}
    key = _secret("OPENALEX_API_KEY")
    if key:
        params["api_key"] = key
    else:
        params["mailto"] = MAILTO
    return params


_budget_spent_until = 0.0
BUDGET_SPENT = object()
FAILED = object()


def budget_spent():
    return time.time() < _budget_spent_until


def _get_json(session, url, params, retries=4):
    """GET with retries. Returns the JSON, None if OpenAlex doesn't have it,
    FAILED, or BUDGET_SPENT (today's free budget is used up)."""
    global _budget_spent_until
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=30)
        except requests.RequestException:
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return None
        if r.status_code == 429 and "daily_budget" in r.text:
            reset = r.headers.get("X-RateLimit-Reset", "")
            _budget_spent_until = time.time() + (float(reset) if reset.replace(".", "", 1).isdigit() else 3600)
            return BUDGET_SPENT
        if r.status_code in (429, 500, 502, 503, 504):
            wait = r.headers.get("Retry-After", "")
            time.sleep(float(wait) if wait.replace(".", "", 1).isdigit() else 1.5 * (attempt + 1))
            continue
        return FAILED
    return FAILED


def _session():
    s = requests.Session()
    s.headers.update({"User-Agent": f"OpenAlex DOI Search Tool (mailto:{MAILTO})"})
    adapter = requests.adapters.HTTPAdapter(pool_connections=MAX_WORKERS, pool_maxsize=MAX_WORKERS)
    s.mount("https://", adapter)
    return s


def clean_doi(doi):
    """Lower-case bare DOI ('10.xxxx/...'), whatever prefix it was pasted with."""
    if doi is None or (isinstance(doi, float) and np.isnan(doi)):
        return ""
    d = str(doi).strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/",
                   "doi.org/", "doi:"):
        if d.lower().startswith(prefix):
            d = d[len(prefix):]
    return d.strip().lower()


def _abstract(inverted):
    """Rebuild abstract text from OpenAlex's word -> positions index."""
    if not isinstance(inverted, dict) or not inverted:
        return None
    words = sorted((pos, word) for word, positions in inverted.items() for pos in positions)
    return " ".join(word for _, word in words)


def _slim(work):
    """Replace the bulky abstract index with plain text."""
    work = dict(work)
    work["abstract"] = _abstract(work.pop("abstract_inverted_index", None))
    return work


@st.cache_data(ttl=CACHE_TTL, show_spinner=False, max_entries=100)
def _fetch(dois):
    found, complete = {}, True
    batchable = [d for d in dois if "," not in d and "|" not in d]
    singles = [d for d in dois if d not in set(batchable)]
    with _session() as session:
        def run_batch(batch):
            if budget_spent():
                return None, batch
            data = _get_json(session, f"{API}/works",
                             _params(filter="doi:" + "|".join(batch), **{"per-page": 200}))
            if not isinstance(data, dict):
                return None, batch
            return data.get("results", []), batch

        def run_single(d):
            return d, _get_json(session, f"{API}/works/doi:{d}", _params())

        with ThreadPoolExecutor(MAX_WORKERS) as pool:
            chunks = [batchable[i:i + BATCH_SIZE] for i in range(0, len(batchable), BATCH_SIZE)]
            for results, batch in pool.map(run_batch, chunks):
                if results is None:
                    singles.extend(batch)
                    continue
                for w in results:
                    # A DOI can match more than one OpenAlex record: keep them all
                    found.setdefault(clean_doi(w.get("doi")), {})[w["id"]] = _slim(w)
            for d, w in pool.map(run_single, singles):
                if isinstance(w, dict):
                    found.setdefault(d, {})[w["id"]] = _slim(w)
                elif w is not None:
                    complete = False
    return {d: list(recs.values()) for d, recs in found.items()}, complete


def fetch_works(dois):
    """dois: tuple of cleaned DOIs. Returns {doi: [work, ...]} for the DOIs OpenAlex knows.
    A result with failed lookups isn't kept in the cache, so the next search retries them."""
    found, complete = _fetch(dois)
    if not complete:
        _fetch.clear(dois)
    return found


# ── Tidy tables ─────────────────────────────────────────────────────────────────

def _get(d, *path, default=None):
    for p in path:
        if not isinstance(d, dict):
            return default
        d = d.get(p)
    return default if d is None else d


def _names(items, key="display_name"):
    return "; ".join(dict.fromkeys(str(i.get(key)) for i in items or [] if isinstance(i, dict) and i.get(key)))


def outputs_table(found, submitted):
    """One row per OpenAlex record, in the order the DOIs were entered."""
    rows = []
    for doi in submitted:
        for w in found.get(doi, []):
            loc = w.get("primary_location") or {}
            src = loc.get("source") or {}
            oa = w.get("open_access") or {}
            best = w.get("best_oa_location") or {}
            pct = w.get("citation_normalized_percentile") or {}
            topic = w.get("primary_topic") or {}
            authorships = w.get("authorships") or []
            corresponding = [a for a in authorships if a.get("is_corresponding")]
            rows.append({
                "DOI": doi,
                "DOI link": f"https://doi.org/{doi}",
                "OpenAlex ID": w.get("id"),
                "Title": w.get("display_name") or w.get("title") or "(no title)",
                "Year": w.get("publication_year"),
                "Publication date": w.get("publication_date"),
                "Type": w.get("type") or "unknown",
                "Language": w.get("language"),
                "Source": src.get("display_name") or "No source name",
                "Source type": src.get("type"),
                "ISSN-L": src.get("issn_l"),
                "Publisher": src.get("host_organization_name") or "No publisher name",
                "Open access": "Open access" if oa.get("is_oa") else "Closed access",
                "OA status": oa.get("oa_status") or "unknown",
                "OA URL": oa.get("oa_url"),
                "Licence": loc.get("license") or best.get("license"),
                "In repository": bool(oa.get("any_repository_has_fulltext")),
                "Citations": w.get("cited_by_count") or 0,
                "FWCI": w.get("fwci"),
                "Citation percentile": pct.get("value"),
                "Top 10% cited": bool(pct.get("is_in_top_10_percent")),
                "Top 1% cited": bool(pct.get("is_in_top_1_percent")),
                "Authors": len(authorships),
                "Countries": w.get("countries_distinct_count"),
                "Institutions": w.get("institutions_distinct_count"),
                "Corresponding author(s)": _names([a.get("author") for a in corresponding]),
                "APC list (USD)": _get(w, "apc_list", "value_usd"),
                "APC paid (USD)": _get(w, "apc_paid", "value_usd"),
                "Primary topic": topic.get("display_name"),
                "Subfield": _get(topic, "subfield", "display_name"),
                "Field": _get(topic, "field", "display_name"),
                "Domain": _get(topic, "domain", "display_name"),
                "SDGs": _names(w.get("sustainable_development_goals")),
                "Funders": _names(w.get("funders")),
                "Retracted": bool(w.get("is_retracted")),
                "Abstract": w.get("abstract"),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype("Int64")
        df["Duplicate DOI"] = df.duplicated("DOI", keep=False)
    return df


def authorships_table(found, ids):
    """One row per author × institution (or one row with no institution)."""
    rows = []
    for recs in found.values():
        for w in recs:
            if w["id"] not in ids:
                continue
            for a in w.get("authorships") or []:
                author = a.get("author") or {}
                base = {"OpenAlex ID": w["id"], "Author": author.get("display_name") or a.get("raw_author_name"),
                        "Author ID": author.get("id"), "ORCID": author.get("orcid"),
                        "Position": a.get("author_position"), "Corresponding": bool(a.get("is_corresponding"))}
                insts = a.get("institutions") or []
                if not insts:
                    countries = a.get("countries") or [None]
                    for c in countries:
                        rows.append({**base, "Institution": None, "Institution type": None, "ROR": None,
                                     "Country code": c})
                for inst in insts:
                    rows.append({**base, "Institution": inst.get("display_name"),
                                 "Institution type": inst.get("type"), "ROR": inst.get("ror"),
                                 "Country code": inst.get("country_code")})
    return pd.DataFrame(rows, columns=["OpenAlex ID", "Author", "Author ID", "ORCID", "Position", "Corresponding",
                                       "Institution", "Institution type", "ROR", "Country code"])


def list_table(found, ids, field, label, key="display_name"):
    """One row per output × item of a list field (SDGs, funders, ...)."""
    rows = [{"OpenAlex ID": w["id"], label: item.get(key)}
            for recs in found.values() for w in recs if w["id"] in ids
            for item in (w.get(field) or []) if isinstance(item, dict) and item.get(key)]
    return pd.DataFrame(rows, columns=["OpenAlex ID", label])


def raw_table(found, ids):
    """Every OpenAlex field, flattened (for the 'All OpenAlex fields' view)."""
    recs = [w for rs in found.values() for w in rs if w["id"] in ids]
    if not recs:
        return pd.DataFrame()
    return pd.json_normalize(recs, sep=".")
