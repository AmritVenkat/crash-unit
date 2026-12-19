"""Alert payload shaped like the EU eCall Minimum Set of Data (EN 15722).

JSON, not the ASN.1 PER encoding a real eCall modem sends; no real VIN (we use the unit id and a FAKE plate).
Field names follow the MSD where one exists; our extras sit in optionalAdditionalData.
"""
from __future__ import annotations

import itertools
import time

_msg_id = itertools.count(1)


def _mas(deg):
    """Degrees -> milliarcseconds, the MSD's position unit."""
    return None if deg is None else int(round(deg * 3_600_000))


def build_msd(inc: dict, unit_snapshot: dict) -> dict:
    s = unit_snapshot["sensors"]
    gps = s["gps"]["fields"]
    seats = s["seats"]["fields"]
    veh = s["vehicle"]["fields"]
    lat = inc["location"]["lat"]
    lon = inc["location"]["lon"]
    heading = inc["location"].get("heading_deg")
    energy = veh.get("energy", "petrol")
    imu = inc.get("imu") or {}
    return {
        "format": "EN 15722-shaped JSON (not ASN.1 PER). SIMULATED fields are labelled in the UI.",
        "messageIdentifier": next(_msg_id) % 256,
        "control": {"automaticActivation": inc["trigger"] == "auto", "testCall": False,
                    "positionCanBeTrusted": bool(inc["location"].get("trusted")),
                    "vehicleType": "passengerVehicleClassM1"},
        "vehicleIdentificationNumber": {"unit_id": inc["unit_id"],
                                        "number_plate": s["driver"]["fields"]["number_plate"]},
        "vehiclePropulsionStorageType": {"gasolineTankPresent": energy == "petrol", "dieselTankPresent": energy == "diesel",
                                         "compressedNaturalGas": energy == "CNG", "electricEnergyStorage": energy == "EV"},
        "timestamp": int(inc["created_epoch"]),
        "vehicleLocation": {"positionLatitude": _mas(lat), "positionLongitude": _mas(lon)},
        "vehicleDirection": None if heading is None else int(heading // 2) % 180,   # 2-degree steps, as in the MSD
        "numberOfPassengers": seats["occupants"],
        # the simple top-level view the dispatcher reads first
        "summary": {"timestamp": inc["created_at"], "lat": lat, "lon": lon, "heading_deg": heading,
                    "vehicle_id": inc["unit_id"], "trigger": inc["trigger"], "severity_score": inc["severity_score"],
                    "severity_class": inc["severity_class"], "direction": inc["direction"],
                    "occupants": seats["occupants"], "belted": seats["belted"],
                    "airbag_state": (inc.get("airbag") or {}).get("deploy") and "deployed" or "not deployed",
                    "fix": gps.get("fix"), "sent_at_epoch": int(time.time())},
        "optionalAdditionalData": {
            "oid": "demo.crashguard.v1",
            "event_class": inc["event_class"], "p_crash": inc["p_crash"], "model": inc["model"],
            "seats": seats["seats"], "child_seat": seats["child_seat"],
            "airbag_decision": inc.get("airbag"),
            "fire_smoke": veh.get("fire_smoke"), "doors": veh.get("doors"),
            "imu_window": {"fs": imu.get("fs"), "accel_g": imu.get("accel_g"), "gyro_dps": imu.get("gyro_dps"),
                           "source": imu.get("source")},
        },
    }
