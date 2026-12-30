from __future__ import annotations
from typing import Any, Dict, Optional
import re
from urllib.parse import quote
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict
from tsa.auth import require_auth, require_super_admin
from tsa.store import JsonStore
from tsa.services.notifications import _graph_access_token, _graph_headers

router = APIRouter(prefix="/api/chat", tags=["chat"])
admin_router = APIRouter(prefix="/api/admin/chat", tags=["chat"])

GRAPH_TEAMS_MESSAGE_URL = "https://graph.microsoft.com/v1.0/teams/{team_id}/channels/{channel_id}/messages"
BOT_FRAMEWORK_TOKEN_URL = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
BOT_FRAMEWORK_SCOPE = "https://api.botframework.com/.default"


class ChatSendIn(BaseModel):
    text: str = Field(..., max_length=4000)


class TeamsWebhookIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    threadId: Optional[str] = Field(default=None, max_length=500)
    replyToId: Optional[str] = Field(default=None, max_length=500)
    text: str = Field(..., max_length=4000)
    from_: Optional[str] = Field(default=None, alias="from", max_length=500)


class ChatReplyIn(BaseModel):
    text: str = Field(..., max_length=4000)


class BotMessageIn(BaseModel):
    """Bot Framework Activity payload pushed by the Azure Bot to /api/chat/bot-messages."""
    model_config = ConfigDict(populate_by_name=True)
    type: Optional[str] = Field(default=None, max_length=50)
    text: Optional[str] = Field(default=None, max_length=4000)
    from_: Optional[Dict[str, Any]] = Field(default=None, alias="from")
    conversation: Optional[Dict[str, Any]] = None
    replyToId: Optional[str] = Field(default=None, max_length=500)
    serviceUrl: Optional[str] = Field(default=None, max_length=2000)
    channelData: Optional[Dict[str, Any]] = None


class ChatConfigIn(BaseModel):
    enabled: bool = False
    teamId: str = Field(default="", max_length=255)
    channelId: str = Field(default="", max_length=255)
    webhookUrl: str = Field(default="", max_length=2000)
    retentionHours: int = Field(default=168, ge=0)


def _teams_graph_cfg(store: JsonStore) -> Optional[Dict[str, Any]]:
    """Return Graph client-credentials config when OAuth2 email settings are saved, else None."""
    smtp = store.get_email_config().get("smtp", {}) or {}
    if str(smtp.get("authType") or "").lower() != "oauth2":
        return None
    tenant_id = str(smtp.get("tenantId") or "").strip()
    client_id = str(smtp.get("clientId") or "").strip()
    client_secret = str(smtp.get("clientSecret") or "").strip()
    if client_secret.startswith("kv:") and getattr(store, "vault", None) is not None:
        client_secret = str(store.vault.resolve_ref(client_secret) or "").strip()
    if not (tenant_id and client_id and client_secret):
        return None
    return {
        "tenantId": tenant_id,
        "clientId": client_id,
        "clientSecret": client_secret,
        "timeoutSeconds": int(smtp.get("timeoutSeconds") or 15),
    }


