"""Zentrale UI-Styles ohne unsicheres Roh-HTML aus Nutzereingaben."""

from __future__ import annotations

import streamlit as st

_APP_CSS = """
<style>
    .block-container {
        max-width: 1120px;
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
    }
    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 10px 14px;
    }
    a.ytbot-link-primary,
    a.ytbot-link-secondary {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 100%;
        height: 38px;
        padding: 0 14px;
        border-radius: 8px;
        font-size: 0.9rem;
        font-weight: 600;
        text-decoration: none;
        box-sizing: border-box;
        transition: opacity 0.15s ease, border-color 0.15s ease;
    }
    a.ytbot-link-primary {
        background: #FF0033;
        color: #FFFFFF !important;
        border: 1px solid #FF0033;
    }
    a.ytbot-link-primary:hover {
        opacity: 0.9;
    }
    a.ytbot-link-secondary {
        background: rgba(255, 255, 255, 0.04);
        color: #F0F6FC !important;
        border: 1px solid rgba(255, 255, 255, 0.22);
    }
    a.ytbot-link-secondary:hover {
        border-color: rgba(255, 255, 255, 0.45);
    }
</style>
"""


def inject_global_styles() -> None:
    st.markdown(_APP_CSS, unsafe_allow_html=True)
