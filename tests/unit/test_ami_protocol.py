"""Тесты AMI-протокола: рамки, поля, действия."""
import unittest

from asterisk_bridge.ami.protocol import format_action, parse_block, split_frames


class ParseBlockTest(unittest.TestCase):
    def test_simple_event(self):
        block = "Event: DialBegin\r\nChannel: PJSIP/lab-00000000\r\nUniqueid: 1700000000.1\r\n"
        parsed = parse_block(block)
        self.assertEqual("DialBegin", parsed["Event"])
        self.assertEqual("1700000000.1", parsed["Uniqueid"])

    def test_value_with_colon(self):
        parsed = parse_block("Event: X\r\nData: a: b\r\n")
        self.assertEqual("a: b", parsed["Data"])

    def test_lf_only(self):
        parsed = parse_block("Event: X\nKey: value\n")
        self.assertEqual("X", parsed["Event"])
        self.assertEqual("value", parsed["Key"])

    def test_empty(self):
        self.assertEqual({}, parse_block(""))
        self.assertEqual({}, parse_block("\r\n\r\n"))

    def test_ignores_lines_without_separator(self):
        parsed = parse_block("Event: X\r\nmumbo jumbo\r\n")
        self.assertEqual({"Event": "X"}, parsed)

    def test_strips_spaces_around_value(self):
        self.assertEqual("v", parse_block("Key:   v  \r\n")["Key"])


class SplitFramesTest(unittest.TestCase):
    def test_two_frames_and_remainder(self):
        buf = "Event: A\r\nX: 1\r\n\r\nEvent: B\r\nX: 2\r\n\r\nEvent: C\r\nX"
        frames, rest = split_frames(buf)
        self.assertEqual(2, len(frames))
        self.assertIn("Event: A", frames[0])
        self.assertIn("Event: B", frames[1])
        self.assertTrue(rest.startswith("Event: C"))

    def test_lf_only(self):
        frames, rest = split_frames("Event: A\nX: 1\n\nEvent: B\n")
        self.assertEqual(1, len(frames))
        self.assertIn("Event: B", rest)

    def test_no_complete_frame(self):
        frames, rest = split_frames("Event: A\r\n")
        self.assertEqual([], frames)
        self.assertEqual("Event: A\r\n", rest)


class FormatActionTest(unittest.TestCase):
    def test_login(self):
        data = format_action("Login", Username="bridge", Secret="p@ss")
        self.assertEqual(b"Action: Login\r\nUsername: bridge\r\nSecret: p@ss\r\n\r\n", data)

    def test_ping(self):
        self.assertEqual(b"Action: Ping\r\n\r\n", format_action("Ping"))


if __name__ == "__main__":
    unittest.main()
