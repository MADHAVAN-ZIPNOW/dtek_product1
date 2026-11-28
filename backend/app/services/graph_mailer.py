"""Sends e-mail through Microsoft Graph as the app itself, from one configured mailbox (needs the Mail.Send application permission,
approved by a Microsoft 365 admin). Used for the "which Claude account is in use" notices."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
import msal

logger = logging.getLogger("pr_assistant.mail")


class Mailer:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, sender: str, recipients: list[str], http: httpx.AsyncClient) -> None:
        self.sender, self.recipients, self.http = sender, recipients, http
        self._creds = (tenant_id, client_id, client_secret)
        self._app: msal.ConfidentialClientApplication | None = None  # made on first use: it contacts Microsoft, which must never block start-up

    @property
    def configured(self) -> bool:
        return bool(self.sender and self.recipients)

    async def _token(self) -> str:
        def acquire() -> dict[str, Any]:
            if self._app is None:
                tenant, client, secret = self._creds
                self._app = msal.ConfidentialClientApplication(client, client_credential=secret, authority=f"https://login.microsoftonline.com/{tenant}")
            return self._app.acquire_token_for_client(["https://graph.microsoft.com/.default"])

        result = await asyncio.to_thread(acquire)
        if "access_token" not in result:
            raise RuntimeError(str(result.get("error_description") or result.get("error") or "no token")[:300])
        return result["access_token"]

    async def send_message(self, subject_line: str, html_body: str, recipients: list[str]) -> None:
        """Send any HTML email from the configured mailbox (used for Claude account notices)."""
        body = {
            "message": {
                "subject": subject_line,
                "body": {"contentType": "HTML", "content": html_body},
                "toRecipients": [{"emailAddress": {"address": a}} for a in recipients],
            },
            "saveToSentItems": True,
        }
        res = await self.http.post(
            f"https://graph.microsoft.com/v1.0/users/{self.sender}/sendMail", json=body, headers={"Authorization": f"Bearer {await self._token()}"}
        )
        if res.status_code >= 400:
            why = ""
            try:
                why = (res.json().get("error") or {}).get("message", "")
            except ValueError:
                pass
            if res.status_code == 403:
                raise RuntimeError("Microsoft refused to send: an admin must approve the Mail.Send permission for Team Pulse. " + why[:160])
            raise RuntimeError(f"Microsoft could not send the email (HTTP {res.status_code}). {why[:160]}")
        logger.info("Email sent to %d people: %s", len(recipients), subject_line[:60])
