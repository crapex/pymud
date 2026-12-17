"""Terminal theme preset catalog endpoint."""
from __future__ import annotations

from fastapi import Depends

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, ok

from pymud.core.terminal_themes import DEFAULT_THEME_NAME, THEME_PRESETS


class StylesProvider(RouterProvider):
    """`GET /api/v1/pymud/styles/themes` - terminal theme catalog."""

    def __init__(self) -> None:
        super().__init__(prefix="/api/v1/pymud", tags=["pymud"])

    def register_endpoints(self) -> None:
        @self.router.get("/styles/themes", response_model=ApiResponse[dict])
        async def list_themes(user: User = Depends(get_current_user)) -> ApiResponse:
            themes = {}
            for name, preset in THEME_PRESETS.items():
                themes[name] = {
                    "label": preset.label,
                    "background": preset.background,
                    "foreground": preset.foreground,
                    "selectionBackground": preset.selection_background,
                    "palette": dict(preset.palette),
                }
            return ok(data={"themes": themes, "default": DEFAULT_THEME_NAME})
