import unittest
import numpy as np
import cv2
from auto_leaf import analyze_auto_leaves

class AutoLeafTest(unittest.TestCase):
    def test_black_image_inconclusive(self):
        result,layers=analyze_auto_leaves(np.zeros((240,320,3),np.uint8))
        self.assertEqual(result['diagnosis'],'no_concluyente')
        self.assertEqual(result['observation_status'],'no_concluyente')
        self.assertIn('auto_leaf_overlay.png',layers)

    def test_synthetic_leaf_colored_anomaly(self):
        img=np.full((400,500,3), (110,110,110),np.uint8)
        cv2.ellipse(img,(230,195),(135,43),-30,0,360,(35,175,40),-1)
        cv2.circle(img,(214,188),18,(25,170,235),-1)
        result,layers=analyze_auto_leaves(img)
        self.assertGreaterEqual(result['region_count'],1)
        self.assertTrue(any(r['visual_variation_boxes'] for r in result['regions']))
        self.assertEqual(result['diagnosis'],'no_concluyente')
        self.assertEqual(layers['auto_leaf_overlay.png'].shape,img.shape)

    def test_no_pathology_asserted(self):
        im=np.full((200,300,3),(40,160,35),np.uint8)
        result,_=analyze_auto_leaves(im)
        self.assertFalse('disease_name' in result)
        self.assertEqual(result['diagnosis'],'no_concluyente')

if __name__=='__main__': unittest.main()
