"""Gmail 답장 대상·스레드 헤더, Slack 마크업 정리 테스트."""

from __future__ import annotations

import base64
import email
import tempfile
import unittest

from core.google_service import GoogleService
from core.slack_service import _plain_text

ME = "me@company.co.kr"


def _message(sender: str, to: str, msg_id: str) -> dict:
    headers = {"From": sender, "To": to, "Subject": "보고", "Message-ID": msg_id}
    return {"payload": {"headers": [{"name": k, "value": v} for k, v in headers.items()]}, "snippet": "본문"}


class TestReplyTargets(unittest.TestCase):
    def setUp(self) -> None:
        self.sent: list[dict] = []
        thread = {
            "messages": [
                _message("김팀장 <lead@company.co.kr>", ME, "<1@x>"),
                _message(f"나 <{ME}>", "lead@company.co.kr", "<2@x>"),
            ]
        }

        def fake_http(url, **kwargs):
            if url.endswith("/messages/send"):
                self.sent.append(kwargs["data"])
                return {}
            if "/threads?" in url:
                return {"threads": [{"id": "t1"}]}
            return thread

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service = GoogleService(self.tmp.name, http_json=fake_http)
        self.service.status = lambda: {"connected": True}
        self.service._access_token = lambda: ("token", ME)

    def test_reply_goes_to_the_other_person(self) -> None:
        self.assertEqual(self.service.list_mails()["mails"][0]["replyTo"], "lead@company.co.kr")

    def test_reply_keeps_thread_headers_and_korean_subject(self) -> None:
        self.service.send_mail("lead@company.co.kr", "Re: 보고", "네", thread_id="t1")
        msg = email.message_from_bytes(base64.urlsafe_b64decode(self.sent[0]["raw"]))
        self.assertEqual(msg["In-Reply-To"], "<2@x>")
        self.assertEqual(msg["References"], "<1@x> <2@x>")
        subject = str(email.header.make_header(email.header.decode_header(msg["Subject"])))
        self.assertEqual(subject, "Re: 보고")

    def test_slack_markup_is_readable(self) -> None:
        self.assertEqual(
            _plain_text("<@U1> <!here> <https://a.com|문서> &lt;중요&gt;"),
            "@멤버 @here 문서 (https://a.com) <중요>",
        )


if __name__ == "__main__":
    unittest.main()
