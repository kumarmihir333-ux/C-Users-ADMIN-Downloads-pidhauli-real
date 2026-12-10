import io
import unittest

from openpyxl import load_workbook

from app import app


class SatelliteExportTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_field_map_offers_local_sample_pack_controls(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="sampleDistrict"', response.data)
        self.assertIn(b'id="addSampleField"', response.data)
        self.assertIn(b'id="exportSamplePack"', response.data)

    def test_xlsx_download_contains_separate_analysis_sheets(self):
        response = self.client.post('/api/satellite/export.xlsx', json={
            'sheets': [
                {'name': 'Summary', 'rows': [['Metric', 'Value'], ['Mean NDVI', 0.42]]},
                {'name': 'Observations', 'rows': [['Date', 'NDVI'], ['2026-11-12', 0.31]]},
            ]
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertIn(
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            response.mimetype,
        )
        workbook = load_workbook(io.BytesIO(response.data), read_only=True, data_only=True)
        self.assertEqual(workbook.sheetnames, ['Summary', 'Observations'])
        self.assertEqual(workbook['Summary']['B2'].value, 0.42)

    def test_xlsx_export_keeps_formula_like_text_inert(self):
        response = self.client.post('/api/satellite/export.xlsx', json={
            'sheets': [
                {'name': 'Summary', 'rows': [['Metric', 'Value'], ['Label', '=1+1']]}
            ]
        })

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(io.BytesIO(response.data), read_only=True, data_only=False)
        self.assertEqual(workbook['Summary']['B2'].value, "'=1+1")

    def test_xlsx_export_rejects_invalid_sheets(self):
        response = self.client.post('/api/satellite/export.xlsx', json={'sheets': []})

        self.assertEqual(response.status_code, 400)
        self.assertIn('error', response.get_json())


if __name__ == '__main__':
    unittest.main()
