"""Canaux WebSocket réservés aux Agents de contrôle."""

from channels.generic.websocket import AsyncJsonWebsocketConsumer


class AlertesAgentConsumer(AsyncJsonWebsocketConsumer):
    """Transmet les nouveaux BL orange/rouge aux Agents connectés."""

    group_name = "alertes_agents"

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated or user.role != "agent":
            await self.close(code=4403)
            return
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def alerte_prioritaire(self, event):
        await self.send_json({"type": "alerte_prioritaire", "alerte": event["alerte"]})

    async def manifeste_nouveau(self, event):
        await self.send_json(
            {"type": "nouveau_manifeste", "manifeste": event["manifeste"]}
        )
