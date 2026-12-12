# models.py

from datetime import datetime

# from enum import unique

from flask_login import UserMixin

# from httpx._transports import default
# from sqlalchemy.orm import foreign
from werkzeug.security import generate_password_hash, check_password_hash

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON

from extensions import db


# =========================================================
# USERS
# =========================================================


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(120), nullable=True)

    email = db.Column(db.String(120), unique=True, nullable=True)

    phone_number = db.Column(db.String(20), unique=True, nullable=False)

    password_hash = db.Column(db.String(255), nullable=False)

    # 🔑 ROLE CONTROL
    role = db.Column(db.String(20), default="user", nullable=False)
    # user | admin | driver

    driver_score = db.Column(db.Integer, default=100)

    is_active = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    car_ownerships = db.relationship(
        "CarOwnership",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    # --------------------
    # Helpers
    # --------------------
    @property
    def is_admin(self):
        return self.role == "admin"

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email} ({self.role})>"

    @property
    def is_driver(self):
        return self.role == "driver"


# ========================================================
# CAR DRIVERS
# ========================================================


class CarDriver(db.Model):
    __tablename__ = "car_drivers"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    assigned_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

    car = db.relationship("Car")
    user = db.relationship("User")


# ====================================================
# ACCESS CODE
# ====================================================


class AccessCode(db.Model):
    __tablename__ = "access_code"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    role = db.Column(db.String(20), nullable=False)  # driver/admin
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    is_used = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow())
    expires_at = db.Column(db.DateTime, nullable=False)


# ====================================================
# CLIENT ACTIVATION INVITATIONS
# ====================================================


class ClientInvitation(db.Model):
    """Single-use advisor-created invitation for an owner account."""

    __tablename__ = "client_invitations"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    token_hash = db.Column(db.String(64), unique=True, nullable=False)

    expires_at = db.Column(db.DateTime, nullable=False)
    accepted_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", foreign_keys=[user_id])
    created_by = db.relationship("User", foreign_keys=[created_by_user_id])

    @property
    def is_consumed(self):
        return self.accepted_at is not None or self.revoked_at is not None


# =========================================================
# CARS
# =========================================================


