"""View 3: Upload-Profile, Schema-Regeln und KI-Prompts (Desktop & Mobile optimiert)."""

from __future__ import annotations

import streamlit as st

from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus, SelectionOrder, VideoOrientation
from src.domain.models import UploadProfile
from src.domain.schemas import normalize_hashtag
from src.storage.repository import SqlBotRepository
from src.ui.state import invalidate_app_cache


def _render_profile_editor(profile: UploadProfile, repository: SqlBotRepository) -> None:
    with st.form(f"profile_form_{profile.name}"):
        c1, c2 = st.columns(2)
        display_name = c1.text_input("Anzeigename", value=profile.display_name)
        enabled = c2.checkbox("Profil aktiv", value=profile.enabled)

        c3, c4 = st.columns(2)
        orientation = c3.selectbox(
            "Orientierung",
            options=[o.value for o in VideoOrientation],
            index=[o.value for o in VideoOrientation].index(profile.orientation.value),
        )
        order = c4.selectbox(
            "Auswahlreihenfolge",
            options=[o.value for o in SelectionOrder],
            index=[o.value for o in SelectionOrder].index(profile.selection_order.value),
        )

        c5, c6 = st.columns(2)
        min_dur = c5.number_input(
            "Min. Länge (s)", min_value=0.0, max_value=43200.0, value=float(profile.min_duration_seconds or 0.0)
        )
        max_dur = c6.number_input(
            "Max. Länge (s)", min_value=1.0, max_value=43200.0, value=float(profile.max_duration_seconds or 180.0)
        )

        c7, c8 = st.columns(2)
        min_ratio = c7.number_input(
            "Min. Seitenverhältnis", min_value=0.1, max_value=5.0, value=float(profile.min_aspect_ratio or 0.45)
        )
        max_ratio = c8.number_input(
            "Max. Seitenverhältnis", min_value=0.1, max_value=5.0, value=float(profile.max_aspect_ratio or 0.85)
        )

        c9, c10 = st.columns(2)
        max_uploads = c9.number_input(
            "Uploads pro Lauf", min_value=1, max_value=20, value=int(profile.max_uploads_per_run)
        )
        privacy = c10.selectbox(
            "YouTube-Sichtbarkeit",
            options=[p.value for p in PrivacyStatus],
            index=[p.value for p in PrivacyStatus].index(profile.privacy_status.value),
        )

        c11, c12 = st.columns(2)
        language = c11.text_input("KI-Sprache (ISO)", value=profile.language)
        req_hashtags = c12.text_input(
            "Pflicht-Hashtags (kommagetrennt)",
            value=", ".join(profile.required_hashtags),
        )

        c13, c14 = st.columns(2)
        date_from = c13.text_input("Aufnahmedatum ab (YYYY-MM-DD)", value=profile.date_from or "")
        date_to = c14.text_input("Aufnahmedatum bis (YYYY-MM-DD)", value=profile.date_to or "")

        footer = st.text_input("Fester Beschreibungs-Footer", value=profile.description_footer)
        ai_prompt = st.text_area("Gemini Analyse-Prompt", value=profile.ai_prompt, height=110)

        if st.form_submit_button("💾 Profil speichern", type="primary", use_container_width=True):
            parsed_hashtags = tuple(
                norm for raw in req_hashtags.split(",") if (norm := normalize_hashtag(raw))
            )
            updated = UploadProfile(
                name=profile.name,
                display_name=display_name.strip() or profile.name,
                enabled=enabled,
                orientation=VideoOrientation(orientation),
                min_aspect_ratio=float(min_ratio),
                max_aspect_ratio=float(max_ratio),
                min_duration_seconds=float(min_dur),
                max_duration_seconds=float(max_dur),
                min_width=profile.min_width,
                min_height=profile.min_height,
                date_from=date_from.strip() or None,
                date_to=date_to.strip() or None,
                include_filename_patterns=profile.include_filename_patterns,
                exclude_filename_patterns=profile.exclude_filename_patterns,
                selection_order=SelectionOrder(order),
                max_uploads_per_run=int(max_uploads),
                privacy_status=PrivacyStatus(privacy),
                category_id=profile.category_id,
                made_for_kids=profile.made_for_kids,
                language=language.strip() or "en",
                required_hashtags=parsed_hashtags,
                default_tags=profile.default_tags,
                description_footer=footer.strip(),
                ai_prompt=ai_prompt.strip(),
            )
            repository.upsert_profile(updated)
            invalidate_app_cache()
            st.success(f"Profil '{profile.name}' gespeichert.")
            st.rerun()


def render_profiles_view(settings: AppSettings, repository: SqlBotRepository) -> None:  # noqa: ARG001
    st.header("🎛️ Upload-Profile & KI-Prompts")
    profiles = repository.list_profiles()
    if profiles:
        with st.container(border=True):
            tabs = st.tabs([f"{'🟢' if p.enabled else '⚪'} {p.name}" for p in profiles])
            for tab, profile in zip(tabs, profiles, strict=True):
                with tab:
                    _render_profile_editor(profile, repository)

    with st.container(border=True), st.expander("➕ Neues Profil anlegen"), st.form("new_profile_form"):
        col_a, col_b = st.columns(2)
        new_name = col_a.text_input("Technischer Profilname (z. B. travel_reels)")
        new_display = col_b.text_input("Anzeigename")
        new_orient = st.selectbox("Orientierung", options=[o.value for o in VideoOrientation])
        if st.form_submit_button("Profil anlegen", type="primary"):
            clean = new_name.strip().lower().replace(" ", "_")
            if not clean:
                st.error("Bitte einen Profilnamen angeben.")
            else:
                repository.upsert_profile(
                    UploadProfile(
                        name=clean,
                        display_name=new_display.strip() or clean,
                        enabled=False,
                        orientation=VideoOrientation(new_orient),
                    )
                )
                invalidate_app_cache()
                st.success(f"Profil '{clean}' angelegt.")
                st.rerun()
