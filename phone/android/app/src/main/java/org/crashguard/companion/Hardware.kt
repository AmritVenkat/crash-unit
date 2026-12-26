package org.crashguard.companion

import android.graphics.RectF

/**
 * Everything the app knows about the hardware. Sources: firmware/include/hw_pins.h (pins),
 * hardware/BOM.md (prices), hardware/WIRING.md, STARTER_BUILD.md, SAFETY.md. HardwareTest checks the pins.
 */

/** Wire colours are the jumper colours to use on the bench. */
enum class Net(val color: Int) {
    GROUND(0xFF1B1F1D.toInt()), V3(0xFFD0312D.toInt()), V5(0xFFE0701A.toInt()), V12(0xFF8E1F5B.toInt()),
    SCL(0xFF2C62C9.toInt()), SDA(0xFF0E8C8C.toInt()), CANCEL(0xFF23834A.toInt()), LED(0xFFC2453F.toInt()),
    BUZZER(0xFFB7791F.toInt()), SOS(0xFFA3251F.toInt()), GPS_A(0xFF7A4FC0.toInt()), GPS_B(0xFFB04A94.toInt()),
    MODEM_A(0xFF4C6B1F.toInt()), MODEM_B(0xFF20708F.toInt()), KEY(0xFF6B5B4B.toInt()), SENSE(0xFF5B6670.toInt()),
}

class Part(
    val id: String, val name: String, val job: String, val how: String, val without: String,
    val care: String, val price: String?,
)

/**
 * One connection. [part] is the end that is not the ESP32. [path] is the drawn route (x, y, x, y, ...);
 * without one, the board shows coloured pads instead of a line.
 */
class Wire(val part: String, val from: String, val to: String, val net: Net, val path: FloatArray? = null, val gpio: Int? = null)

class Step(val title: String, val body: String)

class Build(
    val key: String, val name: String, val summary: String, val cost: String, val height: Float,
    val places: Map<String, RectF>, val extras: List<String>, val wires: List<Wire>,
    val steps: List<Step>, val warnings: List<String>, val padNote: String?,
) {
    val partIds get() = places.keys.toList() + extras
}

object Hardware {
    private fun p(vararg v: Int) = FloatArray(v.size) { v[it].toFloat() }
    private fun r(l: Int, t: Int, right: Int, b: Int) = RectF(l.toFloat(), t.toFloat(), right.toFloat(), b.toFloat())

    val LEFT_PINS = listOf("EN", "VP", "VN", "D34", "D35", "D32", "D33", "D25", "D26", "D27", "D14", "D12", "D13", "GND", "VIN")
    val RIGHT_PINS = listOf("D23", "D22", "TX0", "RX0", "D21", "D19", "D18", "D5", "TX2", "RX2", "D4", "D2", "D15", "GND", "3V3")
    const val PIN_TOP = 70f
    const val PIN_STEP = 22f

