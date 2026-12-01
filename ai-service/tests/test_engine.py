import unittest
from unittest.mock import patch
import engine
from engine import analyze,validate
class TestAgro(unittest.TestCase):
 def payload(self,**values):return {'device_id':'baliza-01','parcel_id':'parcela-01','measurements':values}
 def test_dry(self):
  r=analyze(self.payload(soil_moisture_pct=18,temperature_c=32))
  self.assertEqual(r['level'],'high'); self.assertEqual(r['alerts'][0]['code'],'SOIL_DRY')
  self.assertFalse(r['model_used'])
 def test_model_used_flag(self):
  with patch.object(engine,'ollama_explanation',return_value='Resumen LLM'):
   r=analyze(self.payload(soil_moisture_pct=50))
   self.assertTrue(r['model_used'])
   self.assertEqual(r['farmer_message'],'Resumen LLM')
 def test_normal(self):
  r=analyze(self.payload(soil_moisture_pct=50,temperature_c=28))
  self.assertEqual(r['alerts'],[]); self.assertEqual(r['level'],'ok')
 def test_invalid(self):
  with self.assertRaises(ValueError):validate(self.payload(humidity_rh=130))
 def test_bool(self):
  with self.assertRaises(ValueError):validate(self.payload(soil_moisture_pct=True))
 def test_humidity(self):
  self.assertEqual(analyze(self.payload(humidity_rh=92))['alerts'][0]['code'],'AIR_HUMID')
if __name__=='__main__':unittest.main()
