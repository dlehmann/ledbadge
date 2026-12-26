import unittest

from ledbadge import core


class PixelFontAndThresholdTests(unittest.TestCase):
    def test_pixel_font_renders_crisp_ascii_and_finnish(self):
        msg = core.Message(text="Moi Olli! ÄÖÅäöå", font=core.PIXEL_FONT_NAME, mode="left")
        img, size = core.render_message(msg)
        self.assertEqual(img.height, core.HEIGHT)
        self.assertEqual(size, 7)
        self.assertGreater(img.width, 40)
        # Rows 0 and 10 stay clean when bordered.
        msg_ants = core.Message(text="Moro, poro!", font=core.PIXEL_FONT_NAME, frame="ants")
        img_ants, _ = core.render_message(msg_ants)
        for x in range(img_ants.width):
            self.assertEqual(img_ants.getpixel((x, 0)), 0)
            self.assertEqual(img_ants.getpixel((x, core.HEIGHT - 1)), 0)

    def test_pixel_font_spacing_widens_output(self):
        m0 = core.Message(text="HI", font=core.PIXEL_FONT_NAME, spacing=0)
        m2 = core.Message(text="HI", font=core.PIXEL_FONT_NAME, spacing=2)
        w0 = core.render_message(m0)[0].width
        w2 = core.render_message(m2)[0].width
        self.assertEqual(w2 - w0, 2)

    def test_threshold_controls_stroke_thickness(self):
        thin = core.render_text("Hello", size=10, threshold=200)[0]
        thick = core.render_text("Hello", size=10, threshold=60)[0]
        thin_lit = sum(thin.getdata())
        thick_lit = sum(thick.getdata())
        self.assertGreater(thick_lit, thin_lit)

    def test_message_threshold_validation(self):
        m = core.Message(text="OK", threshold=128)
        m.validate()
        with self.assertRaises(core.BadgeError):
            core.Message(text="OK", threshold=300).validate()
        with self.assertRaises(core.BadgeError):
            core.Message(text="OK", threshold=-1).validate()


if __name__ == "__main__":
    unittest.main()
