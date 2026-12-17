"""The process-wide controller survives Streamlit script and fragment reruns."""
import streamlit as st

from sentifox.services.task_controller import TaskController


@st.cache_resource(show_spinner=False)
def get_controller() -> TaskController:
    return TaskController()
