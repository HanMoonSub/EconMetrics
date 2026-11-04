"""Serve the built interface and existing API from one origin."""
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from backend.main import create_app
from backend.research_demo import register_demo

DIST = Path(__file__).resolve().parents[1] / 'frontend/dist'


def create_web_app(frontend_dir=None, enable_demo=True, **api_options):
    folder = Path(frontend_dir) if frontend_dir is not None else DIST
    if not (folder / 'index.html').is_file():
        raise RuntimeError('먼저 frontend 폴더에서 npm run build를 실행하세요.')
    application = create_app(**api_options)
    if enable_demo:
        register_demo(application)
    # API routes are registered first; only the built public directory is served.
    application.mount('/', StaticFiles(directory=folder, html=True), name='web')
    return application
