import unittest
from config.settings import load
from communication.protocol import ring_position
from vision.ring import select_trio


class TestRing(unittest.TestCase):
    def test_middle(self):
        cfg = load()["ring"]
        a,b,c,d = [(x, 300, 56) for x in (60,240,420,600)]
        self.assertEqual(select_trio([b,c,a],cfg), (a,b,c))
        self.assertIsNone(select_trio([b,c],cfg))
        self.assertIsNone(select_trio([a,b,c,d],cfg))
        self.assertIsNone(select_trio([a,(240,360,56),c],cfg))

    def test_packet(self):
        self.assertEqual(ring_position(400,300), bytes.fromhex("66 05 01 90 01 2c 77"))
        with self.assertRaises(ValueError):
            ring_position(-1, 300)
