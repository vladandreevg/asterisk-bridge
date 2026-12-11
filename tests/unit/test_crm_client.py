"""Тесты клиента CRM: URL, авторизация, разбор ответа, ошибки."""
import json
import unittest

from asterisk_bridge.crm.client import CrmClient, CrmError


class FakeTransport:
    def __init__(self, status=200, body=b'{"resp_status":"ok","error":""}', exc=None):
        self.status = status
        self.body = body
        self.exc = exc
        self.requests = []

    def __call__(self, url, body, timeout):
        self.requests.append((url, body, timeout))
        if self.exc is not None:
            raise self.exc
        return self.status, self.body


class CrmClientTest(unittest.TestCase):
    def test_posts_json_with_crmkey(self):
        transport = FakeTransport(body=json.dumps({"resp_status": "ok", "to_ext": "101"}).encode())
        client = CrmClient("http://crm.local", "secret-key", transport=transport)
        response = client.send_event({"event": "inbound_start", "call_id": "1.1"})
        self.assertEqual("101", response["to_ext"])
        url, body, timeout = transport.requests[0]
        self.assertIn("/calls/events?crmkey=secret-key", url)
        self.assertEqual({"event": "inbound_start", "call_id": "1.1"}, json.loads(body))
        self.assertGreater(timeout, 0)

    def test_error_body_included(self):
        client = CrmClient("http://crm.local", "k",
                           transport=lambda url, body, timeout: (500, b'{"error":"boom"}'))
        with self.assertRaises(CrmError) as ctx:
            client.send_event({"event": "x"})
        self.assertIn("boom", str(ctx.exception))

    def test_custom_events_path(self):
        transport = FakeTransport()
        client = CrmClient("http://crm.local", "k", transport=transport,
                           events_path="/content/pbx/asteriskapi/events.php")
        client.send_event({"event": "x"})
        self.assertIn("/content/pbx/asteriskapi/events.php?crmkey=k",
                      transport.requests[0][0])

    def test_base_url_trailing_slash(self):
        transport = FakeTransport()
        client = CrmClient("http://crm.local/", "k", transport=transport)
        client.send_event({"event": "x"})
        self.assertIn("http://crm.local/calls/events", transport.requests[0][0])

    def test_http_error_raises(self):
        client = CrmClient("http://crm.local", "k", transport=FakeTransport(status=500))
        with self.assertRaises(CrmError):
            client.send_event({"event": "x"})

    def test_invalid_json_raises(self):
        client = CrmClient("http://crm.local", "k", transport=FakeTransport(body=b"not json"))
        with self.assertRaises(CrmError):
            client.send_event({"event": "x"})

    def test_timeout_raises(self):
        client = CrmClient(
            "http://crm.local", "k", transport=FakeTransport(exc=TimeoutError("slow"))
        )
        with self.assertRaises(CrmError):
            client.send_event({"event": "x"})

    def test_resp_status_error_is_returned(self):
        body = json.dumps({"resp_status": "error", "error": "bad"}).encode()
        client = CrmClient("http://crm.local", "k", transport=FakeTransport(body=body))
        self.assertEqual("error", client.send_event({"event": "x"})["resp_status"])


if __name__ == "__main__":
    unittest.main()
