"""Тесты решения Stasis-хука: to_ext, отсутствие to_ext, ошибка CRM."""
import asyncio
import unittest

from asterisk_bridge.app.router import StasisRouter
from asterisk_bridge.crm.client import CrmError


class FakeCrm:
    def __init__(self, response=None, exc=None):
        self.response = response or {"resp_status": "ok", "error": ""}
        self.exc = exc
        self.sent = []

    def send_event(self, payload):
        self.sent.append(payload)
        if self.exc is not None:
            raise self.exc
        return self.response


class FakeAri:
    def __init__(self):
        self.actions = []

    async def set_variable(self, channel_id, name, value):
        self.actions.append(("set_variable", channel_id, name, value))

    async def continue_in_dialplan(self, channel_id):
        self.actions.append(("continue", channel_id))


CHANNEL = {
    "id": "1796719044.24",
    "name": "Local/101@from-trunk-00000001;1",
    "caller": {"number": "79000000000", "name": ""},
    "dialplan": {"exten": "74959898533", "context": "from-trunk"},
}


class RouterTest(unittest.TestCase):
    def run_router(self, router, channel=CHANNEL, args=None):
        asyncio.run(router.on_stasis_start(channel, args or ["74959898533"]))

    def test_inbound_start_payload(self):
        crm = FakeCrm()
        router = StasisRouter(crm=crm, ari=FakeAri())
        self.run_router(router)
        payload = crm.sent[0]
        self.assertEqual("inbound_start", payload["event"])
        self.assertEqual("call_start", payload["event_type"])
        self.assertEqual("inbound", payload["call_direction"])
        self.assertEqual("79000000000", payload["call_cid_num"])
        self.assertEqual("74959898533", payload["call_callee_num"])
        self.assertEqual("74959898533", payload["did"])
        self.assertEqual("1796719044.24", payload["call_id"])

    def test_to_ext_sets_variable_and_continues(self):
        ari = FakeAri()
        router = StasisRouter(crm=FakeCrm({"resp_status": "ok", "to_ext": "101"}), ari=ari)
        self.run_router(router)
        self.assertEqual(
            [("set_variable", "1796719044.24", "CRM_TO_EXT", "101"),
             ("continue", "1796719044.24")],
            ari.actions,
        )

    def test_empty_to_ext_only_continues(self):
        ari = FakeAri()
        router = StasisRouter(crm=FakeCrm({"resp_status": "ok", "to_ext": ""}), ari=ari)
        self.run_router(router)
        self.assertEqual([("continue", "1796719044.24")], ari.actions)

    def test_crm_error_falls_back_to_dialplan(self):
        ari = FakeAri()
        router = StasisRouter(crm=FakeCrm(exc=CrmError("down")), ari=ari)
        self.run_router(router)
        self.assertEqual([("continue", "1796719044.24")], ari.actions)

    def test_registers_inbound_call_in_mapper(self):
        crm = FakeCrm({"resp_status": "ok", "to_ext": "101"})
        router = StasisRouter(crm=crm, ari=FakeAri())
        self.run_router(router)
        self.assertIn("1796719044.24", router.mapper.calls)
        self.assertEqual("inbound", router.mapper.calls["1796719044.24"].direction)


if __name__ == "__main__":
    unittest.main()
