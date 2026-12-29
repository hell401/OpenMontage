"""Protocol, billing and task-recovery tests with no live network calls."""

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools.graphics.rainnexus_image import RainNexusImage
from tools.provider_pricing import PriceQuoteRequired
from tools.rainnexus import Client, RainNexusError
from tools.tool_registry import ToolRegistry
from tools.video.rainnexus_video import RainNexusH3


class RainNexusTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            "os.environ",
            {
                "RAINNEXUS_APP_TOKEN": "test-app",
                "RAINNEXUS_MODEL_API_KEY": "test-model",
            },
            clear=True,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_auth_domains_are_separate(self):
        response = Mock(status_code=200)
        response.json.return_value = {"id": "task"}
        with patch("tools.rainnexus.requests.request", return_value=response) as send:
            client = Client()
            client.request("/app")
            self.assertEqual(
                send.call_args.kwargs["headers"]["Authorization"], "Bearer test-app"
            )
            client.request("/model", model=True)
            self.assertEqual(
                send.call_args.kwargs["headers"]["Authorization"], "Bearer test-model"
            )
            self.assertFalse(send.call_args.kwargs["allow_redirects"])

    def test_login_cached_and_never_sent_as_model_key(self):
        with patch.dict(
            "os.environ",
            {
                "RAINNEXUS_APP_TOKEN": "",
                "RAINNEXUS_APP_KEY": "app",
                "RAINNEXUS_APP_SECRET": "secret",
            },
        ):
            response = Mock(status_code=200)
            response.json.side_effect = [
                {"code": 0, "data": {"token": "session"}},
                {"data": []},
                {"data": []},
            ]
            with patch(
                "tools.rainnexus.requests.request", return_value=response
            ) as send:
                client = Client()
                client.request("/one")
                client.request("/two")
                self.assertEqual(send.call_count, 3)
                self.assertNotIn(
                    "Authorization", send.call_args_list[0].kwargs["headers"]
                )
                self.assertEqual(
                    send.call_args.kwargs["headers"]["Authorization"], "Bearer session"
                )

    def test_billing_blocks_next_request_without_leaking_body(self):
        response = Mock(status_code=402, text="secret upstream trace")
        with patch("tools.rainnexus.requests.request", return_value=response) as send:
            client = Client()
            for _ in range(2):
                with self.assertRaisesRegex(
                    RainNexusError, "insufficient_balance"
                ) as caught:
                    client.request("/paid", json={})
                self.assertNotIn("secret", str(caught.exception))
            self.assertEqual(send.call_count, 1)

    def test_resume_after_poll_failure_never_resubmits(self):
        output = self.root / "image.png"
        inputs = {"output_path": str(output), "prompt": "blue sphere"}
        client = Client()
        submit = Mock(return_value="task-example")
        with patch.object(
            client, "request", side_effect=RainNexusError("poll_network_error")
        ), self.assertRaises(RainNexusError):
            client.job("image", inputs, submit)
        job = json.loads(Path(str(output) + ".rainnexus.json").read_text())
        self.assertEqual(job["task_id"], "task-example")
        with (
            patch.object(
                client,
                "request",
                return_value={
                    "status": "completed",
                    "result": {"images": [{"url": "https://assets.example/result"}]},
                },
            ),
            patch("tools.rainnexus.download") as download,
        ):
            result = client.job("image", inputs, submit)
        self.assertEqual(submit.call_count, 1)
        self.assertEqual(result["task_id"], "task-example")
        download.assert_called_once_with("https://assets.example/result", output)

    def test_unknown_submission_is_not_retried(self):
        inputs = {"output_path": str(self.root / "video.mp4")}
        submit = Mock(side_effect=RainNexusError("request_result_unknown"))
        client = Client()
        with self.assertRaises(RainNexusError):
            client.job("h3", inputs, submit)
        with self.assertRaisesRegex(RainNexusError, "submission_unknown"):
            client.job("h3", inputs, submit)
        self.assertEqual(submit.call_count, 1)

    def test_expired_output_never_regenerated(self):
        client = Client()
        submit = Mock()
        with patch.object(
            client, "request", return_value={"status": "completed", "outputs": []}
        ), self.assertRaisesRegex(RainNexusError, "expired"):
            client.job(
                "h3",
                {"output_path": str(self.root / "expired.mp4"), "task_id": "old"},
                submit,
            )
        submit.assert_not_called()

    def test_image_reference_rejected_before_network(self):
        with patch("tools.rainnexus.requests.request") as send:
            result = RainNexusImage().execute(
                {
                    "output_path": str(self.root / "out.png"),
                    "prompt": "test",
                    "images": ["ref.png"],
                }
            )
        self.assertFalse(result.success)
        send.assert_not_called()

    def test_h3_fields_and_idempotency(self):
        image = self.root / "reference.png"
        image.write_bytes(b"local image bytes")
        client = Mock()
        client.job.side_effect = lambda service, inputs, submit: submit()
        client.request.return_value = {"id": "h3"}
        RainNexusH3().run(
            {
                "prompt": "move",
                "image_path": str(image),
                "output_path": "out.mp4",
                "idempotency_key": "stable",
            },
            client,
        )
        kwargs = client.request.call_args.kwargs
        self.assertEqual(kwargs["headers"], {"Idempotency-Key": "stable"})
        self.assertNotIn("model", json.loads(kwargs["data"]["parameters"]))
        self.assertIn("first_frame", kwargs["files"])
        client.request.reset_mock()
        with self.assertRaises(ValueError):
            RainNexusH3().run({"resolution": "1080p", "duration": 9}, client)
        client.request.assert_not_called()

    def test_model_key_only_and_media_defaults(self):
        client = Mock()
        client.job.side_effect = lambda service, inputs, submit: submit()
        with patch.dict(
            os.environ, {"RAINNEXUS_MODEL_API_KEY": "test-model"}, clear=True
        ):
            self.assertEqual(RainNexusImage().get_status().name, "AVAILABLE")
        client.request.return_value = [{"task_id": "ok"}]
        image = self.root / "ref.png"
        image.write_bytes(b"ref")
        inputs = {
            "prompt": "change <Picture 1>",
            "images": [str(image)],
            "output_path": "out.png",
        }
        RainNexusImage().run(inputs, client)
        self.assertTrue(
            client.request.call_args.kwargs["json"]["images"][0].startswith(
                "data:image/png;"
            )
        )
        with self.assertRaises(ValueError):
            RainNexusImage().run(dict(inputs, model="moss-image"), client)
        client.request.return_value = {"id": "ok"}
        RainNexusH3().run({"prompt": "sunrise", "duration": 12}, client)
        self.assertEqual(client.request.call_args.kwargs["json"]["duration"], 12)

    def test_registry_discovers_concrete_tools_and_unknown_cost(self):
        registry = ToolRegistry()
        for module in [
            "graphics.rainnexus_image",
            "video.rainnexus_video",
        ]:
            registry.register_module(importlib.import_module("tools." + module))
        self.assertEqual(len(registry.get_by_provider("rainnexus")), 2)
        for tool in registry.get_by_provider("rainnexus"):
            with self.assertRaises(PriceQuoteRequired):
                tool.estimate_cost({})
            self.assertEqual(tool.retry_policy.max_retries, 0)


if __name__ == "__main__":
    unittest.main()
