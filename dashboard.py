"""The results dashboard: headline figures, filters and one tab per part of the report.

Laid out like the dashboard on the Intelligence Studies Bibliography home page:
headline figures, sideways bar charts with readable labels, and bars you can click to list
the outputs behind them. Only the open tab is drawn, and the open tab is kept in the
address bar (&tab=Funders), so a shared link can open straight on a tab.
"""
import datetime
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import plotly.express as px
import pycountry
import requests
import streamlit as st

from openalex_utils import MAILTO, _secret, authorships_table, list_table, raw_table

TABS = ["Open access", "Citations & impact", "Journals & publishers",
        "Authors & affiliations", "Topics & SDGs", "Funders", "All results"]
BAR = "#1f77b4"
OA_COLOURS = {"gold": "#e6b800", "diamond": "#7fb3d5", "green": "#2ca02c", "hybrid": "#1f77b4",
              "bronze": "#b87333", "closed": "#d62728", "unknown": "#9e9e9e"}
OA_ORDER = ["gold", "diamond", "hybrid", "green", "bronze", "closed", "unknown"]
LIST_COLUMNS = ["Title", "Year", "Source", "Type", "OA status", "Citations", "FWCI", "DOI link"]


# ── Small helpers ───────────────────────────────────────────────────────────────

def hbar(df, label, value, title, colour=BAR, top=20):
    """Sideways bar chart, largest at the top, so long names stay readable."""
    df = df.head(top).sort_values(value)
    fig = px.bar(df, x=value, y=label, orientation="h", title=title,
                 height=max(300, 28 * len(df) + 110))
    fig.update_layout(yaxis_title=None, xaxis_title=value, margin=dict(l=10, r=10, t=50, b=10))
    fig.update_traces(marker_color=colour)
    return fig


def counts(series, label, value="Outputs"):
    s = series.dropna()
    s = s[s.astype(str).str.strip() != ""]
    return s.value_counts().rename_axis(label).reset_index(name=value)


CLICK_HINT = "<br><span style='font-size:11px'>👆 Click to list these outputs</span>"


def _add_click_hint(fig):
    """Add 'Click to list these outputs' to the chart's hover popups."""
    for trace in fig.data:
        template = trace.hovertemplate
        if template and CLICK_HINT not in template:
            if "<extra>" in template:
                i = template.index("<extra>")
                trace.hovertemplate = template[:i] + CLICK_HINT + template[i:]
            else:
                trace.hovertemplate = template + CLICK_HINT
    return fig


def clickable(fig, key, axis="x"):
    """Draw a chart whose bars can be clicked; returns the clicked labels."""
    _add_click_hint(fig)
    event = st.plotly_chart(fig, width="stretch", on_select="rerun", selection_mode="points", key=key,
                            config={"displayModeBar": False})
    try:
        points = event["selection"]["points"]
    except (KeyError, TypeError):
        points = []
    return list(dict.fromkeys(p[axis] for p in points if p.get(axis) is not None))


def join(labels):
    labels = [str(l) for l in labels]
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


def output_list(items, heading):
    """The outputs behind a clicked bar."""
    items = items.drop_duplicates("OpenAlex ID").sort_values(["Year", "Citations"], ascending=False)
    with st.container(border=True):
        st.markdown(f"**{heading}** · {len(items):,} output{'' if len(items) == 1 else 's'}")
        st.dataframe(items[LIST_COLUMNS], hide_index=True, width="stretch",
                     height=min(420, 35 * len(items) + 38),
                     column_config={"Title": st.column_config.TextColumn(width="large"),
                                    "Year": st.column_config.NumberColumn(format="%d"),
                                    "FWCI": st.column_config.NumberColumn(format="%.2f"),
                                    "DOI link": st.column_config.LinkColumn("DOI", display_text="Open")})
        st.caption("Click another bar to change the list. Double-click the chart to clear it.")


