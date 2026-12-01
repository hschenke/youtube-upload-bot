"""Zentrale Desktop- & Mobile-CSS-Styles (inkl. Streamlit-Topbar-Freiraum & Thumbnails)."""

from __future__ import annotations

import streamlit as st

_APP_CSS = """
<style>
    .block-container {
        max-width: 1080px;
        padding-top: 4.25rem !important;
        padding-bottom: 3rem;
        padding-left: 1.5rem;
        padding-right: 1.5rem;
    }
    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 10px 14px;
    }
    .ytbot-thumb-placeholder {
        aspect-ratio: 16 / 10;
        min-height: 76px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.6rem;
        border-radius: 8px;
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.1);
    }
    .ytbot-next-badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        background: rgba(255, 0, 51, 0.18);
        border: 1px solid rgba(255, 0, 51, 0.55);
        color: #FF8FA3;
        margin-bottom: 4px;
    }
    @media (max-width: 768px) {
        .block-container {
            padding-top: 3.75rem !important;
            padding-left: 0.85rem;
            padding-right: 0.85rem;
        }
        button,
        a[data-testid="stBaseButton-primary"],
        a[data-testid="stBaseButton-secondary"] {
            min-height: 44px;
        }
    }
</style>
"""


def inject_global_styles() -> None:
    st.markdown(_APP_CSS, unsafe_allow_html=True)
