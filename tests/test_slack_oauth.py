import json
import pathlib
import tempfile
import unittest
from unittest import mock

from core.slack_service import SlackError, SlackService


class SlackOAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        patcher = mock.patch.dict("os.environ", {"SLACK_CLIENT_ID": "", "SLACK_CLIENT_SECRET": ""})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.svc = SlackService(self.tmp)

    def test_not_configured_blocks_login(self):
        with mock.patch.object(SlackService, "_read_client", return_value=None):
            self.assertFalse(self.svc.status()["oauthConfigured"])
            with self.assertRaises(SlackError):
                self.svc.start_auth()

    def test_start_builds_url_and_waits(self):
        client = {"client_id": "1.2", "client_secret": "s"}
        self.svc.oauth_port = 0  # 임의 포트
        with mock.patch.object(SlackService, "_read_client", return_value=client):
            res = self.svc.start_auth()
            self.assertIn("client_id=1.2", res["url"])
            self.assertIn("scope=channels%3Aread", res["url"])
            self.assertEqual(self.svc.status()["auth"]["state"], "waiting")
            self.svc.cancel_auth()
            self.assertIsNone(self.svc.status()["auth"])

    def test_exchange_saves_token(self):
        client = {"client_id": "1.2", "client_secret": "s"}
        payload = {"ok": True, "access_token": "xoxb-abc", "team": {"name": "데모"}, "bot_user_id": "U1"}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(payload).encode()

        with mock.patch("urllib.request.urlopen", return_value=Resp()):
            team = self.svc._exchange_code("code123", "http://localhost:1/slack/callback", client)
        self.assertEqual(team, "데모")
        self.assertTrue(self.svc.status()["botConnected"])

    def test_exchange_error(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": false, "error": "invalid_code"}'

        with mock.patch("urllib.request.urlopen", return_value=Resp()):
            with self.assertRaises(SlackError):
                self.svc._exchange_code("bad", "http://x", {"client_id": "a", "client_secret": "b"})


if __name__ == "__main__":
    unittest.main()