def show_clicked(df, picked, column, heading=None):
    if picked:
        output_list(df[df[column].astype(str).isin([str(p) for p in picked])], heading or join(picked))


def download(df, name, label="Download as CSV", key=None):
    st.download_button(label, df.to_csv(index=False).encode("utf-8"), file_name=name,
                       mime="text/csv", icon=":material/download:", key=key)


def iso3(code):
    try:
        return pycountry.countries.get(alpha_2=code).alpha_3
    except Exception:
        return None


def country_name(code):
    if code == "XK":
        return "Kosovo"
    try:
        c = pycountry.countries.get(alpha_2=code)
        return getattr(c, "common_name", None) or c.name
    except Exception:
        return code


# ── Tabs ────────────────────────────────────────────────────────────────────────

def tab_open_access(df):
    n = len(df)
    oa = df["Open access"].eq("Open access")
    c = st.columns(4)
    c[0].metric("Open access", f"{oa.sum():,} ({oa.mean():.0%})", border=True)
    c[1].metric("Closed access", f"{(~oa).sum():,}", border=True)
    c[2].metric("Copy in a repository", f"{df['In repository'].mean():.0%}", border=True,
                help="Share of outputs with a full-text copy in a repository (green route), whatever their status.")
    c[3].metric("With a licence", f"{df['Licence'].notna().mean():.0%}", border=True)

    col1, col2 = st.columns(2)
    with col1:
        oa_counts = counts(df["OA status"], "OA status")
        fig = px.bar(oa_counts, x="Outputs", y="OA status", orientation="h", color="OA status",
                     color_discrete_map=OA_COLOURS, title="Outputs by open access status",
                     category_orders={"OA status": [s for s in OA_ORDER if s in set(oa_counts["OA status"])]})
        fig.update_layout(showlegend=False, yaxis_title=None, margin=dict(t=50, b=10))
        picked = clickable(fig, "oa_status", axis="y")
    with col2:
        lic = counts(df["Licence"].fillna("No licence"), "Licence")
        picked_lic = clickable(hbar(lic, "Licence", "Outputs", "Licences", top=15), "oa_lic", axis="y")
    show_clicked(df, picked, "OA status", f"OA status: {join(picked)}" if picked else None)
    show_clicked(df.assign(Licence=df["Licence"].fillna("No licence")), picked_lic, "Licence")

    with st.expander("Open access details for every output"):
        table = df[["Title", "Year", "Source", "OA status", "Licence", "OA URL", "DOI link"]]
        st.dataframe(table, hide_index=True, width="stretch",
                     column_config={"OA URL": st.column_config.LinkColumn("OA URL"),
                                    "DOI link": st.column_config.LinkColumn("DOI", display_text="Open"),
                                    "Year": st.column_config.NumberColumn(format="%d")})
        download(table, "open_access.csv", key="dl_oa")

    unpaywall_check(df)


@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def _unpaywall(dois):
    email = _secret("UNPAYWALL_EMAIL") or MAILTO

    def one(doi):
        try:
            r = requests.get(f"https://api.unpaywall.org/v2/{doi}", params={"email": email}, timeout=20)
            if r.status_code == 200:
                d = r.json()
                return doi, d.get("oa_status") or "unknown", d.get("publisher")
            return doi, "not found" if r.status_code == 404 else "error", None
        except requests.RequestException:
            return doi, "error", None

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, dois))
    return pd.DataFrame(rows, columns=["DOI", "OA status (Unpaywall)", "Publisher (Unpaywall)"])