class Car(db.Model):
    __tablename__ = "cars"

    id = db.Column(db.Integer, primary_key=True)

    brand = db.Column(db.String(100), nullable=False)

    model = db.Column(db.String(100), nullable=False)

    year = db.Column(db.Integer, nullable=True)

    vin = db.Column(db.String(50), unique=True, nullable=False)

    engine_number = db.Column(db.String(100), nullable=True)

    engine_type = db.Column(db.String(100), nullable=True)

    transmission_type = db.Column(db.String(100), nullable=True)

    current_mileage = db.Column(db.Integer, nullable=True)

    color = db.Column(db.String(50), nullable=True)

    vehicle_identity_source = db.Column(
        db.String(20),
        default="manual",
        nullable=False,
        server_default="manual",
    )
    # manual | vin | oem

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    ownerships = db.relationship(
        "CarOwnership",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    events = db.relationship(
        "VehicleEvent",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    faults = db.relationship(
        "CarFault",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    # =========================================================
    # VEHICLE INTELLIGENCE
    # =========================================================

    vehicle_profile = db.relationship(
        "VehicleProfile",
        back_populates="car",
        uselist=False,
        cascade="all, delete-orphan",
    )

    dtcs = db.relationship(
        "VehicleDTC",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    recalls = db.relationship(
        "VehicleRecall",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    maintenance_schedules = db.relationship(
        "MaintenanceSchedule",
        back_populates="car",
        cascade="all, delete-orphan",
    )

    @property
    def display_name(self):
        return f"{self.brand} {self.model} {self.year}"

    @property
    def active_ownership(self):
        return next((o for o in self.ownerships if o.is_active), None)

    @property
    def current_owner(self):
        ownership = self.active_ownership
        return ownership.user if ownership else None

    @property
    def rina_display_name(self):
        label = self.decoded_display_name.strip()
        year = str(self.year or "").strip()
        return label if not year or label.endswith(year) else f"{label} {year}"

    @property
    def decoded_display_name(self):
        profile = self.vehicle_profile

        if profile and profile.vin_decoded:
            if profile.trim:
                return f"{self.brand} {profile.trim}"

        return self.display_name


# =========================================================
# VEHICLE PROFILE
# =========================================================


class VehicleProfile(db.Model):
    __tablename__ = "vehicle_profiles"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    trim = db.Column(db.String(100))
    body_style = db.Column(db.String(100))
    fuel_type = db.Column(db.String(50))
    drive_type = db.Column(db.String(50))
    plant_country = db.Column(db.String(100))
    engine_model = db.Column(db.String(100))

    vin_decoded = db.Column(
        db.Boolean,
        default=False,
        nullable=False,
    )

    decoded_at = db.Column(db.DateTime)

    source = db.Column(db.String(100))

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    car = db.relationship(
        "Car",
        back_populates="vehicle_profile",
    )


# =========================================================
# DIAGNOSTIC CODE DEFINITIONS
# =========================================================


class DiagnosticCodeDefinition(db.Model):
    """
    Reusable diagnostic-code knowledge.

    This table stores the meaning of a DTC independently
    from any particular vehicle.

    Examples:
    - P0300 generic SAE definition
    - Mercedes-specific manufacturer definition
    """

    __tablename__ = "diagnostic_code_definitions"

    __table_args__ = (
        db.UniqueConstraint(
            "code",
            "manufacturer",
            name="uq_diagnostic_code_manufacturer",
        ),
        db.Index(
            "idx_diagnostic_code",
            "code",
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    code = db.Column(
        db.String(20),
        nullable=False,
    )

    code_type = db.Column(
        db.String(20),
        default="SAE",
        nullable=False,
    )

    manufacturer = db.Column(
        db.String(100),
        nullable=False,
        default="GENERIC",
        server_default="GENERIC",
    )

    is_generic = db.Column(
        db.Boolean,
        default=True,
        nullable=False,
    )

    description = db.Column(
        db.Text,
        nullable=False,
    )

    affected_system = db.Column(
        db.String(100),
        nullable=True,
    )

    severity = db.Column(
        db.String(20),
        default="attention",
        nullable=False,
    )

    possible_causes = db.Column(
        db.Text,
        nullable=True,
    )

    recommended_action = db.Column(
        db.Text,
        nullable=True,
    )

    source = db.Column(
        db.String(100),
        default="manual",
        nullable=False,
    )

    last_verified_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    vehicle_dtcs = db.relationship(
        "VehicleDTC",
        back_populates="definition",
    )

    def __repr__(self):
        manufacturer = self.manufacturer or "Generic"
        return (
            f"<DiagnosticCodeDefinition "
            f"code={self.code} manufacturer={manufacturer}>"
        )


# =========================================================
# VEHICLE DTC
# =========================================================


class VehicleDTC(db.Model):
    """
    A DTC occurrence recorded against one particular vehicle.

    DiagnosticCodeDefinition stores what the code means.
    VehicleDTC stores when and where it occurred.
    """

    __tablename__ = "vehicle_dtcs"

    __table_args__ = (
        db.Index(
            "idx_vehicle_dtc_car",
            "car_id",
        ),
        db.Index(
            "idx_vehicle_dtc_status",
            "status",
        ),
        db.Index(
            "idx_vehicle_dtc_definition",
            "definition_id",
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    car_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "cars.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    definition_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "diagnostic_code_definitions.id",
            name="fk_vehicle_dtcs_definition_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    code = db.Column(
        db.String(20),
        nullable=False,
    )

    code_type = db.Column(
        db.String(20),
        default="SAE",
        nullable=False,
    )

    # -----------------------------------------------------
    # LEGACY SNAPSHOT FIELDS
    # -----------------------------------------------------
    # Keep these temporarily so existing records remain
    # readable while definitions are being backfilled.
    # They can be removed in a later dedicated migration.

    description = db.Column(
        db.Text,
        nullable=True,
    )

    affected_system = db.Column(
        db.String(100),
        nullable=True,
    )

    severity = db.Column(
        db.String(20),
        default="attention",
        nullable=True,
    )

    status = db.Column(
        db.String(20),
        default="active",
        nullable=False,
    )

    advisor_note = db.Column(
        db.Text,
        nullable=True,
    )

    detected_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    cleared_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    cleared_by = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_vehicle_dtcs_cleared_by",
        ),
        nullable=True,
    )

    source = db.Column(
        db.String(100),
        default="manual",
        nullable=False,
    )

    car = db.relationship(
        "Car",
        back_populates="dtcs",
    )

    definition = db.relationship(
        "DiagnosticCodeDefinition",
        back_populates="vehicle_dtcs",
    )

    clearing_advisor = db.relationship(
        "User",
        foreign_keys=[cleared_by],
    )

    @property
    def resolved_description(self):
        if self.definition and self.definition.description:
            return self.definition.description

        return self.description or "Diagnostic code pending interpretation"

    @property
    def resolved_affected_system(self):
        if self.definition and self.definition.affected_system:
            return self.definition.affected_system

        return self.affected_system or "Unknown"

    @property
    def resolved_severity(self):
        if self.definition and self.definition.severity:
            return self.definition.severity

        return self.severity or "information"

    def __repr__(self):
        return (
            f"<VehicleDTC car_id={self.car_id} "
            f"code={self.code} status={self.status}>"
        )

# =========================================================
# VEHICLE RECALLS
# =========================================================


class VehicleRecall(db.Model):
    __tablename__ = "vehicle_recalls"

    __table_args__ = (db.Index("idx_vehicle_recall_car", "car_id"),)

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    recall_number = db.Column(
        db.String(100),
        nullable=False,
    )

    title = db.Column(
        db.String(255),
        nullable=False,
    )

    summary = db.Column(db.Text)

    risk_level = db.Column(
        db.String(20),
        default="medium",
    )

    is_open = db.Column(
        db.Boolean,
        default=True,
        nullable=False,
    )

    published_at = db.Column(db.DateTime)

    closed_at = db.Column(db.DateTime)

    source = db.Column(
        db.String(100),
        default="OEM",
    )

    car = db.relationship(
        "Car",
        back_populates="recalls",
    )


# =========================================================
# MAINTENANCE SCHEDULE
# =========================================================


class MaintenanceSchedule(db.Model):
    __tablename__ = "maintenance_schedules"

    __table_args__ = (
        db.Index("idx_maintenance_car", "car_id"),
        db.Index("idx_maintenance_status", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    service_name = db.Column(
        db.String(150),
        nullable=False,
    )

    due_mileage = db.Column(db.Integer)

    due_date = db.Column(db.Date)

    completed_at = db.Column(db.DateTime)

    status = db.Column(
        db.String(20),
        default="upcoming",
        nullable=False,
    )

    source = db.Column(
        db.String(100),
        default="OEM",
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    car = db.relationship(
        "Car",
        back_populates="maintenance_schedules",
    )


# =========================================================
# CAR OWNERSHIP
# =========================================================


class CarOwnership(db.Model):
    __tablename__ = "car_ownership"

    __table_args__ = (
        UniqueConstraint("plate_number", "is_active", name="uq_active_plate"),
    )

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)

    plate_number = db.Column(db.String(20), nullable=True)

    mileage_at_transfer = db.Column(db.Integer, nullable=True)

    start_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    end_date = db.Column(db.DateTime, nullable=True)

    is_active = db.Column(db.Boolean, default=True, nullable=False)

    user = db.relationship("User", back_populates="car_ownerships")

    car = db.relationship("Car", back_populates="ownerships")

    priority_access = db.Column(
        db.Boolean, default=False
    )  # LEGACY FIELD  # Deprecated in favor of care_plan

    care_plan = db.Column(db.String(50), default="active_monitoring")


# =========================================================
# CAR FAULTS (OBSERVATIONS)
# =========================================================


class CarFault(db.Model):
    """
    CLIENT-FACING: Reported Concerns

    IMPORTANT:
    - This model represents observations, NOT diagnoses
    - Language and structure are intentionally calm
    - Health impact is informational only
    """

    __tablename__ = "car_faults"  # ⛔ DO NOT RENAME YET (safe migration later)

    id = db.Column(db.Integer, primary_key=True)

    # =====================================================
    # FOREIGN KEYS
    # =====================================================

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    reported_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    resolved_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    reviewed_at = db.Column(db.DateTime, nullable=True)

    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    # =====================================================
    # REPORTED CONCERN DETAILS
    # =====================================================

    title = db.Column(
        db.String(200),
        nullable=False,
        default="Reported concern",
    )

    category = db.Column(
        db.String(50),
        nullable=False,
        default="observation",
    )
    """
    engine & powertrain
    transmission & drivetrain
    brakes
    electrical & electronics
    fuel & emissions
    body & interior
    cooling & HVAC
    suspension & steering
    warning_light
    other
    """

    description = db.Column(
        db.Text,
        nullable=False,
    )

    # -----------------------------------------------------
    # STATUS (CALM + NON-DIAGNOSTIC)
    # -----------------------------------------------------

    status = db.Column(
        db.String(20),
        nullable=False,
        default="reported",
    )

    source = db.Column(
        db.String(32),
        default="client",
        nullable=False,
    )
    """
    under_review   → newly submitted, awaiting professional review
    monitoring     → observed, no immediate action required
    resolved       → addressed or closed
    """

    # =====================================================
    # TIMESTAMPS
    # =====================================================

    observed_at = db.Column(
        db.DateTime,
        nullable=True,
        doc="When the client first noticed the observation",
    )

    reported_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    resolved_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    # =====================================================
    # RELATIONSHIPS
    # =====================================================

    car = db.relationship(
        "Car",
        back_populates="faults",
    )

    reporter = db.relationship(
        "User",
        foreign_keys=[reported_by],
        backref="reported_concerns",
    )

    resolver = db.relationship(
        "User",
        foreign_keys=[resolved_by],
        backref="resolved_concerns",
    )

    # =====================================================
    # HELPERS
    # =====================================================

    def is_active(self) -> bool:
        """
        Active concerns influence monitoring,
        but do NOT imply failure.
        """
        return self.status in ("under_review", "monitoring")

    def is_resolved(self) -> bool:
        return self.status == "resolved"

    def safe_status_label(self) -> str:
        """
        Client-facing labels (UI-safe)
        """
        return {
            "under_review": "Under Professional Review",
            "monitoring": "Being Monitored",
            "resolved": "Resolved",
        }.get(self.status, "Under Review")

    def __repr__(self):
        return f"<ReportedConcern car_id={self.car_id} status={self.status}>"


# =========================================================
# VEHICLE EVENTS
# =========================================================


class VehicleEvent(db.Model):
    __tablename__ = "vehicle_events"

    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_vehicle_event_fingerprint"),
    )

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    ownership_id = db.Column(
        db.Integer,
        db.ForeignKey("car_ownership.id"),
        nullable=False,
    )

    event_type = db.Column(db.String(50), nullable=False)

    severity = db.Column(db.String(20), default="low")

    event_date = db.Column(db.Date, nullable=True)

    title = db.Column(db.String(120), nullable=False)

    description = db.Column(db.Text, nullable=True)

    mileage = db.Column(db.Integer, nullable=True)

    source = db.Column(db.String(50), default="manual")

    data = db.Column(JSON)

    fingerprint = db.Column(db.String(64), nullable=False)

    # =====================================================
    # WAVE 1.2 — CANONICAL EVENT ENVELOPE
    # =====================================================

    schema_version = db.Column(
        db.Integer,
        nullable=True,
    )

    occurred_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    recorded_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    subject_type = db.Column(
        db.String(64),
        nullable=True,
    )

    subject_id = db.Column(
        db.Integer,
        nullable=True,
    )

    actor_type = db.Column(
        db.String(32),
        nullable=True,
    )

    actor_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_vehicle_events_actor_user_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    actor_authority = db.Column(
        db.String(32),
        nullable=True,
    )

    visibility = db.Column(
        db.String(20),
        nullable=True,
    )

    previous_state = db.Column(
        db.String(64),
        nullable=True,
    )

    new_state = db.Column(
        db.String(64),
        nullable=True,
    )

    progression_direction = db.Column(
        db.String(32),
        nullable=True,
    )

    correlation_id = db.Column(
        db.String(64),
        nullable=True,
    )

    causation_id = db.Column(
        db.String(64),
        nullable=True,
    )

    evidence_refs = db.Column(
        db.JSON,
        nullable=True,
    )

    correction_of_event_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "vehicle_events.id",
            name="fk_vehicle_events_correction_of_event_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    created_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    resolved_at = db.Column(db.DateTime, nullable=True)

    car = db.relationship("Car", back_populates="events")

    ownership = db.relationship("CarOwnership")

    actor = db.relationship(
        "User",
        foreign_keys=[actor_user_id],
    )

    corrected_event = db.relationship(
        "VehicleEvent",
        remote_side=[id],
        foreign_keys=[correction_of_event_id],
    )


# =========================================================
# EVENT AUDIT LOGS
# =========================================================


class EventAuditLog(db.Model):
    __tablename__ = "event_audit_logs"

    id = db.Column(db.Integer, primary_key=True)

    event_id = db.Column(
        db.Integer,
        db.ForeignKey("vehicle_events.id"),
        nullable=False,
    )

    action = db.Column(db.String(20), nullable=False)
    # create | edit | delete

    old_data = db.Column(JSON)

    new_data = db.Column(JSON)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


# =========================================================
# VEHICLE HEALTH SNAPSHOT
# =========================================================


class VehicleHealthSnapshot(db.Model):
    __tablename__ = "vehicle_health_snapshots"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    ownership_id = db.Column(
        db.Integer,
        db.ForeignKey("car_ownership.id", ondelete="CASCADE"),
        nullable=False,
    )

    health_score = db.Column(db.Integer, nullable=False)

    health_status = db.Column(db.String(20), nullable=False)
    # excellent | good | fair | poor | critical

    reasons = db.Column(JSON, nullable=True)
    evidence_context = db.Column(db.JSON, nullable=True)
    reviewed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL", name="fk_health_snapshot_reviewer"), nullable=True)
    review_due_at = db.Column(db.DateTime, nullable=True)
    review_reason = db.Column(db.Text, nullable=True)

    triggered_by = db.Column(db.String(30), nullable=False)
    # event_created | event_updated | ownership_transferred | manual | system

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    car = db.relationship("Car")

    ownership = db.relationship("CarOwnership")

    __table_args__ = (db.Index("idx_health_car_time", "car_id", "created_at"),)


# =========================================================
# VEHICLE HEALTH ALERTS
# =========================================================


class VehicleHealthAlert(db.Model):
    __tablename__ = "vehicle_health_alerts"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id"),
        nullable=False,
    )

    ownership_id = db.Column(
        db.Integer,
        db.ForeignKey("car_ownership.id"),
        nullable=False,
    )

    alert_type = db.Column(db.String(50), nullable=False)
    # rapid_decline | critical_health | predicted_failure | overdue_maintenance

    severity = db.Column(db.String(20), nullable=False)
    # critical | high | medium | low

    status = db.Column(db.String(30), default="new", nullable=False)

    acknowledged_at = db.Column(db.DateTime)

    acknowledged_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    acknowledged_by = db.relationship("User", foreign_keys=[acknowledged_by_id])

    message = db.Column(db.Text, nullable=False)

    is_active = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    resolved_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "car_id",
            "ownership_id",
            "alert_type",
            "is_active",
            name="uq_active_health_alert",
        ),
    )


# =============================================
# CONSULTATION
# =============================================


class Consultation(db.Model):
    __tablename__ = "consultations"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)

    notes = db.Column(db.Text, nullable=True)

    ownership_id = db.Column(
        db.Integer,
        db.ForeignKey("car_ownership.id"),
        nullable=False,
    )

    advisor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    client_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        default="scheduled",  # scheduled | in_progress | completed
    )

    scheduled_for = db.Column(db.DateTime, nullable=False)
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)

    summary = db.Column(db.Text)  # internal
    client_visible_summary = db.Column(db.Text)  # sanitized

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car")
    client = db.relationship("User", foreign_keys=[client_id])
    advisor = db.relationship("User", foreign_keys=[advisor_id])

    # -------------------------
    # Helpers
    # -------------------------
    def is_active(self):
        return self.status == "in_progress"

    def is_completed(self):
        return self.status == "completed"


# ======================================
# VEHICLE ASSESSMENT (root document)
# ======================================


class VehicleAssessment(db.Model):
    __tablename__ = "vehicle_assessments"

    id = db.Column(db.Integer, primary_key=True)

    # ----------------------------
    # Authority & identity
    # ----------------------------
    consultation_id = db.Column(
        db.Integer,
        db.ForeignKey("consultations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id", ondelete="CASCADE"),
        nullable=False,
    )

    advisor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    finalized_by = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    # ----------------------------
    # Lifecycle
    # ----------------------------
    status = db.Column(
        db.String(20),
        nullable=False,
        default="draft",
    )
    # draft | finalized

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    is_finalized = db.Column(db.Boolean, default=False, nullable=False)
    finalized_at = db.Column(db.DateTime, nullable=True)

    # ----------------------------
    # SECTION 1 — Vehicle overview (frozen)
    # ----------------------------
    vin = db.Column(db.String(50), nullable=False)
    mileage_at_assessment = db.Column(db.Integer, nullable=False)

    engine_number = db.Column(db.String(100), nullable=True)
    engine_type = db.Column(db.String(100), nullable=True)

    transmission = db.Column(db.String(100), nullable=True)
    usage_pattern = db.Column(db.String(100), nullable=True)
    ownership_duration = db.Column(db.String(50), nullable=True)

    # ----------------------------
    # SECTION 2 — Current health status
    # ----------------------------
    engine_status = db.Column(db.String(30), nullable=True)
    engine_note = db.Column(db.Text, nullable=True)

    transmission_status = db.Column(db.String(30), nullable=True)
    transmission_note = db.Column(db.Text, nullable=True)

    suspension_status = db.Column(db.String(30), nullable=True)
    suspension_note = db.Column(db.Text, nullable=True)

    electrical_status = db.Column(db.String(30), nullable=True)
    electrical_note = db.Column(db.Text, nullable=True)

    cooling_status = db.Column(db.String(30), nullable=True)
    cooling_note = db.Column(db.Text, nullable=True)

    braking_status = db.Column(db.String(30), nullable=True)
    battery_status = db.Column(db.String(30), nullable=True)
    ac_status = db.Column(db.String(30), nullable=True)
    bodywork_status = db.Column(db.String(30), nullable=True)
    interior_status = db.Column(db.String(30), nullable=True)
    tyres_status = db.Column(db.String(30), nullable=True)
    safety_status = db.Column(db.String(30), nullable=True)
    assessment_location = db.Column(db.String(200), nullable=True)
    assessment_scope = db.Column(db.Text, nullable=True)
    assessment_limitations = db.Column(db.Text, nullable=True)

    # ----------------------------
    # SECTION 5 — Cost vs consequence framing
    # ----------------------------
    cost_consequence_analysis = db.Column(db.Text, nullable=True)

    # ----------------------------
    # SECTION 7 — Professional recommendation
    # ----------------------------
    professional_recommendation = db.Column(db.Text, nullable=True)

    # ----------------------------
    # Relationships
    # ----------------------------

    consultation = db.relationship(
        "Consultation",
        backref=db.backref("assessment", uselist=False),
    )

    car = db.relationship(
        "Car",
        backref="assessments",
    )

    advisor = db.relationship(
        "User",
        foreign_keys=[advisor_id],
        backref="assessments_created",
    )

    finalizer = db.relationship(
        "User",
        foreign_keys=[finalized_by],
        backref="assessments_finalized",
    )

    risks = db.relationship(
        "VehicleAssessmentRisk",
        backref="assessment",
        cascade="all, delete-orphan",
    )

    treatment_options = db.relationship(
        "VehicleAssessmentTreatmentOption",
        backref="assessment",
        cascade="all, delete-orphan",
    )


# ===================================
# VEHICLE ASSESSMENT RISK MODEL (Section 3 + 4)
# ===================================
class VehicleAssessmentRisk(db.Model):
    __tablename__ = "vehicle_assessment_risks"

    id = db.Column(db.Integer, primary_key=True)

    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("vehicle_assessments.id", ondelete="CASCADE"),
        nullable=False,
    )

    description = db.Column(db.Text, nullable=False)
    likely_cause = db.Column(db.Text, nullable=False)
    consequence_if_ignored = db.Column(db.Text, nullable=False)

    urgency = db.Column(
        db.String(30),
        nullable=False,
    )
    # immediate | monitoring | preventive


