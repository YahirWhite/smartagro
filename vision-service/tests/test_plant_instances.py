import unittest
import numpy as np
from plant_instances import check_box, leaf_color_metrics, mask_iou, pick_proposals
from segmentation_metrics import scores

class SegmentationTests(unittest.TestCase):
    def test_box(self):
        self.assertEqual(check_box([1,2,10,15],100,100),(1,2,10,15))
    def test_invalid_box(self):
        with self.assertRaises(ValueError): check_box([8,2,1,15],100,100)
    def test_iou(self):
        a=np.zeros((10,10),bool); a[:5,:5]=True
        self.assertEqual(mask_iou(a,a),1.)
    def test_dice(self):
        a=np.zeros((8,8),bool); a[1:3,1:3]=True
        self.assertEqual(scores(a,a)['dice'],1.)
    def test_no_candidates(self):
        black=np.zeros((64,64,3),np.uint8)
        m=np.zeros((64,64),bool);m[5:20,5:20]=True
        self.assertEqual(pick_proposals([m],black),[])
    def test_color_metrics(self):
        green=np.zeros((32,32,3),np.uint8); green[:]=(0,255,0)
        stats=leaf_color_metrics(green,np.ones((32,32),bool))
        self.assertGreater(stats['greenish_percent'],99.)

if __name__=='__main__': unittest.main()
