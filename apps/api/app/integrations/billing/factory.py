import httpx


def get_billing_http_client() -> httpx.AsyncClient | None:
    """FastAPI dependency: the HTTP client used for Razorpay API calls (None = a fresh one per
    call). Tests override it with a mocked transport."""
    return None