# ===================================================
# VEHICLE ASSESSMENT TREATMENT OPTION (Section 6)
# ===================================================


class VehicleAssessmentTreatmentOption(db.Model):
    __tablename__ = "vehicle_assessment_treatment_options"

    id = db.Column(db.Integer, primary_key=True)

    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("vehicle_assessments.id", ondelete="CASCADE"),
        nullable=False,
    )

    option_code = db.Column(
        db.String(1),
        nullable=False,
    )
    # A | B | C

    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)


# ================================================
# USER MEMORY (identification + personalization)
# ===================================================


class UserMemory(db.Model):
    __tablename__ = "user_memory"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True)

    name = db.Column(db.String(100))
    preferences = db.Column(db.JSON, nullable=True)

    last_seen = db.Column(db.DateTime, default=db.func.now())
    last_vehicle = db.Column(db.String)
    last_topic = db.Column(db.String)
    created_at = db.Column(db.DateTime, default=db.func.now())

    user = db.relationship("User", backref="memory", uselist=False)


# =========================================================
# CHAT MESSAGES (conversation memory)
# ===========================================================


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    role = db.Column(db.String(20))  # "user" or "assistant"
    message = db.Column(db.Text, nullable=False)

    timestamp = db.Column(db.DateTime, default=db.func.now())

    user = db.relationship("User", backref="chat_messages")


