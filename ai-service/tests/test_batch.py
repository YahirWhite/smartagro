import unittest
from batch_telemetry import analyze_batch

class TestBatch(unittest.TestCase):
    def sample(self):
        return {'proyecto':'AgroAlerta','version_esquema':'1.0.0',
          'payload_baliza_climatica':{'nodo_id':'baliza_clima_01','tipo_nodo':'climatica','telemetria':{'temp_ambiente_promedio_c':24.55,'humedad_relativa_promedio_pct':68.5,'presion_barometrica_hpa':878.4},'estado_sistema':{'bateria_pct':94}},
          'payload_baliza_suelo':{'nodo_id':'baliza_suelo_01','tipo_nodo':'suelo','telemetria':{'humedad_capacitiva_pct':76.5,'temp_suelo_c':22.1,'conductividad_ec_us_cm':850.0},'estado_sistema':{'bateria_pct':88}},
          'payload_nodo_dron':{'nodo_id':'dron_sonda_01','tipo_nodo':'dron_contacto','telemetria_contacto':{'humedad_suelo_pct':18.2,'temp_suelo_c':28.7,'micro_riego_activado':True},'estado_sistema':{'bateria_pct':76}}}
    def test_all_three(self):
        r=analyze_batch(self.sample())
        self.assertEqual(r['node_count'],3)
        self.assertEqual(r['level'],'high')
        self.assertEqual(r['nodes'][2]['alerts'][0]['code'],'SOIL_DRY')
        self.assertEqual(r['nodes'][1]['telemetria_original']['conductividad_ec_us_cm'],850)
        self.assertTrue(r['nodes'][2]['telemetria_original']['micro_riego_activado'])
    def test_partial(self):
        doc=self.sample();del doc['payload_baliza_climatica'];del doc['payload_nodo_dron']
        self.assertEqual(analyze_batch(doc)['node_count'],1)
    def test_bad_battery(self):
        doc=self.sample();doc['payload_baliza_suelo']['estado_sistema']['bateria_pct']=120
        with self.assertRaises(ValueError):analyze_batch(doc)
    def test_missing_nodes(self):
        with self.assertRaises(ValueError):analyze_batch({'proyecto':'AgroAlerta','version_esquema':'1.0.0'})
    def test_bad_project(self):
        doc=self.sample();doc['proyecto']='Otro'
        with self.assertRaises(ValueError):analyze_batch(doc)
if __name__=='__main__': unittest.main()
