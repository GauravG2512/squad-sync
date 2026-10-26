"""
Steam Authentication and Dota 2 OpenDota Integration API Endpoints.
Provides RESTful endpoints for:
- Steam OpenID 2.0 login URL generation
- Steam OpenID callback and account ownership verification
- Dota 2 competitive telemetry synchronization (real-time and background)
- Cached Dota 2 profile, MMR, medal rank, favorite heroes, and recent matches retrieval
"""

import json
from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse

from app.core.dependencies import CurrentUser, Dota2ServiceDep, UserServiceDep
from app.core.security import decode_token
from app.schemas.common import ApiResponse
from app.schemas.dota2 import (
    Dota2SyncResponse,
    SteamLoginUrlResponse,
)
from app.services.dota2_service import run_background_dota2_sync

logger = logging.getLogger("squadsync.routers.steam_dota")

router = APIRouter()


@router.get(
    "/steam/login",
    response_model=ApiResponse[SteamLoginUrlResponse],
    summary="Get Steam OpenID Login URL",
    description=(
        "Generates a Valve Steam OpenID 2.0 redirect URL. Direct your client/browser to this URL "
        "to allow the user to authenticate on the official Steam Community website."
    ),
)
async def get_steam_login_url(
    dota2_service: Dota2ServiceDep,
    return_to: str | None = Query(
        None,
        description="Optional custom frontend callback URL where Steam redirects with assertion parameters",
    ),
    token: str | None = Query(
        None,
        description="Optional JWT bearer token to pass through callback for browser redirects",
    ),
) -> ApiResponse[SteamLoginUrlResponse]:
    url_data = dota2_service.get_steam_login_url(return_to=return_to, token=token)
    return ApiResponse.ok(
        data=url_data,
        message="Steam OpenID authentication URL generated successfully",
    )


