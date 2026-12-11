from django.urls import path

from .consumers import AlertesAgentConsumer


websocket_urlpatterns = [
    path("ws/agent/alertes/", AlertesAgentConsumer.as_asgi()),
]