def _post_to_teams(store: JsonStore, cfg: Dict[str, Any], text: str,
                   user_id: Optional[Any] = None) -> tuple[bool, Optional[str]]:
    """Deliver text to the configured Teams channel; returns (delivered, teams_message_id).

    When the user's thread has an established Bot Framework conversation, the text is
    posted back into that same Teams thread; otherwise the webhook/Graph paths apply.
    """
    team_id = str(cfg.get("teamId") or "").strip()
    channel_id = str(cfg.get("channelId") or "").strip()
    webhook_url = str(cfg.get("webhookUrl") or "").strip()
    graph_cfg = _teams_graph_cfg(store) if (team_id and channel_id) else None
    try:
        meta = store.get_chat_thread_meta(user_id) if user_id is not None else {}
        conversation_id = str(meta.get("teamsConversationId") or "").strip()
        service_url = str(meta.get("teamsServiceUrl") or "").strip()
        oauth_cfg = _teams_graph_cfg(store) if (conversation_id and service_url) else None
        if conversation_id and service_url and oauth_cfg is not None:
            token_resp = httpx.post(
                BOT_FRAMEWORK_TOKEN_URL.format(tenant_id=quote(oauth_cfg["tenantId"], safe="")),
                data={
                    "grant_type": "client_credentials",
                    "client_id": oauth_cfg["clientId"],
                    "client_secret": oauth_cfg["clientSecret"],
                    "scope": BOT_FRAMEWORK_SCOPE,
                },
                timeout=oauth_cfg.get("timeoutSeconds") or 15,
            )
            access_token = ""
            if token_resp.status_code == 200:
                token_payload = token_resp.json()
                if isinstance(token_payload, dict):
                    access_token = str(token_payload.get("access_token") or "").strip()
            if access_token:
                resp = httpx.post(
                    f"{service_url.rstrip('/')}/v3/conversations/{quote(conversation_id, safe='')}/activities",
                    json={"type": "message", "text": text},
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=oauth_cfg.get("timeoutSeconds") or 15,
                )
                if resp.status_code in (200, 201, 202):
                    return True, None
        if webhook_url:
            card_payload = {
                "type": "message",
                "attachments": [
                    {
                        "contentType": "application/vnd.microsoft.card.adaptive",
                        "content": {
                            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                            "type": "AdaptiveCard",
                            "version": "1.2",
                            "body": [{"type": "TextBlock", "text": text, "wrap": True}],
                        },
                    }
                ],
            }
            resp = httpx.post(webhook_url, json=card_payload, timeout=15)
            return resp.status_code in (200, 201, 202), None
        if graph_cfg is not None:
            token = _graph_access_token(graph_cfg)
            resp = httpx.post(
                GRAPH_TEAMS_MESSAGE_URL.format(team_id=team_id, channel_id=channel_id),
                json={"message": {"body": {"contentType": "text", "content": text}}},
                headers=_graph_headers(token),
                timeout=graph_cfg.get("timeoutSeconds") or 15,
            )
            if resp.status_code in (200, 201):
                message_id = str(resp.json().get("id") or "").strip() or None
                return True, message_id
            return False, None
    except Exception:
        return False, None
    return False, None


@router.get("/status", response_model=Dict[str, Any])
async def chat_status(request: Request, user: dict = Depends(require_auth)):
    """Report whether the in-app live support chat is enabled."""
    store: JsonStore = request.app.state.store
    return {"enabled": bool(store.get_chat_config().get("enabled"))}


@router.get("/messages", response_model=Dict[str, Any])
async def chat_messages(request: Request, user: dict = Depends(require_auth)):
    """Return the logged-in user's live support chat thread."""
    store: JsonStore = request.app.state.store
    return {"messages": store.list_chat_messages(user["id"])}


@router.delete("/messages", response_model=Dict[str, Any])
async def chat_clear_messages(request: Request, user: dict = Depends(require_auth)):
    """Delete the logged-in user's own live support chat thread (messages + thread meta)."""
    store: JsonStore = request.app.state.store
    store.clear_chat_messages(user["id"])
    return {"ok": True}


@router.post("/send", response_model=Dict[str, Any])
async def chat_send(request: Request, body: ChatSendIn, user: dict = Depends(require_auth)):
    """Save the user's message and bridge it to the configured Teams channel."""
    store: JsonStore = request.app.state.store
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "Message text is required")
    cfg = store.get_chat_config()
    if not cfg.get("enabled"):
        raise HTTPException(403, "Live chat is disabled")
    message = store.add_chat_message(user["id"], "user", text)
    sender_label = f"{user.get('name') or 'User'} ({user.get('email') or ''})".strip()
    teams_text = f"**{sender_label}**:\n{text}"
    delivered, teams_message_id = _post_to_teams(store, cfg, teams_text, user_id=user["id"])
    if delivered and teams_message_id:
        index = len(store.list_chat_messages(user["id"])) - 1
        store.update_chat_message_teams_id(user["id"], index, teams_message_id)
        message["teamsMessageId"] = teams_message_id
    return {"ok": True, "message": message, "delivered": delivered}


@router.post("/teams-webhook", response_model=Dict[str, Any])
async def teams_webhook(request: Request, body: TeamsWebhookIn):
    """Receive a Teams channel reply and append it to the matching user's chat thread."""
    store: JsonStore = request.app.state.store
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "Reply text is required")
    identifier = str(body.from_ or "").strip()
    target = None
    if identifier:
        target = store.find_user_by_email(identifier)
        if target is None:
            for user in store.list_users(include_super_admins=True):
                if str(user.get("id")) == identifier:
                    target = user
                    break
    if target is None:
        raise HTTPException(404, "Unknown chat user")
    store.add_chat_message(target["id"], "teams", text,
                           teams_message_id=(body.threadId or body.replyToId or None))
    return {"ok": True}


