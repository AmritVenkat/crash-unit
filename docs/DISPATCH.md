# Dispatch: how an alert reaches the nearest ambulance

## What happens

1. **Alert arrives.** A RED or YELLOW alert with a location comes in over 4G or SMS.
2. **Nearest free ambulance is notified.** The server takes each free ambulance's current position, live or simulated, takes the four closest by straight line, and picks the one with the shortest road time (one OSRM request, straight-line estimate if OSRM is down). Only that crew's phone page (`/crew/AMB-0X`) shows the job, with sound and vibration.
3. **The crew answers.** They have 60 s to press **Accept** or **Decline**.
   - On Decline, or no answer, the job goes to the next nearest free ambulance, and the log records why.
   - If every ambulance is busy, the incident waits. The first ambulance to become free gets it.
   - The dispatcher can send any free ambulance by hand at any time. The page has an "Auto-notify nearest ambulance" switch.
4. **The job runs:** drive to the crash, on scene, transporting, at hospital, closed, then the ambulance is free again.
   - **Crew phone sharing GPS:** the ambulance moves with the phone. Arrival at the crash and at the hospital is detected automatically within 200 m. The crew can also press the status buttons.
   - **No phone:** the ambulance is **SIMULATED**. It drives along the OSRM road route at 10× speed (set with `CS_SIM_SPEED`). The page says this.
5. **No automatic dispatch** for GREEN alerts (call back to verify) or alerts without a location (call back for the location).

Everything is logged live on `/control`, printed in the server terminal, and shown by `python sim/watch.py`.

## Try it

```bash
uvicorn dashboard.app:app --host 0.0.0.0 --port 8000
python sim/demo_live.py        # SIMULATED crashes at 5 places, one crew declines
```

- **Control room:** http://localhost:8000/control (the digital-twin control room is now /admin, see docs/TWIN.md)
- **One ambulance's crew page:** http://localhost:8000/crew/AMB-02, or click a unit in the fleet bar.

## Crew phones (real GPS)

Phone browsers only share location with **https** pages (or localhost). To try it with a real phone:

1. Start the server as above.
2. Expose it over https with a tunnel, for example [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/): `cloudflared tunnel --url http://localhost:8000`. It prints an `https://….trycloudflare.com` address.
3. On the phone, open `https://…trycloudflare.com/crew/AMB-02`, tap **Turn on alert sound**, then **Share live location**.
4. Post a crash near the phone: `python sim/replay.py --scenario car_red --post http://localhost:8000 --at <phone lat>,<phone lon>`. If the phone is the nearest free ambulance, it gets the job.

> A tunnel makes the demo reachable from the internet. Set `CS_ADMIN_TOKEN` first, or anyone with the address can use it. Use it only for a short test, and stop it afterwards.

## What is real and what is not

| part | status |
|---|---|
| Nearest-unit choice, offer, decline, timeout, re-offer, queueing when all are busy | real logic, tested (`tests/test_dashboard.py`) |
| Crew page: offer, accept/decline, status buttons, phone GPS, geofence arrival | real; **not yet tried on a phone in a vehicle** |
| Ambulance movement without a phone | **SIMULATED** at 10× speed |
| Fleet and bases | **DEMO** points at town centres, not real 108 units |
| Choosing the nearest unit | road time from the public OSRM demo server. A real system needs its own OSRM |
| Choosing the hospital | RED: fastest Level 1 by road time, up to 60 min away. YELLOW: nearest Level 1 or general ER. The six Chennai trauma levels are **DEMO tags, not verified** |
| Security | operator login, crew keys and signed devices exist, but are off until `CS_ADMIN_TOKEN` and `CS_DEVICE_AUTH=enforce` are set |
| Persistence | alerts are kept in SQLite (`data/crashguard.db`) and survive a restart |
