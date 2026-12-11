"""gpuq-web: Multi-server GPU experiment manager."""

import sys
from pathlib import Path

from flask import Flask, abort, request, send_from_directory
from flask_socketio import SocketIO

from config import Config
from models import db


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

    app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "[::1]"]

    @app.before_request
    def check_browser_origin():
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403)

    # Database
    from workflow import bp as workflow_bp
    app.register_blueprint(workflow_bp)
    db.init_app(app)

    # WebSocket - use threading mode, eventlet blocks on SSH calls
    socketio = SocketIO(app, async_mode="threading")

    # Register blueprints
    from api.servers import bp as servers_bp
    from api.jobs import bp as jobs_bp
    from api.gpu import bp as gpu_bp, gpus_bp
    from api.dashboard import bp as dashboard_bp
    from api.settings import bp as settings_bp, mode_bp as scheduler_mode_bp
    from api.conda import bp as conda_bp
    from api.tags import bp as tags_bp
    from api.resources import bp as resources_bp

    app.register_blueprint(servers_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(gpu_bp)
    app.register_blueprint(gpus_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(scheduler_mode_bp)
    app.register_blueprint(conda_bp)
    app.register_blueprint(tags_bp)
    app.register_blueprint(resources_bp)

    # Register WebSocket handlers
    from api.websocket import register_handlers
    register_handlers(socketio)

    # Create tables
    with app.app_context():
        # This deployment keeps SQLite on local disk. WAL lets bounded read
        # probes coexist with inventory and scheduler commits.
        if db.engine.url.get_backend_name() == "sqlite" and db.engine.url.database != ":memory:":
            with db.engine.connect() as connection:
                connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        db.create_all()
        from schema import ensure_schema
        ensure_schema()

    from resources import ResourceInventory
    inventory = ResourceInventory(app)
    app.extensions["resource_inventory"] = inventory

    from conda_manager import CondaMigrationManager
    conda_manager = CondaMigrationManager(app)
    app.extensions["conda_manager"] = conda_manager

    # Scheduler
    from scheduler import MultiServerScheduler
    scheduler = MultiServerScheduler(app, socketio, inventory=inventory, conda_manager=conda_manager)
    app.extensions["scheduler"] = scheduler
    inventory.set_on_available(scheduler.wake)

    @app.get("/.well-known/gpuq.json")
    def discover_gpuq():
        return {"product":"GPUQ","version":2,"quickstart":"/api/v2/quickstart","agent_guide":"/api/v2/agent-guide","capabilities":"/api/v2/capabilities","openapi":"/api/v2/openapi.json"}

    @app.route("/health")
    def health():
        return {"status": "ok", "fleet": inventory.readiness()}

    from config import DATA_DIR
    from native_board import install as install_native_board
    app.config.setdefault("TENSORBOARD_ROOT", str(DATA_DIR / "tensorboard"))
    install_native_board(app)

    # Serve frontend build (production mode)
    frontend_dist = Path(__file__).parent.parent / "web" / "dist"
    if frontend_dist.exists():
        @app.route("/")
        @app.route("/<path:path>")
        def serve_frontend(path=""):
            file = frontend_dist / path
            if path and file.exists():
                return send_from_directory(str(frontend_dist), path)
            return send_from_directory(str(frontend_dist), "index.html")

    return app, socketio, scheduler


def main():
    import fcntl
    from config import DATA_DIR
    writer = (DATA_DIR / "scheduler.lock").open("a")
    fcntl.flock(writer,fcntl.LOCK_EX | fcntl.LOCK_NB)
    app, socketio, scheduler = create_app()
    inventory = app.extensions["resource_inventory"]
    conda_manager = app.extensions["conda_manager"]

    from config import MODE
    if MODE == "sandbox":
        from sandbox import seed
        with app.app_context():
            seed()
    inventory.start()
    conda_manager.start()
    scheduler.start()
    print("[gpuq-web] Scheduler started")
    port = app.config["API_PORT"]
    host = app.config["API_HOST"]
    print(f"[gpuq-web] v2 API running on http://{host}:{port}")

    try:
        socketio.run(app, host=host, port=port, debug=False, allow_unsafe_werkzeug=True)
    finally:
        scheduler.stop()
        conda_manager.stop()
        inventory.stop()


if __name__ == "__main__":
    main()