@st.fragment
def unpaywall_check(df):
    st.markdown("##### Compare with Unpaywall")
    st.caption("Looks every DOI up on Unpaywall and compares its open access status with OpenAlex's.")
    key = "unpaywall_on"
    if not st.session_state.get(key):
        if st.button("Check on Unpaywall", icon=":material/compare_arrows:"):
            st.session_state[key] = True
            st.rerun(scope="fragment")
        return
    with st.spinner(f"Checking {df['DOI'].nunique():,} DOIs on Unpaywall..."):
        up = _unpaywall(tuple(sorted(df["DOI"].unique())))
    both = df[["DOI", "Title", "OA status"]].drop_duplicates("DOI").rename(
        columns={"OA status": "OA status (OpenAlex)"}).merge(up, on="DOI", how="left")
    checked = both[~both["OA status (Unpaywall)"].isin(["error", "not found"])]
    differ = checked[checked["OA status (OpenAlex)"] != checked["OA status (Unpaywall)"]]
    c = st.columns(3)
    c[0].metric("Found on Unpaywall", f"{len(checked):,} of {len(both):,}", border=True)
    c[1].metric("Same status", f"{len(checked) - len(differ):,}", border=True)
    c[2].metric("Different status", f"{len(differ):,}", border=True)
    only_diff = st.toggle("Show only DOIs where the two differ", value=bool(len(differ)))
    shown = differ if only_diff else both
    st.dataframe(shown, hide_index=True, width="stretch")
    download(shown, "unpaywall_comparison.csv", key="dl_unpaywall")


def tab_citations(df):
    cites = df["Citations"]
    fwci = pd.to_numeric(df["FWCI"], errors="coerce")
    c = st.columns(4)
    c[0].metric("Citations", f"{int(cites.sum()):,}", border=True)
    c[1].metric("Mean citations", f"{cites.mean():.1f}", border=True, help=f"Median: {cites.median():.0f}")
    c[2].metric("Mean FWCI", f"{fwci.mean():.2f}" if fwci.notna().any() else "N/A", border=True,
                help="Field-Weighted Citation Impact: 1.0 is the world average for similar outputs. "
                     f"Available for {fwci.notna().sum():,} of {len(df):,} outputs.")
    c[3].metric("Not yet cited", f"{(cites == 0).mean():.0%}", border=True)
    c = st.columns(4)
    c[0].metric("In top 1% cited", f"{df['Top 1% cited'].sum():,} ({df['Top 1% cited'].mean():.1%})", border=True)
    c[1].metric("In top 10% cited", f"{df['Top 10% cited'].sum():,} ({df['Top 10% cited'].mean():.1%})", border=True,
                help="Compared with outputs of the same type, field and year (OpenAlex's citation percentile).")
    c[2].metric("FWCI above 1", f"{(fwci > 1).sum():,}", border=True)
    c[3].metric("Median FWCI", f"{fwci.median():.2f}" if fwci.notna().any() else "N/A", border=True)

    def band(row):
        if row["Top 1% cited"]:
            return "Top 1%"
        if row["Top 10% cited"]:
            return "Top 10% (excluding top 1%)"
        p = row["Citation percentile"]
        if pd.isna(p):
            return "No percentile available"
        return "Top 50% (excluding top 10%)" if p >= 0.5 else "Bottom 50%"
    order = ["Top 1%", "Top 10% (excluding top 1%)", "Top 50% (excluding top 10%)", "Bottom 50%",
             "No percentile available"]
    banded = df.assign(Band=df.apply(band, axis=1))
    col1, col2 = st.columns(2)
    with col1:
        b = banded["Band"].value_counts().reindex(order).dropna().rename_axis("Band").reset_index(name="Outputs")
        fig = px.bar(b, x="Outputs", y="Band", orientation="h", title="Citation percentile bands",
                     category_orders={"Band": order})
        fig.update_traces(marker_color=BAR)
        fig.update_layout(yaxis_title=None, margin=dict(t=50, b=10))
        picked = clickable(fig, "cit_band", axis="y")
    with col2:
        by_year = df.dropna(subset=["Year"]).groupby("Year")["Citations"].sum().reset_index()
        fig = px.bar(by_year, x="Year", y="Citations", title="Citations received, by year of publication")
        fig.update_traces(marker_color=BAR)
        fig.update_layout(xaxis_type="category", margin=dict(t=50, b=10))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    show_clicked(banded, picked, "Band")

    st.markdown("##### Most cited outputs")
    top = df.sort_values("Citations", ascending=False).head(20)
    st.dataframe(top[LIST_COLUMNS + ["Citation percentile"]], hide_index=True, width="stretch",
                 column_config={"Title": st.column_config.TextColumn(width="large"),
                                "Year": st.column_config.NumberColumn(format="%d"),
                                "FWCI": st.column_config.NumberColumn(format="%.2f"),
                                "Citation percentile": st.column_config.ProgressColumn(
                                    min_value=0, max_value=1, format="percent"),
                                "DOI link": st.column_config.LinkColumn("DOI", display_text="Open")})