    val parts: Map<String, Part> = listOf(
        Part("esp32", "ESP32 board",
            "The brain. Reads the sensors, decides if it was a crash, and sends the alert.",
            "It has two cores. One reads the motion sensor 200 times a second. The other sends alerts, so a slow network never stops detection. Unsent alerts are saved in flash and survive a restart.",
            "Nothing works.",
            "Buy the 30-pin DevKit with the ESP32-WROOM-32 module. WROVER boards use pins 16 and 17 for memory, and the GPS needs those pins. Match the names printed on your board, not the position in the picture. Never power it from USB and the VIN pin at the same time.",
            "₹450"),
        Part("mpu", "MPU6050 motion sensor",
            "Feels impacts, tilt and stillness.",
            "Tiny weights inside the chip move when the vehicle is hit, up to 16 g. A gyro measures rotation, which gives the lean angle. A two-wheeler fall is a tilt of 60° or more, then 3 seconds of no movement.",
            "No crash detection. The LED blinks fast to warn you.",
            "Power it from 3V3. Mount it flat, chip side up, X arrow pointing forward. Keep the unit still for 5 seconds after switching on. Leave INT, AD0, XCL and XDA empty.",
            "₹150"),
        Part("adxl", "ADXL375 high-g sensor",
            "Measures hard crashes that the MPU6050 cannot.",
            "The MPU6050 stops counting at 16 g. Serious car crashes go well past that: the EU eCall test pulse peaks at 65 to 77 g. This sensor reads up to 200 g, so the severity is not cut short.",
            "Crashes are still detected, but severity above 16 g reads too low.",
            "It shares the two data wires with the MPU6050. Set its address to 0x53 (SDO to ground). Pin order differs between sellers, so follow the names.",
            "₹2,300"),
        Part("buzzer", "Buzzer",
            "Sounds for 15 seconds so the rider can cancel a false alarm.",
            "An active buzzer beeps by itself when it gets power. The ESP32 only switches it on and off. A bare buzzer can draw more than an ESP32 pin should supply, so a small transistor does the switching.",
            "The rider would not know an alert is about to go out.",
            "3-pin module: connect it straight to 3V3, GND and D25. Bare 2-pin buzzer: D25 to a 1 kΩ resistor to the base of a BC547 or 2N2222, emitter to GND, buzzer between 5 V and the collector.",
            "₹30 with transistor"),
        Part("led", "LED and resistor",
            "Shows the state: blinking during the countdown, solid once the alert is sent or queued.",
            "The resistor limits the current to a few milliamps so neither the LED nor the pin is damaged. 220 Ω or 330 Ω both work.",
            "The unit still works, but you lose the visual warning.",
            "The long leg goes to the resistor, the short leg to ground. Fast blinking means the motion sensor was not found.",
            "₹5"),
        Part("cancel", "CANCEL button",
            "Stops the alert during the 15-second countdown.",
            "The pin sits at 3.3 V through a resistor inside the ESP32. Pressing the button connects it to ground, and the firmware sees the change.",
            "Every false alarm would go out.",
            "On a 4-leg button, use two legs that are diagonally opposite. On a bike, mount it within reach of the handlebar.",
            "₹200 for both buttons (IP65)"),
        Part("sos", "SOS button",
            "Hold for 2 seconds to call for help by hand.",
            "Wired the same way as CANCEL. The 2-second hold prevents accidental alerts.",
            "No manual alert, for example when you stop to help someone else.",
            "Use a guarded or recessed button on a real vehicle.",
            "₹200 for both buttons (IP65)"),
        Part("bank", "USB power bank",
            "Powers the kit on the bench.",
            "Feeds 5 V through the USB socket. The ESP32 board makes 3.3 V for the sensor.",
            "Use a laptop USB port instead.",
            "Some power banks switch off when little current is drawn. If the unit goes dead after a minute, that is the likely cause.",
            null),
        Part("gps", "GPS module",
            "Gives the crash location, the speed and the correct time.",
            "Listens to satellites and sends its position to the ESP32 once a second. Speed matters too: it lets the unit ignore a parked bike that falls over.",
            "The dispatcher gets an alert with no location, and parked tip-overs raise false alarms.",
            "Pick the ATGM336H. It costs about the same as the older NEO-6M and sees more satellites over India. Check that yours runs at 9600 baud. Point the antenna at the sky, away from the 4G antenna.",
            "₹350"),
        Part("modem", "4G modem, A7670G",
            "Sends the alert over mobile data, or by SMS when data fails.",
            "The ESP32 sends it text commands. It has its own SIM, so the unit does not need a phone or Wi-Fi.",
            "The full firmware cannot send alerts. Until you fit the modem, use the starter firmware, which sends over Wi-Fi.",
            "Check the marking on the chip: buy A7670G, not A7670E. The E version lacks band 40, which Jio and Airtel rely on. Its data pins must accept 3.3 V, so choose a breakout with a level shifter. It pulls up to 2 A in bursts: fit the 1000 µF capacitor right at its power pins.",
            "₹1,600"),
        Part("power", "12 V input protection",
            "Takes power from the vehicle without risking its wiring.",
            "A 2 A fuse, a diode against reversed wires, and a TVS diode that absorbs voltage spikes. Two resistors (100 kΩ and 22 kΩ) scale 12 V down so the ESP32 can tell when vehicle power is cut.",
            "A wiring fault could damage the unit or the vehicle.",
            "Tap a spare fuse slot that is live only with the ignition on. Never splice airbag, ABS or engine-computer wires. Never connect 12 V straight to the ESP32. Add a 3.3 V zener on the sense wire.",
            "₹110 with fuse, diodes, resistors and capacitor"),
        Part("buck", "12 V to 5 V converter",
            "Turns vehicle power into a steady 5 V.",
            "It switches the 12 V on and off very fast and smooths the result, so little energy is lost as heat.",
            "The unit cannot run from the vehicle.",
            "Use one rated for 3 A. Set its output to 5.0 V with a multimeter before you connect anything else.",
            "₹80"),
        Part("backup", "Backup battery and charger",
            "Keeps the unit alive when the crash cuts vehicle power.",
            "The power board charges an 18650 cell from 5 V and switches to it when the vehicle supply drops. Estimated standby is about 11 hours.",
            "If the crash cuts the power, the alert never leaves.",
            "Use a protected cell. Do not use a plain TP4056 board: it does not switch over cleanly. Lithium cells should not charge above about 45 °C, so keep the unit out of direct sun. Pull the 12 V wire on the bench and check that the ESP32 does not restart.",
            "₹400"),
        Part("antenna", "4G antenna and SIM",
            "Connects the modem to the mobile network.",
            "The antenna sits outside the metal body, where the signal is better. Any normal 4G SIM with data and SMS works.",
            "The modem cannot send anything.",
            "Attach the antenna before you power the modem. Test SMS with the exact SIM you will use.",
            "₹200, plus the SIM plan"),
        Part("case", "Sealed case",
            "Keeps water and dust out and holds the sensor rigidly to the frame.",
            "The sensor must move exactly as the vehicle moves. A loose case rattles, and every rattle looks like an impact.",
            "False alarms, water damage, and a loose object in a crash.",
            "IP65, about 120 × 80 × 50 mm. Bolt it to the frame. Do not use tape or velcro. On a two-wheeler, mount it under the seat, away from the exhaust.",
            "₹300"),
    ).associateBy { it.id }