@router.get(
    "/steam/callback",
    summary="Steam OpenID Callback & Ownership Verification",
    description=(
        "Processes the callback from Steam OpenID 2.0. Verifies cryptographic signature with Valve's "
        "servers (openid.mode=check_authentication), extracts the 64-bit SteamID, and links the verified "
        "account to the authenticated user."
    ),
)
async def steam_callback(
    request: Request,
    dota2_service: Dota2ServiceDep,
    user_service: UserServiceDep,
    token: str | None = Query(None, description="Optional bearer token passed via return_to query parameter"),
    authorization: str | None = Header(None, alias="Authorization"),
) -> Any:
    # 1. Resolve authentication token from header or query param
    auth_token = None
    if authorization and authorization.lower().startswith("bearer "):
        auth_token = authorization.split(" ", 1)[1].strip()
    elif token:
        auth_token = token
    elif "token" in request.query_params:
        auth_token = request.query_params.get("token")
    elif "user_token" in request.query_params:
        auth_token = request.query_params.get("user_token")

    if not auth_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token required via Authorization header or token query parameter.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_token(auth_token)
        user_id_str = payload.get("sub")
        if not user_id_str:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")
        user = await user_service.get_by_id(uuid.UUID(user_id_str))
        if not user or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"Failed to authenticate user in Steam callback: {exc}")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.")

    # Extract all OpenID parameters from the incoming query string
    openid_params = dict(request.query_params)
    if not openid_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing OpenID query parameters from Steam callback",
        )

    linked_account = await dota2_service.verify_and_link_steam(
        user_id=user.id,
        openid_params=openid_params,
    )

    data = {
        "account_id": str(linked_account.id),
        "steam_id": linked_account.account_identifier,
        "player_name": linked_account.in_game_name,
        "is_verified": linked_account.is_verified,
        "game_name": linked_account.game_name,
        "platform": linked_account.platform,
    }

    # If accessed by a browser window directly via GET redirect:
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Steam Connected - SquadSync</title>
  <style>
    body {{
      background: #090d16;
      color: #f1f5f9;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      margin: 0;
    }}
    .card {{
      background: rgba(18, 24, 38, 0.95);
      border: 1px solid rgba(56, 189, 248, 0.4);
      box-shadow: 0 10px 40px rgba(0, 0, 0, 0.6);
      border-radius: 16px;
      padding: 36px 32px;
      text-align: center;
      max-width: 400px;
      width: 90%;
    }}
    h2 {{
      margin: 0 0 10px;
      color: #38bdf8;
      font-size: 22px;
    }}
    p {{
      color: #94a3b8;
      font-size: 14px;
      line-height: 1.5;
      margin: 0 0 20px;
    }}
    .badge {{
      display: inline-block;
      background: rgba(56, 189, 248, 0.15);
      color: #38bdf8;
      padding: 6px 14px;
      border-radius: 20px;
      font-size: 13px;
      font-weight: 600;
      margin-bottom: 20px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div style="font-size: 48px; margin-bottom: 16px;">🎮</div>
    <h2>Steam Account Linked!</h2>
    <div class="badge">{linked_account.in_game_name or linked_account.account_identifier}</div>
    <p>Your Steam OpenID verification was successful. You can safely close this window.</p>
  </div>
  <script>
    try {{
      if (window.opener) {{
        window.opener.postMessage({{
          type: 'STEAM_LINKED_SUCCESS',
          account: {json.dumps(data)}
        }}, '*');
        setTimeout(() => {{ window.close(); }}, 1200);
      }}
    }} catch (e) {{
      console.error(e);
    }}
  </script>
</body>
</html>"""
        return HTMLResponse(content=html_content, status_code=200)

    return ApiResponse.ok(
        data=data,
        message="Steam account ownership verified and linked successfully",
    )


@router.post(
    "/dota2/sync",
    response_model=ApiResponse[Dota2SyncResponse],
    summary="Synchronize Dota 2 Telemetry",
    description=(
        "Synchronizes Dota 2 competitive telemetry via the OpenDota API. "
        "Retrieves MMR estimate, medal rank, wins, losses, favorite heroes, and recent matches. "
        "Stores the complete raw publisher API responses inside PostgreSQL JSONB. "
        "Set ?background=true to offload telemetry refresh to a background worker task."
    ),
)
async def sync_dota2(
    current_user: CurrentUser,
    dota2_service: Dota2ServiceDep,
    background_tasks: BackgroundTasks,
    account_id: uuid.UUID | None = Query(None, description="Optional target GameAccount UUID"),
    steam_id: str | None = Query(None, description="Optional 64-bit Steam ID (e.g. 76561198000000000)"),
    background: bool = Query(default=False, description="Whether to execute sync in background worker task"),
) -> ApiResponse[Dota2SyncResponse]:
    if background:
        # Resolve target account or default Dota 2 account
        account = await dota2_service.get_or_create_dota_account(
            user_id=current_user.id,
            steam_id=steam_id or "76561198000000000",
        ) if steam_id else None

        if not account and account_id:
            account = await dota2_service.account_repo.get_by_id(account_id)

        target_acc_id = account.id if account else account_id or uuid.uuid4()
        background_tasks.add_task(
            run_background_dota2_sync,
            user_id=current_user.id,
            account_id=target_acc_id,
        )

        # Return fast acknowledgment response
        return ApiResponse.ok(
            data=Dota2SyncResponse(
                account_id=target_acc_id,
                user_id=current_user.id,
                steam_id=account.account_identifier if account else (steam_id or "pending"),
                player_name=account.in_game_name if account else "Syncing...",
                avatar=None,
                mmr=None,
                rank="Syncing in Background...",
                wins=0,
                losses=0,
                favorite_heroes=[],
                recent_matches=[],
                is_verified=account.is_verified if account else False,
                last_synced_at=account.last_synced_at if (account and account.last_synced_at) else datetime.now(timezone.utc),
                sync_mode="background",
            ),
            message="Dota 2 telemetry refresh scheduled in background task",
        )

    # Real-time synchronization
    sync_result = await dota2_service.sync_dota2_account(
        user_id=current_user.id,
        account_id=account_id,
        steam_id=steam_id,
        sync_mode="realtime",
    )

    return ApiResponse.ok(
        data=sync_result,
        message="Dota 2 telemetry synchronized successfully",
    )


@router.get(
    "/dota2/me",
    response_model=ApiResponse[Dota2SyncResponse],
    summary="Get Current User's Dota 2 Profile",
    description="Retrieve cached competitive Dota 2 telemetry, MMR, medal rank, favorite heroes, and recent matches.",
)
async def get_my_dota2_profile(
    current_user: CurrentUser,
    dota2_service: Dota2ServiceDep,
) -> ApiResponse[Dota2SyncResponse]:
    profile_data = await dota2_service.get_dota2_profile(user_id=current_user.id)
    return ApiResponse.ok(
        data=profile_data,
        message="Dota 2 competitive profile retrieved successfully",
    )
