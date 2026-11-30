"""Styling CSS global untuk antarmuka Streamlit yang bersih, kontras tinggi, dan profesional."""

from __future__ import annotations

import streamlit as st

GLOBAL_CSS = """
<style>
/* Tipografi & ruang bernapas yang bersih */
.block-container {
    padding-top: 1.5rem;
    padding-bottom: 2.5rem;
    max-width: 1280px;
}

/* Header halaman */
.pfa-page-header {
    margin-bottom: 1.25rem;
    padding-bottom: 0.75rem;
    border-bottom: 1px solid #E2E8F0;
}
.pfa-page-title {
    font-size: 1.7rem;
    font-weight: 700;
    color: #0F172A;
    margin: 0;
    line-height: 1.25;
}
.pfa-page-subtitle {
    font-size: 0.92rem;
    color: #475569;
    margin-top: 0.3rem;
    margin-bottom: 0;
}

/* Kartu metrik */
.pfa-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 1rem 1.1rem;
    margin-bottom: 0.75rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    height: 100%;
}
.pfa-card-label {
    font-size: 0.78rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: #475569;
    margin-bottom: 0.35rem;
}
.pfa-card-value {
    font-size: 1.45rem;
    font-weight: 700;
    color: #0F172A;
    font-variant-numeric: tabular-nums;
    margin-bottom: 0.35rem;
    line-height: 1.2;
}
.pfa-card-subtitle {
    font-size: 0.82rem;
    color: #64748B;
    margin-top: 0.25rem;
    line-height: 1.35;
}

/* Badge status (selalu membawa ikon + teks + warna, bukan hanya warna) */
.pfa-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.2rem 0.6rem;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
    line-height: 1.2;
    border: 1px solid transparent;
}
.pfa-badge-green {
    background-color: #ECFDF5;
    color: #065F46;
    border-color: #A7F3D0;
}
.pfa-badge-yellow {
    background-color: #FFFBEB;
    color: #92400E;
    border-color: #FDE68A;
}
.pfa-badge-red {
    background-color: #FEF2F2;
    color: #991B1B;
    border-color: #FECACA;
}
.pfa-badge-neutral {
    background-color: #F1F5F9;
    color: #334155;
    border-color: #CBD5E1;
}

/* Guardrail box */
.pfa-guardrail {
    background-color: #FFFBEB;
    border: 1px solid #F59E0B;
    border-left: 4px solid #D97706;
    border-radius: 8px;
    padding: 0.85rem 1rem;
    color: #78350F;
    font-size: 0.9rem;
    margin: 0.75rem 0 1rem 0;
}

/* Empty state box */
.pfa-empty-state {
    background-color: #FFFFFF;
    border: 1px dashed #CBD5E1;
    border-radius: 12px;
    padding: 2rem 1.5rem;
    text-align: center;
    margin: 1rem 0;
}
.pfa-empty-title {
    font-size: 1.05rem;
    font-weight: 700;
    color: #0F172A;
    margin-bottom: 0.35rem;
}
.pfa-empty-desc {
    font-size: 0.9rem;
    color: #475569;
    margin: 0;
}

/* Banner mode dummy di sidebar */
.pfa-env-pill {
    background-color: #ECFEFF;
    border: 1px solid #A5F3FC;
    color: #155E75;
    border-radius: 8px;
    padding: 0.5rem 0.7rem;
    font-size: 0.78rem;
    font-weight: 600;
    margin-bottom: 0.75rem;
}
</style>
"""


def inject_global_styles() -> None:
    """Menyuntikkan stylesheet global untuk konsistensi tampilan seluruh halaman."""
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)
