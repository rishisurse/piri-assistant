import base64
from datetime import datetime, timedelta
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from core.llm import chat_text, get_memory
from core.tts import speak

from core.paths import APP_DIR as ROOT
CREDS_FILE = ROOT / "credentials.json"
TOKEN_FILE = ROOT / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
]


def _get_google_creds() -> Credentials:
    if not CREDS_FILE.exists():
        raise FileNotFoundError(
            "credentials.json not found. Download Desktop OAuth credentials from Google Cloud Console "
            "and place credentials.json in the project root."
        )
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES) if TOKEN_FILE.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def fetch_todays_calendar(creds: Credentials) -> list[str]:
    service = build("calendar", "v3", credentials=creds)
    now = datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    end = (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).isoformat()

    events = (
        service.events()
        .list(calendarId="primary", timeMin=start, timeMax=end, singleEvents=True, orderBy="startTime")
        .execute()
        .get("items", [])
    )
    lines = []
    for ev in events:
        when = ev["start"].get("dateTime", ev["start"].get("date", "All day"))
        lines.append(f"- {when}: {ev.get('summary', '(No title)')}")
    return lines or ["No calendar events scheduled today."]


def fetch_recent_emails(creds: Credentials, max_results: int = 8) -> list[str]:
    service = build("gmail", "v1", credentials=creds)
    msgs = service.users().messages().list(userId="me", q="newer_than:2d", maxResults=max_results).execute().get("messages", [])
    summaries = []
    for m in msgs:
        detail = service.users().messages().get(userId="me", id=m["id"], format="metadata",
                                                metadataHeaders=["From", "Subject"]).execute()
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        snippet = detail.get("snippet", "")
        summaries.append(f"- From: {headers.get('From', '?')} | Subject: {headers.get('Subject', '?')} | Snippet: {snippet}")
    return summaries or ["No recent emails in the last 48 hours."]


def run_morning_digest(config: dict, spoken: bool = True) -> str:
    print("\n[Morning Digest: fetching Calendar & Gmail locally...]")
    creds = _get_google_creds()
    events = "\n".join(fetch_todays_calendar(creds))
    emails = "\n".join(fetch_recent_emails(creds))
    memories = get_memory(config)
    today_str = f"{datetime.now():%A, %d %B %Y}"

    prompt = (
        f"Today is {today_str}.\n"
        f"User memory/notes:\n{memories or 'None'}\n\n"
        f"Today's Calendar Events:\n{events}\n\n"
        f"Recent Emails:\n{emails}\n\n"
        "Create a concise, friendly spoken morning briefing (under 150 words, plain sentences, no markdown bullets)."
    )
    print("\nPiri (Morning Digest): ", end="", flush=True)
    summary = chat_text(
        model=config["models"]["chat_model"],
        system="You are Piri, a calm personal assistant delivering a morning audio briefing.",
        prompt=prompt,
        stream=True,
    )
    if spoken:
        speak(summary, config)
    return summary