import struct
import unittest
from unittest.mock import patch

from PIL import Image

from ledbadge import core


def _make_reply(command, index=1, payload=b"\x00", total=64, count=1):
    b = bytearray(64)
    struct.pack_into(">2sHHHB", b, 0, b"HD", total, count, index, command)
    b[9:9 + len(payload)] = payload
    struct.pack_into(">H", b, 61, sum(b[:61]) & 65535)
    b[63] = 0xAA
    return bytes(b)


class FakeHidDevice:
    def __init__(self, replies):
        self.replies = list(replies)
        self.writes = []
        self.closed = False

    def open_path(self, path):
        self.path = path

    def write(self, data):
        self.writes.append(bytes(data))
        return len(data)

    def read(self, size, timeout_ms=0):
        if timeout_ms == 1:
            return b""
        return self.replies.pop(0) if self.replies else b""

    def close(self):
        self.closed = True


class FakeHidModule:
    def __init__(self, devices, fake_dev=None):
        self._devices = devices
        self._fake_dev = fake_dev

    def enumerate(self, vid, pid):
        return [d for d in self._devices if d["vendor_id"] == vid and d["product_id"] == pid]

    def device(self):
        return self._fake_dev


class HDSmartTests(unittest.TestCase):
    def test_frame_layout_and_checksum(self):
        pkt = core.hdsmart_frame(3, b"0")
        self.assertEqual(len(pkt), 65)
        self.assertEqual(pkt[0], 0)
        body = pkt[1:]
        self.assertEqual(body[:2], b"HD")
        self.assertEqual(struct.unpack_from(">HHHB", body, 2), (1, 1, 1, 3))
        self.assertEqual(body[9:10], b"0")
        self.assertEqual(struct.unpack_from(">H", body, 61)[0], sum(body[:61]) & 65535)
        self.assertEqual(body[63], 0xAA)

    def test_validate_reply(self):
        ok = _make_reply(3, 1, b"\x00\x2c\x0b")
        parsed = core.hdsmart_validate_reply(ok, 3, 1)
        self.assertEqual((parsed[10], parsed[11]), (44, 11))
        # Leading report ID 0 is stripped
        self.assertEqual(core.hdsmart_validate_reply(b"\x00" + ok, 3, 1), parsed)
        # Stale reply returns None
        stale = _make_reply(0, 2, b"\x00")
        self.assertIsNone(core.hdsmart_validate_reply(stale, 3, 1))
        # Bad checksum raises
        bad = bytearray(ok)
        bad[10] ^= 0xFF
        with self.assertRaises(core.BadgeError):
            core.hdsmart_validate_reply(bytes(bad), 3, 1)
        # Non-zero status raises
        rej = _make_reply(0, 1, b"\x01")
        with self.assertRaises(core.BadgeError):
            core.hdsmart_validate_reply(rej, 0, 1)

    def test_pack_hdsmart_bitmap_active_low_msb_left(self):
        im = Image.new("1", (9, 11), 0)
        im.putpixel((0, 0), 1)
        im.putpixel((8, 10), 1)
        packed = core.pack_hdsmart_bitmap(im)
        self.assertEqual(len(packed), 22)
        self.assertEqual(packed[0], 0x7F)
        self.assertEqual(packed[21], 0x7F)
        self.assertTrue(all(b == 0xFF for b in packed[1:21]))

    def test_build_hdsmart_payload(self):
        msgs = [
            core.Message(text="HI!", mode="fixed", speed=5, blink=True),
            core.Message(text="BYE", mode="left", speed=3, blink=False),
        ]
        payload = core.build_hdsmart_payload(msgs)
        self.assertEqual(payload[0], core.WIDTH)
        self.assertEqual(payload[49], 2)
        total_len = struct.unpack_from(">H", payload, 47)[0]
        self.assertEqual(len(payload), total_len + len(core.HDSMART_ATLAS))
        off0 = struct.unpack_from(">I", payload, 50)[0]
        off1 = struct.unpack_from(">I", payload, 54)[0]
        self.assertEqual(off0, 100)
        self.assertGreater(off1, off0 + 35)
        self.assertEqual(payload[off0 + 2:off0 + 6], bytes([0, 5, 3, 1]))
        self.assertEqual(payload[off0 + 6], 0)
        self.assertEqual(payload[off1 + 2:off1 + 6], bytes([3, 3, 0, 0]))
        self.assertTrue(payload.endswith(core.HDSMART_ATLAS))

    def test_build_hdsmart_payload_enables_ants_border(self):
        payload = core.build_hdsmart_payload([core.Message(text="HI!", mode="fixed", frame="ants")])
        off0 = struct.unpack_from(">I", payload, 50)[0]
        self.assertEqual(payload[off0 + 6:off0 + 8], bytes([1, 5]))

    def test_build_hdsmart_payload_chunks_wide_bitmaps_by_44px(self):
        # "Moi Olli!" renders wider than 44px; HDSmart reads 44px (6-bank) chunks.
        msg = core.Message(text="Moi Olli!", mode="left", speed=4)
        bmp, _ = core.render_message(msg)
        self.assertGreater(bmp.width, core.WIDTH)
        self.assertLessEqual(bmp.width, 2 * core.WIDTH)

        payload = core.build_hdsmart_payload([msg])
        off0 = struct.unpack_from(">I", payload, 50)[0]
        img_len, img_w, _ = struct.unpack_from(">HHB", payload, off0 + 30)
        self.assertEqual(img_w, 2 * core.WIDTH)
        self.assertEqual(img_len, 5 + 2 * 6 * core.HEIGHT)
        # Pixel at logical x=44 must be placed at chunk 1, x=0 (MSB of byte 66 + y).
        bits = payload[off0 + 35:off0 + 35 + 2 * 6 * core.HEIGHT]
        for y in range(core.HEIGHT):
            lit_in_chunk1 = not (bits[66 + y] & 0x80)
            self.assertEqual(lit_in_chunk1, bool(bmp.getpixel((44, y))))

    def test_find_device_prefers_wang_and_filters_hdsmart(self):
        hdsmart_dev = {
            "vendor_id": 0x0483,
            "product_id": 0x5750,
            "interface_number": 0,
            "usage_page": 0x8C,
            "path": b"DevSrvsID:hdsmart",
        }
        wrong_usage = dict(hdsmart_dev, usage_page=0x01, path=b"DevSrvsID:wrong")
        with patch.object(core, "IS_LINUX", False), patch.object(
            core, "_hidapi", return_value=FakeHidModule([wrong_usage, hdsmart_dev])
        ):
            self.assertEqual(core.find_device(), "DevSrvsID:hdsmart")
            self.assertEqual(core.device_protocol("DevSrvsID:hdsmart"), "hdsmart")

        wang_dev = {
            "vendor_id": 0x0416,
            "product_id": 0x5020,
            "path": b"DevSrvsID:wang",
        }
        with patch.object(core, "IS_LINUX", False), patch.object(
            core, "_hidapi", return_value=FakeHidModule([hdsmart_dev, wang_dev])
        ):
            self.assertEqual(core.find_device(), "DevSrvsID:wang")
            self.assertEqual(core.device_protocol("DevSrvsID:wang"), "wang")

    def test_send_messages_uses_hdsmart_exchange(self):
        hdsmart_dev = {
            "vendor_id": 0x0483,
            "product_id": 0x5750,
            "interface_number": 0,
            "usage_page": 0x8C,
            "path": b"DevSrvsID:hdsmart",
        }
        msgs = [core.Message(text="HI!", mode="fixed", speed=4)]
        expected_payload = core.build_hdsmart_payload(msgs)
        count = (len(expected_payload) + 51) // 52
        replies = [_make_reply(3, 1, b"\x00\x2c\x0b")] + [
            _make_reply(0, i + 1, b"\x00") for i in range(count)
        ]
        fake_dev = FakeHidDevice(replies)
        with patch.object(core, "IS_LINUX", False), patch.object(
            core, "_hidapi", return_value=FakeHidModule([hdsmart_dev], fake_dev)
        ):
            device, sent_bytes = core.send_messages(msgs, brightness=100)
        self.assertEqual(device, "DevSrvsID:hdsmart")
        self.assertEqual(sent_bytes, len(expected_payload))
        self.assertEqual(len(fake_dev.writes), 1 + count)
        self.assertTrue(fake_dev.closed)
        self.assertEqual(fake_dev.writes[0], core.hdsmart_frame(3, b"0"))

    def test_send_messages_clears_before_hdsmart_scroll(self):
        hdsmart_dev = {
            "vendor_id": 0x0483,
            "product_id": 0x5750,
            "interface_number": 0,
            "usage_page": 0x8C,
            "path": b"DevSrvsID:hdsmart",
        }
        msgs = [core.Message(text="HI!", mode="left", speed=4)]
        blank_payload = core.build_hdsmart_payload([core.Message(text=" ", mode="fixed", speed=4)])
        real_payload = core.build_hdsmart_payload(msgs)
        blank_count = (len(blank_payload) + 51) // 52
        real_count = (len(real_payload) + 51) // 52
        replies = (
            [_make_reply(3, 1, b"\x00\x2c\x0b")]
            + [_make_reply(0, i + 1, b"\x00") for i in range(blank_count)]
            + [_make_reply(3, 1, b"\x00\x2c\x0b")]
            + [_make_reply(0, i + 1, b"\x00") for i in range(real_count)]
        )
        fake_dev = FakeHidDevice(replies)
        with patch.object(core, "IS_LINUX", False), patch.object(
            core, "_hidapi", return_value=FakeHidModule([hdsmart_dev], fake_dev)
        ), patch.object(core.time, "sleep") as sleep_mock:
            device, sent_bytes = core.send_messages(msgs, brightness=100)
        self.assertEqual(device, "DevSrvsID:hdsmart")
        self.assertEqual(sent_bytes, len(real_payload))
        self.assertEqual(len(fake_dev.writes), 1 + blank_count + 1 + real_count)
        sleep_mock.assert_called_once_with(1.5)


if __name__ == "__main__":
    unittest.main()