def tab_sources(df):
    apc_list = pd.to_numeric(df["APC list (USD)"], errors="coerce")
    apc_paid = pd.to_numeric(df["APC paid (USD)"], errors="coerce")
    c = st.columns(4)
    c[0].metric("Sources", f"{df.loc[df['Source'] != 'No source name', 'Source'].nunique():,}", border=True)
    c[1].metric("Publishers", f"{df.loc[df['Publisher'] != 'No publisher name', 'Publisher'].nunique():,}", border=True)
    c[2].metric("APC list prices (USD)", f"${apc_list.sum():,.0f}", border=True,
                help=f"Total of the journals' listed APCs, for the {apc_list.notna().sum():,} outputs that have one. "
                     "An estimate, not what was actually paid.")
    c[3].metric("APC paid (USD)", f"${apc_paid.sum():,.0f}" if apc_paid.notna().any() else "Not available",
                border=True, help=f"Known for {apc_paid.notna().sum():,} outputs (OpenAlex estimate).")
    col1, col2 = st.columns(2)
    with col1:
        src = counts(df["Source"], "Source")
        picked_src = clickable(hbar(src, "Source", "Outputs", "Top 20 sources"), "src_top", axis="y")
    with col2:
        pub = counts(df["Publisher"], "Publisher")
        picked_pub = clickable(hbar(pub, "Publisher", "Outputs", "Top 20 publishers"), "pub_top", axis="y")
    show_clicked(df, picked_src, "Source")
    show_clicked(df, picked_pub, "Publisher")
    with st.expander("All sources and publishers"):
        c1, c2 = st.columns(2)
        with c1:
            st.dataframe(src, hide_index=True, width="stretch")
            download(src, "sources.csv", key="dl_src")
        with c2:
            st.dataframe(pub, hide_index=True, width="stretch")
            download(pub, "publishers.csv", key="dl_pub")


