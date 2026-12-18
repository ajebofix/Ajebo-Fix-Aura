# app.py

from datetime import timedelta
import os

from dotenv import load_dotenv
from flask import Flask, g, redirect, request, session, url_for
from flask_login import LoginManager
from flask_migrate import Migrate
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix

from evidence.readiness import (
    evaluate_evidence_cutover_readiness,
    require_safe_evidence_cutover_configuration,
)
from extensions import db
from security.csrf import init_csrf
from security.email_verification import (
    email_verification_bp,
    init_email_verification,
    register_email_verification_gates,
)
from security.rate_limits import init_rate_limiting, register_rate_limits
from security.session_registry import init_session_registry, session_registry_bp
from services.feature_gateways import has_feature

import security.session_events  # noqa: F401, E402
import services.reported_concern_session_events  # noqa: F401, E402
import rina.memory_model_extensions  # noqa: F401, E402


load_dotenv(override=False)


def _environment_name() -> str:
    return (
        os.getenv("APP_ENV")
        or os.getenv("RAILWAY_ENVIRONMENT_NAME")
        or "development"
    ).strip().lower()


def _environment_flag(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _database_uri(*, is_production: bool) -> str:
    uri = (
        os.getenv("SQLALCHEMY_DATABASE_URI")
        or os.getenv("DATABASE_URL")
        or os.getenv("DATABASE_PRIVATE_URL")
    )

    if uri and uri.startswith("postgres://"):
        uri = "postgresql://" + uri[len("postgres://") :]

    if uri:
        return uri

    if is_production or os.getenv("RAILWAY_ENVIRONMENT_NAME"):
        raise RuntimeError(
            "Production database is not configured. Set SQLALCHEMY_DATABASE_URI, "
            "DATABASE_URL, or DATABASE_PRIVATE_URL to the Railway PostgreSQL URL."
        )

    return "sqlite:///aura.db"


def create_app():
    app = Flask(__name__)

    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1,
        x_port=1,
    )

    environment = _environment_name()
    is_production = environment == "production" or bool(
        os.getenv("RAILWAY_ENVIRONMENT_NAME")
    )
    runtime_commit = (
        os.getenv("RAILWAY_GIT_COMMIT_SHA")
        or os.getenv("GIT_COMMIT_SHA")
        or "unknown"
    )

    app.config["APP_ENV"] = environment
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = _environment_flag("VEHICLE_RECORD_SHARING_ENABLED", default=False)
    isolated_sharing_qa = (
        environment == "staging"
        and os.getenv("RAILWAY_PROJECT_ID") == "4acf602f-11e1-4da5-99e5-d0483ae56374"
        and os.getenv("RAILWAY_ENVIRONMENT_ID") == "2a158e6f-e984-4092-8e4f-046a403c5752"
        and _environment_flag("STAGING_SYNTHETIC_FIXTURES_ENABLED")
    )
    app.config["VEHICLE_SHARING_PILOT_REQUIRED"] = not (isolated_sharing_qa or (
        not is_production and environment in {"testing", "development"}))
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = os.getenv("VEHICLE_SHARING_PILOT_ACCOUNT_IDS", "")
    app.config["RUNTIME_COMMIT"] = runtime_commit
    app.config["AURA_PRIVATE_ACCESS_ONLY"] = _environment_flag(
        "AURA_PRIVATE_ACCESS_ONLY", default=is_production
    )
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")
    app.config["SQLALCHEMY_DATABASE_URI"] = _database_uri(
        is_production=is_production
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["RATELIMIT_STORAGE_URI"] = (
        os.getenv("RATE_LIMIT_STORAGE_URI")
        or os.getenv("REDIS_URL")
        or "memory://"
    )
    app.config["PROFILE_ENCRYPTION_KEY"] = os.getenv("PROFILE_ENCRYPTION_KEY")
    app.config["PROFILE_ENCRYPTION_KEY_VERSION"] = os.getenv(
        "PROFILE_ENCRYPTION_KEY_VERSION",
        "v1",
    )
    app.config["PROFILE_ENCRYPTION_KEYS"] = os.getenv("PROFILE_ENCRYPTION_KEYS")
    app.config["PROFILE_ENCRYPTION_ACTIVE_KEY_VERSION"] = os.getenv(
        "PROFILE_ENCRYPTION_ACTIVE_KEY_VERSION",
        app.config["PROFILE_ENCRYPTION_KEY_VERSION"],
    )
    app.config["EVIDENCE_IMAGE_INTAKE_ENABLED"] = _environment_flag(
        "EVIDENCE_IMAGE_INTAKE_ENABLED",
        default=False,
    )
    app.config["EVIDENCE_RETRIEVAL_ENABLED"] = _environment_flag(
        "EVIDENCE_RETRIEVAL_ENABLED",
        default=False,
    )
    app.config["EVIDENCE_ADVISOR_DELETION_ENABLED"] = _environment_flag(
        "EVIDENCE_ADVISOR_DELETION_ENABLED",
        default=False,
    )
    app.config["EVIDENCE_ADVISOR_REVIEW_ENABLED"] = _environment_flag(
        "EVIDENCE_ADVISOR_REVIEW_ENABLED",
        default=False,
    )
    app.config["EVIDENCE_TIMELINE_ENABLED"] = _environment_flag(
        "EVIDENCE_TIMELINE_ENABLED",
        default=False,
    )
    app.config["EVIDENCE_RETENTION_DAYS"] = os.getenv("EVIDENCE_RETENTION_DAYS")
    app.config["EVIDENCE_RETRIEVAL_GRANT_SECONDS"] = os.getenv(
        "EVIDENCE_RETRIEVAL_GRANT_SECONDS"
    )
    app.config["EVIDENCE_STORAGE_PROVIDER"] = os.getenv(
        "EVIDENCE_STORAGE_PROVIDER",
        "r2",
    )
    app.config["R2_ACCOUNT_ID"] = os.getenv("R2_ACCOUNT_ID")
    app.config["R2_ACCESS_KEY_ID"] = os.getenv("R2_ACCESS_KEY_ID")
    app.config["R2_SECRET_ACCESS_KEY"] = os.getenv("R2_SECRET_ACCESS_KEY")
    app.config["R2_BUCKET"] = os.getenv("R2_BUCKET")
    # Gulf One-Pay is an internal draft until partner authorisation is complete.
    app.config["AURA_GULF_PILOT_ENABLED"] = _environment_flag(
        "AURA_GULF_PILOT_ENABLED", default=False,
    )
    # Separate workshop pilot; disabled unless explicitly enabled.
    app.config["AURA_PRINCE_PILOT_API_ENABLED"] = _environment_flag(
        "AURA_PRINCE_PILOT_API_ENABLED", default=False,
    )
    # Only for the isolated Prince demonstration. Never enabled in normal Aura.
    app.config["PRINCE_STAGING_LOCKDOWN"] = _environment_flag(
        "PRINCE_STAGING_LOCKDOWN", default=False,
    )
    app.config["AURA_GULF_CAMPAIGN_ACTIVE"] = _environment_flag(
        "AURA_GULF_CAMPAIGN_ACTIVE", default=False,
    )
    for gulf_approval in (
        "AURA_GULF_PARTNER_SIGNED", "AURA_GULF_FILTERS_APPROVED",
        "AURA_GULF_RATES_APPROVED",
    ):
        app.config[gulf_approval] = _environment_flag(gulf_approval, default=False)
    app.config["AURA_GULF_CAR_FEE_NGN"] = os.getenv("AURA_GULF_CAR_FEE_NGN")
    app.config["AURA_GULF_SUV_FEE_NGN"] = os.getenv("AURA_GULF_SUV_FEE_NGN")
    app.config["AURA_GULF_CHECKLIST_ITEMS"] = [
        part.strip() for part in os.getenv("AURA_GULF_CHECKLIST_ITEMS", "").split("|")
        if part.strip()
    ]


    if not app.config["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY is not set. Check your environment variables.")

    evidence_cutover = evaluate_evidence_cutover_readiness(app.config)
    app.config["EVIDENCE_CUTOVER_STATE"] = evidence_cutover.state
    if is_production:
        require_safe_evidence_cutover_configuration(app.config)

    app.config.update(
        SESSION_COOKIE_SECURE=is_production,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_SECURE=is_production,
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        # Each evidence workflow enforces its own stricter payload/member bounds.
        # The larger request ceiling is required for advisor-imported WhatsApp
        # case bundles that can contain media alongside the chat transcript.
        MAX_CONTENT_LENGTH=160 * 1024 * 1024,
    )

    app.config["MAIL_SERVER"] = "smtp.gmail.com"
    app.config["MAIL_PORT"] = 587
    app.config["MAIL_USE_TLS"] = True
    app.config["MAIL_USE_SSL"] = False
    app.config["MAIL_SUPPRESS_SEND"] = False
    app.config["MAIL_USERNAME"] = os.environ.get("MAIL_USERNAME")
    app.config["MAIL_PASSWORD"] = os.environ.get("MAIL_PASSWORD")
    app.config["MAIL_DEFAULT_SENDER"] = os.environ.get("MAIL_DEFAULT_SENDER")
    app.config["MAIL_MAX_EMAILS"] = None
    app.config["MAIL_ASCII_ATTACHMENTS"] = False
    app.config["MAIL_TIMEOUT"] = 30
    app.config["MAIL_DEBUG"] = not is_production and os.getenv("MAIL_DEBUG") == "1"

    app.config["SERVER_NAME"] = os.getenv("SERVER_NAME")
    app.config["PREFERRED_URL_SCHEME"] = os.getenv(
        "PREFERRED_URL_SCHEME",
        "https" if is_production else "http",
    )

    app.jinja_env.globals.update(has_feature=has_feature)

    db.init_app(app)
    Migrate(app, db)

    login_manager = LoginManager()
    login_manager.login_view = "auth.login"  # type: ignore
    login_manager.session_protection = "strong"
    login_manager.init_app(app)

    @app.before_request
    def limit_assessment_photo_request():
        if request.endpoint == "professional_assessment.capture":
            request.max_content_length = 17 * 1024 * 1024

    init_csrf(app)
    init_rate_limiting(app)
    init_email_verification(app)
    init_session_registry(app)

    from models import User
    import health.conflict_models  # noqa: F401 — conflict ledger database metadata
    import health.observation_models  # noqa: F401 — observation ledger database metadata
    import sharing.models  # noqa: F401 — F13 sharing grant metadata; no routes
    from profiles.models import ClientProfile, ProfileAuditEvent  # noqa: F401
    import partnerships.models  # noqa: F401 — Gulf admin-only database metadata
    import partnerships.prince_models  # noqa: F401 — isolated Prince pilot metadata
    from historical_ingestion.models import HistoricalServiceEpisode  # noqa: F401

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None
        except SQLAlchemyError:
            db.session.rollback()
            session.clear()
            app.logger.exception(
                "Discarded an incompatible or stale authenticated session"
            )
            return None

    @app.after_request
    def apply_security_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "font-src 'self' https://fonts.gstatic.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )

        if request.endpoint == "professional_assessment.findings":
            # Private same-page blob previews of verified media; no remote media sources.
            response.headers["Content-Security-Policy"] += "; media-src 'self' blob:"

        if request.path == "/sharing" or request.path.startswith("/sharing/"):
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'self' 'unsafe-inline'; "
                "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            )
            preview_nonce = getattr(g, "sharing_preview_nonce", None)
            if request.endpoint == "vehicle_sharing.preview" and preview_nonce:
                response.headers["Content-Security-Policy"] += f"; script-src 'nonce-{preview_nonce}'"

        if is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )

        return response

    from public_site.routes import public_site_bp
    from auth.routes import auth_bp, advisor_bp
    from cars.routes import cars_bp
    from sharing.routes import sharing_bp
    from admin.routes import admin_bp
    from partnerships.routes import gulf_bp
    from partnerships.prince_routes import prince_pilot_bp
    from admin.progression_routes import concern_progression_bp
    from admin.rina_operations import rina_operations_bp
    from routes.chat import chat_bp
    from events.routes import treatments_bp
    from events.audit_routes import audit_bp
    from cars.intelligence_routes import intelligence_bp
    from health.routes import health_bp
    from health.alert_routes import notices_bp
    from routes.health_trends import health_trajectory_bp
    from ownership.routes import stewardship_bp
    from dashboard.routes import dashboard_bp
    from cars.fault_routes import concerns_bp
    from admin.modules.assessments import assessments_bp
    from services.professional_assessment_routes import professional_assessment_bp
    from driver.routes import driver_bp
    from mileage.routes import mileage_bp
    from evidence.routes import evidence_bp
    from evidence.review_routes import evidence_review_bp
    from evidence.interaction_routes import evidence_interaction_bp
    from evidence.timeline_routes import (
        advisor_evidence_timeline_bp,
        evidence_timeline_bp,
    )
    from profiles.routes import profiles_bp
    from onboarding.routes import owner_onboarding_bp
    from historical_ingestion.routes import historical_ingestion_bp
    from historical_ingestion.background_runner import (
        ensure_historical_background_runner,
    )
    from services.owner_driver_management import init_owner_driver_management
    from services.billing_client_routes import client_billing_bp

    app.register_blueprint(public_site_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(advisor_bp)
    app.register_blueprint(email_verification_bp)
    app.register_blueprint(session_registry_bp)
    app.register_blueprint(cars_bp)
    app.register_blueprint(sharing_bp)
    from services.vehicle_sharing_retention import register_sharing_retention_cli
    register_sharing_retention_cli(app)
    app.config['VEHICLE_SHARING_RETENTION_APPLY_ENABLED'] = _environment_flag('VEHICLE_SHARING_RETENTION_APPLY_ENABLED', default=False)
    app.register_blueprint(client_billing_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(driver_bp)
    app.register_blueprint(mileage_bp)
    app.register_blueprint(profiles_bp)
    app.register_blueprint(owner_onboarding_bp)
    app.register_blueprint(historical_ingestion_bp)
    app.register_blueprint(evidence_bp)
    app.register_blueprint(evidence_review_bp)
    app.register_blueprint(evidence_interaction_bp)
    app.register_blueprint(evidence_timeline_bp)
    app.register_blueprint(advisor_evidence_timeline_bp)

    app.register_blueprint(admin_bp)
    app.register_blueprint(gulf_bp)
    app.register_blueprint(prince_pilot_bp)
    from partnerships.prince_staging_portal import register_prince_staging_portal
    register_prince_staging_portal(app)
    app.register_blueprint(concern_progression_bp)
    app.register_blueprint(rina_operations_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(treatments_bp, url_prefix="/treatments")
    app.register_blueprint(audit_bp, url_prefix="/audit")
    app.register_blueprint(intelligence_bp, url_prefix="/intelligence")
    app.register_blueprint(health_bp, url_prefix="/health")
    app.register_blueprint(notices_bp, url_prefix="/clinical_notices")
    app.register_blueprint(health_trajectory_bp, url_prefix="/health_trajectory")
    app.register_blueprint(stewardship_bp, url_prefix="/stewardship")
    app.register_blueprint(concerns_bp)
    app.register_blueprint(assessments_bp)
    app.register_blueprint(professional_assessment_bp)

    init_owner_driver_management(app)
    register_rate_limits(app)
    register_email_verification_gates(app)

    @app.before_request
    def _ensure_historical_analysis_runner():
        ensure_historical_background_runner(app)

    @app.route("/login", methods=["GET", "POST"])
    def login_alias():
        next_path = request.args.get("next")
        target = (
            url_for("auth.login", next=next_path)
            if next_path
            else url_for("auth.login")
        )
        return redirect(target, code=307 if request.method == "POST" else 302)

    @app.get("/.well-known/aura-billing-public-key")
    def aura_billing_public_key():
        # Public verification key only; no billing/customer data or private seed.
        from flask import jsonify
        from services.billing_bridge_signing import public_key_document

        response = jsonify(public_key_document())
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/internal/health/billing-bridge")
    def billing_bridge_smoke_check():
        # One-time, read-only operational handshake. There is no customer
        # input, no user lookup, and no pathway to any published document.
        # Disabled by default and again immediately after production test.
        from flask import abort, jsonify
        import requests

        if os.getenv("AURA_BILLING_SMOKE_TEST_ENABLED", "").lower() != "true":
            abort(404)
        from services.billing_bridge_signing import sign_billing_request
        endpoint = os.getenv("AURA_BILLING_BRIDGE_URL", "")
        if endpoint != (
            "https://odtctmjhkcphyaozpcup.supabase.co/"
            "functions/v1/aura-billing-bridge"
        ):
            return jsonify({"handshake": "unavailable"}), 503
        payload, headers = sign_billing_request({
            "car_id": 2147483647,
            "owner_user_id": 2147483647,
            "vin": "00000000000000000",
        })
        try:
            unsigned = requests.post(
                endpoint,
                data=payload,
                headers={"Content-Type": "application/json"},
                timeout=(3.05, 15),
                allow_redirects=False,
            )
            if unsigned.status_code != 401:
                return jsonify({"handshake": "unavailable"}), 503

            signed_headers = {**headers, "Content-Type": "application/json"}
            response = requests.post(
                endpoint,
                data=payload,
                headers=signed_headers,
                timeout=(3.05, 15),
                allow_redirects=False,
            )
            response.raise_for_status()
            answer = response.json()
            if (
                answer.get("state") == "not_published"
                and answer.get("documents") == []
                and answer.get("payments") == []
            ):
                replay = requests.post(
                    endpoint,
                    data=payload,
                    headers=signed_headers,
                    timeout=(3.05, 15),
                    allow_redirects=False,
                )
                if replay.status_code == 401:
                    out = jsonify({
                        "handshake": "authenticated",
                        "publication": "none",
                        "unsigned": "rejected",
                        "replay": "rejected",
                    })
                    out.headers["Cache-Control"] = "no-store"
                    return out, 200
        except (requests.RequestException, ValueError):
            pass
        return jsonify({"handshake": "unavailable"}), 503

    @app.get("/version")
    def version():
        return {
            "service": "Ajebo Fix Aura",
            "commit": app.config["RUNTIME_COMMIT"],
            "environment": app.config["APP_ENV"],
            "database": db.engine.url.get_backend_name(),
        }, 200

    @app.get("/healthz")
    def healthz():
        try:
            db.session.execute(text("SELECT 1"))
            inspector = inspect(db.engine)
            tables = set(inspector.get_table_names())
            user_columns = (
                {column["name"] for column in inspector.get_columns("users")}
                if "users" in tables
                else set()
            )

            required_tables = {
                "users",
                "user_sessions",
                "client_profiles",
                "profile_audit_events",
                "client_invitations",
                "evidence_bundle_items",
                "treatment_action_completion_details",
                "treatment_action_addenda",
            }
            missing_tables = required_tables - tables
            treatment_plan_columns = (
                {column["name"] for column in inspector.get_columns("treatment_plans")}
                if "treatment_plans" in tables
                else set()
            )
            vehicle_evidence_columns = (
                {column["name"] for column in inspector.get_columns("vehicle_evidence")}
                if "vehicle_evidence" in tables
                else set()
            )
            missing_columns = {"email_verified_at"} - user_columns
            missing_evidence_columns = {
                "historical_source_type",
            } - vehicle_evidence_columns
            missing_treatment_columns = {
                "record_origin",
                "source_evidence_id",
                "source_extraction_id",
            } - treatment_plan_columns
            evidence_readiness = evaluate_evidence_cutover_readiness(app.config)

            if (
                missing_tables
                or missing_columns
                or missing_treatment_columns
                or missing_evidence_columns
                or not evidence_readiness.ready
            ):
                return {
                    "status": "not_ready",
                    "commit": app.config["RUNTIME_COMMIT"],
                    "missing_tables": sorted(missing_tables),
                    "missing_columns": sorted(missing_columns),
                    "missing_treatment_columns": sorted(missing_treatment_columns),
                    "missing_evidence_columns": sorted(missing_evidence_columns),
                    "evidence": evidence_readiness.to_public_dict(),
                }, 503

            return {
                "status": "ok",
                "commit": app.config["RUNTIME_COMMIT"],
                "database": db.engine.url.get_backend_name(),
                "evidence": evidence_readiness.to_public_dict(),
            }, 200
        except Exception:
            app.logger.exception("Aura readiness check failed")
            return {
                "status": "not_ready",
                "commit": app.config["RUNTIME_COMMIT"],
            }, 503

    with app.app_context():
        app.logger.warning(
            "Aura runtime identity commit=%s environment=%s database=%s",
            app.config["RUNTIME_COMMIT"],
            app.config["APP_ENV"],
            db.engine.url.get_backend_name(),
        )

    return app


# Railway currently starts Aura with ``gunicorn app:app``. Expose a WSGI
# application object while keeping ``create_app`` available to tests and tools.
app = create_app()
