import os
from pathlib import Path

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db, errors
from .api import auth, customers, health, org, products

RELEASE_FILE = Path(__file__).resolve().parent.parent / "RELEASE"


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        DATABASE_URL=os.environ.get("DATABASE_URL"),
        DB_POOL_SIZE=int(os.environ.get("DB_POOL_SIZE") or os.environ.get("GUNICORN_THREADS") or 4),
        JWT_SECRET=os.environ.get("JWT_SECRET", ""),
        ACCESS_TOKEN_MINUTES=int(os.environ.get("ACCESS_TOKEN_MINUTES", 60)),
        REFRESH_TOKEN_DAYS=int(os.environ.get("REFRESH_TOKEN_DAYS", 30)),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        RELEASE=RELEASE_FILE.read_text().strip() if RELEASE_FILE.exists() else "dev",
    )
    app.config.update(config or {})
    app.json.ensure_ascii = False

    if not app.config["DATABASE_URL"]:
        raise RuntimeError("Thiếu biến môi trường DATABASE_URL")
    if len(app.config["JWT_SECRET"]) < 32:
        raise RuntimeError("JWT_SECRET phải có ít nhất 32 ký tự")

    # Chỉ máy Nginx kết nối được tới ứng dụng, và nó luôn ghi đè các header này.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    errors.init_app(app)
    app.register_blueprint(health.bp)
    for module in (auth, org, customers, products):
        app.register_blueprint(module.bp, url_prefix="/api/v1")
    return app