def tab_authors(df, found):
    ids = set(df["OpenAlex ID"])
    au = authorships_table(found, ids)
    if au.empty:
        st.info("No author information for these outputs.")
        return
    au["Country"] = au["Country code"].map(country_name)
    intl = pd.to_numeric(df["Countries"], errors="coerce")
    c = st.columns(5)
    c[0].metric("Authors", f"{au['Author ID'].nunique():,}", border=True)
    c[1].metric("Institutions", f"{au['Institution'].nunique():,}", border=True)
    c[2].metric("Countries", f"{au['Country code'].nunique():,}", border=True)
    c[3].metric("Authors per output", f"{df['Authors'].mean():.1f}", border=True, help=f"Median: {df['Authors'].median():.0f}")
    c[4].metric("International", f"{(intl >= 2).mean():.0%}", border=True,
                help="International collaboration: share of outputs with authors affiliated in two or more countries.")

    # Map: number of outputs with at least one author affiliated in each country
    per_country = (au.dropna(subset=["Country code"]).drop_duplicates(["OpenAlex ID", "Country code"])
                   ["Country code"].value_counts().rename_axis("Country code").reset_index(name="Outputs"))
    per_country["Country"] = per_country["Country code"].map(country_name)
    per_country["ISO3"] = per_country["Country code"].map(iso3)
    st.markdown("##### Where the authors are based")
    col1, col2 = st.columns([5, 2])
    with col1:
        on_map = per_country.dropna(subset=["ISO3"])
        fig = px.choropleth(on_map, locations="ISO3", color="Outputs", custom_data=["Country"],
                            color_continuous_scale=["#c6dbef", "#6baed6", "#2171b5", "#08306b"],
                            projection="natural earth")
        fig.update_traces(hovertemplate="<b>%{customdata[0]}</b><br>%{z} outputs" + CLICK_HINT + "<extra></extra>",
                          marker_line_color="white", marker_line_width=0.5)
        fig.update_geos(showframe=False, showcoastlines=False, showcountries=True, countrycolor="white",
                        showland=True, landcolor="#e5e5e5", showocean=False, showlakes=False,
                        bgcolor="rgba(0,0,0,0)", projection_rotation=dict(lon=10),
                        lataxis_range=[-57, 84], lonaxis_range=[-170, 190])
        fig.update_layout(height=430, margin=dict(l=0, r=0, t=0, b=0), dragmode=False,
                          coloraxis_colorbar=dict(title="Outputs", thickness=12, len=0.6))
        event = st.plotly_chart(fig, width="stretch", key="au_map", on_select="rerun",
                                selection_mode="points", config={"displayModeBar": False})
        st.caption(":material/touch_app: Click a country to list its outputs. Countries are counted once per output.")
    with col2:
        st.dataframe(per_country[["Country", "Outputs"]], hide_index=True, width="stretch",
                     height=min(430, 35 * len(per_country) + 38))
    try:
        points = event["selection"]["points"]
    except (KeyError, TypeError):
        points = []
    if points and points[0].get("customdata"):
        name = points[0]["customdata"][0]
        code = per_country.loc[per_country["Country"] == name, "Country code"].iloc[0]
        output_list(df[df["OpenAlex ID"].isin(au.loc[au["Country code"] == code, "OpenAlex ID"])],
                    f"Outputs with authors in {name}")

    col1, col2 = st.columns(2)
    with col1:
        inst = (au.dropna(subset=["Institution"]).drop_duplicates(["OpenAlex ID", "Institution"])
                ["Institution"].value_counts().rename_axis("Institution").reset_index(name="Outputs"))
        picked_inst = clickable(hbar(inst, "Institution", "Outputs", "Top 20 institutions"), "au_inst", axis="y")
    with col2:
        itype = (au.dropna(subset=["Institution type"]).drop_duplicates(["OpenAlex ID", "Institution type"])
                 ["Institution type"].value_counts().rename_axis("Institution type").reset_index(name="Outputs"))
        picked_type = clickable(hbar(itype, "Institution type", "Outputs", "Outputs by institution type"),
                                "au_itype", axis="y")
    if picked_inst:
        output_list(df[df["OpenAlex ID"].isin(au.loc[au["Institution"].isin(picked_inst), "OpenAlex ID"])],
                    join(picked_inst))
    if picked_type:
        output_list(df[df["OpenAlex ID"].isin(au.loc[au["Institution type"].isin(picked_type), "OpenAlex ID"])],
                    f"Institution type: {join(picked_type)}")

    st.markdown("##### Authors")
    authors = (au.drop_duplicates(["OpenAlex ID", "Author ID"])
               .groupby(["Author ID", "Author"], dropna=False)
               .agg(Outputs=("OpenAlex ID", "nunique"), ORCID=("ORCID", "first"),
                    Corresponding=("Corresponding", "sum"))
               .reset_index().sort_values("Outputs", ascending=False))
    inst_of = (au.dropna(subset=["Institution"]).groupby("Author ID")["Institution"]
               .agg(lambda s: "; ".join(s.value_counts().index[:3])))
    authors["Institutions"] = authors["Author ID"].map(inst_of)
    authors = authors[["Author", "Outputs", "Corresponding", "Institutions", "ORCID", "Author ID"]]
    st.dataframe(authors, hide_index=True, width="stretch", height=400,
                 column_config={"ORCID": st.column_config.LinkColumn("ORCID"),
                                "Author ID": st.column_config.LinkColumn("OpenAlex", display_text="Profile"),
                                "Corresponding": st.column_config.NumberColumn(
                                    "Corresponding", help="Outputs where they're a corresponding author")})
    c1, c2 = st.columns(2)
    with c1:
        download(authors, "authors.csv", "Download authors (CSV)", key="dl_authors")
    with c2:
        download(au, "authorships.csv", "Download every author × institution row (CSV)", key="dl_authorships")


