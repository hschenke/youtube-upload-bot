# 🎬 YouTube-Upload-Bot

Autonomer Multi-Account YouTube-Upload-Bot: Videos bequem über den **Google Photos Picker** (oder direkt vom Rechner) auswählen – auch **kontoübergreifend** aus Google Fotos eines anderen Kontos → **chronologisch nach Aufnahmedatum** in der eigenen Konto-Queue ablegen → **Gemini AI** erzeugt automatisch Titel, Beschreibung & Hashtags → täglicher Upload des ältesten Videos zur für den jeweiligen Kanal konfigurierten Uhrzeit (**Hochkant ≤ 180 s automatisch als YouTube Short**, Querformat ohne Einschränkungen).

Nach erfolgreichem Upload wird die temporäre Kopie im **Google Drive Staging-Ordner** automatisch in den Papierkorb verschoben (das Original bleibt sicher in Google Fotos).

---

## 🏗️ Architektur (100 % Remote + Multi-Account Web-OAuth)

```text
Streamlit Cloud Web-App (Desktop & Mobile-First Top-Bar)
   ├─► Verschlüsseltes 30-Tage-Browser-Cookie (AES-256-GCM + Server-Session in Turso)
   ├─► Top-Bar Account-Switcher (isoliert Queue, Historie, Drive-Ordner & Zeitplan je Kanal)
   ├─► 3 klare Tabs: 🎬 Queue (Startseite) • 📺 Historie • ⚙️ Settings
   ├─► Zusätzlich: 🛠️ YT-Verwaltung (reiner KI-Vergleich AI-Brain vs. Gemini Direkt mit gespeicherter Testdatei)
   ├─► Cross-Account Google Photos Picker & PC-Upload -> eigene chronologische Queue
   ├─► Queue-Karten mit Video-Thumbnail, Aufnahme-Datum & Drive-Videolink
   └─► Zeitplan & Non-Secret Settings je Google-Konto in Turso DB

cron-job.org (`*/15 * * * *` -> GitHub `workflow_dispatch` mit `respect_schedule=true`)
   ├─► Endpunkt: `POST https://api.github.com/repos/hschenke/youtube-upload-bot/actions/workflows/upload_videos.yaml/dispatches`
   ├─► Body: `{"ref":"main","inputs":{"respect_schedule":"true"}}`
   ├─► Prüft DB-Zeitplan je Kanal via `--check-due` und lädt einmal täglich zur konfigurierten Uhrzeit hoch
   ├─► ffprobe (Rotation-aware Hochkant/Querformat) + Thumbnail-Extraktion
   ├─► AI-Brain Framework (`AI_BRAIN_KEY`, Tier-Routing) mit automatischem Fallback auf Gemini Direkt & Template
   ├─► YouTube Data API v3 (Short bei Hochkant ≤180s, sonst Standard-Video)
   ├─► Drive Staging Kopie → Papierkorb
   └─► E-Mail-Benachrichtigung (Resend)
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
Ausschließlich diese Secrets werden bei **GitHub Actions** und **Streamlit Cloud** benötigt:
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OAUTH_ENCRYPTION_KEY`, `TURSO_URL`, `TURSO_KEY`, `RESEND_API_KEY` (optional zusätzlich `RESEND_API_KEYS` als Mapping `konto1@gmail.com=re_...,konto2@gmail.com=re_...` oder JSON) sowie für die Video-KI **`AI_BRAIN_KEY`** (1-Secret Plug-&-Play über das zentrale `ai_brain`-Framework) und/oder **`GEMINI_API_KEY`** (Direktanbindung).

- **Mehrstufiger KI-Fallback:** Ist `AI_BRAIN_KEY` gesetzt und unter **⚙️ Settings → 🧠 AI-Brain** aktiviert, läuft die multimodale Videoanalyse automatisch über `ai_brain` (`AppBrainPolicy`: `Fast` als Single-Call mit Free→Paid-Fallback, `Standard` / `Deep` als hybride Dual-Analyse; Budgetlimits zentral im Bot-Dashboard unter **💰 Verbrauch**). Ist AI-Brain deaktiviert, nicht konfiguriert oder tritt ein `BrainError` auf, fällt der Bot automatisch und nahtlos auf die direkte `GEMINI_API_KEY`-Implementierung (`GeminiVideoMetadataGenerator`) zurück – und bei Bedarf zuletzt auf den deterministischen `TemplateVideoMetadataGenerator`.
- **🛠️ YT-Verwaltung (KI-Vergleich):** Im Tab **🛠️ YT-Verwaltung** kannst du eine Testdatei dauerhaft hinterlegen (inkl. Löschfunktion) und beide KIs (**AI-Brain** vs. **Gemini Direkt**) mit Tier-Auswahl, Fortschrittsbalken sowie Hybrid-/Modell-, Token- und Kostenanzeige direkt miteinander vergleichen — ganz ohne YouTube-Upload.

Alle anderen Einstellungen (tägliche Upload-Uhrzeit, Zeitzone, `use_ai_brain`, `GEMINI_MODEL`, `GOOGLE_DRIVE_STAGING_FOLDER_NAME`, optionaler eigener `RESEND_API_KEY` je Konto, `EMAIL_FROM`, `STREAMLIT_APP_URL`) stellst du bequem pro Konto in der Web-App unter **⚙️ Settings** ein – als E-Mail-Empfänger wird automatisch die Adresse des jeweiligen Google-Kontos genutzt.

### 4. Nutzung im Alltag
1. Web-App öffnen und mit **🔐 Mit Google anmelden** einloggen (dieser Browser bleibt per verschlüsseltem 30-Tage-Cookie automatisch angemeldet, bis du auf **🚪 Abmelden** klickst).
2. Weitere Kanäle/Konten unter **⚙️ Settings → 🔗 Weiteres Google-Konto verbinden** hinzufügen und oben in der Top-Bar jederzeit umschalten – jedes Konto hat seine eigene Queue, Historie, Drive-Ablage und Uhrzeit.
3. Auf **🎬 Queue** oben Videos vom eigenen oder einem anderen verbundenen Google-Konto in Google Fotos wählen (oder vom Rechner hochladen) – sie landen automatisch chronologisch sortiert (ältestes zuerst) in der aktiven Queue.

---

## 🧪 Lokal starten & testen

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\streamlit.exe run streamlit_app.py
```
