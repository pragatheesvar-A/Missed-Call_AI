import pytest

from tests.ai_helpers import TRANSCRIPTS, Env
from tests.fakes import FakeLLM


@pytest.fixture
async def env(request, engine, make_user, onboard):  # type: ignore[no-untyped-def]
    """A business named 'CoolAir Services' and a scripted fake Claude, ready for scenario tests."""
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    e = Env(
        engine=engine,
        business_id=__import__("uuid").UUID(business["id"]),
        business_name="CoolAir Services",
        llm=FakeLLM(),
    )
    yield e
    if e.transcript:
        TRANSCRIPTS[request.node.name] = e.transcript


@pytest.fixture
async def bill(client, app, engine, make_user, onboard, monkeypatch):  # type: ignore[no-untyped-def]
    """A business (on its free trial) with Razorpay configured against a fake Razorpay API."""
    import uuid

    from app.integrations.billing.factory import get_billing_http_client
    from tests.billing_helpers import Bill, FakeRazorpay, enable_billing

    enable_billing(monkeypatch)
    fake = FakeRazorpay()
    app.dependency_overrides[get_billing_http_client] = lambda: fake.client()
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    return Bill(owner, uuid.UUID(business["id"]), engine, fake, client)
