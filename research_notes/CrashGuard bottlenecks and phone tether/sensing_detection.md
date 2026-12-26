# CrashGuard: sensing and crash-detection bottlenecks (ESP32 + MPU6050, 200 Hz)

Scope: sensor limits, sample rate/filtering, Delta-V, severity, two-wheeler fall detection and false positives, mounting, detection without GPS, testing without crashes. About 16 tool calls were used. Several datasheet pages (TDK MPU-6000/6050 PDF returned HTTP 503; WreckWatch PDF could not be text-extracted) were not readable. Numbers not confirmed from a source are listed under Gaps, not as findings.

## 1. MPU6050 limits: saturation, noise, rate, EOL, counterfeits, drift

### Takeaway
The MPU6050's +/-16 g ceiling is far below car crash pulses: the EU eCall test corridor peaks at 65-77 g, and sled tests run at 24-35 g. Peak g and Delta-V will clip and under-read in exactly the serious car and truck crashes that matter. The part is also EOL. TDK names the ICM-42670-P as its replacement, and the ICM-42688-P is the better-performing sibling.

### Cited Findings
- The EU eCall (UN/EU 112-based) inertial-load test pulse corridor reaches a maximum curve of 77 g at about 25 ms. The minimum-curve plateau is 65 g and the maximum-curve plateau 77 g. The test checks that the eCall unit keeps working after a severe crash pulse. — [EU eCall regulation draft (parlament.gv.at)](https://www.parlament.gv.at/dokument/XXV/EU/114866/imfname_10654172.pdf)
- A 2025 Chinese paper on automatic emergency-call triggering used sled tests with peak accelerations of 24-35 g, comparable to or slightly above UN R94/R95 crash intensity. Source is in Chinese; this is a search-summary translation. — [Automobile Technology journal, 2024-0644](https://castjournals.cast.org.cn/joweb/qcjs/CN/PDF/10.19620/j.cnki.1000-3703.20240644)
- An analysis of 1,094 NHTSA crash tests computed occupant-compartment peak deceleration, onset rate, duration and Delta-V, with data filtered at CFC 60 (100 Hz). The spread of peak deceleration across vehicle classes narrowed from 17.1 g (1997-1999 models) to 10.7 g in newer generations. — [PMC3503406](https://pmc.ncbi.nlm.nih.gov/articles/PMC3503406)
- Crash-pulse sensors should sit where deformation is minor or absent, so the signal is rigid-body motion. — [SAE 2012-01-0548, Crash Test Pulses for Advanced Batteries](https://saemobilus.sae.org/papers/crash-test-pulses-advanced-batteries-2012-01-0548)
- TDK lists the MPU-6050 as EOL. Its product page says "The ICM-42670-P is the recommended replacement for the EOL MPU-6050." Distributors show "NOT RECOMMENDED FOR NEW DESIGN", and Avnet shows "Obsolete". — [TDK MPU-6050 page](https://adm.invensense.tdk.com/mpu-6050-six-axis-gyro-accelerometer); [TDK "not for new design"](https://adm.invensense.tdk.com/mpu-6050-not-new-design); [Avnet](https://www.avnet.com/shop/apac/search/MPU-6050); [Rapid Online: MPU6050 alternatives](https://www.rapidonline.com/news/mpu6050-alternatives-equivalents)
- One SparkFun community post calls the ST ISM330DLC a superior replacement: "more accurate, less offset and much less noisy". This is user opinion. — [SparkFun forum](https://community.sparkfun.com/t/mpu6050-obsolete/63218)

### Inferences
- With +/-16 g full scale, any car or truck crash with a rigid-body pulse above 16 g (most frontal crashes at real-world speeds, judging by the 24-77 g test pulses) will flat-top. Effects of clipping:
  - Peak-g severity always reads "16 g". GREEN/YELLOW/RED from peak g cannot tell a 20 g crash from a 60 g crash.
  - Delta-V integrated from a clipped pulse is systematically low. The car rule "Delta-V >= 6 km/h" will still fire, but the severity Delta-V will be underestimated.
- Low-severity crashes (the 3-4 g trigger region) sit well inside +/-16 g, so detection is not the problem. Severity grading is.
- An EOL part plus cheap GY-521 clones means the parts may not be genuine and may vary from batch to batch. Calibrate per unit (6-position static calibration for offset and scale) and log the WHO_AM_I register value. Clone boards commonly return different WHO_AM_I values (community-reported, not verified here).

### Gaps
- MPU6050 datasheet numbers could not be fetched (TDK PDF returned 503). From recollection, unverified: accel noise about 400 µg/√Hz, accel output max 1 kHz, 1024-byte FIFO, I2C 400 kHz, zero-g offset tempco about +/-35 mg (X/Y). Check against PS-MPU-6000A rev 3.4 before citing.
- No primary source found on counterfeit GY-521 prevalence. Evidence is anecdotal (forums).
- No sourced chassis-level peak-g values for real-world (not test) Indian crashes or for motorcycle-to-car impacts. ISO 13232 (motorcycle impact test) parts 4/6 are paywalled. — [ISO 13232-4](https://www.iso.org/standard/37424.html)

## 2. Better IMUs and high-g accelerometers (price and India availability)

### Takeaway
Best cheap upgrade path:
- **Low-g channel:** ICM-42688-P (70 µg/√Hz, 2 kB FIFO, about ₹279 as a bare chip in India) or LSM6DSO/LSM6DSOX. The LSM6DSOX adds an on-chip decision-tree Machine Learning Core. A ₹365 LSM6DSO breakout is sold in India.
- **High-g channel:** ADXL372 (+/-200 g, peak capture, about 1.4 µA impact mode) or ADXL375 (+/-200 g, 32-level FIFO, up to 1 kHz bandwidth). This channel fixes the saturation and severity problem.

### Cited Findings
- ICM-42688-P:
  - Accel noise 70 µg/√Hz. A TDK comparison table gives X/Y 65 and Z 70.
  - +/-16 g, 16-bit, 2 kB FIFO. FIFO packets carry 18-bit accel and 19-bit gyro data.
  - ODR conflict: an older TDK table says 32 kHz, while the current product page says accel ODR 1.5625 Hz-6.4 kHz.
  - Sources: [TDK ICM-42688-P product page](https://invensense.tdk.com/products/icm-42688-p/); [TDK SmartMotion flyer](https://invensense.tdk.com/wp-content/uploads/2024/12/tdk-invensense-flyers_smartmotion.pdf); [Farnell datasheet](https://www.farnell.com/datasheets/3045877.pdf)
- LSM6DSOX Machine Learning Core:
  - Runs decision-tree logic in hardware, up to 8 trees in parallel.
  - Computes features over a user-set window, with an optional "meta-classifier" output filter.
  - Sources: [ST AN5259 LSM6DSOX MLC](https://www.st.com/resource/zh/application_note/an5259-lsm6dsox-machine-learning-core-stmicroelectronics.pdf); [ST decision tree design tip DT0139](https://www.st.com/resource/en/design_tip/dm00747046-decision-tree-generation-stmicroelectronics.pdf); [ST community MLC inclination example](https://community.st.com/mems-and-sensors-62/how-to-use-the-machine-learning-core-to-detect-inclination-angles-an-example-with-lsm6dsox-148)
- ADXL372:
  - +/-200 g, 12-bit at 100 mg/LSB, deep multimode FIFO, several activity-detection modes.
  - Can capture only the peak acceleration of over-threshold events.
  - Always-on impact mode draws about 1.4 µA.
  - Source: [ADI ADXL372 datasheet](https://wcm-cce.cldnet.analog.com/media/en/technical-documentation/data-sheets/adxl372.pdf); [ADI product page](https://www.analog.com/en/products/adxl372.html)
- ADXL375: 32-level FIFO, bandwidth up to 1 kHz, shock event detection, about 35 µA in measurement mode. — [Mouser India ADXL37x](https://www.mouser.in/new/analog-devices/analog-devices-adxl37-accelerometers/)
- India prices (search snippets; may be stale):
  - ICM-42688-P bare QFN-14 chip: ₹279 at Flyrobo. — [Flyrobo](https://www.flyrobo.in/icm-42688-p-qfn-14-6-axis-accelerometer-and-gyroscope-motion-sensor)
  - EV_ICM-42688-P board: about ₹3,024 at Mouser India, on order. — [Mouser India](https://www.mouser.in/c/sensors/sensor-development-tools/multiple-function-sensor-development-tools/?m=TDK)
  - DK-42688-P kit: ₹13,487 at Tanotis. — [Tanotis](https://tanotis.com/products/invensense-dk-42688-p-development-kit-icm-42688-p-6-axis-motion-sensor)
  - Generic ICM42688 module (I2C/SPI): listed on Fruugo India. — [Fruugo India](https://www.fruugoindia.com/icm42688-six-axis-imu-module-6-axis-attitude-sensor-module-low-temperature-drift-and-offset-supports-iic-spi-driver/p-464825466)
  - SmartElex LSM6DSO breakout: ₹365 at Robocraze (marked down from ₹789; low stock). — [Robocraze](https://robocraze.com/products/smartelex-lsm6dso-6-dof-accelerometer-and-gyroscope-sensor-breakout)
  - Same breakout also listed on Robu. — [Robu](https://st.robu.in/?p=1931058)
  - Adafruit LSM6DSOX breakout: ₹1,379 at Thingbits, out of stock. — [Thingbits](https://legacy.thingbits.in/products/adafruit-lsm6dsox-6-dof-accelerometer-gyro-sensor-stemma-qt-qwiic)
  - LSM6DSOXTR bare chip: ₹457 at Digi-Key India. — [Digi-Key India](https://www.digikey.in/en/products/detail/stmicroelectronics/LSM6DSOXTR/9841887)
  - LSM6DSO32 (+/-32 g variant): listed at Digi-Key India. — [Digi-Key India LSM6DSO32TR](https://www.digikey.in/en/products/detail/stmicroelectronics/LSM6DSO32TR/11696265)

### Inferences
- Recommended sensor pair: a low-g 6-axis IMU on SPI (ICM-42688-P or LSM6DSO32) plus an ADXL375 or ADXL372 high-g channel. Sample the high-g channel at ≥1 kHz into FIFO. Use the low-g channel for orientation, tilt, rollover, stillness, and ML features. Use the high-g channel for peak g and Delta-V.
- LSM6DSO32 (+/-32 g) is a middle option. It roughly doubles headroom but still clips above about 32 g.
- The ADXL372 peak-capture mode suits an always-on, low-power "was there an impact and how big" use (for example, a parked-vehicle hit). It is not ideal for full pulse-shape Delta-V, because its noise is coarse at 100 mg/LSB.
- The LSM6DSOX MLC could offload the 2 s window classifier to the sensor. Decision trees only, so the current ML model would have to be refit as a tree.

### Gaps
- H3LIS331DL and LIS331HH: no specs or prices retrieved this session.
- BMI270/BMI088: not researched (budget).
- ADXL375/ADXL372 India stock and price: not retrieved. Only the Mouser India listing is known.
- LSM6DSOX noise density and max ODR not confirmed from the datasheet. The "6.6 kHz" figure is unverified.

## 3. Sample rate, filtering and Delta-V accuracy

### Takeaway
US EDRs (49 CFR 563) must report Delta-V at 100 samples/s over 0-250 ms, with ±10% accuracy and 1 km/h resolution, over a range of -100 to +100 km/h. Crash-test practice filters vehicle acceleration at CFC 60 (about 100 Hz, Butterworth basis). One vendor rule says CFC 60 needs at least 600 Hz sampling. CrashGuard's 200 Hz is borderline for the pulse but adequate for Delta-V, provided the anti-alias DLPF is set correctly and the sensor does not clip. Raise raw sampling to ≥1 kHz via FIFO.

### Cited Findings
- 49 CFR 563.7: longitudinal Delta-V is recorded from 0 to 250 ms (or End of Event + 30 ms, whichever is shorter) at 100 samples per second. Lateral Delta-V uses the same window and rate. Pre-crash data is -5.0 to 0 s at 2 Hz for vehicles built before 1 Sept 2027. — [Cornell LII 49 CFR 563.7](https://www.law.cornell.edu/cfr/text/49/563.7)
- 49 CFR 563.8 Table III:
  - Longitudinal and lateral Delta-V: range -100 to +100 km/h, accuracy ±10%, resolution 1 km/h.
  - Longitudinal and lateral acceleration range, accuracy and resolution are "at option of manufacturer".
  - Acceleration time-history must be filtered during recording or download, but no filter class is specified.
  - Source: [Cornell LII 49 CFR 563.8](https://www.law.cornell.edu/cfr/text/49/563.8)
- A Dec 2024 NHTSA rulemaking proposes extending pre-crash capture from 5 s at 2 Hz to 20 s at 10 Hz. Finalization not confirmed. — [Federal Register 2024-29862](https://www.govinfo.gov/content/pkg/FR-2024-12-18/html/2024-29862.htm)
- SAE J211 defines four filter classes for impact-test channels: CFC 60, 180, 600 and 1000. They derive from a Butterworth prototype with cutoff = 5/3 × CFC, so CFC 60 is about 100 Hz. Filters are phaseless 4-pole. CFC 60 is used for total-vehicle comparisons, simulations and sleds; CFC 600 for components. — [DADiSP CFC](https://www.dadisp.com/cfc1.htm); [SAE J211/1_202208](https://saemobilus.sae.org/content/J211/1_202208)
- One analysis-software vendor requires sampling >6× the filter's 3 dB cutoff, so ≥600 Hz for CFC 60. This is a tool requirement, not quoted from J211 itself. — [Weisang FlexPro CFC filter](https://www.weisang.com/en/?p=23719)
- The NHTSA 1,094-test analysis filtered vehicle acceleration at CFC 60 before computing Delta-V. — [PMC3503406](https://pmc.ncbi.nlm.nih.gov/articles/PMC3503406)

### Inferences
- Delta-V is the integral of acceleration, which acts as a low-pass filter. 200 Hz is fine for Delta-V on a 60-150 ms car pulse (12-30 samples), provided three conditions hold:
  - (a) The sensor's internal DLPF is set below about 100 Hz, so higher-frequency ringing does not alias.
  - (b) The signal does not clip.
  - (c) Offset is removed just before the event. A 10 mg bias over 250 ms adds about 0.09 km/h, so it is negligible. Drift matters only for long windows.
- The bigger Delta-V error is clipping (Section 1), not sample rate.
- Peak-g and the two-wheeler "3.5 g for 20 ms" rule are sensitive to sample rate and filter: 20 ms is only 4 samples at 200 Hz. A short spike can be missed or doubled depending on the filter. Recommendation:
  - Sample at 1 kHz into FIFO (ICM-42688/LSM6DSO support this; read in bursts over SPI).
  - Apply a CFC 60-like low-pass (about 100 Hz) in software.
  - Make the detector decisions on the filtered stream, then decimate for ML.
- At 200 Hz on I2C, the MPU6050 needs 14-byte burst reads every 5 ms. ESP32 task jitter will drop samples unless the FIFO is used. Polling without FIFO is a likely silent bottleneck (inference; verify by logging sample timestamps).
- To be EDR-comparable, report Delta-V over a fixed 0-250 ms window from trigger, at 100 Hz output.

### Gaps
- No primary source retrieved on the eCall (UN R144) crash-detection trigger sample rate, or on how production airbag ECUs sample (typically kHz; not confirmed here).
- SAE J211 full text is paywalled. The 600 Hz minimum is a vendor interpretation.

## 4. Severity estimation: Delta-V to injury risk, peak g, motorcycles

### Takeaway
Validated car-occupant severity models (URGENCY, AACN/OnStar-type logistic regressions) use Delta-V, principal direction of force, seatbelt, rollover, multiple impacts and vehicle type, not peak g. CrashGuard's Delta-V + direction + rollover inputs match that literature. Peak g should be demoted to a secondary feature. No equivalent validated model was found for motorcycles.

### Cited Findings
- URGENCY (Malliaris et al., 1997) is a logistic regression that predicts the likelihood of AIS 3+ injury from crash conditions. It was the first widely disseminated model of its kind. — [PMC3217552](https://pmc.ncbi.nlm.nih.gov/articles/PMC3217552); [PMC7035169](https://pmc.ncbi.nlm.nih.gov/articles/PMC7035169)
- More than 10 URGENCY variants exist. They predict MAIS 3+ risk using different variable sets. — [NHTSA ESV 25-000313](https://www-nrd.nhtsa.dot.gov/pdf/ESV/Proceedings/25/25ESV-000313.pdf)
- AACN model inputs include principal direction of force, Delta-V, airbag deployment, number of impacts, vehicle type and rollover. — [Traffic Injury Prevention 2015](https://informahealthcare.com/doi/full/10.1080/15389588.2015.1012664)
- Kononen, Flannagan & Wang (2011), Accident Analysis & Prevention 43:112-122, built the OnStar AACN logistic model. The target is ISS 15+. Coefficients were not retrieved. — cited in [PMC7035169](https://pmc.ncbi.nlm.nih.gov/articles/PMC7035169)
- MAIS3+ risk at 30 mph Delta-V, by impact mode (search summary of PMC3217552; model attribution not verified):
  - Frontal: about 38.9%
  - Near-side: 83.8%
  - Far-side: 47.8%
  - Rear: 19.9%
  - Source: [PMC3217552](https://pmc.ncbi.nlm.nih.gov/articles/PMC3217552)
- NHTSA has a publication on AACN/URGENCY field-triage algorithms. — [NHTSA 813219](https://crashstats.nhtsa.dot.gov/Api/Public/Publication/813219)

### Inferences
- Direction matters as much as Delta-V: near-side risk at the same Delta-V is about 2× frontal. Severity rules should weight lateral (side) Delta-V more heavily than longitudinal.
- These models were fit on US car occupants with belts and airbags. Applying them to Indian two-wheelers or trucks is not validated. Use them as a car-only basis and label the severity output "indicative".
- For two-wheelers, the best available severity proxies are pre-crash speed and rider separation/stillness. Fall-type detection (lowside, highside, collision) is also used, though no validated injury model was found. Without GPS, pre-crash speed is unknown (see Section 7).

### Gaps
- No motorcycle Delta-V/peak-g to injury-risk curve found.
- CDC Field Triage 2021 vehicle-telemetry criterion text not retrieved.
- Kononen 2011 coefficients not retrieved.

## 5. Two-wheeler fall/crash detection literature, datasets, false-positive sources

### Takeaway
Two critical findings for CrashGuard:
- **Boubezoul dataset:** the IMU in the Boubezoul 2019 PTW dataset is ranged at only ±1.8 g. That fully explains why falls "peaked under 2.6 g": the sqrt(3) × 1.8 = 3.1 g vector maximum clips per axis. Its acceleration channel looks gravity-compensated, which would explain the post-fall |a| ≈ 0.13 g. The dataset therefore cannot validate a 3.5 g impact threshold at all.
- **Fixed thresholds:** the Politecnico di Milano group showed that fixed-threshold motorcycle crash detection produces false positives during normal riding. Their anomaly-detection (cepstrum) method had zero false triggers in 80 h, at the cost of a 3.6 s detection delay.

### Cited Findings
- Boubezoul et al. 2019, Data in Brief PTW fall dataset:
  - Sensor: Bosch automotive 3D IMU (3 accelerometers, 3 gyroscopes) at 1000 samples/s with 4 µs time stamping. Acceleration range "±1.8 g"; gyro "100°/s resolution".
  - Riders: falls performed by a stuntman; near-falls and extreme manoeuvres by professional riders.
  - Fall scenarios (4), with durations from first pad touch to rider's hips on the ground:
    - Slippery straight road: 296 ms
    - Leaning: 214 ms
    - Roundabout: 284 ms
    - Curve: 270 ms
  - Other events: extreme braking, accelerating, fall-like manoeuvres, zigzags.
  - Target speed 90 kph after a 200 m run-up (as stated).
  - Mounting location not specified. Whether acceleration units are g or m/s², and whether gravity is removed, is not stated.
  - Licence: CC BY.
  - Source: [Boubezoul et al., Data in Brief, PMC6660605](https://pmc.ncbi.nlm.nih.gov/articles/PMC6660605/)
- Boubezoul's own threshold method triggers when ‖a‖ < 0.5 g and ‖ω‖ > 2 rad/s, a "near free-fall" condition. Gelmini et al. recalibrated it to 7.86 m/s² (≈0.80 g) and 1.77 rad/s for their sensor. — [Gelmini, Panzani, Savaresi, arXiv 1907.09453](https://ar5iv.arxiv.org/html/1907.09453)
- Gelmini et al. study details:
  - Setup: 5-DoF IMU at 100 Hz; 10 professional riders, on-track, more than 80 h of riding, 7 crashes.
  - Crash types: front lowside ×2, cornering lowside, highside ×2, sliding ×2.
  - Threshold method: false activations during normal riding. The authors conclude "static threshold methods do not seem a viable solution in real eCall applications".
  - One-class cepstrum anomaly detector: zero triggers over the 80 h validation set; detected all crashes; delay 3.64 s.
  - Source: [arXiv 1907.09453](https://arxiv.org/pdf/1907.09453); related validation in [Politecnico di Milano IFAC paper](https://re.public.polimi.it/retrieve/e0c31c10-5add-4599-e053-1705fe0aef77/1-s2.0-S2405896319307025-main.pdf)
- Bosch Help Connect (motorcycles):
  - Uses the bike's IMU, sampling acceleration and angular rate 100 times/s, with a crash algorithm that separates real crashes from tip-overs. Parked-bike tip-over is handled as a separate case.
  - Bosch crashed 18 motorcycles to build the algorithm.
  - Launched in Germany via the Calimoto app with a rigidly mounted phone.
  - Sources: [Rushlane](https://www.rushlane.com/bosch-launches-sos-system-for-bikers-12364211.html); [MCN](https://motorcyclenews.com/news/new-tech/bosch-accident-detection-system); [Engadget](https://www.engadget.com/bosch-motorcycle-crash-detection-060119306.html); [Neowin](https://www.neowin.net/news/bosch-introduces-automatic-crash-detection-service-for-motorcycles/)
- A motocross IMU classifier study (TU Delft) covered 6 activities including falls. Accuracy was about 74-78%, dropping to about 68-79% on new riders and tracks. — [TU Delft repository](https://repository.tudelft.nl/file/File_ee26e31f-797c-42b5-a614-dd2378566277)
- Wearable fall-detector analogue (pedestrians): real-world false alarms over 1-day monitoring ranged from 3 to 85 per subject, depending on algorithm. An ML study reported >80% sensitivity at 0.56 false alarms/hour. — [PMC3353905](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3353905/); [PMC7697900](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7697900/)
- Phone crash detection (cars):
  - Patents filter phone drops: the threshold sits above typical drop values, plus a velocity-profile check (a phone dropped while walking does not match vehicle speed). Example values: about 3 g for car deceleration, with a 2-2.5 g band flagged as "drop". Optional requirements: above threshold for about 1 s, or on ≥2 axes.
  - A drop signature is near-0 g free fall, then an impact spike, then near-0 g bounce, all within about 20 ms.
  - Sources: [US7119669](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7119669); [US10083551 Automatic crash detection](https://patents.google.com/patent/US10083551)
- Apple Crash Detection has false-triggered on roller-coaster stops, and Apple states it "cannot detect all car crashes". Life360 detection only arms above 25 mph (GPS speed gate). Sentiance reports about 5× fewer false positives after adding a signal-energy check; its smoothed signal takes 10-20 s to settle after high-energy activity. — [Apple support](https://apple.co/3Dnfokj); [Wikipedia: Crash Detection](https://en.Wikipedia.com/wiki/Crash_Detection); [Life360](https://www.life360.com/?p=208202); [Coverager on Sentiance](https://coverager.com/?p=172214)
- WreckWatch (Vanderbilt): Android crash detection with explicit false-positive evaluation and accident reconstruction. Thresholds could not be extracted this session. — [WreckWatch paper](https://www.dre.vanderbilt.edu/~schmidt/PDF/wreckwatch.pdf); [journal version](https://www.dre.vanderbilt.edu/~schmidt/PDF/wreckwatchj.pdf)
- Road-input false-positive magnitudes:
  - Truck load platform over a speed bump: 0.76 g at 5 km/h, 2.4 g at 10 km/h, 1.9 g at 15 km/h. — [IOS Press ATDE 2024](https://ebooks.iospress.nl/doi/10.3233/ATDE240548)
  - Motorcycle over potholes, depressions and speed bumps: measured in SAE 2019-01-0434 (Wahba et al.), paywalled, numbers not retrieved. — [SAE 2019-01-0434](https://saemobilus.sae.org/papers/motorcycle-accelerations-successfully-traversing-roadway-irregularities-traffic-calming-devices-speed-bumps-small-lean-angles-2019-01-0434)
  - Low-cost motorcycle speed-bump vibration study using VDV and kurtosis. — [PMC10346519](https://pmc.ncbi.nlm.nih.gov/articles/PMC10346519)

### Inferences
- **Boubezoul validation:** CrashGuard's "validated on Boubezoul" claim should be restated as follows.
  - The dataset validates tilt, stillness and low-g fall logic only.
  - It cannot exercise the 3.5 g/20 ms impact branch, because the sensor saturates at 1.8 g per axis.
  - Check whether the files are in m/s² or g, and whether gravity is compensated. The post-fall 0.13 g strongly suggests gravity-removed data or a units mismatch. If so, the CrashGuard pipeline's gravity removal is subtracting gravity twice.
- **Two-wheeler falls are low-g, long events** (200-300 ms ground-contact phase, multi-second sequences). A "peak > 3.5 g" rule will miss many lowside slides. Weight more heavily:
  - orientation change (tilt > 60° held)
  - angular-rate energy
  - post-event stillness
- **Speed-breaker false positives:** the truck data shows speed breakers alone produce 2.4 g at only 10 km/h. Indian speed breakers and potholes at higher speed will plausibly exceed 3-4 g at a stiff chassis mount (inference; no direct measurement found). Mitigations:
  - Require a sustained orientation change or Delta-V, not peak g alone.
  - Use a short-window vertical-axis signature: up-then-down symmetric bump vs. a one-sided horizontal impulse.
  - Require 2 axes.
  - Add a cancel window (countdown with button or phone notification).
- **Other false-positive sources to collect data for:**
  - parking drops / side-stand tip-over (Bosch handles this separately)
  - kick-start
  - hard braking on ABS-less bikes
  - loading/unloading trucks
  - car doors slamming (unit near door)
  - vehicle being towed or carried
- **Detection delay:** the anomaly-detection approach trades a 3-4 s delay for zero false positives. Given CrashGuard already waits 3 s for rider stillness, a delay of that size costs nothing.

### Gaps
- No public dataset of real (not staged) two-wheeler crashes found. No India-specific road-vibration dataset with chassis-mounted IMU found this session.
- No published false-positive rate per hour/km for motorcycle crash detectors on public roads.
- Apple/Google crash detection technical details (sensor fusion: barometer, mic, GPS, high-g accel) not retrieved from primary sources.

## 6. Mounting and vibration

### Takeaway
Thin evidence this session. Crash-pulse practice puts the sensor on rigid, non-deforming structure. Mounting stiffness changes what peak g you see, but Delta-V is far less sensitive to it.

### Cited Findings
- Crash-pulse accelerometers belong at locations "where deformation is minor or non-existent", so the signal represents rigid-body motion. — [SAE 2012-01-0548](https://saemobilus.sae.org/papers/crash-test-pulses-advanced-batteries-2012-01-0548)
- Vehicle Delta-V in standard practice is computed from occupant-compartment accelerometers filtered at CFC 60. — [PMC3503406](https://pmc.ncbi.nlm.nih.gov/articles/PMC3503406)
- Bosch's motorcycle system used the bike's built-in IMU, or a phone rigidly mounted to the bike. — [MCN](https://motorcyclenews.com/news/new-tech/bosch-accident-detection-system)

### Inferences
- A soft (foam, rubber) mount low-passes the signal and can resonate. That raises or lowers peak g at the resonance and smears short pulses, but preserves the integral (Delta-V) roughly. Use a rigid metal bracket bolted to the frame/chassis near the vehicle CG. Then low-pass in software (CFC 60-like) rather than mechanically.
- Two-wheeler placement: under-seat on the frame is better than handlebar. The handlebar adds steering rotation and vibration and is the first part to strike in a fall.
- For cars and trucks: tunnel/floor near the B-pillar or under a seat is closest to the EDR/airbag ECU location. Avoid the bumper, doors and dashboard plastics.
- Tilt and rollover need a known mounting orientation. Add an install-time calibration step (record the gravity vector at rest) so arbitrary mounting angles work.

### Gaps
- No sourced numbers on resonance of typical plastic enclosures or on handlebar-vs-frame g differences.

## 7. Detection without GPS speed (fail-open gate)

### Takeaway
Commercial systems use speed gates (Life360: >25 mph) and velocity-profile checks to suppress drops and parked events. A fail-open gate removes that defence. The cheapest replacement is the rider's phone GPS over BLE. IMU-only motion-state estimation (vibration-energy "engine on / moving" classifier) is the fallback.

### Cited Findings
- Life360 detects crashes only when the vehicle is moving above 25 mph. — [Life360](https://www.life360.com/?p=208202)
- Patent: a velocity-profile check rejects a phone dropped while standing or walking, because the speed does not match a vehicle. — [US10083551](https://patents.google.com/patent/US10083551)
- Bosch Help Connect at launch ran through a phone app (Calimoto), with the bike/phone IMU and phone connectivity. — [MCN](https://motorcyclenews.com/news/new-tech/bosch-accident-detection-system)
- Gelmini et al.'s cepstrum detector does not use vehicle speed at all. Speed was logged only for comparison. Zero false triggers over 80 h. — [arXiv 1907.09453](https://ar5iv.arxiv.org/html/1907.09453)
- Sentiance uses a signal-energy history check (recent high-energy activity) to suppress false triggers. — [Coverager on Sentiance](https://coverager.com/?p=172214)

### Inferences
- With the gate failing open, every parked tip-over, kickstand drop or workshop knock that passes the g or tilt rule triggers an alert. Recommended gate order, best first:
  1. Phone GPS speed over BLE (zero added hardware; the phone is already needed for SMS/call in a no-SIM build).
  2. IMU "in-motion" classifier: RMS vibration band energy in roughly 10-80 Hz over the last 10-30 s. Engine and road vibration are distinctive. This could run on the LSM6DSOX MLC.
  3. Hall-effect wheel-speed sensor (cheap; needs mechanical install per vehicle).
  4. ESP32 reading the OBD-II speed PID (cars only; not on most Indian two-wheelers).
- When no speed source is available, fail to a different policy, not to open: require a longer post-event stillness plus an orientation change, and a longer cancel window.
- Gelmini's result suggests a speed-free anomaly detector is viable for two-wheelers, but it was only shown on a track with professional riders.

### Gaps
- No sourced numbers on false-alarm rates with versus without a speed gate.

## 8. Testing without real crashes

### Takeaway
Thin primary evidence this session. Industry builds crash algorithms from real staged crashes: Bosch crashed 18 motorcycles, and the Boubezoul and Gelmini groups used stuntmen and professional riders on tracks. Low-cost teams can only partially substitute with drop and pendulum rigs. Indian test houses (ARAI, ICAT, GARC) were not researched in depth.

### Cited Findings
- Bosch crashed 18 motorcycles to gather IMU data for its crash algorithm. — [MCN](https://motorcyclenews.com/news/new-tech/bosch-accident-detection-system)
- Staged PTW falls used a stuntman with crash-protector pads at about 90 kph target speed on a test track. — [PMC6660605](https://pmc.ncbi.nlm.nih.gov/articles/PMC6660605/)
- Sled tests at 24-35 g peak were used to validate an automatic emergency-call trigger. — [Automobile Technology 2024-0644](https://castjournals.cast.org.cn/joweb/qcjs/CN/PDF/10.19620/j.cnki.1000-3703.20240644)
- The eCall regulation defines a 65-77 g sled pulse corridor for unit survivability testing. — [EU eCall regulation draft](https://www.parlament.gv.at/dokument/XXV/EU/114866/imfname_10654172.pdf)

### Inferences
- Practical low-cost test ladder:
  1. **Drop tests** of the boxed unit onto foam vs. concrete from known heights. These validate the saturation, FIFO and timing path, and give known Delta-V = sqrt(2gh) (impact velocity, plus rebound).
  2. **Pendulum or trolley-into-barrier rig** with a crushable stop (foam, honeycomb). Gives repeatable Delta-V of 5-20 km/h and pulse shape; compare against an integrated reference.
  3. **Tip-over of a real (parked, stripped) scooter** for tilt, stillness and kickstand false positives.
  4. **Long real-road logging** on Indian roads (potholes, speed breakers) to measure the false-positive rate per 100 km. This matters most for credibility.
  5. **Hackathon scale:** replay Boubezoul data correctly scaled, plus own recordings.
- Partner tests at ARAI, ICAT or GARC are realistic only as a stretch goal or through a university collaboration.

### Gaps
- No sourced published low-cost crash-detector validation protocol (pendulum or drop) found this session.
- No info retrieved on ARAI/ICAT/GARC sled availability or cost for academic teams.
- WreckWatch drop-test numbers not extracted.