def tab_topics(df, found):
    level = st.segmented_control("Topic level", ["Domain", "Field", "Subfield", "Primary topic"],
                                 default="Field", key="topic_level", required=True)
    col1, col2 = st.columns(2)
    with col1:
        t = counts(df[level], level)
        st.caption(f"{t[level].nunique():,} {level.lower()}s · based on each output's primary topic")
        picked = clickable(hbar(t, level, "Outputs", f"Outputs by {level.lower()} (top 20)"), f"tp_{level}", axis="y")
    with col2:
        sdg = list_table(found, set(df["OpenAlex ID"]), "sustainable_development_goals", "SDG")
        if sdg.empty:
            st.info("None of these outputs are linked to a Sustainable Development Goal.")
            picked_sdg = []
        else:
            s = counts(sdg.drop_duplicates()["SDG"], "SDG")
            st.caption(f"{sdg['OpenAlex ID'].nunique():,} of {len(df):,} outputs are linked to at least one SDG")
            picked_sdg = clickable(hbar(s, "SDG", "Outputs", "Sustainable Development Goals"), "tp_sdg", axis="y")
    show_clicked(df, picked, level)
    if picked_sdg:
        output_list(df[df["OpenAlex ID"].isin(sdg.loc[sdg["SDG"].isin(picked_sdg), "OpenAlex ID"])], join(picked_sdg))


def tab_funders(df, found):
    ids = set(df["OpenAlex ID"])
    fu = list_table(found, ids, "funders", "Funder").drop_duplicates()
    aw = list_table(found, ids, "awards", "Funder", key="funder_display_name")
    if fu.empty and aw.empty:
        st.info("OpenAlex has no funding information for these outputs.")
        return
    fu = pd.concat([fu, aw]).drop_duplicates()
    c = st.columns(3)
    c[0].metric("Outputs with funding information", f"{fu['OpenAlex ID'].nunique():,} of {len(df):,}", border=True)
    c[1].metric("Funders", f"{fu['Funder'].nunique():,}", border=True)
    awards = [(w["id"], a.get("funder_display_name"), a.get("funder_award_id"), a.get("display_name"))
              for recs in found.values() for w in recs if w["id"] in ids for a in (w.get("awards") or [])]
    c[2].metric("Grants / awards listed", f"{len(awards):,}", border=True)
    f = counts(fu["Funder"], "Funder")
    picked = clickable(hbar(f, "Funder", "Outputs", "Top 20 funders"), "fu_top", axis="y")
    if picked:
        output_list(df[df["OpenAlex ID"].isin(fu.loc[fu["Funder"].isin(picked), "OpenAlex ID"])], join(picked))
    with st.expander("All funders and grants"):
        c1, c2 = st.columns(2)
        with c1:
            st.dataframe(f, hide_index=True, width="stretch")
            download(f, "funders.csv", key="dl_funders")
        with c2:
            if awards:
                aw_df = pd.DataFrame(awards, columns=["OpenAlex ID", "Funder", "Award ID", "Award"])
                aw_df = aw_df.merge(df[["OpenAlex ID", "Title", "DOI"]], on="OpenAlex ID", how="left")
                st.dataframe(aw_df[["Funder", "Award ID", "Award", "Title", "DOI"]], hide_index=True, width="stretch")
                download(aw_df, "grants.csv", key="dl_grants")


