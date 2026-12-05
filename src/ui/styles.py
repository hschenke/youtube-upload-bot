"""Zentrale Desktop- & Mobile-CSS-Styles (inkl. Topbar-Freiraum, Account-Bar & Thumbnails)."""

from __future__ import annotations

import streamlit as st

_APP_CSS = """
<style>
    section[data-testid="stSidebar"],
    div[data-testid="stSidebarCollapsedControl"] {
        display: none !important;
    }
    .block-container {
        max-width: 1080px;
        padding-top: 4.25rem !important;
        padding-bottom: 3rem;
        padding-left: 1.5rem;
        padding-right: 1.5rem;
    }
    div[data-testid="stVerticalBlockBorderWrapper"] {
        border-radius: 14px;
    }
    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 10px 14px;
    }
    div[data-testid="stImage"] img {
        max-height: 170px;
        object-fit: cover;
        border-radius: 8px;
    }
    .ytbot-brand {
        font-size: 1.25rem;
        font-weight: 700;
        letter-spacing: -0.01em;
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex-wrap: wrap;
    }
    .ytbot-ver {
        font-size: 0.72rem;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.14);
        color: #CBD5E1;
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
    .ytbot-pos-badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        background: rgba(148, 163, 184, 0.14);
        border: 1px solid rgba(148, 163, 184, 0.35);
        color: #CBD5E1;
        margin-bottom: 4px;
    }
    .ytbot-cross-badge {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 8px;
        font-size: 0.82rem;
        font-weight: 600;
        background: rgba(56, 189, 248, 0.12);
        border: 1px solid rgba(56, 189, 248, 0.35);
        color: #BAE6FD;
        margin: 0.25rem 0 0.5rem 0;
    }
    .ytbot-hist-thumb {
        width: 52px;
        height: 52px;
        object-fit: cover;
        border-radius: 6px;
        display: block;
    }
    .ytbot-hist-thumb-empty {
        width: 52px;
        height: 52px;
        border-radius: 6px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.15rem;
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.1);
    }
    .ytbot-hist-title {
        font-weight: 600;
        font-size: 0.94rem;
        line-height: 1.25;
        margin-bottom: 2px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .ytbot-hist-meta {
        font-size: 0.79rem;
        color: #94A3B8;
        line-height: 1.25;
    }
    .ytbot-hist-divider {
        border: none;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        margin: 4px 0;
    }
    #ytbot-busy-overlay {
        position: fixed;
        inset: 0;
        z-index: 999999;
        background: rgba(15, 23, 42, 0.55);
        backdrop-filter: blur(2px);
        display: flex;
        align-items: center;
        justify-content: center;
        pointer-events: all;
        opacity: 1;
        transition: opacity 150ms ease;
    }
    #ytbot-busy-overlay.ytbot-busy-hiding {
        opacity: 0;
        pointer-events: none;
    }
    .ytbot-busy-card {
        display: inline-flex;
        align-items: center;
        gap: 0.75rem;
        padding: 0.85rem 1.25rem;
        border-radius: 12px;
        background: rgba(15, 23, 42, 0.92);
        border: 1px solid rgba(148, 163, 184, 0.28);
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.45);
    }
    .ytbot-busy-spinner {
        width: 20px;
        height: 20px;
        border-radius: 50%;
        border: 2.5px solid rgba(148, 163, 184, 0.35);
        border-top-color: #F8FAFC;
        animation: ytbot-spin 0.75s linear infinite;
    }
    .ytbot-busy-text {
        font-size: 0.92rem;
        font-weight: 600;
        color: #F8FAFC;
    }
    @keyframes ytbot-spin {
        to {
            transform: rotate(360deg);
        }
    }
    .ytbot-upload-hint {
        font-size: 0.82rem;
        color: #94A3B8;
        margin: 0.2rem 0 0.1rem 0;
        line-height: 1.35;
    }
    .ytbot-upload-hint a {
        color: #60A5FA;
        font-weight: 600;
        text-decoration: underline;
    }
    .ytbot-upload-line {
        font-size: 0.92rem;
        line-height: 1.35;
    }
    .ytbot-upload-timer {
        color: #FBBF24;
        font-weight: 600;
        font-variant-numeric: tabular-nums;
    }
    .ytbot-upload-timer--due {
        color: #4ADE80;
    }
    .ytbot-upload-danger {
        font-size: 0.82rem;
        font-weight: 500;
        color: rgba(248, 113, 113, 0.72);
        margin: 0.1rem 0 0.45rem 0;
        line-height: 1.35;
    }
    body.ytbot-upload-locking button,
    body.ytbot-upload-locking a[data-testid^="stBaseButton"],
    body.ytbot-upload-locking div[data-testid="stSegmentedControl"],
    body.ytbot-upload-locking div[data-testid="stSelectbox"],
    body.ytbot-upload-locking div[data-testid="stFileUploader"],
    body.ytbot-upload-locking section[data-testid="stFileUploaderDropzone"] {
        pointer-events: none !important;
        opacity: 0.45 !important;
        cursor: not-allowed !important;
    }
    #ytbot-batch-limit-alert {
        position: fixed;
        top: 1rem;
        left: 50%;
        transform: translateX(-50%);
        z-index: 1000000;
        max-width: min(560px, calc(100vw - 2rem));
        display: flex;
        align-items: center;
        gap: 0.75rem;
        padding: 0.85rem 1rem;
        border-radius: 10px;
        background: rgba(127, 29, 29, 0.96);
        border: 1px solid rgba(248, 113, 113, 0.7);
        color: #FEF2F2;
        font-size: 0.9rem;
        font-weight: 600;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.5);
    }
    .ytbot-batch-alert-close {
        background: transparent;
        border: none;
        color: #FECACA;
        font-size: 1rem;
        font-weight: 700;
        cursor: pointer;
        padding: 0 0.25rem;
        line-height: 1;
    }
    @media (max-width: 768px) {
        .block-container {
            padding-top: 3.5rem !important;
            padding-left: 0.85rem;
            padding-right: 0.85rem;
        }
        .ytbot-brand {
            font-size: 1.08rem;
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
