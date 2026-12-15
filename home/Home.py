import time

import pandas as pd
import streamlit as st

from dashboard import render_dashboard
from openalex_utils import budget_spent, clean_doi, fetch_works, outputs_table
from search_reset import clean_address_after_reset, reset_button, uploader_key
from share_link import load_shared_search, share_box
from sidebar_content import sidebar_content

st.set_page_config(layout="wide",
                   page_title="OpenAlex DOI Search Tool",
                   page_icon=":material/manage_search:",
                   initial_sidebar_state="auto")

MAX_DOIS = 700
DOI_COLUMNS = ["doi", "DOI", "dois", "DOIs", "Hyperlinked DOI"]

sidebar_content()

st.title("OpenAlex DOI Search Tool", anchor=False)

with st.expander("About this tool", expanded=False):
    st.markdown(f'''
This tool looks up a batch of DOIs in the [OpenAlex](https://openalex.org/) database and builds a report on them.
It's intended for tasks like checking the open access status of a set of outputs (e.g. for a REF submission,
a department's publication list or a funder report), or getting a quick overview of the journals, funders,
topics and author affiliations behind a group of papers.

**How it works:** paste in up to {MAX_DOIS} DOIs or upload a CSV, and the tool retrieves the full OpenAlex record
for each one. Once you search, the results replace the search form (press **Reset** to start a new search).
The results are arranged in tabs:

- **Open access**: OA status and licences, how they change over time, and an optional comparison with Unpaywall
- **Citations & impact**: citations, Field-Weighted Citation Impact (FWCI), top 1% and 10% cited outputs
- **Journals & publishers**: top sources and publishers, and article processing charges (APCs) where known
- **Authors & affiliations**: a world map of author countries, top institutions, international collaboration and an author list
- **Topics & SDGs**: research topics at four levels of detail and Sustainable Development Goals
- **Funders**: funders and grants linked to the outputs
- **All results**: every field, with your choice of columns, to view or download

Click a bar in any chart to list the outputs behind it. Use **Filter results** to narrow everything down by year,
type or open access status.

**Sharing:** every search gets a link that reopens the same search, re-run with the latest OpenAlex data.
The address bar also records the open tab, so copying it from there opens the link on that tab.
Searches are saved so that the link works; only the list of DOIs is stored.
''')

# Opened from a shared link: load its DOIs and go straight to the results
load_shared_search()


def search_form():
    """The DOI box or file upload and the Search button. Returns nothing: on Search, the DOIs
    are stored in session state and the page reruns to show the results instead of the form."""
    raw_dois = []
    mode = st.radio("Select an option", ["Insert DOIs", "Upload a file with DOIs"], key="input_mode", horizontal=True)
    if mode == "Insert DOIs":
        st.write(f'Please insert [DOIs](https://www.doi.org/) (commencing "10.") in separate rows. '
                 f'Maximum **{MAX_DOIS} DOIs** permitted.')
        text = st.text_area("Type or paste in one DOI per line in this box, then press Ctrl+Enter.",
                            key="doi_input", height=150,
                            help="DOIs can be with or without https://doi.org/, e.g. 10.1136/bmjgh-2023-013696",
                            placeholder="e.g.\n10.1136/bmjgh-2023-013696\n10.1097/jac.0b013e31822cbdfd")
        raw_dois = [line for line in (text or "").split("\n") if line.strip()]
    else:
        st.write(f'Please upload a .csv file of [DOIs](https://www.doi.org/) (commencing "10.") in separate rows. '
                 f'Maximum **{MAX_DOIS} DOIs** permitted.')
        st.caption("The column with the DOIs should be called one of: " + ", ".join(DOI_COLUMNS) + ".")
        upload = st.file_uploader("Choose a CSV file", type="csv", key=uploader_key("doi_file"))
        if upload is not None:
            try:
                df_upload = pd.read_csv(upload, engine="python")
            except Exception as e:
                st.error("There was a problem reading your CSV file. Check for stray commas or improperly quoted values.")
                st.exception(e)
                return
            column = next((c for c in DOI_COLUMNS if c in df_upload.columns), None)
            if column is None:
                st.error("No DOI column found. The column with the DOIs should be called one of: "
                         + ", ".join(DOI_COLUMNS) + ".")
                return
            raw_dois = df_upload[column].dropna().astype(str).tolist()

    if not raw_dois:
        st.info("Enter DOIs in the box or upload a file to start a search.", icon=":material/info:")
        return

    # Clean, de-duplicate and check the DOIs
    cleaned = [clean_doi(d) for d in raw_dois]
    not_dois = [raw for raw, c in zip(raw_dois, cleaned) if not c.startswith("10.")]
    dois = list(dict.fromkeys(c for c in cleaned if c.startswith("10.")))
    if not_dois:
        st.warning(f"{len(not_dois)} line{'s' if len(not_dois) != 1 else ''} didn't look like a DOI and "
                   f"{'were' if len(not_dois) != 1 else 'was'} skipped: "
                   + ", ".join(f"`{x.strip()[:60]}`" for x in not_dois[:10]) + ("…" if len(not_dois) > 10 else ""))
    if not dois:
        return
    if len(dois) > MAX_DOIS:
        st.error(f"You entered {len(dois):,} DOIs. Please enter {MAX_DOIS} or fewer.")
        return

    with st.expander(f"You entered **{len(dois):,}** unique DOI{'s' if len(dois) != 1 else ''}"):
        st.dataframe(pd.DataFrame({"DOI": dois}, index=range(1, len(dois) + 1)), width="content")

    if st.button("Search DOIs", icon=":material/search:", type="primary"):
        st.session_state["search_dois"] = dois
        st.rerun()          # redraw without the form


dois = st.session_state.get("search_dois")
if not dois:
    # A results tab left in the address would make the next search open on that tab
    st.query_params.pop("tab", None)
    clean_address_after_reset()
    search_form()
    st.stop()

# ── Results ─────────────────────────────────────────────────────────────────────
start = time.time()
with st.spinner(f"Searching {len(dois):,} DOIs in OpenAlex..."):
    found = fetch_works(tuple(dois))
    outputs = outputs_table(found, dois)
elapsed = time.time() - start

if outputs.empty:
    st.error("None of these DOIs were found in OpenAlex. Check the DOIs and try again.")
    reset_button()
    st.stop()

missing = [d for d in dois if d not in found]
col1, col2 = st.columns([3, 2])
with col1:
    st.success(f"**{len(dois) - len(missing):,} of {len(dois):,}** DOIs found in OpenAlex "
               f"({elapsed:.1f} seconds).", icon=":material/check_circle:")
    with st.expander(f"The {len(dois):,} DOI{'s' if len(dois) != 1 else ''} searched"
                     + (f" ({len(missing):,} not found in OpenAlex)" if missing else "")):
        searched = pd.DataFrame({"DOI": dois, "Found in OpenAlex": [d not in set(missing) for d in dois]})
        st.dataframe(searched, hide_index=True, width="stretch")
        st.download_button("Download as CSV", searched.to_csv(index=False).encode(),
                           "dois_searched.csv", "text/csv", icon=":material/download:")
    if budget_spent():
        st.caption(":material/schedule: OpenAlex's free daily allowance for this app is used up, so DOIs were "
                   "looked up one at a time and this search was slower than usual.")
    reset_button()
with col2:
    st.markdown("**Share these results**",
                help="Anyone with this link sees this search, re-run with the latest OpenAlex data. "
                     "To open it on a particular tab, copy the link from the address bar while that tab is open.")
    share_box(dois)

render_dashboard(outputs, found)