def _display_friendly(df):
    df = df.copy()
    for col in df.columns:
        if df[col].map(lambda x: isinstance(x, (list, dict))).any():
            df[col] = df[col].map(lambda v: "; ".join(str(i.get("display_name", i)) if isinstance(i, dict) else str(i)
                                                      for i in v) if isinstance(v, list)
                                  else (str(v.get("display_name", v)) if isinstance(v, dict) else v))
    return df


def tab_all(df, found):
    view = st.segmented_control("View", ["Main fields", "All OpenAlex fields"], default="Main fields",
                                key="all_view", required=True)
    if view == "Main fields":
        table = df.drop(columns=["Duplicate DOI"], errors="ignore")
    else:
        table = _display_friendly(raw_table(found, set(df["OpenAlex ID"])))
    default = list(table.columns) if view == "Main fields" else [
        c for c in ["doi", "display_name", "publication_year", "type", "primary_location.source.display_name",
                    "open_access.oa_status", "cited_by_count", "fwci"] if c in table.columns]
    cols = st.multiselect("Columns", list(table.columns), default=default, key=f"all_cols_{view}")
    shown = table[cols] if cols else table
    st.dataframe(shown, hide_index=True, width="stretch",
                 column_config={"DOI link": st.column_config.LinkColumn("DOI link"),
                                "OA URL": st.column_config.LinkColumn("OA URL"),
                                "OpenAlex ID": st.column_config.LinkColumn("OpenAlex ID"),
                                "Year": st.column_config.NumberColumn(format="%d")})
    download(shown, "openalex_results.csv", f"Download these {len(shown.columns)} columns (CSV)", key="dl_all")


# ── The dashboard ───────────────────────────────────────────────────────────────

TAB_KEY = "results_tab"


def _sync_tab_to_address():
    """Called when the user switches tab: record it in the address (the first tab isn't shown)."""
    tab = st.session_state.get(TAB_KEY)
    if tab and tab != TABS[0]:
        st.query_params["tab"] = tab
    else:
        st.query_params.pop("tab", None)


