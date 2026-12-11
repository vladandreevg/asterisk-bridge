"""AMI action: ответ ищется среди событий, а не берётся первым сообщением."""
import asyncio
import unittest

from asterisk_bridge.ami.client import AmiClient


class FakeWriter:
    def write(self, _data):
        return None

    async def drain(self):
        return None


class ActionSkipsEventsTest(unittest.TestCase):
    def test_skips_event_until_response(self):
        client = AmiClient("127.0.0.1", 5038, "u", "p")
        client._writer = FakeWriter()  # type: ignore[assignment]
        messages = [
            {"Event": "Newchannel", "Channel": "PJSIP/1"},
            {"Event": "DialBegin", "Channel": "PJSIP/1"},
            {"Response": "Success", "Message": "Originate successfully queued"},
        ]

        async def fake_read():
            return messages.pop(0)

        client._read_message = fake_read  # type: ignore[method-assign]
        response = asyncio.run(client.action("Originate", Channel="Local/101@from-internal"))
        self.assertEqual("Success", response["Response"])
        self.assertEqual(0, len(messages))  # два события и ответ прочитаны


if __name__ == "__main__":
    unittest.main()
