import streamlit as st

home = st.Page("home/Home.py", title="Home", default=True)

pg = st.navigation({"Home": [home]})
pg.run()
