from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import SessionDep, TenantDep
from app.core.config import Settings, get_settings
from app.integrations.llm.base import LLMClient
from app.integrations.llm.factory import get_llm_client
from app.schemas.common import Page
from app.schemas.conversations import ConversationOut, DraftOut, MessageOut, ReplyIn
from app.services import conversations as svc
from app.services.ai import draft as draft_svc

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=Page[ConversationOut])
async def list_conversations(
    tenant: TenantDep,
    session: SessionDep,
    unread_only: bool = False,
    status_filter: Annotated[Literal["open", "closed"] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ConversationOut]:
    rows, total = await svc.list_conversations(
        session,
        tenant.business_id,
        unread_only=unread_only,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return Page[ConversationOut](
        items=[ConversationOut.model_validate(c) for c in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: UUID, tenant: TenantDep, session: SessionDep
) -> ConversationOut:
    return ConversationOut.model_validate(
        await svc.get_conversation(session, tenant.business_id, conversation_id)
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(
    conversation_id: UUID,
    tenant: TenantDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[MessageOut]:
    messages = await svc.list_messages(session, tenant.business_id, conversation_id, limit=limit)
    return [MessageOut.model_validate(m) for m in messages]


@router.post("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(conversation_id: UUID, tenant: TenantDep, session: SessionDep) -> Response:
    await svc.mark_read(session, tenant.business_id, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{conversation_id}/takeover", response_model=ConversationOut)
async def take_over(
    conversation_id: UUID, tenant: TenantDep, session: SessionDep
) -> ConversationOut:
    """A person takes the conversation: the assistant stops replying."""
    conversation = await svc.set_assistant(
        session, tenant.business_id, conversation_id, enabled=False
    )
    return ConversationOut.model_validate(conversation)


@router.post("/{conversation_id}/handback", response_model=ConversationOut)
async def hand_back(
    conversation_id: UUID, tenant: TenantDep, session: SessionDep
) -> ConversationOut:
    """Return the conversation to the assistant and clear the "needs a person" flag."""
    conversation = await svc.set_assistant(
        session, tenant.business_id, conversation_id, enabled=True
    )
    return ConversationOut.model_validate(conversation)


@router.post("/{conversation_id}/reply", response_model=MessageOut, status_code=201)
async def reply(
    conversation_id: UUID, payload: ReplyIn, tenant: TenantDep, session: SessionDep
) -> MessageOut:
    """A person answers the customer. Queued for delivery; the assistant stays off after this."""
    message = await svc.send_owner_reply(session, tenant.business_id, conversation_id, payload.body)
    return MessageOut.model_validate(message)


@router.post("/{conversation_id}/suggest-reply", response_model=DraftOut)
async def suggest_reply(
    conversation_id: UUID,
    tenant: TenantDep,
    session: SessionDep,
    llm: Annotated[LLMClient, Depends(get_llm_client)],
    app_settings: Annotated[Settings, Depends(get_settings)],
) -> DraftOut:
    """A draft for the owner to edit. Nothing is sent and nothing is stored."""
    draft = await draft_svc.suggest_reply(
        session, llm, app_settings, tenant.business_id, conversation_id
    )
    return DraftOut(draft=draft.text)
