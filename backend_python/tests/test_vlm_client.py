"""Tests for vlm/client.py — all VLM server calls are mocked."""
from __future__ import annotations

import json
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from vlm.client import VLMClient, VLMUnavailableError


class TestVLMClientIsAvailable(unittest.TestCase):
    def test_returns_true_when_server_responds_200(self) -> None:
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_response):
            client = VLMClient(base_url="http://localhost:8080")
            self.assertTrue(client.is_available())

    def test_returns_false_when_connection_refused(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("Connection refused")):
            client = VLMClient(base_url="http://localhost:8080")
            self.assertFalse(client.is_available())

    def test_returns_false_on_timeout(self) -> None:
        import socket
        with patch("urllib.request.urlopen", side_effect=socket.timeout("timed out")):
            client = VLMClient(base_url="http://localhost:8080")
            self.assertFalse(client.is_available())


class TestVLMClientQueryImage(unittest.TestCase):
    def _make_response(self, content: str) -> MagicMock:
        payload = {
            "choices": [{"message": {"content": content}}]
        }
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(payload).encode("utf-8")
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        return mock_response

    def test_returns_content_on_success(self, tmp_path=None) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = Path(f.name)
            f.write(b"\x89PNG\r\n")  # minimal PNG header

        mock_response = self._make_response('[{"label":"SHOP-01","bbox":[10,20,45,60]}]')
        with patch("urllib.request.urlopen", return_value=mock_response):
            client = VLMClient(base_url="http://localhost:8080")
            result = client.query_image(img_path, "list rooms")
        self.assertIn("SHOP-01", result)
        img_path.unlink(missing_ok=True)

    def test_raises_on_http_error(self, tmp_path=None) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = Path(f.name)
            f.write(b"\x89PNG\r\n")

        http_error = urllib.error.HTTPError(
            url="http://localhost:8080/v1/chat/completions",
            code=503,
            msg="Service Unavailable",
            hdrs=MagicMock(),
            fp=None,
        )
        with patch("urllib.request.urlopen", side_effect=http_error):
            client = VLMClient(base_url="http://localhost:8080")
            with self.assertRaises(VLMUnavailableError):
                client.query_image(img_path, "list rooms")
        img_path.unlink(missing_ok=True)

    def test_raises_on_connection_error(self) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = Path(f.name)
            f.write(b"\x89PNG\r\n")

        with patch("urllib.request.urlopen", side_effect=OSError("Connection refused")):
            client = VLMClient(base_url="http://localhost:8080")
            with self.assertRaises(VLMUnavailableError):
                client.query_image(img_path, "list rooms")
        img_path.unlink(missing_ok=True)

    def test_raises_file_not_found_for_missing_image(self) -> None:
        client = VLMClient(base_url="http://localhost:8080")
        with self.assertRaises(FileNotFoundError):
            client.query_image(Path("/nonexistent/image.png"), "list rooms")

    def test_raises_on_malformed_response(self) -> None:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = Path(f.name)
            f.write(b"\x89PNG\r\n")

        mock_response = MagicMock()
        mock_response.read.return_value = b"not json at all"
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_response):
            client = VLMClient(base_url="http://localhost:8080")
            with self.assertRaises(VLMUnavailableError):
                client.query_image(img_path, "list rooms")
        img_path.unlink(missing_ok=True)


class TestVLMClientDefaults(unittest.TestCase):
    def test_reads_base_url_from_env(self) -> None:
        import os
        os.environ["VLM_BASE_URL"] = "http://custom-host:9090"
        try:
            client = VLMClient()
            self.assertEqual(client.base_url, "http://custom-host:9090")
        finally:
            del os.environ["VLM_BASE_URL"]

    def test_default_timeout(self) -> None:
        client = VLMClient()
        self.assertEqual(client.timeout, 120)


if __name__ == "__main__":
    unittest.main()
