from __future__ import annotations
from typing import Any, Dict, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict
from tsa.auth import require_auth, require_super_admin
from tsa.store import JsonStore
from tsa.services.notifications import _graph_access_token, _graph_headers

router = APIRouter(prefix="/api/chat", tags=["chat"])
admin_router = APIRouter(prefix="/api/admin/chat", tags=["chat"])

GRAPH_TEAMS_MESSAGE_URL = "https://graph.microsoft.com/v1.0/teams/{team_id}/channels/{channel_id}/messages"


class ChatSendIn(BaseModel):
    text: str = Field(..., max_length=4000)


class TeamsWebhookIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    threadId: Optional[str] = Field(default=None, max_length=500)
    replyToId: Optional[str] = Field(default=None, max_length=500)
    text: str = Field(..., max_length=4000)
    from_: Optional[str] = Field(default=None, alias="from", max_length=500)


class ChatConfigIn(BaseModel):
    enabled: bool = False
    teamId: str = Field(default="", max_length=255)
    channelId: str = Field(default="", max_length=255)
    webhookUrl: str = Field(default="", max_length=2000)


def _teams_graph_cfg(store: JsonStore) -> Optional[Dict[str, Any]]:
    """Return Graph client-credentials config when OAuth2 email settings are saved, else None."""
    smtp = store.get_email_config().get("smtp", {}) or {}
    if str(smtp.get("authType") or "").lower() != "oauth2":
        return None
    tenant_id = str(smtp.get("tenantId") or "").strip()
    client_id = str(smtp.get("clientId") or "").strip()
    client_secret = str(smtp.get("clientSecret") or "").strip()
    if not (tenant_id and client_id and client_secret):
        return None
    return {
        "tenantId": tenant_id,
        "clientId": client_id,
        "clientSecret": client_secret,
        "timeoutSeconds": int(smtp.get("timeoutSeconds") or 15),
    }


def _post_to_teams(store: JsonStore, cfg: Dict[str, Any], text: str) -> tuple[bool, Optional[str]]:
    """Deliver text to the configured Teams channel; returns (delivered, teams_message_id)."""
    team_id = str(cfg.get("teamId") or "").strip()
    channel_id = str(cfg.get("channelId") or "").strip()
    webhook_url = str(cfg.get("webhookUrl") or "").strip()
    graph_cfg = _teams_graph_cfg(store) if (team_id and channel_id) else None
    try:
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
    delivered, teams_message_id = _post_to_teams(store, cfg, text)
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