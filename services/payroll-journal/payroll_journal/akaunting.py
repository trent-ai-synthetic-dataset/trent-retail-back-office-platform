"""Akaunting REST client: HTTP Basic auth, company picked by ?company_id=.

Routes come from routes/api.php in Akaunting 3.x:
  GET  /api/transactions?search=number:<n>   (laravel-search-string; number is searchable)
  POST /api/transactions                     (validated by Http/Requests/Banking/Transaction)
Core Akaunting has no journal-entry endpoint; the Double-Entry app is a paid add-on.
"""

import logging

import httpx

from .http import UpstreamError, send_with_retries

log = logging.getLogger(__name__)


class AkauntingValidationError(UpstreamError):
    def __init__(self, status: int, body: dict | str):
        super().__init__("akaunting", f"rejected transaction (HTTP {status}): {body}", status)
        self.body = body


class AkauntingClient:
    def __init__(
        self, base_url: str, user: str, password: str, company_id: int, timeout: float = 30.0
    ):
        self._company_id = company_id
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            auth=httpx.BasicAuth(user, password),
            headers={"Accept": "application/json"},
            params={"company_id": company_id},
        )

    def close(self) -> None:
        self._client.close()

    def find_transaction_by_number(self, number: str) -> dict | None:
        request = self._client.build_request(
            "GET", "/api/transactions", params={"search": f"number:{number}", "limit": 10}
        )
        response = send_with_retries(self._client, request, system="akaunting")
        if response.status_code != 200:
            raise UpstreamError("akaunting", "search transactions failed", response.status_code)
        for item in response.json().get("data", []):
            if item.get("number") == number:
                return item
        return None

    def create_transaction(self, payload: dict) -> dict:
        request = self._client.build_request("POST", "/api/transactions", json=payload)
        response = send_with_retries(self._client, request, system="akaunting")
        if response.status_code in (200, 201):
            return response.json().get("data", {})
        body: dict | str
        try:
            body = response.json()
        except ValueError:
            body = response.text[:500]
        if response.status_code == 422:
            raise AkauntingValidationError(response.status_code, body)
        raise UpstreamError("akaunting", f"create transaction failed: {body}", response.status_code)