# =================================================
# CONVERSATION SESSION
# =================================================


class ChatSession(db.Model):
    __tablename__ = "chat_sessions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    started_at = db.Column(db.DateTime, default=db.func.now())
    active = db.Column(db.Boolean, default=True)

    user = db.relationship("User", backref="chat_sessions")


# ========================================================
# COMPLAINT / ESCALATION SYSTEM
# =======================================================


class EscalationLog(db.Model):
    __tablename__ = "escalation_logs"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    message = db.Column(db.Text)

    status = db.Column(db.String(50), default="pending")  # pending, resolved
    created_at = db.Column(db.DateTime, default=db.func.now())

    user = db.relationship("User", backref="escalations")


# ========================================
# BOOKING INTENT
# ========================================


class BookingIntent(db.Model):
    __tablename__ = "booking_intent"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )
    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id"),
        nullable=False,
    )
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed = db.Column(db.Boolean, default=False)


# =========================================
# DRIVER CHECK IN
# =========================================
class DriverCheckIn(db.Model):
    __tablename__ = "driver_checkins"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    driver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    tyre_warning = db.Column(db.Boolean, default=False)
    fuel_low = db.Column(db.Boolean, default=False)
    dashboard_light = db.Column(db.Boolean, default=False)
    vibration = db.Column(db.Boolean, default=False)
    unusual_sound = db.Column(db.Boolean, default=False)

    notes = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car")
    driver = db.relationship("User")


