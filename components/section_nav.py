"""Navigasi sub-bagian berbasis session_state pengganti st.tabs.

Menyimpan pilihan tab aktif di `st.session_state` sehingga halaman tidak
pernah mental balik ke tab pertama saat tombol, form, edit, atau hapus diklik.
"""

from __future__ import annotations

from collections.abc import Sequence

import streamlit as st


def set_section_nav(state_key: str, value: str) -> None:
    """Mengubah bagian aktif secara langsung di session_state."""
    st.session_state[state_key] = value


def _on_select_section(state_key: str, option: str) -> None:
    st.session_state[state_key] = option


def render_section_nav(
    options: Sequence[str],
    *,
    state_key: str,
    default: str | None = None,
) -> str:
    """Merender deretan tombol tab yang tersimpan rapi di session_state."""
    if not options:
        raise ValueError("options tidak boleh kosong.")

    option_list = list(options)
    fallback = default if default in option_list else option_list[0]
    current = st.session_state.get(state_key)
    if current not in option_list:
        current = fallback
        st.session_state[state_key] = current

    cols = st.columns(len(option_list), gap="small")
    for idx, (col, opt) in enumerate(zip(cols, option_list)):
        is_active = opt == current
        with col:
            st.button(
                opt,
                key=f"{state_key}_btn_{idx}",
                type="primary" if is_active else "secondary",
                width="stretch",
                on_click=_on_select_section,
                args=(state_key, opt),
            )
    st.markdown('<div class="pfa-nav-divider"></div>', unsafe_allow_html=True)
    return str(st.session_state[state_key])
