"""Styling CSS global aplikasi — mendelegasikan ke design system di `utils/ui_theme.py`."""

from __future__ import annotations

import streamlit as st

from utils.ui_theme import GLOBAL_CSS

__all__ = ["GLOBAL_CSS", "inject_global_styles"]


def inject_global_styles() -> None:
    """Menyuntikkan stylesheet global untuk konsistensi tampilan seluruh workspace."""
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)
