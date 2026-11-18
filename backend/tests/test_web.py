"""Verify that the same-origin site serves its build and the real prediction API."""
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.web import create_web_app


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder/'index.html').write_text('<html lang="ko"><body>site fixture</body></html>')
        (self.folder/'assets').mkdir()
        (self.folder/'assets/app.js').write_text('console.log("fixture")')

    def test_built_site_assets_and_real_api_share_one_server(self):
        with TestClient(create_web_app(self.folder,enable_demo=False)) as client:
            self.assertEqual(client.get('/').status_code,200)
            self.assertIn('site fixture',client.get('/').text)
            self.assertEqual(client.get('/assets/app.js').status_code,200)
            self.assertEqual(client.get('/health').status_code,200)
            self.assertEqual(client.post('/predict',json={'area':84.5,'floor':10,'built_year':2015}).status_code,200)
            self.assertEqual(client.get('/apartments').json()['total'],189)

    def test_public_mode_serves_only_location_free_routes(self):
        from unittest.mock import patch
        sentinel = object()
        with patch.dict('os.environ', {'ECONMETRICS_PUBLIC': '1'}):
            app = create_web_app(self.folder, ensemble_loader=lambda: sentinel)
            paths = {route.path for route in app.routes}
            self.assertIn('/api/v1/ensemble/predictions', paths)
            self.assertIn('/api/v1/rankings', paths)
            self.assertNotIn('/api/v1/predictions', paths)  # school/bus spatial trial
            self.assertNotIn('/demo/predict', paths)
            with self.assertRaisesRegex(RuntimeError, 'restricted location'):
                create_web_app(self.folder, enable_trial=True)

    def test_unbuilt_site_has_clear_startup_failure(self):
        (self.folder/'index.html').unlink()
        with self.assertRaisesRegex(RuntimeError,'npm run build'): create_web_app(self.folder)

    def test_only_public_build_is_served(self):
        with TestClient(create_web_app(self.folder,enable_demo=False)) as client:
            for path in ['/.env','/backend/model.pkl','/.work/','/assets/missing.js','/..%2Fbackend/model.pkl']:
                with self.subTest(path=path): self.assertEqual(client.get(path).status_code,404)

    def test_site_remains_visible_but_failed_model_never_returns_a_price(self):
        with TestClient(create_web_app(self.folder,enable_demo=False,model_path=self.folder/'missing.pkl')) as client:
            self.assertEqual(client.get('/').status_code,200)
            result=client.post('/predict',json={'area':84.5,'floor':10,'built_year':2015})
            self.assertEqual(result.status_code,503)
            self.assertNotIn('predicted_price',result.json())


if __name__=='__main__': unittest.main()
