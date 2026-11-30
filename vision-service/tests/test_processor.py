import unittest
import numpy as np
from processor import analyze_image, parse_roi

class TestProcessor(unittest.TestCase):
    def test_green_field(self):
        bgr = np.zeros((80, 100, 3), np.uint8)
        bgr[:] = (25, 180, 35)
        report, layers = analyze_image(bgr)
        self.assertGreater(report['metrics']['green_cover_percent_heuristic'], 95)
        self.assertEqual(report['assessment']['diagnosis'], 'no_concluyente')
        self.assertIn('vari_map.png', layers)

    def test_black_area_does_not_crash(self):
        report, _ = analyze_image(np.zeros((20,20,3), np.uint8))
        self.assertEqual(report['metrics']['green_cover_percent_heuristic'], 0)
        self.assertIsNone(report['metrics']['vari_mean_on_green'])

    def test_roi_limits_region(self):
        img = np.zeros((80, 100, 3), dtype=np.uint8)
        img[:, :50] = (25, 180, 35)
        img[:, 50:] = (100, 100, 100)
        report, _ = analyze_image(img, '0,0,0.5,1')
        self.assertGreater(report['metrics']['green_cover_percent_heuristic'], 95)

    def test_bad_roi(self):
        with self.assertRaises(ValueError):
            parse_roi('0.9,0,0.2,1', 100, 100)

if __name__ == '__main__':
    unittest.main()
