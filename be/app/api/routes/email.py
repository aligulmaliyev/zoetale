"""M50: product emails: the reader's settings, one-click unsubscribe, Resend's webhook, and
the admin panel's templates and log (`plans/milestones/M50/M50-decisions.md` D9 to D11)."""

import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import AdminDep, MemberDep, SessionDep, SettingsDep
from app.db.enums import EmailStatus
from app.email.addresses import mask_email
from app.errors import InvalidInputError, InvalidSignatureError
from app.schemas.email import (
    EmailLogEntryRead,
    EmailLogPageRead,
    EmailPreferencesRead,
    EmailPreferencesUpdate,
    EmailPreviewRead,
    EmailTemplateRead,
    EmailTestQueued,
    EmailUnsubscribeRead,
    ResendWebhookAck,
)
from app.services import admin_service, email_service

# Public: a mail client's one-click POST carries no session or CSRF token (RFC 8058); the
# token itself is the proof.
public_router = APIRouter(prefix="/email", tags=["email"])
webhooks_router = APIRouter(prefix="/webhooks", tags=["email"])
router = APIRouter(prefix="/account/email-preferences", tags=["account"])
admin_router = APIRouter(prefix="/admin/emails", tags=["admin"])

_MAX_WEBHOOK_BYTES = 256 * 1024


def _now() -> datetime:
    return datetime.now(UTC)


@public_router.get("/unsubscribe")
async def read_unsubscribe(
    token: Annotated[str, Query(max_length=512)], session: SessionDep, settings: SettingsDep
) -> EmailUnsubscribeRead:
    """What the link would turn off; changes nothing (a link scanner may open it)."""
    state = await email_service.read_unsubscribe(session, settings, token, _now())
    return EmailUnsubscribeRead(category=state.category, is_enabled=state.is_enabled)


@public_router.post("/unsubscribe")
async def unsubscribe(
    token: Annotated[str, Query(max_length=512)], session: SessionDep, settings: SettingsDep
) -> EmailUnsubscribeRead:
    """Turn the link's kind of email off (idempotent). 422 for a forged or old link."""
    state = await email_service.apply_unsubscribe(session, settings, token, _now())
    await session.commit()
    return EmailUnsubscribeRead(category=state.category, is_enabled=state.is_enabled)


@webhooks_router.post("/resend")
async def resend_webhook(
    request: Request, session: SessionDep, settings: SettingsDep
) -> ResendWebhookAck:
    """Resend's signed events (Svix). 401 for a missing, bad, or old signature, and for
    every call while `RESEND_WEBHOOK_SECRET` is not set."""
    body = await request.body()
    if len(body) > _MAX_WEBHOOK_BYTES:
        raise InvalidSignatureError("The webhook is too large.")
    email_service.verify_webhook(
        settings.resend_webhook_secret.get_secret_value(), request.headers, body, now=_now()
    )
    try:
        event = json.loads(body)
    except ValueError:
        raise InvalidInputError("The webhook is not JSON.") from None
    if not isinstance(event, dict):
        raise InvalidInputError("The webhook is not an event.")
    result = await email_service.handle_webhook_event(
        session, event, request.headers.get("svix-id", "")
    )
    await session.commit()
    return ResendWebhookAck(result=result)


@router.get("")
async def read_email_preferences(user: MemberDep) -> EmailPreferencesRead:
    preferences = email_service.preferences_of(user)
    return EmailPreferencesRead(
        is_studio_email_enabled=preferences.is_studio_email_enabled,
        is_credits_email_enabled=preferences.is_credits_email_enabled,
    )


@router.put("")
async def update_email_preferences(
    body: EmailPreferencesUpdate, user: MemberDep, session: SessionDep
) -> EmailPreferencesRead:
    preferences = email_service.set_preferences(
        user,
        is_studio_email_enabled=body.is_studio_email_enabled,
        is_credits_email_enabled=body.is_credits_email_enabled,
    )
    await session.commit()
    return EmailPreferencesRead(
        is_studio_email_enabled=preferences.is_studio_email_enabled,
        is_credits_email_enabled=preferences.is_credits_email_enabled,
    )


def _template_read(info: email_service.TemplateInfo) -> EmailTemplateRead:
    return EmailTemplateRead(
        kind=info.kind,
        category=info.category,
        pill=info.pill,
        sender=info.sender,
        can_turn_off=info.can_turn_off,
    )


@admin_router.get("/templates")
async def list_email_templates(admin: AdminDep, settings: SettingsDep) -> list[EmailTemplateRead]:
    return [_template_read(info) for info in email_service.templates(settings)]


@admin_router.get("/templates/{kind}")
async def preview_email_template(
    kind: str, admin: AdminDep, settings: SettingsDep
) -> EmailPreviewRead:
    """The kind's sample (the design canvas's data), in the frame it is sent in."""
    email_kind = email_service.parse_kind(kind)
    info = next(item for item in email_service.templates(settings) if item.kind is email_kind)
    rendered = email_service.preview(settings, email_kind, admin, _now())
    return EmailPreviewRead(
        **_template_read(info).model_dump(),
        subject=rendered.subject,
        preheader=rendered.preheader,
        html=rendered.html,
        text=rendered.text,
    )


@admin_router.post("/templates/{kind}/test", status_code=status.HTTP_202_ACCEPTED)
async def send_test_email(
    kind: str, admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> EmailTestQueued:
    """Queue the sample to the signed-in admin's own address ("[Test] …"). With
    `EMAIL_ENABLED=false` it is logged as skipped and nothing is sent."""
    email_kind = email_service.parse_kind(kind)
    message_id = await email_service.queue_test_email(session, admin, email_kind)
    admin_service.audit(
        session,
        admin,
        "email.test_queued",
        target_type="email",
        target_id=message_id,
        after={"kind": email_kind.value},
    )
    await session.commit()
    return EmailTestQueued(
        id=message_id,
        to_address=mask_email(admin.email or ""),
        is_email_enabled=settings.email_enabled,
        provider=settings.email_provider,
    )


@admin_router.get("")
async def list_emails(
    admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
    kind: Annotated[str | None, Query()] = None,
    status_filter: Annotated[EmailStatus | None, Query(alias="status")] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> EmailLogPageRead:
    """The email log, newest first (addresses masked)."""
    log = await email_service.email_log(
        session,
        kind=email_service.parse_kind(kind) if kind else None,
        status=status_filter,
        page=page,
    )
    return EmailLogPageRead(
        items=[
            EmailLogEntryRead(
                id=message.id,
                kind=message.kind,
                category=message.category,
                status=message.status,
                to_address=mask_email(message.to_address),
                user_id=message.user_id,
                subject=message.subject,
                error=message.error,
                attempts=message.attempts,
                is_test=bool(message.payload.get("is_test")),
                created_at=message.created_at,
                send_after=message.send_after,
                sent_at=message.sent_at,
            )
            for message in log.items
        ],
        total=log.total,
        page=log.page,
        page_size=log.page_size,
        is_email_enabled=settings.email_enabled,
        provider=settings.email_provider,
    )
