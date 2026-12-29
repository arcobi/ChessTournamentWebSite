import os
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'chess_tournaments.settings')

django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from chess_tournaments.routing import websocket_urlpatterns


class WebSocketLoginRequiredMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        user = scope.get("user")
        if not user or not user.is_authenticated:
            await receive()
            await send({"type": "websocket.close", "code": 4401})
            return
        return await self.inner(scope, receive, send)


application = ProtocolTypeRouter({
    'http': django_asgi_app,
    'websocket': AllowedHostsOriginValidator(
        AuthMiddlewareStack(
            WebSocketLoginRequiredMiddleware(
                URLRouter(websocket_urlpatterns)
            )
        )
    ),
})