    // --- shared by both builds: buttons, LED, buzzer on the left of the ESP32
    private val controls = listOf(
        Wire("cancel", "D32", "CANCEL, one leg", Net.CANCEL, p(150, 180, 100, 180, 100, 108, 94, 108), 32),
        Wire("led", "D33", "resistor, then LED long leg", Net.LED, p(150, 202, 94, 202), 33),
        Wire("buzzer", "D25", "buzzer +, or I/O on a module", Net.BUZZER, p(150, 224, 108, 224, 108, 260, 84, 260), 25),
        Wire("sos", "D13", "SOS, one leg", Net.SOS, p(150, 334, 94, 334), 13),
    )
    private val controlPlaces = arrayOf(
        "esp32" to r(150, 30, 250, 410), "cancel" to r(34, 86, 94, 130), "led" to r(34, 180, 94, 224),
        "buzzer" to r(44, 240, 84, 280), "sos" to r(34, 312, 94, 356),
    )

    val starter = Build(
        "starter", "Starter kit",
        "Build this first. It proves the sensor, the buttons and the alert on your desk. It sends alerts over Wi-Fi; location needs a phone or the full unit.",
        "About ₹640, plus buttons, breadboard and jumpers", 500f,
        linkedMapOf(*controlPlaces, "mpu" to r(300, 166, 392, 300), "bank" to r(150, 444, 250, 484)),
        emptyList(),
        controls + listOf(
            Wire("mpu", "D22", "MPU6050 SCL", Net.SCL, p(250, 92, 274, 92, 274, 254, 300, 254), 22),
            Wire("mpu", "D21", "MPU6050 SDA", Net.SDA, p(250, 158, 286, 158, 286, 238, 300, 238), 21),
            Wire("mpu", "3V3", "MPU6050 VCC", Net.V3, p(250, 378, 286, 378, 286, 286, 300, 286)),
            Wire("mpu", "GND", "MPU6050 GND", Net.GROUND, p(250, 356, 274, 356, 274, 270, 300, 270)),
            Wire("cancel", "GND", "CANCEL, other leg", Net.GROUND, p(34, 108, 14, 108, 14, 384, 112, 384, 112, 356, 150, 356)),
            Wire("led", "GND", "LED short leg", Net.GROUND, p(34, 202, 14, 202)),
            Wire("buzzer", "GND", "buzzer −", Net.GROUND, p(44, 260, 14, 260)),
            Wire("sos", "GND", "SOS, other leg", Net.GROUND, p(34, 334, 14, 334)),
            Wire("bank", "USB", "power bank, by cable", Net.V5, p(200, 414, 200, 444)),
        ),
        listOf(
            Step("Wire it with the power off", "Use the wiring list above and tick each wire. Check 3V3 and GND twice."),
            Step("Set your Wi-Fi", "Copy firmware/include/device_config.example.h to device_config.h. Fill in the Wi-Fi name, password and your laptop's address. The ESP32 only joins 2.4 GHz Wi-Fi."),
            Step("Load the firmware", "Connect USB. In the firmware folder run: pio run -e starter -t upload. If it waits at Connecting, hold the BOOT button."),
            Step("Let it settle", "Keep the board flat and still for 5 seconds after power-on. It learns which way is down."),
            Step("Test a fall", "Tip it 90° and leave it. After about 3 seconds the buzzer starts and the LED blinks."),
            Step("Test CANCEL", "Tip it again and press CANCEL within 15 seconds. Nothing should reach the dashboard."),
            Step("Test the alert", "Tip it and wait 15 seconds. The incident should appear on the dashboard."),
            Step("Test SOS", "Hold SOS for 2 seconds. A manual alert should appear."),
            Step("Test a lost connection", "Turn the Wi-Fi off, trigger an alert, then turn it on. The alert should arrive late, not vanish."),
        ),
        listOf(
            "Without GPS, tipping the unit on a desk counts as a fall. That is expected.",
            "Desk tests prove the wiring and the alert path. They do not prove crash detection on a vehicle.",
        ),
        "Dots on the left line are joined to ground. Lines that cross without a dot do not touch.",
    )

