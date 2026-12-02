"""Controlled F13 terminal snapshot minimization.

No scheduler, no automatic deletion and no canonical clinical record mutation.
Operations must approve a retention schedule and any preservation holds before
using the explicit apply mode. Audit metadata retention is a separate decision.
"""
from datetime import datetime, timedelta

import click
from sqlalchemy import or_

from extensions import db
from models import Car
from sharing.models import VehicleShareGrant

REDACTED = {"retention_redacted": True}


def minimize_terminal_snapshots(*, now, days, limit=100, apply=False):
    """Count or minimize bounded terminal grants; never expose data or IDs.

    Retain immutable digest, lifecycle metadata and minimal audit ledger.
    Recheck terminal state under the canonical vehicle/grant lock order.
    This is an operational exception to snapshot immutability, not an edit to
    a currently readable authorization. A redacted snapshot cannot be served.
    """
    if type(days) is not int or days < 0 or type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid retention parameters")
    cutoff = now - timedelta(days=days)
    terminal = or_(VehicleShareGrant.expires_at <= cutoff,
                   VehicleShareGrant.revoked_at <= cutoff,
                   VehicleShareGrant.invalidated_at <= cutoff)
    # Exclude redacted rows in Python for consistent SQLite/PG JSON semantics.
    # Select only minimal data and do not load complete snapshots on dry run.
    query = VehicleShareGrant.query.filter(terminal, VehicleShareGrant.snapshot_purged_at.is_(None))
    if not apply:
        count = query.count()
        db.session.rollback()
        return {"eligible": count, "minimized": 0}
    candidates = query.with_entities(VehicleShareGrant.id, VehicleShareGrant.car_id).order_by(
        VehicleShareGrant.car_id, VehicleShareGrant.id).limit(limit).all()
    count = 0
    try:
        for grant_id, car_id in candidates:
            car = Car.query.filter_by(id=car_id).with_for_update().first()
            if car is None:
                continue
            row = query.filter_by(id=grant_id).populate_existing().with_for_update().first()
            if row is None:
                continue
            # Only the controlled terminal minimization path may overwrite a
            # stored snapshot. No user input, no replacement clinical content.
            db.session.execute(VehicleShareGrant.__table__.update().where(
                VehicleShareGrant.id == grant_id,
                VehicleShareGrant.snapshot_purged_at.is_(None),
                terminal).values(snapshot=REDACTED, snapshot_purged_at=now))
            count += 1
        db.session.commit()
        return {"eligible": len(candidates), "minimized": count}
    except Exception:
        db.session.rollback()
        raise


def register_sharing_retention_cli(app):
    @app.cli.command("sharing-retention")
    @click.option("--days", type=click.IntRange(0, 3650), required=True,
                  help="Approved retention period after termination.")
    @click.option("--limit", type=click.IntRange(1, 500), default=100)
    @click.option("--apply", is_flag=True, help="Apply approved minimization; default is count only.")
    def sharing_retention(days, limit, apply):
        if apply and not app.config.get("VEHICLE_SHARING_RETENTION_APPLY_ENABLED", False):
            raise click.ClickException("Retention apply is disabled; obtain policy approval and check preservation holds.")
        result = minimize_terminal_snapshots(now=datetime.utcnow(), days=days, limit=limit, apply=apply)
        click.echo(f"Eligible: {result['eligible']}; minimized: {result['minimized']}; mode: {'apply' if apply else 'dry-run'}")
