"""Named scenarios for the virtual board. Each one is a short ride with scripted events, faults and a rider.

Every run draws its numbers (speeds, Delta-V, timings) from ranges, so the same scenario never repeats
exactly (domain randomisation). `expected` is what a correct unit should do:
  "alert"      an alert reaches the dispatcher
  "none"       nothing happens (no buzzer either)
  "cancelled"  the unit pre-alerts and the occupant cancels (a nuisance the occupant can absorb)
All SIMULATED. Locations are demo points in Tamil Nadu chosen by us.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import physics as P

PLACES = {
    "chennai_omr": (12.9516, 80.2410), "nh48_sriperumbudur": (12.9600, 79.9490),
    "vellore_bypass": (12.9165, 79.1325), "ecr_mahabalipuram": (12.6208, 80.1945),
    "kodaikanal_ghat": (10.2381, 77.4892), "chennai_anna_salai": (13.0569, 80.2425),
}


@dataclass
class Plan:
    """A concrete run of a scenario (all random draws already made)."""
    events: list[tuple[float, str, dict]]          # (time s, event name in physics.EVENTS, kwargs)
    faults: list[tuple[float, str, float]]         # (time s, fault, duration s)
    rider: dict                                    # {"cancel_after_s": x} | {"sos_at": t} | {}
    duration_s: float
    cruise_kmh: float


@dataclass
class Scenario:
    id: str
    title: str
    profile: str
    road: str
    place: str
    expected: str
    story: str
    build: Callable                                # (rng) -> Plan
    parked: bool = False
    tags: list = field(default_factory=list)

    def public(self) -> dict:
        return {"id": self.id, "title": self.title, "profile": self.profile, "road": self.road, "place": self.place,
                "expected": self.expected, "story": self.story, "tags": self.tags, "parked": self.parked}


T0 = 10.0          # event time: leaves time for the detector to calibrate and the speed gate to see movement
TAIL = 26.0        # after the event: roll check + inactivity + 15 s cancel window + margin


def _crash_plan(rng, cruise, events, faults=(), rider=None, tail=TAIL):
    return Plan(list(events), list(faults), rider or {}, T0 + tail, cruise)


def _bike_lowside(r):
    v = r.uniform(45, 70)
    return _crash_plan(r, v, [(T0, "fall", {"to_deg": float(r.choice([-1, 1]) * r.uniform(80, 95)), "slide": True})])


def _bike_highside(r):
    return _crash_plan(r, r.uniform(55, 80), [(T0, "highside", {})])


def _bike_rear_ended(r):
    return _crash_plan(r, r.uniform(30, 45), [(T0, "crash", {"dv_kmh": r.uniform(20, 35), "direction": "rear", "post_s": 0.3}),
                                              (T0 + 0.35, "fall", {"to_deg": r.uniform(80, 95), "slide": True})])


def _bike_head_on(r):
    return _crash_plan(r, r.uniform(50, 70), [(T0, "crash", {"dv_kmh": r.uniform(40, 60), "direction": "front", "post_s": 0.2}),
                                              (T0 + 0.25, "fall", {"to_deg": r.uniform(80, 100), "slide": False})])


def _bike_potholes(r):
    ev = [(T0 + i * r.uniform(3, 6), "pothole", {"deep": bool(r.random() < 0.3)}) for i in range(6)]
    return Plan(ev, [], {}, T0 + 40, r.uniform(30, 50))


def _bike_breakers(r):
    ev = [(T0 + i * r.uniform(4, 7), "speed_breaker", {}) for i in range(5)]
    return Plan(ev, [], {}, T0 + 40, r.uniform(25, 45))


def _bike_kickstand(r):
    return Plan([(T0, "parked_tipover", {})], [], {}, T0 + 25, 0.0)


def _bike_rough(r):
    return Plan([(T0, "rough", {"seconds": 40.0, "gain": r.uniform(3, 5)})], [], {}, T0 + 45, r.uniform(25, 40))


def _bike_minor_skid(r):
    return _crash_plan(r, r.uniform(15, 25), [(T0, "fall", {"to_deg": r.uniform(70, 85), "slide": True})],
                       rider={"cancel_after_s": r.uniform(4, 9)})


def _bike_ditch(r):
    return _crash_plan(r, r.uniform(40, 60), [(T0, "ditch", {"drop_m": r.uniform(1.5, 4.0)})])


def _car_frontal(r):
    return _crash_plan(r, r.uniform(60, 90), [(T0, "crash", {"dv_kmh": r.uniform(35, 60), "direction": "front"})])


def _car_tbone(r):
    return _crash_plan(r, r.uniform(25, 45), [(T0, "crash", {"dv_kmh": r.uniform(20, 35), "direction": str(r.choice(["left", "right"]))})])


def _car_rear_minor(r):
    return _crash_plan(r, r.uniform(10, 25), [(T0, "crash", {"dv_kmh": r.uniform(8, 14), "direction": "rear"})],
                       rider={"cancel_after_s": r.uniform(3, 8)})


def _car_rollover(r):
    return _crash_plan(r, r.uniform(50, 75), [(T0, "sharp_turn", {}), (T0 + 1.2, "rollover", {"turns": float(r.choice([0.5, 0.75, 1.0]))})])


def _car_pothole(r):
    return Plan([(T0 + i * r.uniform(3, 5), "pothole", {"deep": True}) for i in range(4)], [], {}, T0 + 30, r.uniform(40, 60))


def _car_kerb(r):
    return Plan([(T0, "kerb", {}), (T0 + 6, "kerb", {})], [], {}, T0 + 25, r.uniform(20, 35))


def _car_hard_brake(r):
    return Plan([(T0, "hard_brake", {"to_kmh": 0.0})], [], {}, T0 + 25, r.uniform(60, 90))


def _car_parking_bump(r):
    return Plan([(T0, "parking_bump", {})], [], {}, T0 + 25, 0.0)


def _car_power_cut(r):
    return _crash_plan(r, r.uniform(60, 80), [(T0, "crash", {"dv_kmh": r.uniform(40, 55), "direction": "front"})],
                       faults=[(T0 + 0.15, "power_cut", 999.0)])


def _car_tunnel(r):
    return _crash_plan(r, r.uniform(50, 70), [(T0, "crash", {"dv_kmh": r.uniform(30, 45), "direction": "front"})],
                       faults=[(T0 - 6.0, "gps_loss", 60.0)])


def _car_no_network(r):
    return _crash_plan(r, r.uniform(60, 80), [(T0, "crash", {"dv_kmh": r.uniform(35, 50), "direction": "front"})],
                       faults=[(0.0, "net_down", 999.0)], tail=TAIL + 25)


def _car_pileup(r):
    return _crash_plan(r, r.uniform(60, 80), [(T0, "crash", {"dv_kmh": r.uniform(30, 40), "direction": "front", "post_s": 1.2}),
                                              (T0 + 1.5, "crash", {"dv_kmh": r.uniform(12, 20), "direction": "rear"})])


def _car_sensor_fault(r):
    return _crash_plan(r, r.uniform(50, 70), [(T0, "crash", {"dv_kmh": r.uniform(35, 50), "direction": "front"})],
                       faults=[(T0 - 3.0, "sensor_fault", 2.0)])


def _truck_rollover(r):
    return _crash_plan(r, r.uniform(40, 60), [(T0, "sharp_turn", {}), (T0 + 1.0, "rollover", {"turns": 0.25})])


def _truck_frontal(r):
    return _crash_plan(r, r.uniform(45, 65), [(T0, "crash", {"dv_kmh": r.uniform(20, 35), "direction": "front"})])


def _truck_breakers(r):
    return Plan([(T0 + i * r.uniform(5, 8), "speed_breaker", {}) for i in range(4)], [], {}, T0 + 40, r.uniform(30, 45))


def _device_drop(r):
    return Plan([(T0, "device_drop", {})], [], {}, T0 + 25, 0.0)


def _commute(r):
    """10-minute city commute with random potholes, breakers, braking and turns: false alarms per km."""
    t, ev = T0, []
    while t < 600:
        name = str(r.choice(["pothole", "pothole", "speed_breaker", "hard_brake", "sharp_turn", "kerb"]))
        kw = {"deep": bool(r.random() < 0.15)} if name == "pothole" else ({"to_kmh": float(r.uniform(5, 20))} if name == "hard_brake" else {})
        ev.append((t, name, kw))
        t += float(r.exponential(12.0)) + 3.0
    return Plan(ev, [], {}, 610.0, r.uniform(30, 45))


def _sos(r):
    return Plan([], [], {"sos_at": T0 + 2}, T0 + 8, r.uniform(20, 40))


S = Scenario
SCENARIOS: dict[str, Scenario] = {s.id: s for s in [
    S("bike_lowside_night", "Night highway: bike slides out, rider down", "two_wheeler", "highway", "nh48_sriperumbudur",
      "alert", "Solo rider loses the front on a curve at night. Bike slides on its side and stops. Rider does not move.",
      _bike_lowside, tags=["golden-hour", "solo"]),
    S("bike_highside", "High-side: rider thrown, bike flips", "two_wheeler", "highway", "ecr_mahabalipuram",
      "alert", "Rear wheel slides then grips; the bike snaps over the high side and hits the road hard.", _bike_highside),
    S("bike_rear_ended", "Bike rear-ended by a car at a junction", "two_wheeler", "city", "chennai_omr",
      "alert", "A car hits the bike from behind at a signal; the bike goes down.", _bike_rear_ended),
    S("bike_head_on_bus", "Head-on with a bus (beyond 16 g)", "two_wheeler", "rural", "vellore_bypass",
      "alert", "Overtaking on a two-lane road, head-on with a bus. The pulse goes past the MPU6050's 16 g.",
      _bike_head_on, tags=["clipping"]),
    S("bike_potholes", "City potholes (should stay quiet)", "two_wheeler", "city", "chennai_anna_salai",
      "none", "Six potholes in a row, some deep. A correct unit does nothing.", _bike_potholes, tags=["false-alarm"]),
    S("bike_speed_breakers", "Speed breakers (should stay quiet)", "two_wheeler", "city", "chennai_omr",
      "none", "Five unmarked speed breakers taken a bit fast.", _bike_breakers, tags=["false-alarm"]),
    S("bike_kickstand", "Parked bike falls off its stand", "two_wheeler", "city", "chennai_anna_salai",
      "none", "Nobody is riding. The bike tips over in the parking lot. Needs a speed source to reject.",
      _bike_kickstand, parked=True, tags=["false-alarm", "needs-speed"]),
    S("bike_rough_road", "Broken rural road for 40 s", "two_wheeler", "rural", "vellore_bypass",
      "none", "Long stretch of broken tarmac and gravel.", _bike_rough, tags=["false-alarm"]),
    S("bike_minor_skid", "Low-speed skid, rider gets up and cancels", "two_wheeler", "city", "chennai_omr",
      "cancelled", "Slow slide on sand at a corner. Rider is fine and presses CANCEL.", _bike_minor_skid),
    S("bike_ditch", "Bike off the road into a ditch", "two_wheeler", "rural", "vellore_bypass",
      "alert", "Leaves the road into a 2-4 m ditch at night. Barometer sees the drop.", _bike_ditch, tags=["barometer"]),
    S("car_frontal_highway", "Car frontal crash on the highway", "car", "highway", "nh48_sriperumbudur",
      "alert", "Car hits a stalled truck at highway speed. Airbags fire.", _car_frontal, tags=["airbag"]),
    S("car_tbone", "T-bone at an unsignalled junction", "car", "city", "chennai_anna_salai",
      "alert", "Side impact from a car running the junction.", _car_tbone),
    S("car_rear_minor", "Minor rear-end, driver cancels", "car", "city", "chennai_omr",
      "cancelled", "Low-speed rear-end in traffic. Driver is fine and cancels.", _car_rear_minor),
    S("car_rollover_ghat", "Rollover on a ghat road", "car", "ghat", "kodaikanal_ghat",
      "alert", "Takes a hairpin too fast and rolls.", _car_rollover, tags=["rollover"]),
    S("car_deep_potholes", "Deep potholes at speed (should stay quiet)", "car", "rural", "vellore_bypass",
      "none", "Four deep potholes. Hard hits, no crash.", _car_pothole, tags=["false-alarm"]),
    S("car_kerb_strike", "Kerb strike while parking (should stay quiet)", "car", "city", "chennai_anna_salai",
      "none", "Scrapes a kerb twice.", _car_kerb, tags=["false-alarm"]),
    S("car_emergency_brake", "Emergency stop (should stay quiet)", "car", "highway", "nh48_sriperumbudur",
      "none", "Full braking from highway speed to a stop.", _car_hard_brake, tags=["false-alarm"]),
    S("car_parking_bump", "Parked car nudged (should stay quiet)", "car", "city", "chennai_omr",
      "none", "Another car bumps this one in a parking lot.", _car_parking_bump, parked=True,
      tags=["false-alarm", "needs-speed"]),
    S("car_crash_power_cut", "Frontal crash that cuts the 12 V supply", "car", "highway", "nh48_sriperumbudur",
      "alert", "The crash tears the battery cable. Without a backup cell the unit dies.", _car_power_cut,
      tags=["fault", "power"]),
    S("car_crash_tunnel", "Crash in an underpass with no GPS", "car", "city", "chennai_anna_salai",
      "alert", "GPS lost in an underpass just before the crash. Only a stale fix is available.", _car_tunnel,
      tags=["fault", "gps"]),
    S("car_crash_no_network", "Crash where data is down (SMS fallback)", "car", "highway", "vellore_bypass",
      "alert", "No mobile data on this stretch. HTTP fails, the SMS fallback must carry the alert.", _car_no_network,
      tags=["fault", "network"]),
    S("car_pileup", "Pile-up: hit, then hit again from behind", "car", "highway", "nh48_sriperumbudur",
      "alert", "Frontal crash, then the car behind hits it 1.5 s later.", _car_pileup, tags=["multi-impact"]),
    S("car_sensor_glitch", "IMU glitch just before a crash", "car", "highway", "ecr_mahabalipuram",
      "alert", "The I2C bus drops out for 2 s just before the crash.", _car_sensor_fault, tags=["fault", "sensor"]),
    S("truck_rollover", "Loaded truck tips over on a curve", "truck", "highway", "vellore_bypass",
      "alert", "Truck takes a curve too fast and tips on its side.", _truck_rollover, tags=["rollover"]),
    S("truck_frontal", "Truck frontal crash (long, low pulse)", "truck", "highway", "nh48_sriperumbudur",
      "alert", "Truck rear-ends another truck. Heavy, long pulse with low peak g.", _truck_frontal),
    S("truck_breakers", "Loaded truck over speed breakers", "truck", "city", "chennai_omr",
      "none", "Four speed breakers with a full load.", _truck_breakers, tags=["false-alarm"]),
    S("device_dropped", "Unit dropped during installation", "car", "city", "chennai_omr",
      "none", "Technician drops the unit on the floor while fitting it.", _device_drop, parked=True,
      tags=["false-alarm", "needs-speed"]),
    S("manual_sos", "Rider presses SOS (medical emergency)", "two_wheeler", "city", "chennai_anna_salai",
      "alert", "No crash: the rider feels unwell and holds SOS.", _sos),
    S("commute_10min", "10-minute city commute (false alarms per km)", "two_wheeler", "city", "chennai_omr",
      "none", "Ordinary commute with potholes, breakers, braking and turns.", _commute, tags=["false-alarm", "long"]),
]}
