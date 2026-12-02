import contextlib
from dataclasses import replace
import io
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from azure.core.exceptions import HttpResponseError, ResourceNotFoundError

import app


SETTINGS = app.Settings(
    endpoint="https://example.services.ai.azure.com/api/projects/test",
    chat_model="chat",
    embedding_model="embedding",
    agent_name="test-agent",
    store_name="test-store",
    ttl_days=30,
    update_delay=1,
)


class MemoryAgentTests(unittest.TestCase):
    def setUp(self):
        self.output = contextlib.redirect_stdout(io.StringIO())
        self.output.__enter__()
        self.addCleanup(self.output.__exit__, None, None, None)

    def test_setup_creates_native_memory_types_and_identity_scoped_agent(self):
        project = Mock()
        project.beta.memory_stores.get.side_effect = ResourceNotFoundError("missing")

        app.setup(project, SETTINGS)

        definition = project.beta.memory_stores.create.call_args.kwargs["definition"].as_dict()
        self.assertEqual(definition["chat_model"], "chat")
        self.assertEqual(definition["embedding_model"], "embedding")
        options = definition["options"]
        self.assertTrue(options["user_profile_enabled"])
        self.assertTrue(options["chat_summary_enabled"])
        self.assertTrue(options["procedural_memory_enabled"])
        self.assertEqual(options["default_ttl_seconds"], 2592000)
        agent = project.agents.create_version.call_args.kwargs["definition"].as_dict()
        self.assertEqual(agent["kind"], "prompt")
        self.assertEqual(agent["tools"][0]["scope"], "{{$userId}}")
        self.assertEqual(agent["tools"][0]["memory_store_name"], "test-store")

    def test_setup_reuses_store_without_deleting_memories(self):
        project = Mock()
        project.beta.memory_stores.get.return_value.definition = app.memory_definition(SETTINGS)

        app.setup(project, SETTINGS)

        project.beta.memory_stores.create.assert_not_called()
        project.beta.memory_stores.delete.assert_not_called()
        project.agents.create_version.assert_called_once()

    def test_setup_rejects_configuration_drift(self):
        project = Mock()
        project.beta.memory_stores.get.return_value.definition = app.memory_definition(
            replace(SETTINGS, ttl_days=7)
        )
        with self.assertRaisesRegex(ValueError, "configuration differs"):
            app.setup(project, SETTINGS)
        project.agents.create_version.assert_not_called()
        project.beta.memory_stores.delete.assert_not_called()

    def test_setup_does_not_treat_authorization_error_as_missing_store(self):
        project = Mock()
        project.beta.memory_stores.get.side_effect = HttpResponseError("forbidden")
        with self.assertRaises(HttpResponseError):
            app.setup(project, SETTINGS)
        project.beta.memory_stores.create.assert_not_called()

    def test_response_always_sends_user_identity_and_conversation(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text="Remembered."
        )
        app.respond(client, SETTINGS, "customer-a", "conv-new", "Hello")
        request = client.responses.create.call_args.kwargs
        self.assertEqual(request["extra_headers"], {"x-memory-user-id": "customer-a"})
        self.assertEqual(request["conversation"], "conv-new")
        self.assertEqual(request["extra_body"]["agent_reference"]["name"], "test-agent")

    def test_incomplete_response_is_an_error(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(
            id="resp-1", status="incomplete", output_text="", error=None,
            incomplete_details={"reason": "max_output_tokens"},
        )
        with self.assertRaisesRegex(RuntimeError, "did not complete"):
            app.respond(client, SETTINGS, "customer-a", "conv-1", "Hello")

    def test_demo_waits_for_extraction_and_uses_fresh_conversation(self):
        project, client = Mock(), Mock()
        client.conversations.create.side_effect = [
            SimpleNamespace(id="conv-teach"), SimpleNamespace(id="conv-recall")
        ]
        client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text="Sample reply"
        )
        project.beta.memory_stores.begin_update_memories.return_value.result.return_value = (
            SimpleNamespace(memory_operations=[])
        )
        project.beta.memory_stores.search_memories.return_value.memories = [
            SimpleNamespace(memory_item=SimpleNamespace(memory_id="m1", content="Python"))
        ]

        app.demo(project, client, SETTINGS, "customer-a")

        update = project.beta.memory_stores.begin_update_memories.call_args.kwargs
        self.assertEqual(update["scope"], "customer-a")
        self.assertEqual(update["update_delay"], 0)
        project.beta.memory_stores.begin_update_memories.return_value.result.assert_called_once_with(
            timeout=300
        )
        calls = client.responses.create.call_args_list
        self.assertEqual(calls[0].kwargs["conversation"], "conv-teach")
        self.assertEqual(calls[1].kwargs["conversation"], "conv-recall")
        self.assertNotIn(app.DEMO_MESSAGE, calls[1].kwargs["input"])
        self.assertEqual(
            project.beta.memory_stores.search_memories.call_args.kwargs["scope"], "customer-a"
        )

    def test_empty_memory_search_stops_demo_before_recall(self):
        project, client = Mock(), Mock()
        client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text="Sample reply"
        )
        project.beta.memory_stores.begin_update_memories.return_value.result.return_value = (
            SimpleNamespace(memory_operations=[])
        )
        project.beta.memory_stores.search_memories.return_value.memories = []
        with self.assertRaisesRegex(RuntimeError, "No memories were retrieved"):
            app.demo(project, client, SETTINGS, "customer-a")
        self.assertEqual(client.conversations.create.call_count, 1)

    def test_extraction_timeout_is_explicit_and_does_not_claim_recall(self):
        project, client = Mock(), Mock()
        client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text="Sample reply"
        )
        poller = project.beta.memory_stores.begin_update_memories.return_value
        poller.result.return_value = None
        poller.done.return_value = False
        poller.update_id = "update-123"
        with self.assertRaisesRegex(TimeoutError, "update-123"):
            app.demo(project, client, SETTINGS, "customer-a")
        project.beta.memory_stores.search_memories.assert_not_called()
        self.assertEqual(client.conversations.create.call_count, 1)

    def test_forget_requires_confirmation_before_connecting(self):
        with (
            patch("sys.argv", ["app.py", "forget", "--user-id", "customer-a"]),
            patch("app.load_dotenv"),
            patch("app.AIProjectClient") as project,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            app.main()
        self.assertEqual(error.exception.code, 2)
        project.assert_not_called()

    def test_environment_rejects_missing_endpoint_and_invalid_retention(self):
        environment = {
            "FOUNDRY_PROJECT_ENDPOINT": SETTINGS.endpoint,
            "CHAT_MODEL_DEPLOYMENT_NAME": "chat",
            "EMBEDDING_MODEL_DEPLOYMENT_NAME": "embedding",
        }
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "FOUNDRY_PROJECT_ENDPOINT"):
                app.Settings.from_env()
        for value in ("0", "-1"):
            with patch.dict(os.environ, {**environment, "MEMORY_TTL_DAYS": value}, clear=True):
                with self.assertRaisesRegex(ValueError, "must be positive"):
                    app.Settings.from_env()


if __name__ == "__main__":
    unittest.main()
