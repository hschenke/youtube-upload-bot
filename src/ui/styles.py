"""Zentrale Desktop- & Mobile-CSS-Styles im Creator-Studio-Obsidian-Designsystem."""

from __future__ import annotations

import streamlit as st

_APP_CSS = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    :root {
        --ytbot-font-sans: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        --ytbot-bg: #0A0D14;
        --ytbot-surface: rgba(17, 23, 38, 0.78);
        --ytbot-surface-elevated: rgba(24, 32, 52, 0.82);
        --ytbot-border: rgba(148, 163, 184, 0.14);
        --ytbot-border-strong: rgba(148, 163, 184, 0.28);
        --ytbot-text: #F8FAFC;
        --ytbot-muted: #94A3B8;
        --ytbot-accent: #FF2B4E;
        --ytbot-accent-hover: #E11D48;
        --ytbot-accent-soft: rgba(255, 43, 78, 0.16);
        --ytbot-radius: 14px;
        --ytbot-ease: cubic-bezier(0.22, 1, 0.36, 1);
        --ytbot-text-heading: 1.0625rem;
        --ytbot-text-body: 0.92rem;
        --ytbot-text-sm: 0.8rem;
    }

    html, body, [class*="stApp"] {
        font-family: var(--ytbot-font-sans);
    }

    [data-testid="stAppViewContainer"] {
        background:
            radial-gradient(ellipse 75% 42% at 50% -10%, rgba(255, 43, 78, 0.085), transparent 72%),
            radial-gradient(ellipse 55% 35% at 88% 0%, rgba(56, 189, 248, 0.05), transparent 70%),
            var(--ytbot-bg);
    }

    header[data-testid="stHeader"] {
        background: rgba(10, 13, 20, 0.72) !important;
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
    }

    section[data-testid="stSidebar"],
    div[data-testid="stSidebarCollapsedControl"] {
        display: none !important;
    }

    [data-testid="stMain"] {
        scrollbar-gutter: stable;
    }

    .block-container,
    [data-testid="stMainBlockContainer"] {
        max-width: 1120px;
        padding-top: 2.85rem !important;
        padding-bottom: 4.5rem;
        padding-left: 1.5rem;
        padding-right: 1.5rem;
    }

    /* Elevated Obsidian cards */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        border-radius: var(--ytbot-radius);
        border: 1px solid var(--ytbot-border);
        background: var(--ytbot-surface);
        box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04), 0 8px 24px rgba(0, 0, 0, 0.22);
        transition: border-color 180ms var(--ytbot-ease), box-shadow 180ms var(--ytbot-ease);
    }

    div[data-testid="stVerticalBlockBorderWrapper"]:hover {
        border-color: var(--ytbot-border-strong);
    }

    div[data-testid="stExpander"] {
        border-radius: var(--ytbot-radius);
        border: 1px solid var(--ytbot-border);
        background: var(--ytbot-surface);
        overflow: hidden;
    }

    div[data-testid="stExpander"] summary {
        font-weight: 600;
        color: var(--ytbot-text);
    }

    /* Modern buttons */
    button[kind="primary"],
    a[data-testid="stBaseButton-primary"] {
        background: linear-gradient(135deg, var(--ytbot-accent) 0%, var(--ytbot-accent-hover) 100%) !important;
        border: 1px solid rgba(255, 143, 163, 0.28) !important;
        border-radius: 10px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(255, 43, 78, 0.24) !important;
        transition: transform 150ms var(--ytbot-ease), box-shadow 150ms var(--ytbot-ease), filter 150ms ease !important;
    }

    button[kind="primary"]:hover,
    a[data-testid="stBaseButton-primary"]:hover {
        filter: brightness(1.06);
        box-shadow: 0 8px 24px rgba(255, 43, 78, 0.36) !important;
        transform: translateY(-1px);
    }

    button[kind="secondary"],
    a[data-testid="stBaseButton-secondary"] {
        background: rgba(30, 41, 59, 0.56) !important;
        border: 1px solid rgba(148, 163, 184, 0.22) !important;
        border-radius: 10px !important;
        font-weight: 500 !important;
        color: #E2E8F0 !important;
        transition: background 150ms ease, border-color 150ms ease, transform 150ms var(--ytbot-ease) !important;
    }

    button[kind="secondary"]:hover,
    a[data-testid="stBaseButton-secondary"]:hover {
        background: rgba(51, 65, 85, 0.72) !important;
        border-color: rgba(148, 163, 184, 0.38) !important;
        color: #FFFFFF !important;
    }

    /* Modern segmented control track */
    div[data-testid="stSegmentedControl"] {
        background: rgba(10, 13, 20, 0.62);
        border: 1px solid var(--ytbot-border);
        border-radius: 12px;
        padding: 3px;
    }

    div[data-testid="stSegmentedControl"] button {
        border-radius: 9px !important;
        font-weight: 600 !important;
        border-color: transparent !important;
        transition: background 160ms var(--ytbot-ease), color 160ms ease !important;
    }

    div[data-testid="stSegmentedControl"] button[aria-pressed="true"],
    div[data-testid="stSegmentedControl"] button[aria-checked="true"],
    div[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] {
        background: var(--ytbot-accent-soft) !important;
        border: 1px solid rgba(255, 43, 78, 0.45) !important;
        color: #FFFFFF !important;
        box-shadow: 0 2px 10px rgba(255, 43, 78, 0.14);
    }

    /* Inputs & file uploader */
    div[data-baseweb="select"] > div,
    div[data-baseweb="input"] > div {
        background: rgba(10, 13, 20, 0.68) !important;
        border-color: rgba(148, 163, 184, 0.22) !important;
        border-radius: 10px !important;
    }

    div[data-baseweb="select"] > div:hover,
    div[data-baseweb="input"] > div:hover {
        border-color: rgba(148, 163, 184, 0.42) !important;
    }

    section[data-testid="stFileUploaderDropzone"] {
        background: rgba(10, 13, 20, 0.52) !important;
        border: 1.5px dashed rgba(148, 163, 184, 0.26) !important;
        border-radius: 12px !important;
        padding: 0.9rem 1rem !important;
        transition: border-color 160ms ease, background 160ms ease !important;
    }

    section[data-testid="stFileUploaderDropzone"]:hover {
        border-color: rgba(255, 43, 78, 0.55) !important;
        background: rgba(255, 43, 78, 0.05) !important;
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

    /* Zero-height Components v2 bridges */
    div[data-testid="stElementContainer"]:has(.ytbot-nav-bridge),
    div[data-testid="stElementContainer"]:has(.ytbot-floating-top-bridge) {
        display: none !important;
        margin: 0 !important;
        padding: 0 !important;
        height: 0 !important;
    }

    /* Floating Back-to-Top button */
    #ytbot-scroll-top-btn {
        position: fixed;
        right: calc(20px + env(safe-area-inset-right, 0px));
        bottom: calc(64px + env(safe-area-inset-bottom, 0px));
        z-index: 95;
        width: 44px;
        height: 44px;
        border-radius: 999px;
        border: 1px solid rgba(148, 163, 184, 0.28);
        background: rgba(17, 23, 38, 0.86);
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        color: #F8FAFC;
        display: flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
        opacity: 0;
        transform: translateY(12px) scale(0.94);
        pointer-events: none;
        transition:
            opacity 200ms var(--ytbot-ease),
            transform 200ms var(--ytbot-ease),
            background 160ms ease,
            border-color 160ms ease,
            box-shadow 160ms ease;
    }

    #ytbot-scroll-top-btn.is-visible {
        opacity: 1;
        transform: translateY(0) scale(1);
        pointer-events: auto;
    }

    #ytbot-scroll-top-btn:hover {
        background: linear-gradient(135deg, var(--ytbot-accent) 0%, var(--ytbot-accent-hover) 100%);
        border-color: rgba(255, 143, 163, 0.55);
        box-shadow: 0 12px 30px rgba(255, 43, 78, 0.42);
        transform: translateY(-2px) scale(1.03);
    }

    #ytbot-scroll-top-btn:focus-visible {
        outline: 2px solid var(--ytbot-accent);
        outline-offset: 2px;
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
        background: var(--ytbot-bg);
        overflow-y: auto;
        pointer-events: auto;
    }

    #ytbot-nav-transition-shell[hidden] {
        display: none !important;
    }

    .ytbot-nav-shell-inner {
        max-width: 1120px;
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

    /* Login gate anti-flash */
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

    [data-testid="stHeadingWithActionElements"] h3,
    div[data-testid="stSubheader"] h3,
    .stMarkdown h3 {
        font-size: var(--ytbot-text-heading) !important;
        font-weight: 700 !important;
        letter-spacing: -0.02em !important;
        line-height: 1.25 !important;
        margin-bottom: 0.15rem !important;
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

    /* Brand header */
    .ytbot-brand {
        font-size: 1.18rem;
        font-weight: 700;
        letter-spacing: -0.025em;
        color: var(--ytbot-text);
        display: flex;
        align-items: center;
        gap: 0.52rem;
        flex-wrap: wrap;
        line-height: 1.15;
    }

    .ytbot-brand-mark {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 28px;
        height: 22px;
        border-radius: 7px;
        background: linear-gradient(135deg, var(--ytbot-accent) 0%, var(--ytbot-accent-hover) 100%);
        color: #FFFFFF;
        font-size: 0.72rem;
        line-height: 1;
        box-shadow: 0 4px 12px rgba(255, 43, 78, 0.35);
    }

    .ytbot-ver {
        font-size: 0.74rem;
        font-weight: 600;
        font-variant-numeric: tabular-nums;
        padding: 2px 8px;
        border-radius: 999px;
        background: rgba(148, 163, 184, 0.10);
        border: 1px solid rgba(148, 163, 184, 0.24);
        color: #CBD5E1;
    }

    /* Schedule pill in Queue controls */
    .ytbot-schedule-pill {
        display: inline-flex;
        align-items: center;
        gap: 0.45rem;
        flex-wrap: wrap;
        width: fit-content;
        max-width: 100%;
        padding: 5px 11px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        font-variant-numeric: tabular-nums;
        color: #E2E8F0;
        background: rgba(30, 41, 59, 0.68);
        border: 1px solid rgba(148, 163, 184, 0.20);
        margin: 0.2rem 0 0.7rem 0;
    }

    .ytbot-schedule-pill--done {
        border-color: rgba(74, 222, 128, 0.38);
        color: #BBF7D0;
        background: rgba(20, 83, 45, 0.28);
    }

    .ytbot-schedule-pill--paused {
        color: var(--ytbot-muted);
    }

    .ytbot-queue-hint {
        font-size: 0.78rem;
        color: var(--ytbot-muted);
        margin: -0.15rem 0 0.55rem 0;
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

    /* History thumbnails & rows */
    .ytbot-hist-thumb-link {
        display: block;
        width: 84px;
        height: 56px;
        border-radius: 10px;
        overflow: hidden;
        position: relative;
        text-decoration: none !important;
        border: 1px solid rgba(148, 163, 184, 0.20);
        background: rgba(10, 13, 20, 0.85);
        transition: transform 160ms var(--ytbot-ease), border-color 160ms var(--ytbot-ease);
    }

    .ytbot-hist-thumb-link:hover {
        transform: scale(1.04);
        border-color: var(--ytbot-accent);
    }

    .ytbot-hist-thumb-link:focus-visible {
        outline: 2px solid var(--ytbot-accent);
        outline-offset: 2px;
    }

    .ytbot-hist-thumb-wrap {
        width: 84px;
        height: 56px;
        position: relative;
        border-radius: 10px;
        overflow: hidden;
    }

    .ytbot-hist-thumb {
        width: 100%;
        height: 100%;
        object-fit: cover;
        object-position: center;
        display: block;
    }

    .ytbot-hist-thumb-empty {
        width: 84px;
        height: 56px;
        border-radius: 10px;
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
        background: rgba(10, 13, 20, 0.42);
        color: #FFFFFF;
        font-size: 0.92rem;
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
        0% { background-position: 200% 0; }
        100% { background-position: -200% 0; }
    }

    .ytbot-hist-divider {
        border: none;
        border-top: 1px solid rgba(148, 163, 184, 0.10);
        margin: 8px 0;
    }

    /* Busy overlay */
    #ytbot-busy-overlay {
        position: fixed;
        inset: 0;
        z-index: 999999;
        background: rgba(10, 13, 20, 0.58);
        backdrop-filter: blur(4px);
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
        background: rgba(17, 23, 38, 0.94);
        border: 1px solid var(--ytbot-border-strong);
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5);
    }

    .ytbot-busy-spinner {
        width: 20px;
        height: 20px;
        border-radius: 50%;
        border: 2.5px solid rgba(148, 163, 184, 0.35);
        border-top-color: var(--ytbot-accent);
        animation: ytbot-spin 0.75s linear infinite;
    }

    .ytbot-busy-text {
        font-size: var(--ytbot-text-body);
        font-weight: 600;
        color: #F8FAFC;
    }

    @keyframes ytbot-spin {
        to { transform: rotate(360deg); }
    }

    /* Upload hints & timer helpers */
    .ytbot-upload-hint {
        font-size: 0.78rem;
        color: var(--ytbot-muted);
        margin: 0.3rem 0 0.15rem 0;
        line-height: 1.35;
    }

    .ytbot-upload-hint a {
        color: #60A5FA;
        font-weight: 600;
        text-decoration: underline;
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
        font-size: 0.76rem;
        font-weight: 500;
        color: rgba(248, 113, 113, 0.85);
        margin: 0.1rem 0 0.15rem 0;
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
            padding-top: calc(2.35rem + env(safe-area-inset-top, 0px)) !important;
            padding-bottom: 4.5rem !important;
            padding-left: 0.8rem !important;
            padding-right: 0.8rem !important;
        }
        .ytbot-nav-shell-inner {
            padding: 0.6rem 0.8rem 2.5rem 0.8rem;
        }
        .ytbot-brand {
            font-size: 1.05rem;
        }
        .ytbot-hist-thumb-link,
        .ytbot-hist-thumb-wrap,
        .ytbot-hist-thumb-empty {
            width: 68px;
            height: 46px;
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
        #ytbot-scroll-top-btn {
            right: calc(16px + env(safe-area-inset-right, 0px));
            bottom: calc(58px + env(safe-area-inset-bottom, 0px));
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