    val full = Build(
        "full", "Full unit",
        "The recommended build. It has its own location, mobile network and backup power, so it needs no phone.",
        "About ₹6,400, or ₹4,100 without the high-g sensor", 690f,
        linkedMapOf(*controlPlaces,
            "mpu" to r(300, 40, 392, 132), "adxl" to r(300, 156, 392, 248), "gps" to r(300, 272, 392, 364),
            "modem" to r(80, 460, 320, 540), "power" to r(10, 584, 122, 656), "buck" to r(150, 584, 250, 656),
            "backup" to r(278, 584, 392, 656)),
        listOf("antenna", "case"),
        controls + listOf(
            Wire("mpu", "D22", "MPU6050 SCL", Net.SCL, p(250, 92, 300, 92), 22),
            Wire("mpu", "D21", "MPU6050 SDA", Net.SDA, p(250, 158, 286, 158, 286, 112, 300, 112), 21),
            Wire("mpu", "3V3", "MPU6050 VCC", Net.V3),
            Wire("mpu", "GND", "MPU6050 GND", Net.GROUND),
            Wire("adxl", "D22", "ADXL375 SCL", Net.SCL, p(274, 92, 274, 228, 300, 228), 22),
            Wire("adxl", "D21", "ADXL375 SDA", Net.SDA, p(286, 158, 286, 208, 300, 208), 21),
            Wire("adxl", "3V3", "ADXL375 VIN", Net.V3),
            Wire("adxl", "GND", "ADXL375 GND and SDO", Net.GROUND),
            Wire("gps", "RX2", "GPS TX", Net.GPS_A, p(250, 268, 270, 268, 270, 344, 300, 344), 16),
            Wire("gps", "TX2", "GPS RX", Net.GPS_B, p(250, 246, 286, 246, 286, 324, 300, 324), 17),
            Wire("gps", "3V3", "GPS VCC", Net.V3),
            Wire("gps", "GND", "GPS GND", Net.GROUND),
            Wire("modem", "D26", "modem TXD", Net.MODEM_A, p(150, 246, 126, 246, 126, 430, 106, 430, 106, 460), 26),
            Wire("modem", "D27", "modem RXD", Net.MODEM_B, p(150, 268, 138, 268, 138, 440, 148, 440, 148, 460), 27),
            Wire("modem", "D4", "modem PWRKEY", Net.KEY, p(250, 290, 262, 290, 262, 440, 284, 440, 284, 460), 4),
            Wire("modem", "Power board 5 V", "modem 5 V, with 1000 µF across it", Net.V5),
            Wire("modem", "GND", "modem GND", Net.GROUND),
            Wire("cancel", "GND", "CANCEL, other leg", Net.GROUND),
            Wire("led", "GND", "LED short leg", Net.GROUND),
            Wire("buzzer", "GND", "buzzer −, or transistor emitter", Net.GROUND),
            Wire("sos", "GND", "SOS, other leg", Net.GROUND),
            Wire("power", "Vehicle 12 V", "2 A fuse, then diode and TVS", Net.V12),
            Wire("buck", "Protected 12 V", "converter input", Net.V12, p(122, 620, 150, 620)),
            Wire("backup", "Converter 5 V", "power board input", Net.V5, p(250, 620, 278, 620)),
            Wire("esp32", "Power board 5 V", "ESP32 VIN", Net.V5),
            Wire("esp32", "GND", "one common ground for every part", Net.GROUND),
            Wire("power", "D34", "12 V sense, 100 kΩ and 22 kΩ divider", Net.SENSE, null, 34),
            Wire("backup", "VP", "battery sense, 100 kΩ and 100 kΩ divider", Net.SENSE, null, 39),
        ),
        listOf(
            Step("Finish the starter kit", "Pass all its tests first. Then change one thing at a time, so you always know what broke."),
            Step("Load the full firmware", "Run: pio run -e esp32dev -t upload. On the serial monitor, mpu=1 means the motion sensor was found."),
            Step("Add the GPS", "Test it outdoors. The first fix can take a few minutes."),
            Step("Add the high-g sensor", "The serial monitor should show adxl=1. The unit also runs without it."),
            Step("Add the modem", "Power it from a 5 V supply that can give 3 A, never from the ESP32's 3V3 pin. Look for modem=1, then send a test SMS."),
            Step("Build the power chain on its own", "Fuse, protection, converter, power board, cell. Measure 5.0 V before you connect the ESP32."),
            Step("Pull the plug", "Disconnect 12 V while it runs. The ESP32 must not restart. Repeat while sending an SMS on battery."),
            Step("Close it up", "Solder it to perfboard, fit it in the case and bolt it to the frame. Then keep the vehicle still for 5 seconds."),
        ),
        listOf(
            "This design has not been built or tested yet. Check each voltage before you connect the next part.",
            "It is not certified for road use. It does not replace calling 112.",
            "Wire it to an ignition-switched fuse. On a permanent supply it slowly drains the vehicle battery.",
            "After any crash, treat the battery cell as damaged.",
            "Prices are estimates from December 2026. Check them before you order.",
        ),
        "Pads show power: red is 3.3 V, orange is 5 V, purple is 12 V, black is ground. Join red to red and black to black. Do not join all orange or all purple pads together: that would bypass the fuse or the backup. Follow the wiring list for those. A and B mark the two voltage-sense wires.",
    )

    val builds = listOf(starter, full)
}
