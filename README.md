# 🎬 YouTube-Upload-Bot

Autonomer YouTube-Upload-Bot: Videos bequem über den **Google Photos Picker** (oder direkt vom Rechner) auswählen → **chronologisch nach Aufnahmedatum** in die **Queue** legen → **Gemini AI** erzeugt automatisch Titel, Beschreibung & Hashtags → täglicher Upload des ältesten Videos zur in der Web-App konfigurierten Uhrzeit (**Hochkant ≤ 180 s automatisch als YouTube Short**, Querformat ohne Einschränkungen).

Nach erfolgreichem Upload wird die temporäre Kopie im **Google Drive Staging-Ordner** automatisch in den Papierkorb verschoben (das Original bleibt sicher in Google Fotos).

---

## 🏗️ Architektur (100 % Remote + Multi-Account Web-OAuth)

```text
Streamlit Cloud Web-App (Public Repo, inkl. packages.txt -> ffmpeg)
   ├─► Minimalistischer Google Web-OAuth Login (PKCE + AES-256-GCM Token in Turso)
   ├─► 3 klare Seiten: 🎬 Queue (Startseite) • 📺 Historie • ⚙️ Settings
   ├─► Google Photos Picker & PC-Upload -> automatische Übernahme in chronologische Queue
   ├─► Queue-Karten mit Video-Thumbnail, Aufnahme-Datum & Drive-Videolink
   └─► Uhrzeit-Zeitplan & Non-Secret Settings zentral in Turso DB

GitHub Actions Cron (alle 30 Min :10/:40 -> prüft DB-Zeitplan via --check-due)
   ├─► Lädt zur konfigurierten Tageszeit das älteste Queue-Video hoch
   ├─► ffprobe (Rotation-aware Hochkant/Querformat) + Thumbnail-Extraktion
   ├─► Gemini Interactions API + Files API (100 % automatische Metadaten)
   ├─► YouTube Data API v3 (Short bei Hochkant ≤180s, sonst Standard-Video)
   ├─► Drive Staging Kopie → Papierkorb
   └─► E-Mail-Benachrichtigung (Resend / SMTP)
```

---

## 🚀 Einmaliges Setup

### 1. Cloud-Datenbank (Turso)
1. Auf https://app.turso.tech eine Datenbank anlegen (z. B. `youtube-upload-bot` in `aws-eu-west-1`).
2. `TURSO_URL` und `TURSO_KEY` als Secret bei GitHub und Streamlit Cloud eintragen.

### 2. Google Cloud Console (Web-OAuth für beliebige Google-Accounts)
1. Projekt in https://console.cloud.google.com öffnen oder anlegen.
2. **APIs aktivieren:**
   - **Google Photos Picker API**
   - **Google Drive API**
   - **YouTube Data API v3**
3. **OAuth-Zustimmungsbildschirm:** Typ *Extern*, gewünschte Google-Konten als *Testnutzer* hinzufügen (oder App verifizieren lassen).
4. **OAuth 2.0 Client-ID** vom Typ **Webanwendung** erstellen:
   - **Autorisierte Weiterleitungs-URIs (Redirect URIs):**
     - deine Streamlit-Cloud-URL (z. B. `https://deine-app.streamlit.app`)
     - optional für lokale Tests: `http://localhost:8501`
   - `GOOGLE_CLIENT_ID` und `GOOGLE_CLIENT_SECRET` als Secret hinterlegen.

### 3. Nur echte Secrets hinterlegen
Ausschließlich diese **7 Secrets** werden bei **GitHub Actions** und **Streamlit Cloud** benötigt:
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OAUTH_ENCRYPTION_KEY`, `GEMINI_API_KEY`, `TURSO_URL`, `TURSO_KEY`, `RESEND_API_KEY`.

Alle anderen Einstellungen (tägliche Upload-Uhrzeit, Zeitzone, `GEMINI_MODEL`, `GOOGLE_DRIVE_STAGING_FOLDER_NAME`, `EMAIL_TO`, `EMAIL_FROM`, `EMAIL_PROVIDER`, `STREAMLIT_APP_URL`) stellst du bequem in der Web-App unter **⚙️ Settings** ein – sie landen zentral in der Datenbank.

### 4. Nutzung im Alltag
1. Web-App öffnen und mit **🔐 Mit Google anmelden** einloggen.
2. Auf **🎬 Queue** oben über **📸 Google Fotos** oder **💻 Vom Rechner** Videos auswählen – sie landen automatisch chronologisch sortiert (ältestes zuerst) mit Thumbnail und Link in der Queue.
3. Unter **⚙️ Settings** gewünschte tägliche Auto-Upload-Uhrzeit festlegen – oder in der Queue jederzeit **🚀 Nächstes Video jetzt hochladen** / **🧪 Testlauf (Dry-Run)** klicken.

---

## 🧪 Lokal starten & testen

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\streamlit.exe run streamlit_app.py
```
