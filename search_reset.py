"""Reset button: clears the DOIs, the results, the filters and the shared link."""
import streamlit as st

from share_link import clear_link_params

RESULT_KEYS = ["dedupe", "f_years", "f_types", "f_oa", "topic_level", "all_view", "unpaywall_on", "tab"]


def _reset(text_key):
    st.session_state[text_key] = ""
    for key in list(st.session_state.keys()):
        if key in RESULT_KEYS or key.startswith(("ov_", "oa_", "cit_", "src_", "pub_", "au_", "tp_", "fu_",
                                                 "all_cols_")):
            del st.session_state[key]
    st.session_state["status_expanded"] = False
    st.session_state["upload_nonce"] = st.session_state.get("upload_nonce", 0) + 1
    clear_link_params()
    if "tab" in st.query_params:
        del st.query_params["tab"]


def reset_button(text_key):
    st.button("Reset", icon=":material/restart_alt:", on_click=_reset, args=(text_key,),
              help="Clear the DOIs and the results, and start a new search.")


def uploader_key(base):
    return f"{base}_{st.session_state.get('upload_nonce', 0)}"
