# app/intelligence/providers/nhtsa.py

"""
Aura Vehicle Intelligence
NHTSA VIN Provider
"""

from __future__ import annotations

import re
import requests

from .base import (
    IntelligenceResult,
    VINProvider,
)


class NHTSAVINProvider(VINProvider):
    """
    VIN decoder backed by the NHTSA vPIC API.
    """

    BASE_URL = (
        "https://vpic.nhtsa.dot.gov/api/"
        "vehicles/DecodeVinValues/{vin}"
        "?format=json"
    )

    TIMEOUT = 10

    def decode(self, vin: str) -> IntelligenceResult:

        vin = vin.strip().upper()

        if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
            return IntelligenceResult(
                success=False,
                errors=["VIN must contain exactly 17 characters."],
                source="nhtsa",
            )

        try:

            response = requests.get(
                self.BASE_URL.format(vin=vin),
                timeout=self.TIMEOUT,
            )

            response.raise_for_status()

            payload = response.json()

        except (requests.RequestException, ValueError):

            return IntelligenceResult(
                success=False,
                errors=["VIN provider is temporarily unavailable."],
                source="nhtsa",
            )

        results = payload.get("Results", []) if isinstance(payload, dict) else []

        if not isinstance(results, list) or not results or not isinstance(results[0], dict):

            return IntelligenceResult(
                success=False,
                errors=["No VIN data returned."],
                source="nhtsa",
            )

        vehicle = results[0]

        error_code = str(vehicle.get("ErrorCode", "")).strip()
        error_text = (vehicle.get("ErrorText") or "").strip()

        if error_code not in ("0", "1"):
            return IntelligenceResult(
                success=False,
                errors=[error_text or "VIN could not be decoded."],
                source="nhtsa",
            )

        manufacturer = vehicle.get("Manufacturer")
        make = vehicle.get("Make")
        model = vehicle.get("Model")

        if not any([manufacturer, make, model]):
            return IntelligenceResult(
                success=False,
                errors=["No vehicle information could be extracted from this VIN."],
                source="nhtsa",
            )

        return IntelligenceResult(
            success=True,
            source="nhtsa",
            data={
                "vin": vin,
                "manufacturer": vehicle.get("Manufacturer"),
                "make": vehicle.get("Make"),
                "model": vehicle.get("Model"),
                "year": vehicle.get("ModelYear"),
                "trim": vehicle.get("Trim"),
                "body_style": vehicle.get("BodyClass"),
                "fuel_type": vehicle.get("FuelTypePrimary"),
                "drive_type": vehicle.get("DriveType"),
                "plant_country": vehicle.get("PlantCountry"),
                "engine": vehicle.get("EngineModel"),
                "transmission": vehicle.get("TransmissionStyle"),
            },
        )

    def decode_preview(self, vin: str) -> IntelligenceResult:
        """Privacy-minimized, read-only workshop lookup; never send serial digits."""
        vin = (vin or "").strip().upper()
        if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
            return IntelligenceResult(False, errors=["Invalid VIN."], source="nhtsa")
        from .mercedes_fin import decode_mercedes_fin
        local = decode_mercedes_fin(vin)
        if local is not None and local.data.get("model"):
            return local
        # vPIC supports partial VINs and a wildcard for the ninth (check) digit.
        # No unique production serial (positions 12-17) or full VIN leaves Prince.
        pattern = vin[:8] + "*" + vin[9:11]
        try:
            response = requests.get(self.BASE_URL.format(vin=pattern), timeout=self.TIMEOUT)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            return local or IntelligenceResult(False, errors=["provider_unavailable"], source="nhtsa")
        rows = payload.get("Results", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            return local or IntelligenceResult(False, errors=["no_data"], source="nhtsa")
        row = rows[0]
        codes = set(str(row.get("ErrorCode", "")).replace(" ", "").split(","))
        # 6 means incomplete VIN, expected here; 8/14/5 are incomplete or
        # uncertain manufacturer data. Do not use years/specs from those.
        exact_pattern = bool(codes and codes <= {"0", "1", "6"})
        data = {"quality": "pattern" if exact_pattern else "partial"}
        # WMI may be ambiguous or unregistered; never treat the manufacturer
        # name as the make. Omit ambiguous multi-make strings.
        make = row.get("Make")
        if isinstance(make, str) and make.strip() and not any(c in make for c in (",", ";", "|")) and "7" not in codes:
            data["make"] = make
        if exact_pattern and data.get("make"):
            for source, key in (("Model", "model"), ("ModelYear", "year"), ("Trim", "trim"),
                    ("BodyClass", "body_style"), ("FuelTypePrimary", "fuel_type"), ("EngineModel", "engine"),
                    ("TransmissionStyle", "transmission")):
                value = row.get(source)
                if isinstance(value, str) and value.strip():
                    data[key] = value
        # If vPIC returns no make, use its documented WMI lookup with only 3
        # characters; do not use ambiguous makes or invent a model/year.
        if not data.get("make"):
            try:
                wmi = requests.get("https://vpic.nhtsa.dot.gov/api/vehicles/DecodeWMI/" + vin[:3] + "?format=json",
                                   timeout=self.TIMEOUT)
                wmi.raise_for_status()
                items = wmi.json().get("Results", [])
                makes = {r["Make"].strip() for r in items if isinstance(r, dict) and isinstance(r.get("Make"), str)
                         and r["Make"].strip() and not any(c in r["Make"] for c in (",", ";", "|"))}
                if len(makes) == 1:
                    data.update(make=makes.pop(), quality="make_only")
            except (requests.RequestException, ValueError, AttributeError, TypeError):
                pass
        if local is not None and not data.get("model"):
            return local
        if not data.get("make"):
            return IntelligenceResult(False, errors=["no_data"], source="nhtsa")
        if not data.get("model"):
            data["quality"] = "make_only"
            data = {k: v for k, v in data.items() if k in {"make", "quality"}}
        return IntelligenceResult(True, data=data, source="nhtsa")
