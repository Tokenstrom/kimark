"""Tests for the metadata layer. They need only the standard library (the image test is skipped without Pillow)."""
import struct
import unittest

import kimark

# Smallest useful JPEG skeleton: SOI, JFIF APP0, EOI
JPEG = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\xff\xd9"
MP3_FRAME = b"\xff\xfb\x90\x00" + b"\x00" * 64


class Metadata(unittest.TestCase):
    def test_xmp_escapes_tool_name(self):
        packet = kimark.xmp('A "quoted" <tool> & more', site="example.org").decode()
        self.assertIn(kimark.SOURCE_TYPE, packet)
        self.assertNotIn("<tool>", packet)
        import xml.dom.minidom
        xml.dom.minidom.parseString(packet.split("?>", 1)[1].rsplit("<?xpacket", 1)[0])   # well-formed XML

    def test_mp3_gets_id3_tag_and_keeps_audio(self):
        out = kimark.mark_mp3(MP3_FRAME, tool="Test TTS", title="Hällo")
        self.assertTrue(out.startswith(b"ID3\x03"))
        self.assertTrue(out.endswith(MP3_FRAME))
        self.assertTrue(kimark.has_metadata(out))
        self.assertIn(b"AI_GENERATED\x00true", out)

    def test_mp3_replaces_old_tag(self):
        once = kimark.mark_mp3(MP3_FRAME, tool="A")
        twice = kimark.mark_mp3(once, tool="A")
        self.assertEqual(once, twice)
        self.assertEqual(twice.count(b"ID3\x03"), 1)

    def test_jpeg_xmp_inserted_after_jfif(self):
        out = kimark.jpeg_add_xmp(JPEG, tool="Test")
        self.assertTrue(out.startswith(JPEG[:20] + b"\xff\xe1"))
        self.assertTrue(out.endswith(b"\xff\xd9"))
        self.assertTrue(kimark.has_metadata(out))
        self.assertEqual(kimark.jpeg_add_xmp(out), out)          # already marked: unchanged
        self.assertEqual(kimark.jpeg_add_xmp(b"not a jpeg"), b"not a jpeg")

    def test_mark_file_in_place(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name, raw in (("a.jpg", JPEG), ("a.mp3", MP3_FRAME)):
                path = os.path.join(d, name)
                open(path, "wb").write(raw)
                kimark.mark_file(path, tool="Test")
                data = open(path, "rb").read()
                self.assertTrue(kimark.has_metadata(data), name)
                self.assertGreater(len(data), len(raw))

    def test_save_image_formats(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        import io
        img = Image.new("RGB", (16, 16), "red")
        for fmt in ("JPEG", "PNG", "WEBP"):
            buf = io.BytesIO()
            kimark.save_image(img, buf, fmt, tool="Test")
            self.assertTrue(kimark.has_metadata(buf.getvalue()), fmt)


if __name__ == "__main__":
    unittest.main()
