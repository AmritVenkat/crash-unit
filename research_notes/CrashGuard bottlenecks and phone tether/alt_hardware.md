# Alternative hardware for location and alert delivery in CrashGuard (no separate GPS, no separate SIM modem)

Research date: 2026-12-23. Prices come from search snippets and retailer pages. They move often, so check each one live before buying. Anything not backed by a source is in Gaps or marked as an inference.

## Integrated ESP32 + cellular + GNSS boards, and which LTE bands work in India

### Takeaway
One LilyGO A7670G/SIM7670G board replaces both the NEO-6M and the separate 4G modem. It costs roughly Rs 3,200–7,000 in India. Pick a variant whose datasheet lists B1/B3/B5/B8 FDD and B40/B41 TDD, because the A7670E variant lacks the TDD bands.

### Cited Findings
- LilyGO T-A7670G R2 (ESP32-WROVER-E, "comes with GPS", 18650 holder, Li-ion charging, solar input): Rs 6,999 incl. GST at Probots, listed in stock. Working voltage 3.4–4.2 V, about 70 mA working current, about 1.1 mA sleep current. The page does not list LTE bands, and it names the modem as both A7670E and A7670G (inconsistent). — [Probots](https://probots.co.in/lilygo-t-a7670g-r2-simcom-module-with-gps-esp32-wrover-e-ttgo-development-board-4g-lte-2g-gsm-antenna.html)
- LilyGO T-Call V1.4 A7670G: Rs 3,199 incl. 18% GST at Hubtronics. This came from a search snippet; GNSS presence was not confirmed. — [Hubtronics](https://hubtronics.in/lilygo-t-call-v1.4-a7670g?tag=ttgo)
- LilyGO T-SIM7670G-S3 (ESP32-S3 + SIM7670G Cat-1 + GNSS): Rs 4,599 incl. GST at Robu, listed out of stock. — [Robu](https://stgaws.robu.in/product/lilygo%e2%9e%85-esp32-s3-sim7670g-4g-development-board-module-support-lte-cat-1-wifi-bluetooth-gnss-positioning-global-multi-band-communication)
- LilyGO T-SIM7600E-H and TTGO SIM7600E GPS boards are also sold at Probots (prices not captured). — [Probots SIM7600E-H](https://probots.co.in/lilygo-t-sim7600e-h-esp32-4g-lte-gps-solar.html)
- The LilyGO repo lists these families: T-A7670X, T-A7608X, T-SIM7000G, T-SIM7070G, T-SIM7600X, T-Call-A7670X, T-SIM7670G-ESP32S3, plus "S3-Standard" versions (T-A7670X-S3, T-SIM7670G-S3, T-SIM7080G-S3, T-SIM7600G-S3). The repo says LilyGO's TinyGSM fork is required for A7670/A7608/SIM7670G: "If you use the master branch, the compilation will not go smoothly." It also links a "Modem firmware bug summary" document. — [LilyGO GitHub](https://github.com/Xinyuan-LilyGO/LilyGO-T-A76XX)
- A7670G bands per LCSC: LTE-FDD B1/B2/B3/B4/B5/B7/B8/B12/B13/B18/B19/B20/B25/B26/B28/B66 and LTE-TDD B38/B39/B40/B41. — [LCSC A7670G-LABE](https://www.lcsc.com/product-detail/C22462360.html)
- A7670E bands per Avnet: LTE-FDD B1/B3/B5/B7/B8/B20 plus GSM 900/1800, with no B40/B41. — [Avnet](https://my.avnet.com/ebv/products/new-products/npi/2020/simcom-wireless-solutions-a7670x-lte/)
- A7670C bands per Avnet: FDD B1/B3/B5/B8 and TDD B34/B38/B39/B40/B41. — [Avnet](https://my.avnet.com/ebv/products/new-products/npi/2020/simcom-wireless-solutions-a7670x-lte/)
- A zbotic.in tutorial claims the A7670SA covers B1/B3/B5/B8/B40/B41 and the A7670E covers B40/B41. Avnet's lists contradict both claims. — [zbotic](https://zbotic.in/?p=597858); contradicted by [Avnet](https://my.avnet.com/ebv/products/new-products/npi/2020/simcom-wireless-solutions-a7670x-lte/)
- India 2G status: I found no 2026 Airtel or Vi 2G shutdown announcement. DoT wants any 2G discontinuation to be a commercial decision, not a regulatory one. In October 2025 Vi said its strategy was to retain 2G customers. — [TelecomTalk](https://telecomtalk.info/2g-is-still-important-to-india-heres-why/979150/); [India TV, Oct 2025](https://www.indiatvnews.com/technology/news/vodafone-idea-bets-on-2g-users-instead-of-5g-to-boost-revenue-growth-2025-10-12-1012436)
- In May 2025 Vi warned it could not operate beyond March 2026 without AGR relief. I found no confirmation of how this was resolved. — [India News Network](https://www.indianewsnetwork.com/en/20250517/vodafone-idea-warns-of-shutdown-after-2026-without-government-support)

### Inferences
- Jio is LTE-only (VoLTE, no 2G). This is from general knowledge and was not re-verified this session. It means a SIM800L/2G design works only on an Airtel or Vi SIM, and it depends on Vi staying solvent and Airtel keeping 2G. That is fine for a hackathon demo but a poor product bet. Use a Cat-1 module (A7670/SIM7670) so Jio, Airtel and Vi all work.
- Jio relies heavily on B40 (TDD 2300) and B3/B5, and Airtel on B3/B40/B8/B1. That makes TDD B40 important, and it rules out the A7670E (no TDD) as the preferred India pick. Choose the A7670G or SIM7670G, which are "global" variants listing B40/B41.
- The A76xx modems include an internal LTE/GNSS engine on the G variants. Some LilyGO boards instead use a separate GNSS chip (for example the L76K) on the PCB. Either way it is "one board", with no separate breakout to wire.
- A Cat-1 transmit burst can draw well over 1 A. That is why these boards carry an 18650 holder. Never power one from the ESP32 3.3 V rail or a weak USB port.

### Gaps
- The exact GNSS chip and confirmed band list for each LilyGO SKU sold in India were not captured. The repo's Board Selector and `docs/model_comparison.md` hold this but were not fetched.
- No current Robocraze or Amazon.in prices were captured for these boards.
- The Waveshare ESP32-S3-SIM7670G price in India was not found.
- Whether SIM800L still registers on Airtel or Vi 2G in every circle in late 2026 is unverified. No primary source was found.

## NB-IoT / LTE-M availability in India and IoT SIMs for a hobbyist

### Takeaway
NB-IoT exists commercially on Jio and Airtel, mostly for smart meters. LTE-M is effectively unavailable. Hobbyist access to NB-IoT SIMs is hard, so a normal prepaid Cat-1 SIM is the practical path.

### Cited Findings
- A 2025 comparison says Jio and Airtel have commercially deployed NB-IoT, mainly in metros with sparse rural coverage, and that LTE-M is not widely available on Indian networks. — [Zbotic](https://zbotic.in/nb-iot-vs-lte-m-vs-lora-low-power-wan-comparison-for-india-2025/)
- Jio promotes NB-IoT for smart metering and claims coverage of more than 95% of the census population. This is the operator's own claim. — [TelecomLead 2026](https://telecomlead.com/5g/nb-iot-vs-lte-m-vs-5g-redcap-vs-satellite-iot-enterprise-connectivity-costs-operators-and-projects-in-2026-128601)
- In 2019 Airtel claimed pan-India NB-IoT readiness and LTE-M support. This claim is dated. — [IEEE ComSoc](https://techblog.comsoc.org/2019/11/03/indias-airtel-vodafone-idea-preparing-for-commercial-nb-iot-after-pilots/)
- Developer anecdotes (Nordic forum, 2025–26): one user found Jio NB-IoT "much more reliable" than Airtel; another found Airtel M2M NB-IoT "poor and unreliable" in Bangalore. — [Nordic DevZone](https://devzone.nordicsemi.com/f/nordic-q-a/128227/nb-iot-sim-options-for-nrf9160-in-india)
- LilyGO T-SIM7080G-S3 (ESP32-S3 + SIM7080G Cat-M/NB-IoT + GNSS): Rs 4,475 incl. GST at Hubtronics, and $29.60 on LilyGO's own store. NB-IoT bands include B1/B3/B5/B8. There are PMU and no-PMU variants. — [Hubtronics](https://hubtronics.in/lilygo-t-sim7080g-s3-h606); [Tindie/LilyGO](https://www.tindie.com/products/lilygo/t-sim7080g-s3-development-board/)

### Inferences
- The SIM7080G has no LTE Cat-1 fallback. In India that means it depends on an NB-IoT SIM that hobbyists rarely get, so avoid it for CrashGuard. Cat-1 (A7670G/SIM7670G) with a regular Jio or Airtel prepaid SIM is the safer choice.
- Crash alerts are rare, small and latency-sensitive. NB-IoT's power savings matter little for a vehicle unit with a 12 V supply.

### Gaps
- No public hobbyist NB-IoT SIM pricing from Jio or Airtel was found. Enterprise M2M SIMs need a business account.
- No official NB-IoT coverage maps were found.
- Prices for global IoT SIMs (1NCE, Hologram, etc.) and their legality for India (permanent-roaming rules) were not checked.

## Location without GPS: Wi-Fi BSSID and cell-tower geolocation

### Takeaway
The ESP32 can scan nearby Wi-Fi BSSIDs and send them to the Google Geolocation API. The free tier covers 70,000 requests a month on India billing, and city accuracy is typically tens of metres. This is weak on highways with no Wi-Fi. Cell-tower LBS (AT+CLBS) gives 500 m to several km and can return stale positions.

### Cited Findings
- Since March 1, 2025, Google replaced the $200 credit with free monthly caps. Essentials SKUs (Geolocation is one) get 10,000 free requests a month, and accounts on India pricing get 70,000 a month. Quotas can be capped so service stops instead of billing. — [Google Maps Platform March 2025 changes](https://developers.google.com/maps/billing-and-pricing/march-2025); [Geolocation usage and billing](https://developers.google.com/maps/documentation/geolocation/usage-and-billing)
- Mozilla Location Service ran 2013 to 2024 and was retired in June 2024. Its data was never published. — [Wikipedia](https://en.wikipedia.org/wiki/Mozilla_Location_Service); [NixOS commit](https://code.ornl.gov/nix/nixpkgs/-/commit/c8409461426870ffc705b3b703dc7f8daf7472a8)
- BeaconDB is an open replacement that uses the MLS/Ichnaea request format (a drop-in for MLS clients) and publishes public-domain dumps. It is "still in relatively early development", and coverage depends on contributions. — [BeaconDB GitHub](https://github.com/beacondb/beacondb); [Lemmy announcement](https://p.lemmy.world/post/lemmy.world/17697896)
- Unwired Labs LocationAPI has a free Developer tier (limited requests, no commercial use). Business pricing starts "as low as $0.10/device". — [Unwired Labs pricing](https://unwiredlabs.com/pricing)
- SIMCom AT+CLBS: the A76XX response includes lat/lon and an `<acc>` field, and needs an IMEI to be set. The SIM7600 note shows an example accuracy of 500. — [A76XX LBS App Note](https://wirenboard.com/wiki/images/1/16/A76XX_Series_LBS_Application_Note_V1.03.pdf); [SIM7600 LBS App Note](https://files.waveshare.com/upload/7/7e/SIM7100_SIM7500_SIM7600_Series_LBS_Application_Note_V2.00.pdf)
- Users report CLBS error 1 until AT+CLBSCFG sets the server, and some say even that did not help. Another user saw CLBS values not change while driving. — [Arduino forum A7670C](https://forum.arduino.cc/t/a7670c-location-using-cellular-network/1251005); [Arduino forum SIM800L](https://forum.arduino.cc/t/sim800l-for-gsm-location/689561)
- A cell-ID lookup without timing advance or signal data gives roughly 500 m to several km of uncertainty. It is better in dense urban areas and best on LTE. — [Flickswitch](https://flickswitch.freshdesk.com/support/solutions/articles/23000013577-sim-location-lookup-how-does-this-work-)

### Inferences
- Wi-Fi geolocation needs an internet path (phone hotspot or cellular) to send the scan. It suits a "phone-tethered" demo: the ESP32 scans BSSIDs, the phone or laptop forwards them to Google. On rural highways with few access points, expect failure or km-level error. It cannot replace GNSS for highway crashes, which is the main use case.
- If a phone is tethered over BLE, the phone's own GPS (which includes NavIC on many Indian phones) is the best "no GPS module" location source. The phone's SIM is also the best "no SIM module" alert path, sending SMS/push via the app. This is likely the strongest zero-extra-hardware option.

### Gaps
- The exact Google Geolocation per-1,000 price after the free cap was not confirmed in fetched text. (It is commonly $5/1,000, but that is unverified here.)
- No measured Wi-Fi geolocation accuracy for Indian cities or highways was found.
- HERE and Combain options were not checked.

## GNSS modules if one is added

### Takeaway
For under Rs 400, the NEO-6M or ATGM336H gives about 30 s cold-start fixes (GPS+BDS on the ATGM336H). The NEO-M8N costs Rs 1,400–2,400. Only the Quectel L89 (and possibly the L76) adds NavIC, which matters for the AIS-140 product story, not for the demo.

### Cited Findings
- NEO-6M with a 25×25 mm antenna: Rs 333.94 incl. GST at Zbotic. Robu and Robocraze NEO-6M prices were not found. — [search snippet, zbotic](https://zbotic.in/product/neo-m8n-gps-module-with-compass-for-apm/)
- NEO-M8N prices: Probots about Rs 1,399 incl. GST; Robocraze Rs 1,861 (with compass); Robu Rs 2,352 incl. GST; the Robocraze M8N M5T is Rs 2,284 and out of stock. — [Probots](https://probots.co.in/neo-m8n-gps-module.html); [Robocraze](https://robocraze.com/products/neo-m8n-gps-module-with-compass-for-apm-ardupilot); [Robu](https://stgaws.robu.in/?p=1367750)
- ATGM336H-5N71: BDS/GPS/GLONASS, cold-start TTFF 32 s, -148 dBm acquisition sensitivity, sold on LCSC. No NavIC is listed. — [LCSC](https://www.lcsc.com/product-detail/C2940946.html)
- Quectel L76: cold-start TTFF under 15 s with AGNSS and under 35 s without; -148 dBm. The search summary listed NavIC among its constellations, but the L76-L variant does not have NavIC, so verify per SKU. — [Quectel L76 spec](https://enpanel.quectel.com/wp-content/uploads/2021/03/Quectel_L76_GNSS_Specification_V1.6.pdf); [L76-L page](https://www.quectel.com/product/gnss-l76-l)
- Quectel LC76G (L76 successor): cold start 30 s, or 15 s with EASY. No NavIC. — [LC76G spec](https://quectel.com/content/uploads/2024/03/Quectel_LC76G_Series_GNSS_Specification_V1.1-1-1.pdf)
- Quectel L89 R2.0: GPS, GLONASS, BDS, Galileo, NavIC (L5/S band), QZSS, -40 to +85 °C. NavIC-only mode is set with `$PQTMCFGCNST`. — [Quectel L89 R2](https://www.quectel.com/product/gnss-l89-r2); [Quectel forum](https://forums.quectel.com/t/enabling-only-irnss-on-the-l89-chip/59057)
- NavIC mandate: in 2023 the MeitY minister said NavIC support would be required in 5G phones from January 2025 and in all phones from December 2025. Enforcement is unconfirmed. MoRTH has required IRNSS-capable trackers in commercial vehicles since 2019. — [Neowin](https://www.neowin.net/amp/india-plans-to-make-navic-support-mandatory-for-all-smartphones-from-2025/); [Outlook Business](https://www.outlookbusiness.com/news/navic-vs-gps-what-is-navic-why-india-wants-apple-samsung-others-to-make-changes-in-their-smartphones-gps-navigation-news-226154); [PIB Dec 2025](https://www.globalsecurity.org/space/library/news/2025/space-251210-india-pib01.htm)

### Inferences
- The NEO-6M is old (GPS-only) and many cheap boards carry clone chips. The ATGM336H costs about the same and adds BDS, which gives more satellites over India and a faster fix. It is the better cheap pick.
- Cold-start TTFF of 30–35 s is a real bottleneck for crash alerts. Keep the GNSS powered (hot start about 1 s) while the vehicle runs, and cache the last fix so a crash at minute 0 still has a location.

### Gaps
- The L89 India retail price was not found (it is typically a premium part).
- An ATGM336H India retail price was not captured.
- The L89 cold-start TTFF was not captured.

## Off-grid options: LoRa, ESP-NOW, satellite

### Takeaway
LoRa in India runs on the license-exempt 865–867 MHz band (Meshtastic region `IN`). It works for a demo between two nodes but needs receiving infrastructure on highways, so it is not a practical crash-alert backhaul. Consumer satellite messaging for an embedded device in India is not available to hobbyists. BSNL–Viasat D2D is phone-oriented.

### Cited Findings
- 865–867 MHz was delicensed under GSR 564(E) (30 July 2008): max 1 W transmit, 4 W ERP, 200 kHz carrier bandwidth. — [DoT clarification](https://dot.gov.in/sites/default/files/Clarification%20ETA%20865-867%20MHz.pdf?download=1)
- The 2021 "low power equipment in 865–868 MHz for short range devices (Exemption from Licence) Rules" (10 Dec 2021) supersede the 2005 RFID rules. — [DoT/C-DOT PDF](https://dotws.cdot.in/sites/default/files/The%20use%20of%20low%20power%20equipment%20in%20the%20frequency%20band%20865-867%20MHz%20for%20short%20range%20devices%20%28Exemption%20from%20License%29%20Rules%2C%202021.pdf)
- Meshtastic region `IN`: 865.0–867.0 MHz, 100% duty cycle, 30 dBm. Set with `meshtastic --set lora.region IN`. — [Meshtastic LoRa config](https://meshtastic.org/docs/configuration/radio/lora/); [Robocraze India guide](https://robocraze.com/blogs/post/meshtastic-india-setup-guide-xiao-esp32s3-wio-sx1262)
- Indian retail: LilyGO T-Beam Supreme (ESP32-S3, LoRa 868, L76K GPS) and T3 LoRa32 868 boards are sold at Probots (prices not captured). — [Probots T-Beam Supreme](https://probots.co.in/lilygo-t-beam-supreme-esp32-s3-lora-868mhz-l76k-gps.html)
- BSNL–Viasat demonstrated two-way and SOS messaging on a commercial Android phone over Viasat GEO L-band satellites (IMC, October 2024). Later reports describe an emergency/SOS service. Commercial launch details are unclear. — [Viasat](https://www.viasat.com/news/latest-news/enterprise/2024/direct-to-device-satellite-services-successfully-trialed-for-first-time-in-india-by-viasat-and-bsnl/); [ComputerWeekly](https://www.computerweekly.com/news/366613955/Viasat-BSNL-claim-direct-to-device-satellite-first-in-India)

### Inferences
- LoRa or ESP-NOW could serve a vehicle-to-vehicle or vehicle-to-toll-plaza "relay" concept, but that needs deployed gateways. It is good for a hackathon "mesh" stretch feature, not for the core alert path.
- ESP-NOW (ESP32-to-ESP32, about 100–200 m line of sight) fits a split design: a sensor node in the car sends to a receiver node or dashboard nearby. It needs no router.
- Swarm (shut down) has no hobbyist successor reachable from India in this research. Satellite IoT in India needs licensed operators, so treat it as out of scope.

### Gaps
- No ruling was found on whether LoRaWAN or Meshtastic counts as a "short range device" under the 2021 rules. Community sources assume yes.
- Starlink India or direct-to-cell licence status in 2026 was not found.
- No current satellite IoT module legal for India hobbyists was identified.

## AIS-140 vehicle tracking devices

### Takeaway
AIS-140 VLT devices already bundle IRNSS/GNSS, a cellular e-SIM and a mandatory panic button. Government price lists put them at about Rs 11,500 with 1 year of subscription. CrashGuard's natural product story is an add-on or firmware feature for these devices: an accelerometer-triggered automatic "panic" alert.

### Cited Findings
- A state-empanelled VLT price list shows about Rs 11,500–11,700 incl. GST with a 1-year e-SIM and one panic button, about Rs 13,500–13,700 with 2 years, and extra panic buttons about Rs 350–380. The list is undated. — [CG Transport PDF](https://cgtransport.gov.in/Notification/PriceListofEmpaneledVLTDeviceManufacturersInTransportDepartment.pdf)
- IndiaMART AIS-140 devices are listed around Rs 5,000–7,500 (vendor claims). — [IndiaMART QT Loads](https://m.indiamart.com/qtloadstechtransit/gps-tracking-system.html)
- AIS-140 requires IRNSS-based location. The enforced parts are the VLT and the emergency/panic button. — [ARAI AIS-140 PDF](https://hmr.araiindia.com/Control/AIS/14201910518PMAIS-140.pdf); [Outlook Business](https://www.outlookbusiness.com/news/navic-vs-gps-what-is-navic-why-india-wants-apple-samsung-others-to-make-changes-in-their-smartphones-gps-navigation-news-226154)
- A vendor blog notes year-2+ SaaS renewals are often not disclosed upfront. — [Fleetx blog](https://blog.fleetx.io/blog-ais-140-gps-device-price-in-india-2026/)

### Inferences
- The panic-button input on AIS-140 units is a simple digital input. A CrashGuard sensor could assert it, a dry-contact "auto-SOS", without certifying a new tracker. That is a low-friction pilot path with bus or truck fleets.
- Building a certified AIS-140 device yourself requires ARAI/ICAT testing and state empanelment. That is not hackathon scope.

### Gaps
- Whether AIS-140 units support a separate "crash" event type in the backend protocol (versus only the panic event) was not checked.
- Which AIS-140 devices already include accelerometers was not checked.

## MCU choice for a BLE-tethered "Lite" unit

### Takeaway
The ESP32-C3 SuperMini (about Rs 250–300) is the cheapest BLE 5 option and is enough for MPU6050 + BLE to a phone. Use the XIAO ESP32-S3 (about Rs 750) if you want more RAM or a camera. Use the nRF52840 (about Rs 3,000 for an Adafruit Feather) only if battery life on a coin or Li-Po cell matters.

### Cited Findings
- ESP32-C3 SuperMini: Rs 249–263 at Robocraze, Rs 349 incl. GST at Probots, from about Rs 284 bulk at Sunrom. — [Robocraze](https://robocraze.com/products/esp32-c3-super-mini-development-board-unsoldered); [Probots](https://probots.co.in/esp32-c3-supermini-wifi-bluetooth-development-board-32-bit-risc-v-uart-i2c-spi.html)
- Seeed XIAO ESP32S3: about Rs 749 (price tracker). ESP32-S3 dev boards: Rs 1,350+ on IndiaMART. — [cheapestinindia tracker](https://www.cheapestinindia.com/price-history/seeed-studio-xiao-esp32s3-sense-24ghz-wi-fi-ble-50-ov2640-camera-sensor-digital-microphone-8mb-flash-8mb-psram-rich-interface-battery-charging-supported-iot-embedded-ml--66abfd983cd01a5a2063e095); [Probots XIAO S3](https://probots.co.in/seeed-studio-xiao-esp32s3-development-board-onboard-antenna.html)
- Adafruit Feather nRF52840 Express: about Rs 2,960 at Robu (price tracker, may be stale). — [cheapestinindia tracker via search](https://www.cheapestinindia.com/price-history/seeed-studio-xiao-esp32c3-tiny-mcu-board-with-wi-fi-and-ble-for-iot-controlling-scenarios-microcontroller-with-battery-charge-power-efficient-and-rich-interface-for-tiny-machine-learning--680a990f40ee2f993d6b5c39)

### Inferences
- The classic ESP32 (WROOM-32) has BLE 4.2 only, while the C3 and S3 have BLE 5. The current DevKit works for a BLE demo today. The C3 is smaller and cheaper for a "Lite" puck.
- The nRF52840's advantage is µA-level idle current. That is irrelevant for a vehicle-powered unit, but it matters for a helmet or bike tag on a battery.

### Gaps
- Power draw figures for each MCU were not captured from datasheets.
- The Seeed XIAO nRF52840 India price was not found.

## Power for the unit in a vehicle

### Takeaway
Use a 12 V-to-5 V automotive buck (or a USB car charger) with a small Li-ion backup. Cellular boards need 2 A-capable peaks and their 18650 holder. Keep the backup cell so the unit can still alert after the crash cuts vehicle power.

### Cited Findings
- The T-A7670G R2 runs from 3.4–4.2 V (Li-ion range), carries an 18650 holder with charging and solar input, and draws about 70 mA working and about 1.1 mA asleep (retailer figures). — [Probots](https://probots.co.in/lilygo-t-a7670g-r2-simcom-module-with-gps-esp32-wrover-e-ttgo-development-board-4g-lte-2g-gsm-antenna.html)

### Inferences
- Vehicle 12 V rails see load-dump and cranking transients. A product needs a TVS diode and a wide-input buck (for example 8–36 V). For the demo, a USB car charger plus the board's 18650 is enough.
- A crash can sever the battery feed, so the backup cell is a functional requirement, not an option.

### Gaps
- No specific India-sourced automotive buck modules or prices were researched.

## Recommended ladder (synthesis; based on the findings above)

### Takeaway
(a) Now: ESP32 + MPU6050, alert over Wi-Fi via phone hotspot. Add a BLE/phone-tether app for GPS and SMS, plus Wi-Fi BSSID geolocation as a fallback. (b) Under about Rs 3,000 extra: a T-Call A7670G (about Rs 3,199) or ATGM336H/NEO-6M (about Rs 350) plus a prepaid Jio/Airtel SIM. (c) Product: a Cat-1 + multi-GNSS (NavIC) single board, a 12 V automotive supply with backup cell, and an AIS-140 panic-input integration path.

### Cited Findings
- Price anchors: T-Call A7670G Rs 3,199 ([Hubtronics](https://hubtronics.in/lilygo-t-call-v1.4-a7670g?tag=ttgo)); T-A7670G R2 Rs 6,999 ([Probots](https://probots.co.in/lilygo-t-a7670g-r2-simcom-module-with-gps-esp32-wrover-e-ttgo-development-board-4g-lte-2g-gsm-antenna.html)); T-SIM7670G-S3 Rs 4,599 ([Robu](https://stgaws.robu.in/product/lilygo%e2%9e%85-esp32-s3-sim7670g-4g-development-board-module-support-lte-cat-1-wifi-bluetooth-gnss-positioning-global-multi-band-communication)); NEO-6M about Rs 334 ([Zbotic](https://zbotic.in/product/neo-m8n-gps-module-with-compass-for-apm/)); ESP32-C3 about Rs 250 ([Robocraze](https://robocraze.com/products/esp32-c3-super-mini-development-board-unsoldered)); Google Geolocation 70k free/month on India billing ([Google](https://developers.google.com/maps/billing-and-pricing/march-2025)).

### Inferences
- (a) Demo now, zero new parts:
  - The ESP32 joins a phone hotspot, not lab Wi-Fi, so the demo is mobile.
  - Add a BLE GATT link to a companion Android app. The app supplies the phone's GPS/NavIC fix and sends the SMS or call, using the phone's SIM.
  - As a fallback, the ESP32 runs `WiFi.scanNetworks()` and forwards BSSIDs to the Google Geolocation API via the laptop or phone (free tier).
  - Software bottlenecks to handle: BLE reconnection after phone sleep, Android background location permissions, and SMS permission policies on Play Store builds.
- (b) Better demo under Rs 3,000:
  - The T-Call A7670G (verify the GNSS and B40 variant before buying) plus a Jio or Airtel prepaid SIM gives independent SMS, HTTP and GNSS in one board.
  - Alternatively, keep the DevKit and add an ATGM336H/NEO-6M (about Rs 350) for location, with the phone still delivering the alert.
  - Avoid SIM800L/2G: it does not work on Jio, and its future on Vi is uncertain.
- (c) Product direction:
  - Use an ESP32-S3 + A7670G/SIM7670G-class Cat-1 board with a NavIC-capable GNSS (L89-class or the modem's internal GNSS if it supports NavIC).
  - Add a wide-input automotive buck with TVS protection and a Li-ion backup.
  - Pursue fleet pilots through the AIS-140 panic-button input.
  - Treat LoRa mesh and satellite only as future research.

### Gaps
- No hands-on reports were found confirming T-Call A7670G GNSS behaviour on Indian networks.
- Indian SIM KYC rules for M2M versus consumer SIMs in IoT devices were not reviewed.
