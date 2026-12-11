from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase

from accounts.models import Utilisateur
from dashboard.consumers import AlertesAgentConsumer


class AlertesAgentConsumerTests(TransactionTestCase):
    def test_un_agent_connecte_recoit_l_alerte_du_groupe(self):
        agent = Utilisateur.objects.create_user(
            username="agent-websocket", password="Agent-test-2026", role="agent"
        )
        communicator = WebsocketCommunicator(AlertesAgentConsumer.as_asgi(), "/ws/agent/alertes/")
        communicator.scope["user"] = agent

        async def scenario():
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await get_channel_layer().group_send(
                "alertes_agents",
                {
                    "type": "alerte.prioritaire",
                    "alerte": {
                        "id": "test-alert",
                        "evaluation_id": "test-evaluation",
                        "bl_id": "test-bl",
                        "numero_bl": "BL-PRIORITE",
                        "score": 80,
                        "couleur": "rouge",
                        "cree_le": "2026-11-14T12:00:00+00:00",
                    },
                },
            )
            message = await communicator.receive_json_from()
            self.assertEqual(message["type"], "alerte_prioritaire")
            self.assertEqual(message["alerte"]["numero_bl"], "BL-PRIORITE")
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_un_agent_recoit_les_metadonnees_du_nouveau_manifeste(self):
        agent = Utilisateur.objects.create_user(
            username="agent-manifeste-websocket",
            password="test-pass-123",
            role="agent",
        )
        communicator = WebsocketCommunicator(AlertesAgentConsumer.as_asgi(), "/ws/agent/alertes/")
        communicator.scope["user"] = agent

        async def scenario():
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            manifeste = {
                "id": "test-manifest",
                "nom_fichier": "arrivee.xml",
                "societe": "Consignation",
                "deposant": "Agent déclarant",
                "statut": "Reçu",
                "recu_le": "2026-11-14T12:00:00+00:00",
            }
            await get_channel_layer().group_send(
                "alertes_agents",
                {"type": "manifeste.nouveau", "manifeste": manifeste},
            )
            message = await communicator.receive_json_from()
            self.assertEqual(message["type"], "nouveau_manifeste")
            self.assertEqual(message["manifeste"], manifeste)
            self.assertNotIn("contenu_xml", message["manifeste"])
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_un_declarant_ne_peut_pas_ouvrir_le_canal_agent(self):
        declarant = Utilisateur.objects.create_user(
            username="declarant-websocket", password="Declarant-test-2026", role="declarant"
        )
        communicator = WebsocketCommunicator(AlertesAgentConsumer.as_asgi(), "/ws/agent/alertes/")
        communicator.scope["user"] = declarant

        async def scenario():
            connected, _ = await communicator.connect()
            self.assertFalse(connected)

        async_to_sync(scenario)()
