"""Styling CSS global aplikasi yang mendelegasikan ke `utils/ui_theme.py`."""

from __future__ import annotations

import streamlit as st

from utils.ui_theme import GLOBAL_CSS

__all__ = ["GLOBAL_CSS", "inject_global_styles"]


def inject_global_styles() -> None:
    """Memasang CSS global lewat sidebar agar kontainer utama tiap halaman tetap bersih."""
    with st.sidebar:
        st.markdown(GLOBAL_CSS, unsafe_allow_html=True)