_BOT_MENTION_RE = re.compile(r"<at>[^<]*</at>")


def _find_user_id_by_teams_message_id(store: JsonStore, message_id: str) -> Optional[Any]:
    """Return the user id whose chat thread holds a message with this Teams message id."""
    if not message_id:
        return None
    for thread in store.list_chat_threads():
        for message in thread.get("messages") or []:
            if isinstance(message, dict) and message.get("teamsMessageId") == message_id:
                return thread.get("userId")
    return None


@router.post("/bot-messages", response_model=Dict[str, Any])
async def chat_bot_messages(request: Request, body: BotMessageIn):
    """Receive a Bot Framework activity and route the reply into the matching user's chat thread."""
    store: JsonStore = request.app.state.store
    if str(body.type or "") != "message":
        return {"ok": True}
    cfg = store.get_chat_config()
    target_channel = str(cfg.get("channelId") or "").strip()
    incoming_channel = str(((body.channelData or {}).get("channel") or {}).get("id") or "").strip()
    if target_channel and incoming_channel and incoming_channel != target_channel:
        return {"ok": True}
    clean_text = _BOT_MENTION_RE.sub("", body.text or "").strip()
    if not clean_text:
        return {"ok": True}
    from_info = body.from_ if isinstance(body.from_, dict) else {}
    sender = str(from_info.get("name") or from_info.get("id") or "").strip() or "teams"
    conversation = body.conversation if isinstance(body.conversation, dict) else {}
    user_id = _find_user_id_by_teams_message_id(store, str(body.replyToId or "").strip())
    if user_id is None:
        user_id = _find_user_id_by_teams_message_id(store, str(conversation.get("id") or "").strip())
    if user_id is None:
        # No stored-id match: fall back to the most recent active thread.
        threads = store.list_chat_threads()
        user_id = threads[0].get("userId") if threads else None
    if user_id is not None:
        conv_id = str(conversation.get("id") or "").strip()
        svc_url = str(body.serviceUrl or "").strip()
        if conv_id or svc_url:
            store.set_chat_thread_meta(user_id, conv_id, svc_url)
        store.add_chat_message(user_id, sender=sender, text=clean_text)
    return {"ok": True}


@admin_router.get("/threads", response_model=Dict[str, Any])
async def admin_chat_threads(request: Request, admin: dict = Depends(require_super_admin)):
    """List every user's live chat thread for the Admin → Live Chat inbox."""
    store: JsonStore = request.app.state.store
    return {"threads": store.list_chat_threads()}


@admin_router.post("/threads/{user_id}/reply", response_model=Dict[str, Any])
async def admin_chat_reply(request: Request, user_id: int, body: ChatReplyIn,
                           admin: dict = Depends(require_super_admin)):
    """Append the admin's reply to the given user's live chat thread."""
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if target is None:
        raise HTTPException(404, "Unknown chat user")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "Reply text is required")
    message = store.add_chat_message(user_id, sender=admin.get("name") or "admin", text=text)
    return {"ok": True, "message": message}


@admin_router.delete("/threads/{user_id}", response_model=Dict[str, Any])
async def admin_chat_clear_thread(request: Request, user_id: int,
                                  admin: dict = Depends(require_super_admin)):
    """Delete the given user's live chat thread from the Admin → Live Chat inbox."""
    store: JsonStore = request.app.state.store
    target = store.get_user(user_id)
    if target is None:
        raise HTTPException(404, "Unknown chat user")
    store.clear_chat_messages(user_id)
    return {"ok": True}


@admin_router.post("/purge", response_model=Dict[str, Any])
async def admin_chat_purge(request: Request, admin: dict = Depends(require_super_admin)):
    """Delete every user's live chat messages and Bot Framework thread meta."""
    store: JsonStore = request.app.state.store
    cleared = store.purge_chat_messages()
    return {"ok": True, "cleared": cleared}


@admin_router.get("", response_model=Dict[str, Any])
async def get_chat_config(request: Request, admin: dict = Depends(require_super_admin)):
    """Return the Teams live chat configuration."""
    store: JsonStore = request.app.state.store
    return store.get_chat_config()


@admin_router.put("", response_model=Dict[str, Any])
async def put_chat_config(request: Request, body: ChatConfigIn, admin: dict = Depends(require_super_admin)):
    """Persist the Teams live chat configuration."""
    store: JsonStore = request.app.state.store
    return store.save_chat_config(body.model_dump(), updated_by=admin.get("email", "admin"))