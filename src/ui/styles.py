"""Zentrale Desktop- & Mobile-CSS-Styles (inkl. Streamlit-Topbar-Freiraum & Wizard-Stepper)."""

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
    .ytbot-stepper {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin: 0.35rem 0 1.15rem 0;
    }
    .ytbot-step,
    .ytbot-step-active,
    .ytbot-step-done {
        flex: 1 1 140px;
        text-align: center;
        padding: 8px 10px;
        border-radius: 8px;
        font-size: 0.86rem;
        font-weight: 600;
        border: 1px solid rgba(255, 255, 255, 0.12);
        background: rgba(255, 255, 255, 0.03);
        color: #9CA3AF;
    }
    .ytbot-step-active {
        border-color: #FF0033;
        background: rgba(255, 0, 51, 0.16);
        color: #FFFFFF;
    }
    .ytbot-step-done {
        border-color: rgba(46, 160, 67, 0.5);
        background: rgba(46, 160, 67, 0.12);
        color: #8DDB90;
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
        .ytbot-step,
        .ytbot-step-active,
        .ytbot-step-done {
            flex: 1 1 45%;
            font-size: 0.8rem;
            padding: 7px 6px;
        }
    }
</style>
"""


def inject_global_styles() -> None:
    st.markdown(_APP_CSS, unsafe_allow_html=True)
