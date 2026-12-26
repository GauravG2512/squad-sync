"""
Shared handling of the Steam and Riot sign-in popups.

The provider redirects the popup to our callback URL, without the user's login. The popup only hands the
provider's answer to the SquadSync page that opened it; that page sends it back to the same callback with
its normal login, so no token is put in a URL.
"""

import json
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from app.core.config import settings
from app.core.dependencies import UserServiceDep, get_current_active_user, get_current_user
from app.models.user import User

POPUP_PAGE = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>__PROVIDER__ sign-in - SquadSync</title>
  <style>
    body { background: #090d16; color: #f1f5f9; font-family: sans-serif; text-align: center; padding-top: 30vh; }
  </style>
</head>
<body>
  <p id="message">Finishing __PROVIDER__ sign-in...</p>
  <script>
    if (window.opener) {
      const params = Object.fromEntries(new URLSearchParams(location.search));
      for (const origin of __ORIGINS__) {
        window.opener.postMessage({ type: '__TYPE__', params }, origin);
      }
      setTimeout(() => window.close(), 1200);
    } else {
      document.getElementById('message').textContent =
        'Please start __PROVIDER__ sign-in from your SquadSync profile page.';
    }
  </script>
</body>
</html>"""


def popup_response(provider: str, message_type: str) -> HTMLResponse:
    """The page shown in the sign-in popup."""
    page = POPUP_PAGE.replace("__PROVIDER__", provider).replace("__TYPE__", message_type)
    return HTMLResponse(page.replace("__ORIGINS__", json.dumps(settings.BACKEND_CORS_ORIGINS)))


async def get_callback_user(
    request: Request,
    user_service: UserServiceDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    """The logged-in user, or None when the browser popup itself opened the callback."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer":
        return await get_current_active_user(await get_current_user(token.strip(), user_service))
    if "text/html" in request.headers.get("accept", ""):
        return None
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication token required via Authorization header.",
        headers={"WWW-Authenticate": "Bearer"},
    )


CallbackUser = Annotated[User | None, Depends(get_callback_user)]
