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
    st.session_state["_just_reset"] = True    # the next run also cleans the address in the browser


# On Streamlit Community Cloud the app runs in a frame inside the streamlit.app page, and that
# outer page can keep showing the old address after the app has cleared it. This fixed script
# (no user input goes into it) removes the search parameters from both addresses.
_CLEAN_ADDRESS = """<script>
(function () {
  function clean(w) {
    try {
      var u = new URL(w.location.href);
      ["id", "q", "tab"].forEach(function (k) { u.searchParams.delete(k); });
      if (u.href !== w.location.href) w.history.replaceState(w.history.state, "", u.pathname + u.search + u.hash);
    } catch (e) { /* the outer page may not be reachable: nothing to do */ }
  }
  clean(window);
  if (window.parent !== window) clean(window.parent);
  if (window.top !== window && window.top !== window.parent) clean(window.top);
})();
</script>"""


def clean_address_after_reset():
    """Call on the search form page: after a Reset, make sure the browser's address is clean."""
    if st.session_state.pop("_just_reset", False):
        st.html(_CLEAN_ADDRESS, unsafe_allow_javascript=True)


def reset_button():
    st.button("Reset", icon=":material/restart_alt:", on_click=_reset,
              help="Clear the results and start a new search.")


def uploader_key(base):
    return f"{base}_{st.session_state.get('upload_nonce', 0)}"
