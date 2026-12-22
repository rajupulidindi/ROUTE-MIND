import os
import logging
from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
from app.config import Config
from app.extensions import init_db, is_mock_db, get_db
from app.services.seed_service import ensure_order_categories, ensure_single_admin

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(test_config: dict | None = None) -> Flask:
    static_folder = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
    )
    app = Flask(__name__, static_folder=static_folder if os.path.isdir(static_folder) else None, static_url_path="")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    allowed_origins = [Config.FRONTEND_URL, "http://localhost:5173", "http://127.0.0.1:5173"]
    CORS(
        app,
        resources={r"/api/*": {"origins": list(set(allowed_origins))}},
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization", "X-CSRF-Token", "X-Company-Id"],
    )

    if Config.IS_PRODUCTION and not app.config.get("TESTING"):
        if Config.SECRET_KEY.startswith("dev-only") or len(Config.SECRET_KEY) < 16:
            raise RuntimeError("A strong SECRET_KEY (>=16 chars) is required in production.")
        if not Config.MONGODB_URI or "localhost" in Config.MONGODB_URI:
            raise RuntimeError("A valid production MONGODB_URI (e.g. MongoDB Atlas) is required in production.")
        if Config.USE_MOCK_DB:
            raise RuntimeError("USE_MOCK_DB cannot be enabled in production.")

    if not app.config.get("TESTING"):
        init_db()
        try:
            ensure_order_categories()
            # Initialize ONLY the single permanent central Admin from env vars if absent.
            # NEVER resets an existing Admin password, and NEVER seeds any demo data!
            res = ensure_single_admin()
            logging.getLogger("routemind.startup").info("Admin bootstrap status: %s", res.get("status"))
        except Exception as exc:
            logging.getLogger("routemind.startup").warning("Startup bootstrap warning: %s", exc)

    from app.routes.auth_routes import auth_bp
    from app.routes.registration_routes import reg_bp
    from app.routes.admin_routes import admin_bp
    from app.routes.warehouse_routes import warehouse_bp
    from app.routes.vehicle_routes import vehicle_bp
    from app.routes.driver_routes import driver_bp
    from app.routes.order_routes import order_bp
    from app.routes.trip_routes import trip_bp
    from app.routes.optimization_routes import opt_bp
    from app.routes.inspection_routes import inspection_bp
    from app.routes.analytics_routes import analytics_bp
    from app.routes.operations_routes import ops_bp
    from app.routes.comparison_routes import cmp_bp
    from app.routes.geocode_routes import geocode_bp

    for bp in (
        auth_bp,
        reg_bp,
        admin_bp,
        warehouse_bp,
        vehicle_bp,
        driver_bp,
        order_bp,
        trip_bp,
        opt_bp,
        inspection_bp,
        analytics_bp,
        ops_bp,
        cmp_bp,
        geocode_bp,
    ):
        app.register_blueprint(bp)

    @app.get("/api/health")
    def health():
        return jsonify({
            "status": "ok",
            "service": "RouteMind API",
            "version": "2.0.0",
        })

    @app.get("/api/ready")
    def readiness():
        if is_mock_db():
            if Config.IS_PRODUCTION:
                return jsonify({"status": "unhealthy", "database": "mock_forbidden_in_prod"}), 503
            return jsonify({"status": "ready", "database": "mock_memory", "persistent": False}), 200
        try:
            get_db().command("ping")
            return jsonify({"status": "ready", "database": "mongodb_connected", "persistent": True}), 200
        except Exception as exc:
            logging.getLogger("routemind.health").error("Readiness check failed: %s", exc)
            return jsonify({"status": "unhealthy", "database": "disconnected"}), 503

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.errorhandler(404)
    def handle_404(e):
        from flask import request
        if request.path.startswith("/api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        if app.static_folder and os.path.exists(os.path.join(app.static_folder, "index.html")):
            return send_from_directory(app.static_folder, "index.html")
        return jsonify({"error": "Not found."}), 404

    @app.errorhandler(500)
    def handle_500(e):
        return jsonify({"error": "An internal server error occurred."}), 500

    @app.get("/")
    def serve_index():
        if app.static_folder and os.path.exists(os.path.join(app.static_folder, "index.html")):
            return send_from_directory(app.static_folder, "index.html")
        return jsonify({"message": "RouteMind API is running. Build frontend/dist to serve the UI."})

    @app.route("/api/<path:path>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def api_not_found(path):
        return jsonify({"error": "API endpoint not found."}), 404

    @app.get("/<path:path>")
    def serve_static(path):
        if path.startswith("api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        if app.static_folder:
            full_path = os.path.join(app.static_folder, path)
            if os.path.isfile(full_path):
                return send_from_directory(app.static_folder, path)
            index_file = os.path.join(app.static_folder, "index.html")
            if os.path.exists(index_file):
                return send_from_directory(app.static_folder, "index.html")
        return jsonify({"error": "Not found."}), 404

    return app
