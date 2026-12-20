"""One place for students to sign in or register themselves."""

import streamlit as st

from database import init_db
from student_access import render_registration, render_signin


STUDENT_PAGE = "pages/11_Student_Dashboard.py"
STAFF_PAGE = "pages/6_Teacher_Dashboard.py"


init_db()

_current_user = st.session_state.get("user")
if _current_user:
    target = STUDENT_PAGE if _current_user.get("role") == "student" else STAFF_PAGE
    st.switch_page(target)

st.title("Student access")
st.caption("Sign in to your account, or register yourself as a new student.")

signin_tab, register_tab = st.tabs(["Sign in", "Register"])

with signin_tab:
    render_signin("access_signin", show_register_link=False)

with register_tab:
    render_registration("access_register", show_signin_link=False)
