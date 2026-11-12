"""Serve the built interface and existing API from one origin."""
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from backend.main import create_app
from backend.research_demo import register_demo
from backend.spatial_trial import register_spatial_trial
from backend.ensemble_model import register_ensemble
from backend.contract_paths import configure_contract_paths

DIST = Path(__file__).resolve().parents[1] / 'frontend/dist'


def create_web_app(frontend_dir=None, enable_demo=True, enable_trial=None, trial_loader=None,
                   enable_ensemble=None, ensemble_loader=None, **api_options):
    configure_contract_paths()
    folder = Path(frontend_dir) if frontend_dir is not None else DIST
    if not (folder / 'index.html').is_file():
        raise RuntimeError('먼저 frontend 폴더에서 npm run build를 실행하세요.')
    application = create_app(**api_options)
    if enable_demo:
        register_demo(application)
    trial_enabled = enable_demo if enable_trial is None else enable_trial
    if trial_enabled:
        register_spatial_trial(application, **({'loader': trial_loader} if trial_loader is not None else {}))
    if (trial_enabled if enable_ensemble is None else enable_ensemble):
        register_ensemble(application, **({'loader': ensemble_loader} if ensemble_loader is not None else {}))
    # API routes are registered first; only the built public directory is served.
    application.mount('/', StaticFiles(directory=folder, html=True), name='web')
    return application
