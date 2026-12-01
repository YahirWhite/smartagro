import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mvp_runner import multipart,safe_summary
class UnitTests(unittest.TestCase):
    def test_multipart(self):
        data,ctype=multipart({'plants_json':'{"plants":[]}'}, [('file','x.jpg','image/jpeg',b'abcdef')])
        self.assertIn(b'plants_json',data)
        self.assertIn(b'abcdef',data)
        self.assertIn(b'filename="x.jpg"',data)
        self.assertIn('boundary=',ctype)
    def test_summary_refuses_diagnosis(self):
        s=safe_summary({'version':'0.4.0','plants':[{'candidate_count':2}],'diagnosis':'no_concluyente'},{'ok':True})
        self.assertEqual(s['diagnosis'],'no_concluyente')
        self.assertFalse(s['ready_for_field_decisions'])
        self.assertEqual(s['vision']['candidate_count'],2)
    def test_empty_vision(self):
        s=safe_summary({},None)
        self.assertEqual(s['vision']['plant_count'],0)
        self.assertFalse(s['agriculturist']['available'])
if __name__=='__main__': unittest.main()