# =========================================
# CONVERSATION RECORD
# =========================================
class ConversationRecord(db.Model):
    __tablename__ = "conversation_records"

    id = db.Column(db.Integer, primary_key=True)

    # =========================
    # RELATIONS
    # =========================

    user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_conversation_record_user_id",
        ),
        nullable=False,
    )

    vehicle_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "cars.id",
            name="fk_conversation_record_vehicle_id",
        ),
        nullable=False,
    )

    # =========================
    # CORE RECORD
    # =========================
    concern = db.Column(db.Text)

    advisor_summary = db.Column(db.Text)

    emotional_state = db.Column(db.String(50))

    urgency_level = db.Column(db.String(50))

    escalation_level = db.Column(db.String(50))

    recommended_action = db.Column(db.String(120))

    consultation_related = db.Column(
        db.Boolean,
        default=False,
    )

    # =========================
    # STATUS
    # =========================
    status = db.Column(
        db.String(50),
        default="logged",
    )

    # =========================
    # TIMING
    # =========================
    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


# =========================================
# TREATMENT PLAN
# =========================================
class TreatmentPlan(db.Model):

    __tablename__ = "treatment_plans"

    id = db.Column(db.Integer, primary_key=True)

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id"),
        nullable=False,
    )

    consultation_id = db.Column(
        db.Integer,
        db.ForeignKey("consultations.id"),
        nullable=True,
    )

    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("vehicle_assessments.id"),
        nullable=True,
    )

    advisor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    title = db.Column(db.String(255), nullable=False)

    internal_instructions = db.Column(db.Text)

    client_summary = db.Column(db.Text)

    status = db.Column(
        db.String(50),
        default="approved",
    )

    # Provenance for advisor-reviewed historical document imports.
    # Live plans keep the default and no source extraction.
    record_origin = db.Column(
        db.String(40),
        nullable=False,
        default="live",
        server_default="live",
    )

    source_evidence_id = db.Column(
        db.Integer,
        db.ForeignKey("vehicle_evidence.id", ondelete="SET NULL"),
        nullable=True,
    )

    source_extraction_id = db.Column(
        db.Integer,
        db.ForeignKey("evidence_extractions.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


# =========================================
# ADVISOR-NOTE
# =========================================
class AdvisorNote(db.Model):

    __tablename__ = "advisor_notes"

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    car_id = db.Column(
        db.Integer,
        db.ForeignKey("cars.id"),
        nullable=True,
    )

    advisor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
    )

    note = db.Column(
        db.Text,
        nullable=False,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
    )

    user = db.relationship(
        "User",
        foreign_keys=[user_id],
    )

    car = db.relationship(
        "Car",
        foreign_keys=[car_id],
    )

    advisor = db.relationship(
        "User",
        foreign_keys=[advisor_id],
    )
