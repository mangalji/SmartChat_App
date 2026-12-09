# SmartChat 🚀

A real-time AI-assisted chat application built with Django + Channels + Gemini AI.

---

## Tech Stack
- **Backend**: Python 3.14, Django 6.1, Django Channels 4, Daphne
- **Database**: PostgreSQL
- **Auth**: Session-based, OTP via email (console backend)
- **AI**: Google Gemini (model set by `GEMINI_MODEL`, default `gemini-2.5-flash`)
- **Frontend**: Django Templates, Bootstrap 5.3, Vanilla JS

---

## Features
- ✅ Custom user model (email login)
- ✅ OTP-based signup & login (5-min expiry, 30s resend cooldown)
- ✅ Real-time 1-on-1 chat (WebSockets)
- ✅ Group chat with admin controls
- ✅ Typing indicators + online presence
- ✅ Media sharing (images + files, 10 MB max, lightbox viewer)
- ✅ Media gallery per conversation
- ✅ AI Suggest Reply (Gemini, EN + HI)
- ✅ Standalone AI Assistant page
- ✅ Scheduled messages (DM + group, multi-instance safe)
- ✅ WebRTC one-to-one voice and video calls
- ✅ WebRTC group voice and video calls (server-tracked, default limit: 6 participants)
- ✅ Configurable STUN/TURN ICE servers for mobile and cross-network calls
- ✅ Active group-call rejoin banner after a room reload

---

## Setup

### 1. Create virtual environment
```bash
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure PostgreSQL
```sql
CREATE USER smartchat WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE smartchat_db OWNER smartchat;
```

### 4. Configure environment
```bash
cp .env.example .env
# Edit .env — set database, secret key, and optional Gemini/TURN values
```

### 5. Run migrations
```bash
python manage.py makemigrations accounts chat scheduler
python manage.py migrate
```

### 6. Create superuser
```bash
python manage.py createsuperuser
```

### 7. Run server
```bash
python manage.py runserver          # dev (Daphne)
daphne -b 0.0.0.0 -p 8000 smartchat.asgi:application   # production
```

### 8. Run the tests
```bash
python manage.py test --settings=smartchat.test_settings   # SQLite, no MySQL needed
```

## Production notes
- Set `DEBUG=False`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, SMTP settings and `REDIS_URL`
  (Redis is **required** as soon as you run more than one process: channel layer, cache, rate limits).
- `python manage.py collectstatic` – static files are served by WhiteNoise.
- **Do not let nginx serve `/media/chat_media/` or `/media/group_media/` directly.** Those paths are
  authorised per conversation by Django (`chat.views.protected_media`); proxy them to the app.
- The scheduled-message worker starts with the server. To run it separately set `SCHEDULER_ENABLED=False`
  on web processes and run `python manage.py run_scheduler` once. Duplicate runners are harmless.

### WebRTC calls in production

- Serve the app over **HTTPS** (camera/microphone access is blocked on ordinary HTTP outside localhost).
- Set `REDIS_URL` when running more than one Daphne process so WebSocket signalling reaches every instance.
- Configure `WEBRTC_ICE_SERVERS` with a TURN server. STUN-only works on many networks but cannot reliably
  traverse restrictive corporate/mobile NATs. Keep TURN credentials only in environment variables.
- Group calls are server-tracked and limited by `GROUP_CALL_MAX_PARTICIPANTS` (default: 6) per active group call.
- A page reload ends the browser's current WebRTC peer connection; when another participant remains in the
  group session, the room shows a **Rejoin call** action for both voice and video calls.
- For mobile testing from a local computer, expose the app through an HTTPS tunnel and add its hostname to
  `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`. A tunnel provides HTTPS/signalling; TURN still relays media when needed.

Visit: http://127.0.0.1:8000

> **OTP appears in the terminal** (console email backend).

---

## Environment Variables (.env)

| Variable        | Description                        |
|-----------------|------------------------------------|
| `SECRET_KEY`    | Django secret key                  |
| `DEBUG`         | True for local dev                 |
| `DATABASE_URL`  | PostgreSQL URL, e.g. `postgresql://user:password@127.0.0.1:5432/smartchat_db` |
| `GEMINI_API_KEY`| Google Gemini API key              |
| `GEMINI_MODEL`  | Gemini model name                  |
| `REDIS_URL`     | Optional in dev, required for scale|
| `ALLOWED_HOSTS` | Required when DEBUG=False          |
| `CSRF_TRUSTED_ORIGINS` | e.g. https://chat.example.com |
| `SCHEDULER_ENABLED` | Run scheduler in-process (default True) |
| `WEBRTC_ICE_SERVERS` | One-line JSON ICE-server list; include authenticated TURN URLs for reliable cross-network calls |
| `GROUP_CALL_MAX_PARTICIPANTS` | Maximum members in one active group call (default: `6`) |

---

## URL Structure

| URL                        | Page                        |
|----------------------------|-----------------------------|
| `/`                        | Redirect to chat            |
| `/accounts/signup/`        | Sign up                     |
| `/accounts/login/`         | Login                       |
| `/accounts/verify-otp/`    | OTP verification            |
| `/chat/`                   | Chat home                   |
| `/chat/dm/<id>/`           | 1-on-1 chat room            |
| `/chat/dm/<id>/media/`     | Shared media gallery        |
| `/chat/groups/`            | Group list                  |
| `/chat/groups/create/`     | Create group                |
| `/chat/groups/<id>/`       | Group chat room             |
| `/chat/groups/<id>/media/` | Group media gallery         |
| `/ai/`                     | AI Assistant                |
| `/admin/`                  | Django admin                |

---

## Project Structure

```
smartchat/
├── manage.py
├── requirements.txt
├── .env
├── smartchat/          # Project config
├── accounts/           # Auth (User, OTP)
├── chat/               # Chat + WebSockets
├── scheduler/          # Scheduled messages (Phase 7)
├── ai_assist/          # Gemini AI
├── templates/          # All HTML templates
├── static/             # CSS + JS
└── media/              # Uploaded files
```


## Design system ("Aurora Glass")
- **Theme:** dark by default, light on demand (saved in `localStorage`, applied before first paint — no flash; follows the OS setting on first visit).
- **Files:** `static/css/style.css` (tokens → components → layout → motion → responsive), `static/js/ui.js` (theme, ripple, spotlight, tilt, scroll-reveal, count-up, typewriter), `static/js/room.js` (chat rooms).
- **Motion:** every animation is CSS/JS only (no extra libraries) and is disabled automatically for users with *reduce motion* enabled.
- **Responsive:** phones get a floating tab bar and an immersive full-screen chat with a back button; tablets/desktops get the two-panel layout. Safe-area insets and 16 px inputs are handled for iOS.
- **Tokens:** change the whole look in the `:root` / `[data-theme="light"]` blocks at the top of `style.css`.
- **Fonts/icons (CDN):** Sora, Plus Jakarta Sans, JetBrains Mono, Noto Sans Devanagari (Hindi), Bootstrap Icons.
