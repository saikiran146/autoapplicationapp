"""
Reads the Indeed OTP verification code from Gmail using IMAP.
Requires GMAIL_APP_PASSWORD in .env — generate at:
  https://myaccount.google.com/apppasswords  (name it "IndeedBot" or anything)
"""
import imaplib
import email
import re
import time
import logging
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
POLL_INTERVAL = 5   # seconds between Gmail checks
MAX_WAIT = 120       # seconds to wait for OTP email


def _connect(gmail_address: str, app_password: str) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    conn.login(gmail_address, app_password)
    conn.select("INBOX")
    return conn


def _extract_otp(body: str) -> str | None:
    # Indeed sends a 6-digit code
    matches = re.findall(r"\b(\d{6})\b", body)
    return matches[0] if matches else None


def _extract_magic_link(body: str) -> str | None:
    # Indeed sometimes sends a magic sign-in link instead of a code
    links = re.findall(r"(https://secure\.indeed\.com/[^\s\"<>]+)", body)
    return links[0] if links else None


def wait_for_indeed_otp(gmail_address: str, app_password: str, triggered_at: datetime = None) -> dict:
    """
    Polls Gmail inbox until an Indeed verification email arrives.
    Returns {"otp": "123456"} or {"link": "https://..."} or {} on timeout.
    triggered_at: datetime when the Indeed login was triggered (to avoid old emails)
    """
    triggered_at = triggered_at or (datetime.now(timezone.utc) - timedelta(seconds=10))
    deadline = datetime.now(timezone.utc) + timedelta(seconds=MAX_WAIT)
    logger.info("Waiting for Indeed OTP email in Gmail...")

    while datetime.now(timezone.utc) < deadline:
        try:
            conn = _connect(gmail_address, app_password)
            # Search for unread Indeed emails
            _, msg_ids = conn.search(None, '(FROM "indeed.com" UNSEEN)')
            ids = msg_ids[0].split()

            for mid in reversed(ids):  # newest first
                _, data = conn.fetch(mid, "(RFC822)")
                raw = data[0][1]
                msg = email.message_from_bytes(raw)

                # Check email date
                date_str = msg.get("Date", "")
                try:
                    from email.utils import parsedate_to_datetime
                    email_dt = parsedate_to_datetime(date_str).astimezone(timezone.utc)
                    if email_dt < triggered_at:
                        continue
                except Exception:
                    pass

                # Extract body
                body = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        if part.get_content_type() in ("text/plain", "text/html"):
                            body += part.get_payload(decode=True).decode("utf-8", errors="ignore")
                else:
                    body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")

                otp = _extract_otp(body)
                if otp:
                    logger.info(f"Found Indeed OTP: {otp}")
                    conn.store(mid, "+FLAGS", "\\Seen")
                    conn.logout()
                    return {"otp": otp}

                link = _extract_magic_link(body)
                if link:
                    logger.info(f"Found Indeed magic link")
                    conn.store(mid, "+FLAGS", "\\Seen")
                    conn.logout()
                    return {"link": link}

            conn.logout()
        except Exception as e:
            logger.debug(f"Gmail IMAP poll error: {e}")

        time.sleep(POLL_INTERVAL)

    logger.warning("Timed out waiting for Indeed OTP email")
    return {}
