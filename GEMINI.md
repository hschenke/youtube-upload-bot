# Project Rules: `youtube-upload-bot`

- **Multi-account & sessions:** Isolate `video_queue`, `upload_runs`, and `app_settings` (`acct:{account_id}:{key}`) per `account_id`; cross-account picking writes to the active target account. Cache browser sessions for 30 days via `web_sessions` + AES-256-GCM cookie (`st.context.cookies` + `st.components.v2`) and revoke server-side on logout.
- **Upload rules:** Queue chronologically (`recorded_at ASC`); auto-upload vertical videos <= 180 s as Shorts (`#Shorts`, `public`, `made_for_kids = False`), landscape as standard videos; generate metadata via AI.
- **Token safety:** Always validate Google media URLs with `validate_google_media_url` before sending Bearer tokens.
- **Live app:** Always open the live Streamlit Cloud app (`https://holli-youtube-upload-bot.streamlit.app`) in the browser unless local testing is explicitly requested.
