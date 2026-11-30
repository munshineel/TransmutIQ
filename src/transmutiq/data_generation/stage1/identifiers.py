"""Deterministic generation of fictional but syntactically valid business identifiers."""

from __future__ import annotations

import random
import string

from transmutiq.data_generation.models import german_vat_check_digit, iban_is_valid
from transmutiq.data_generation.stage1.reference import IBAN_LENGTHS

_ALNUM = string.ascii_uppercase + string.digits


def _digits(rng: random.Random, n: int, first_nonzero: bool = False) -> str:
    out = "".join(rng.choice(string.digits) for _ in range(n))
    if first_nonzero and out[0] == "0":
        out = str(rng.randint(1, 9)) + out[1:]
    return out


def make_vat_id(rng: random.Random, country: str) -> str:
    """Country-specific VAT-ID format; German IDs carry a valid MOD 11,10 check digit."""
    if country == "DE":
        first = _digits(rng, 8, first_nonzero=True)
        return f"DE{first}{german_vat_check_digit(first)}"
    if country == "AT":
        return f"ATU{_digits(rng, 8)}"
    if country == "NL":
        return f"NL{_digits(rng, 9)}B{rng.randint(1, 9):02d}"
    if country == "FR":
        return f"FR{_digits(rng, 2)}{_digits(rng, 9, True)}"
    if country == "IT":
        return f"IT{_digits(rng, 11)}"
    if country == "PL":
        return f"PL{_digits(rng, 10, True)}"
    if country == "CZ":
        return f"CZ{_digits(rng, 8, True)}"
    if country == "DK":
        return f"DK{_digits(rng, 8, True)}"
    if country == "CH":
        d = _digits(rng, 9, True)
        return f"CHE-{d[:3]}.{d[3:6]}.{d[6:]} MWST"
    if country == "GB":
        return f"GB{_digits(rng, 9, True)}"
    raise ValueError(f"unsupported country {country}")


def iban_with_checksum(country: str, bban: str) -> str:
    numeric = int("".join(str(int(c, 36)) for c in bban + country + "00"))
    return f"{country}{98 - numeric % 97:02d}{bban}"


def make_iban(rng: random.Random, country: str, bank_code_letters: str) -> str:
    """Valid mod-97 IBAN with the correct national length (fictional account)."""
    length = IBAN_LENGTHS[country]
    bban_len = length - 4
    if country in {"NL", "GB"}:  # bank code letters + digits
        bban = bank_code_letters[:4] + _digits(rng, bban_len - 4)
    elif country == "IT":  # CIN letter + digits
        bban = rng.choice(string.ascii_uppercase) + _digits(rng, bban_len - 1)
    else:
        bban = _digits(rng, bban_len, first_nonzero=True)
    iban = iban_with_checksum(country, bban)
    assert iban_is_valid(iban) and len(iban) == length
    return iban


def make_bic(rng: random.Random, country: str, prefix: str) -> str:
    location = rng.choice(["HH", "XX", "BB", "2X", "MM"])
    return f"{prefix}{country}{location}"


def corrupt_iban_checksum(iban: str) -> str:
    """Typical transcription error: change one BBAN digit so the mod-97 check fails."""
    chars = list(iban)
    for pos in range(len(chars) - 1, 4, -1):
        if chars[pos].isdigit():
            chars[pos] = str((int(chars[pos]) + 3) % 10)
            candidate = "".join(chars)
            if not iban_is_valid(candidate):
                return candidate
            chars = list(iban)
    raise ValueError("could not corrupt IBAN")


def format_iban(iban: str) -> str:
    """Human-readable IBAN grouping used on printed documents (DE89 3704 ...)."""
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
