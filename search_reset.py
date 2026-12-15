"""Reset button: clears the DOIs, the results, the filters and the shared link."""
import streamlit as st

from dashboard import TAB_KEY
from share_link import clear_link_params

RESULT_KEYS = ["search_dois", "doi_input", "dedupe", "f_years", "f_types", "f_oa", "topic_level", "all_view", "unpaywall_on"]


def _reset():
    for key in list(st.session_state.keys()):
        if key in RESULT_KEYS or key.startswith(("oa_", "cit_", "src_", "pub_", "au_", "tp_", "fu_",
                                                 "all_cols_")):
            del st.session_state[key]
    st.session_state["upload_nonce"] = st.session_state.get("upload_nonce", 0) + 1
    clear_link_params()
    st.session_state.pop(TAB_KEY, None)       # back to the first tab
    st.query_params.pop("tab", None)


def reset_button():
    st.button("Reset", icon=":material/restart_alt:", on_click=_reset,
              help="Clear the results and start a new search.")


def uploader_key(base):
    return f"{base}_{st.session_state.get('upload_nonce', 0)}"
