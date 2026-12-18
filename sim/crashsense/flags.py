"""Alert flag names and bit positions. MUST match enum Flag in firmware/include/cs_config.h."""

FLAG_BITS = {
    "manual_sos": 1 << 0,
    "rollover": 1 << 1,
    "rider_down": 1 << 2,
    "high_g_used": 1 << 3,
    "power_cut": 1 << 4,
    "speed_unknown": 1 << 5,
    "no_fix": 1 << 6,
    "stale_fix": 1 << 7,
}


def flags_to_bits(flags) -> int:
    return sum(FLAG_BITS[f] for f in flags)


def bits_to_flags(bits: int) -> list[str]:
    return [name for name, b in FLAG_BITS.items() if bits & b]
