"""Zentrale Desktop- & Mobile-CSS-Styles im Creator-Studio-Ink-Designsystem."""

from __future__ import annotations

import streamlit as st

_APP_CSS = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    :root {
        --ytbot-font-sans: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        --ytbot-surface: rgba(15, 23, 42, 0.55);
        --ytbot-surface-elevated: rgba(30, 41, 59, 0.52);
        --ytbot-border: rgba(148, 163, 184, 0.16);
        --ytbot-border-strong: rgba(148, 163, 184, 0.30);
        --ytbot-text: #F8FAFC;
        --ytbot-muted: #94A3B8;
        --ytbot-accent: #FF2B4E;
        --ytbot-accent-soft: rgba(255, 43, 78, 0.16);
        --ytbot-radius: 14px;
        --ytbot-ease: cubic-bezier(0.22, 1, 0.36, 1);
        --ytbot-text-heading: 1.125rem;
        --ytbot-text-body: 0.9375rem;
        --ytbot-text-sm: 0.8125rem;
    }

    html, body, [class*="stApp"] {
        font-family: var(--ytbot-font-sans);
    }

    section[data-testid="stSidebar"],
    div[data-testid="stSidebarCollapsedControl"] {
        display: none !important;
    }

    section[data-testid="stMain"] {
        scrollbar-gutter: stable;
    }

    .block-container {
        max-width: 1080px;
        padding-top: 3.9rem !important;
        padding-bottom: 3rem;
        padding-left: 1.5rem;
        padding-right: 1.5rem;
    }

    div[data-testid="stVerticalBlockBorderWrapper"] {
        border-radius: var(--ytbot-radius);
        border-color: var(--ytbot-border);
        background: var(--ytbot-surface);
        transition: border-color 180ms var(--ytbot-ease), box-shadow 180ms var(--ytbot-ease);
    }

    div[data-testid="stVerticalBlockBorderWrapper"]:hover {
        border-color: var(--ytbot-border-strong);
    }

    /* Hide native Streamlit skeleton flashes and header anchors */
    [data-testid="stSkeleton"],
    [data-testid="stSkeletonElement"],
    .stSkeleton,
    [data-testid="stHeaderActionElements"],
    .stMarkdown a.anchor-link,
    a.header-anchor {
        display: none !important;
        visibility: hidden !important;
        opacity: 0 !important;
        pointer-events: none !important;
    }

    /* Anti-stale stability for in-page reruns */
    [data-stale="true"],
    [data-testid="stElementContainer"][data-stale="true"],
    [data-testid="stVerticalBlockBorderWrapper"][data-stale="true"] {
        opacity: 1 !important;
        transition: none !important;
        filter: none !important;
    }

    /* Cross-page streaming clean sweep: hide remnants of previous view only below top nav */
    html.ytbot-nav-streaming .st-key-ytbot_page_body [data-stale="true"] {
        display: none !important;
    }

    /* Zero-height Components v2 nav bridge */
    div[data-testid="stElementContainer"]:has(.ytbot-nav-bridge) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 0 !important;
    }

    /* Instant text-first page transition shell & accessible semantic skeletons */
    .ytbot-sk-status {
        position: absolute;
        width: 1px;
        height: 1px;
        padding: 0;
        margin: -1px;
        overflow: hidden;
        clip-path: inset(50%);
        white-space: nowrap;
        border: 0;
    }

    #ytbot-nav-transition-shell {
        position: fixed;
        bottom: 0;
        z-index: 45;
        background: #0E1117;
        overflow-y: auto;
        pointer-events: auto;
    }

    #ytbot-nav-transition-shell[hidden] {
        display: none !important;
    }

    .ytbot-nav-shell-inner {
        max-width: 1080px;
        margin: 0 auto;
        padding: 0.75rem 1.5rem 2.5rem 1.5rem;
        box-sizing: border-box;
    }

    .ytbot-nav-shell-heading {
        font-size: 1.25rem;
        font-weight: 700;
        letter-spacing: -0.02em;
        line-height: 1.25;
        color: var(--ytbot-text);
        margin: 0 0 0.25rem 0;
    }

    .ytbot-nav-shell-subtitle {
        font-size: var(--ytbot-text-sm);
        line-height: 1.4;
        color: var(--ytbot-muted);
        margin: 0 0 0.85rem 0;
    }

    .ytbot-sk-wrap[aria-busy="true"] {
        --ytbot-sk-tone: #1E293B;
        --ytbot-sk-tone: color-mix(in oklab, #1E293B 84%, #F8FAFC);
        --ytbot-sk-hi: #334155;
        --ytbot-sk-hi: color-mix(in oklab, #1E293B 66%, #F8FAFC);
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
        margin: 0.25rem 0 0.5rem 0;
    }

    .ytbot-sk-panel {
        display: flex;
        flex-direction: column;
        gap: 0.6rem;
        padding: 0.95rem 1.05rem;
        border-radius: var(--ytbot-radius);
        background: var(--ytbot-surface);
        border: 1px solid var(--ytbot-border);
    }

    .ytbot-sk-row {
        display: flex;
        align-items: center;
        gap: 0.85rem;
        padding: 0.65rem 0.85rem;
        border-radius: 12px;
        background: var(--ytbot-surface);
        border: 1px solid var(--ytbot-border);
    }

    .ytbot-sk-col {
        flex: 1 1 auto;
        display: flex;
        flex-direction: column;
        gap: 0.45rem;
        min-width: 0;
    }

    .ytbot-sk-btn-row {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 0.6rem;
    }

    .ytbot-sk-btn-row--2 {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .ytbot-sk-btn,
    .ytbot-sk-thumb,
    .ytbot-sk-line,
    .ytbot-sk-table-head {
        background-color: var(--ytbot-sk-tone);
        border-radius: 8px;
    }

    .ytbot-sk-btn { height: 40px; width: 100%; }
    .ytbot-sk-thumb { width: 96px; height: 60px; flex-shrink: 0; border-radius: 10px; }
    .ytbot-sk-thumb--sm { width: 72px; height: 52px; }
    .ytbot-sk-table-head { height: 34px; width: 100%; }
    .ytbot-sk-line { height: 14px; width: 100%; border-radius: 6px; }
    .ytbot-sk-line--mid { width: 72%; }
    .ytbot-sk-line--short { width: 42%; }

    /* Instant segmented-control active highlight swap */
    .st-key-ytbot_nav_tabs button.ytbot-nav-pending-active {
        background: var(--ytbot-accent-soft) !important;
        border-color: rgba(255, 43, 78, 0.55) !important;
        color: #FFFFFF !important;
    }

    .st-key-ytbot_nav_tabs button.ytbot-nav-pending-prev {
        opacity: 0.68 !important;
        background: transparent !important;
    }

    /* Defer off-screen rendering for long card/expander lists */
    div[data-testid="stVerticalBlockBorderWrapper"]:nth-of-type(n + 5) {
        content-visibility: auto;
        contain-intrinsic-size: auto none auto 116px;
    }

    div[data-testid="stExpander"]:nth-of-type(n + 6) {
        content-visibility: auto;
        contain-intrinsic-size: auto none auto 54px;
    }

    /* Login gate anti-flash for returning users with valid localStorage session */
    @keyframes ytbotLoginReveal {
        0%, 82% { opacity: 0; visibility: hidden; pointer-events: none; }
        100% { opacity: 1; visibility: visible; pointer-events: auto; }
    }

    .st-key-ytbot_auth_login_gate {
        animation: ytbotLoginReveal 0.65s ease-out forwards;
    }

    .st-key-ytbot_auth_login_gate[data-stale="true"],
    [data-stale="true"] .st-key-ytbot_auth_login_gate {
        display: none !important;
        opacity: 0 !important;
        visibility: hidden !important;
    }

    @keyframes ytbotSkShimmer {
        from { background-position: 180% 0; }
        to { background-position: -80% 0; }
    }

    @keyframes ytbotShellReveal {
        from { opacity: 0.85; }
        to { opacity: 1; }
    }

    @media (prefers-reduced-motion: no-preference) {
        #ytbot-nav-transition-shell:not([hidden]) {
            animation: ytbotShellReveal 120ms ease-out;
        }
        .ytbot-sk-wrap[aria-busy="true"] :is(.ytbot-sk-btn, .ytbot-sk-thumb, .ytbot-sk-line, .ytbot-sk-table-head) {
            background-image: linear-gradient(110deg, transparent 20%, var(--ytbot-sk-hi) 50%, transparent 80%);
            background-size: 200% 100%;
            background-attachment: fixed;
            animation: ytbotSkShimmer 1.6s linear infinite;
        }
        html.ytbot-nav-streaming .st-key-ytbot_page_body {
            animation: ytbotShellReveal 140ms ease-out;
        }
    }

    @media (forced-colors: active) {
        .ytbot-sk-wrap[aria-busy="true"] {
            --ytbot-sk-tone: GrayText;
            --ytbot-sk-hi: GrayText;
        }
        .ytbot-sk-wrap[aria-busy="true"] :is(.ytbot-sk-btn, .ytbot-sk-thumb, .ytbot-sk-line, .ytbot-sk-table-head) {
            forced-color-adjust: none;
        }
    }

    div[data-testid="stSubheader"] h3,
    .stMarkdown h3 {
        font-size: var(--ytbot-text-heading) !important;
        font-weight: 700 !important;
        letter-spacing: -0.02em !important;
        line-height: 1.25 !important;
    }

    p, li, div[data-testid="stMarkdownContainer"] {
        font-size: var(--ytbot-text-body);
    }

    div[data-testid="stCaptionContainer"],
    .stCaption {
        font-size: var(--ytbot-text-sm) !important;
        color: var(--ytbot-muted) !important;
    }

    div[data-testid="stMetric"] {
        background: var(--ytbot-surface-elevated);
        border: 1px solid var(--ytbot-border);
        border-radius: 12px;
        padding: 10px 14px;
        font-variant-numeric: tabular-nums;
    }

    div[data-testid="stImage"] img {
        max-height: 170px;
        object-fit: cover;
        border-radius: 10px;
    }

    .ytbot-brand {
        font-size: 1.22rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: var(--ytbot-text);
        display: flex;
        align-items: center;
        gap: 0.5rem;
        flex-wrap: wrap;
        line-height: 1.15;
    }

    .ytbot-ver {
        font-size: var(--ytbot-text-sm);
        font-weight: 600;
        font-variant-numeric: tabular-nums;
        padding: 2px 9px;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.06);
        border: 1px solid var(--ytbot-border-strong);
        color: #CBD5E1;
    }

    .ytbot-queue-thumb {
        width: 100%;
        aspect-ratio: 16 / 10;
        max-height: 160px;
        object-fit: cover;
        border-radius: 10px;
        display: block;
        border: 1px solid var(--ytbot-border);
        background: rgba(15, 23, 42, 0.65);
    }

    .ytbot-thumb-placeholder {
        aspect-ratio: 16 / 10;
        min-height: 76px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.6rem;
        border-radius: 10px;
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid var(--ytbot-border);
    }

    .ytbot-next-badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: var(--ytbot-text-sm);
        font-weight: 700;
        font-variant-numeric: tabular-nums;
        background: var(--ytbot-accent-soft);
        border: 1px solid rgba(255, 43, 78, 0.55);
        color: #FF8FA3;
        margin-bottom: 4px;
    }

    .ytbot-pos-badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: var(--ytbot-text-sm);
        font-weight: 700;
        font-variant-numeric: tabular-nums;
        background: rgba(148, 163, 184, 0.14);
        border: 1px solid var(--ytbot-border-strong);
        color: #CBD5E1;
        margin-bottom: 4px;
    }

    .ytbot-cross-badge {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 8px;
        font-size: var(--ytbot-text-sm);
        font-weight: 600;
        background: rgba(56, 189, 248, 0.12);
        border: 1px solid rgba(56, 189, 248, 0.35);
        color: #BAE6FD;
        margin: 0.25rem 0 0.5rem 0;
    }

    .ytbot-hist-thumb-link {
        display: block;
        width: 72px;
        height: 52px;
        border-radius: 8px;
        overflow: hidden;
        position: relative;
        text-decoration: none !important;
        border: 1px solid var(--ytbot-border);
        background: rgba(15, 23, 42, 0.7);
        transition: transform 160ms var(--ytbot-ease), border-color 160ms var(--ytbot-ease);
    }

    .ytbot-hist-thumb-link:hover {
        transform: scale(1.03);
        border-color: var(--ytbot-accent);
    }

    .ytbot-hist-thumb-link:focus-visible {
        outline: 2px solid var(--ytbot-accent);
        outline-offset: 2px;
    }

    .ytbot-hist-thumb-wrap {
        width: 72px;
        height: 52px;
        position: relative;
        border-radius: 8px;
        overflow: hidden;
    }

    .ytbot-hist-thumb {
        width: 100%;
        height: 100%;
        object-fit: cover;
        display: block;
    }

    .ytbot-hist-thumb-empty {
        width: 72px;
        height: 52px;
        border-radius: 8px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.15rem;
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid var(--ytbot-border);
    }

    .ytbot-hist-play-badge {
        position: absolute;
        inset: 0;
        display: flex;
        align-items: center;
        justify-content: center;
        background: rgba(15, 23, 42, 0.45);
        color: #FFFFFF;
        font-size: 0.9rem;
        opacity: 0;
        transition: opacity 160ms var(--ytbot-ease);
        pointer-events: none;
    }

    .ytbot-hist-thumb-link:hover .ytbot-hist-play-badge,
    .ytbot-hist-thumb-link:focus-visible .ytbot-hist-play-badge {
        opacity: 1;
    }

    .ytbot-hist-title {
        font-weight: 600;
        font-size: var(--ytbot-text-body);
        line-height: 1.28;
        margin-bottom: 3px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        color: var(--ytbot-text);
    }

    .ytbot-hist-title-link {
        color: var(--ytbot-text) !important;
        text-decoration: none !important;
        transition: color 140ms var(--ytbot-ease);
    }

    .ytbot-hist-title-link:hover {
        color: #FF8FA3 !important;
        text-decoration: underline !important;
    }

    .ytbot-hist-meta {
        font-size: var(--ytbot-text-sm);
        color: var(--ytbot-muted);
        line-height: 1.3;
        font-variant-numeric: tabular-nums;
    }

    .ytbot-hist-views {
        display: flex;
        justify-content: flex-end;
        align-items: center;
        gap: 0.35rem;
        font-size: var(--ytbot-text-sm);
        font-weight: 600;
        font-variant-numeric: tabular-nums;
        color: #E2E8F0;
        white-space: nowrap;
    }

    .ytbot-hist-views--muted {
        color: var(--ytbot-muted);
        font-weight: 500;
    }

    .ytbot-views-skeleton {
        margin-left: auto;
        width: 84px;
        height: 16px;
        border-radius: 6px;
        background: linear-gradient(
            90deg,
            rgba(148, 163, 184, 0.10) 25%,
            rgba(148, 163, 184, 0.24) 50%,
            rgba(148, 163, 184, 0.10) 75%
        );
        background-size: 200% 100%;
        animation: ytbot-shimmer 1.2s ease-in-out infinite;
    }

    @keyframes ytbot-shimmer {
        0% {
            background-position: 200% 0;
        }
        100% {
            background-position: -200% 0;
        }
    }

    .ytbot-hist-divider {
        border: none;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        margin: 6px 0;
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
        transition: opacity 150ms var(--ytbot-ease);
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
        border: 1px solid var(--ytbot-border-strong);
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
        font-size: var(--ytbot-text-body);
        font-weight: 600;
        color: #F8FAFC;
    }

    @keyframes ytbot-spin {
        to {
            transform: rotate(360deg);
        }
    }

    .ytbot-upload-hint {
        font-size: var(--ytbot-text-sm);
        color: var(--ytbot-muted);
        margin: 0.25rem 0 0.1rem 0;
        line-height: 1.35;
    }

    .ytbot-upload-hint a {
        color: #60A5FA;
        font-weight: 600;
        text-decoration: underline;
    }

    .ytbot-upload-line {
        font-size: var(--ytbot-text-body);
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
        font-size: var(--ytbot-text-sm);
        font-weight: 500;
        color: rgba(248, 113, 113, 0.78);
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
        font-size: var(--ytbot-text-body);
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
        .block-container,
        [data-testid="stMainBlockContainer"] {
            padding-top: calc(3.35rem + env(safe-area-inset-top, 0px)) !important;
            padding-bottom: 3.5rem !important;
            padding-left: 0.85rem !important;
            padding-right: 0.85rem !important;
        }
        .ytbot-nav-shell-inner {
            padding: 0.6rem 0.85rem 2.5rem 0.85rem;
        }
        .ytbot-brand {
            font-size: 1.08rem;
        }
        .ytbot-hist-thumb-link,
        .ytbot-hist-thumb-wrap,
        .ytbot-hist-thumb-empty {
            width: 60px;
            height: 44px;
        }
        .ytbot-sk-btn-row {
            grid-template-columns: 1fr;
        }
        .ytbot-sk-thumb {
            width: 68px;
            height: 48px;
        }
        .st-key-ytbot_nav_tabs {
            overflow-x: auto !important;
            scrollbar-width: none !important;
        }
        .st-key-ytbot_nav_tabs::-webkit-scrollbar {
            display: none;
        }
        .st-key-ytbot_nav_tabs button {
            white-space: nowrap !important;
            font-size: 0.82rem !important;
            padding: 0.35rem 0.55rem !important;
        }
        button,
        a[data-testid="stBaseButton-primary"],
        a[data-testid="stBaseButton-secondary"] {
            min-height: 44px;
        }
    }

    @media (prefers-reduced-motion: reduce) {
        *,
        *::before,
        *::after {
            animation-duration: 0.01ms !important;
            animation-iteration-count: 1 !important;
            transition-duration: 0.01ms !important;
        }
    }
</style>
"""


def inject_global_styles() -> None:
    st.markdown(_APP_CSS, unsafe_allow_html=True)
