"""Huawei OAuth configuration and short-lived browser login tickets."""

import hashlib
import os
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from app.auth import service as auth


PREFIX = "/api/v2/workbench/auth/huawei"
TICKETS = "workbench_huawei_tickets"
STATE_TTL = 600
HANDOFF_TTL = 60
TICKET_PATTERN = re.compile(r"[0-9]{1,12}\.[A-Za-z0-9_-]{43}")
AUTHORIZE_URL = "https://oauth-login.cloud.huawei.com/oauth2/v3/authorize"


@dataclass(frozen=True)
class Config:
    origin: str
    client_id: str
    secret: str

    @property
    def callback(self):
        return self.origin + PREFIX + "/callback"

    def authorization_url(self, state):
        return AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": self.callback,
            "scope": "openid", "state": state,
        })


def configuration():
    origin = (os.getenv("HUAWEI_WEB_ORIGIN") or os.getenv("WEBAUTHN_ORIGIN") or "").strip().rstrip("/")
    client_id = os.getenv("HUAWEI_WEB_CLIENT_ID", "").strip()
    secret = os.getenv("HUAWEI_WEB_CLIENT_SECRET", "").strip()
    try:
        parsed = urlsplit(origin)
        authority = parsed.hostname or ""
        if parsed.port:
            authority += f":{parsed.port}"
    except ValueError:
        return None
    if not (parsed.hostname and origin == "https://" + authority and
            re.fullmatch(r"[0-9]{1,64}", client_id) and secret):
        return None
    return Config(origin, client_id, secret)


def _ticket_key(ticket):
    stamp, _ = ticket.split(".", 1)
    return stamp + "." + hashlib.sha256(ticket.encode()).hexdigest()


@auth.atomic_auth
def issue(repo, kind, expires_in, **payload):
    now = auth._now()
    for row in repo.query(TICKETS, limit=24):
        if auth._parse_optional_time(row["expiresAt"]) > now:
            continue
        repo.delete(TICKETS, row["key"])
    ticket = f"{int(now.timestamp())}.{secrets.token_urlsafe(32)}"
    key = _ticket_key(ticket)
    repo.save(TICKETS, key, {"key": key, "kind": kind,
                            "expiresAt": auth._iso(now + timedelta(seconds=expires_in)), **payload})
    return ticket


@auth.atomic_auth
def take(repo, ticket, kind, client_id):
    if not isinstance(ticket, str) or not TICKET_PATTERN.fullmatch(ticket):
        return None
    key = _ticket_key(ticket)
    row = repo.get(TICKETS, key)
    if not row or row["kind"] != kind or row["clientId"] != client_id:
        return None
    repo.delete(TICKETS, key)
    return row if auth._parse_optional_time(row["expiresAt"]) > auth._now() else None