@st.fragment
def render_dashboard(outputs, found):
    """outputs: one row per OpenAlex record (from outputs_table); found: the raw records."""
    df = outputs
    dupes = df[df["Duplicate DOI"]]
    if len(dupes):
        n = dupes["DOI"].nunique()
        dedupe = st.toggle(f"Count each DOI once ({n} DOI{'s' if n != 1 else ''} matched more than one "
                           f"OpenAlex record)", value=True, key="dedupe",
                           help="Keeps the most cited record for each DOI. Turn off to include every record.")
        with st.expander("DOIs with more than one OpenAlex record"):
            st.dataframe(dupes[["DOI", "Title", "Type", "Source", "Citations", "OpenAlex ID"]], hide_index=True,
                         width="stretch", column_config={"OpenAlex ID": st.column_config.LinkColumn("OpenAlex ID")})
        if dedupe:
            df = (df.assign(_order=range(len(df))).sort_values("Citations", ascending=False)
                  .drop_duplicates("DOI").sort_values("_order").drop(columns="_order"))

    # ── Filters ──
    with st.expander("Filter results", icon=":material/filter_list:"):
        c1, c2, c3 = st.columns(3)
        years = df["Year"].dropna().astype(int)
        year_range = None
        if years.nunique() > 1:
            with c1:
                year_range = st.slider("Publication year", int(years.min()), int(years.max()),
                                       (int(years.min()), int(years.max())), key="f_years")
        with c2:
            types = st.multiselect("Type", sorted(df["Type"].unique()), key="f_types", placeholder="All types")
        with c3:
            statuses = st.multiselect("OA status", [s for s in OA_ORDER if s in set(df["OA status"])],
                                      key="f_oa", placeholder="All statuses")
    full = len(df)
    if year_range and year_range != (int(years.min()), int(years.max())):
        df = df[df["Year"].between(*year_range)]
    if types:
        df = df[df["Type"].isin(types)]
    if statuses:
        df = df[df["OA status"].isin(statuses)]
    if len(df) < full:
        st.caption(f":material/filter_list: Showing **{len(df):,} of {full:,}** outputs that match the filters.")
    if df.empty:
        st.warning("No outputs match these filters.")
        return

    retracted = df[df["Retracted"]]
    if len(retracted):
        st.warning(f"{len(retracted)} output{'s are' if len(retracted) != 1 else ' is'} marked as retracted in "
                   f"OpenAlex: " + "; ".join(retracted["Title"].head(5)) + ("…" if len(retracted) > 5 else ""),
                   icon=":material/report:")

    # ── Headline figures ──
    fwci = pd.to_numeric(df["FWCI"], errors="coerce")
    m = st.columns(6)
    m[0].metric("Outputs", f"{len(df):,}")
    m[1].metric("Open access", f"{df['Open access'].eq('Open access').mean():.0%}")
    m[2].metric("Citations", f"{int(df['Citations'].sum()):,}")
    m[3].metric("Mean FWCI", f"{fwci.mean():.2f}" if fwci.notna().any() else "N/A",
                help="Field-Weighted Citation Impact: 1.0 is the world average for similar outputs.")
    m[4].metric("Top 10% cited", f"{df['Top 10% cited'].mean():.0%}")
    shown_years = df["Year"].dropna().astype(int)
    if len(shown_years):
        lo, hi = int(shown_years.min()), int(shown_years.max())
        span = str(lo) if lo == hi else (f"{lo}–{str(hi)[2:]}" if lo // 100 == hi // 100 else f"{lo}–{hi}")
    m[5].metric("Published", span if len(shown_years) else "–", help="Range of publication years")
    download(df.drop(columns=["Duplicate DOI"], errors="ignore"), "openalex_results.csv",
             "Download results (CSV)", key="dl_main")

    # While a tab loads, its area is briefly empty. Without a minimum height the page would
    # shrink for a moment and the browser would scroll up, away from the tabs.
    st.html("<style>[data-testid='stTabs'] [role='tabpanel'] { min-height: 100vh; }</style>")
    # Tell people the charts can be clicked: a notice above the tabs, and a toast once per session
    st.info("**The charts are interactive.** Click a bar, or a country on the map, to list the outputs "
            "behind it. Click another bar to change the list, or double-click the chart to clear it.",
            icon=":material/touch_app:")
    if not st.session_state.get("_click_tip_shown"):
        st.session_state["_click_tip_shown"] = True
        st.toast("Tip: click a bar in any chart, or a country on the map, to see the outputs behind it.",
                 icon=":material/touch_app:", duration="long")
    # The open tab is kept in the address (&tab=Funders) so a copied link opens on it. This is
    # synced by hand rather than with bind="query-params", so that Reset can clear it.
    linked = st.query_params.get("tab")
    if linked is not None and linked not in TABS:      # e.g. an old link to the removed Overview tab
        st.query_params.pop("tab", None)
        linked = None
    tabs = st.tabs(TABS, key=TAB_KEY, default=linked, on_change=_sync_tab_to_address)
    renderers = {
        "Open access": lambda: tab_open_access(df),
        "Citations & impact": lambda: tab_citations(df),
        "Journals & publishers": lambda: tab_sources(df),
        "Authors & affiliations": lambda: tab_authors(df, found),
        "Topics & SDGs": lambda: tab_topics(df, found),
        "Funders": lambda: tab_funders(df, found),
        "All results": lambda: tab_all(df, found),
    }
    for name, tab in zip(TABS, tabs):
        with tab:
            if tab.open:        # only the open tab is built
                renderers[name]()
    st.caption(f"Data from [OpenAlex](https://openalex.org), retrieved {datetime.date.today():%-d %B %Y}.")
