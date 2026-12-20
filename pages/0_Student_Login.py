"""Quick sign-in page for students, teachers and admins."""

import streamlit as st

from database import init_db
from student_access import render_signin


STUDENT_PAGE = "pages/11_Student_Dashboard.py"
STAFF_PAGE = "pages/6_Teacher_Dashboard.py"


init_db()

_current_user = st.session_state.get("user")
if _current_user:
    target = STUDENT_PAGE if _current_user.get("role") == "student" else STAFF_PAGE
    st.switch_page(target)

st.title("Sign in")
render_signin("loginpage")
