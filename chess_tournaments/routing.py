from django.urls import path

from game.consumers import GameConsumer

websocket_urlpatterns = [
    path("gioco/<pk>", GameConsumer.as_asgi()),
]
