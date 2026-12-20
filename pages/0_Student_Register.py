"""Student self-registration with consent and face photos."""

import streamlit as st

from database import init_db
from student_access import render_registration


init_db()

_current_user = st.session_state.get("user")
if _current_user and _current_user.get("role") == "student":
    st.switch_page("pages/11_Student_Dashboard.py")

st.title("Student self-registration")
render_registration("registerpage")
