import secrets
import hashlib
from django.contrib.auth.hashers import make_password, check_password
from django.utils import timezone
from django.db import transaction

class PinExhaustedError(Exception):
    """Raised when all PIN combinations for a given role prefix are exhausted."""
    pass

ROLE_PREFIX_MAP = {
    'ADMIN': 'adm',
    'ENGINEER': 'eng',
    'SUPERVISOR': 'sup',
}

def get_role_prefix(role: str) -> str:
    role_upper = (role or '').upper()
    prefix = ROLE_PREFIX_MAP.get(role_upper)
    if not prefix:
        raise ValueError(f"Unknown role: {role}")
    return prefix

def hash_pin_for_lookup(pin: str) -> str:
    """Computes SHA-256 for plain PIN to support unique DB lookup constraint."""
    return hashlib.sha256(pin.strip().encode('utf-8')).hexdigest()

def generate_unique_pin_for_role(role: str, max_retries: int = 50) -> tuple[str, str, str, str]:
    """
    Generates a unique PIN for a given role:
    Format: adm|eng|sup + 3 digits (e.g. adm482)
    Returns: (plain_pin, pin_lookup, pin_hash, prefix)
    Raises PinExhaustedError if unable to find an unused PIN after max_retries.
    """
    from accounts.models import User

    prefix = get_role_prefix(role)
    for _ in range(max_retries):
        # 3 random digits: 000-999
        number = secrets.randbelow(1000)
        plain_pin = f"{prefix}{number:03d}"
        pin_lookup = hash_pin_for_lookup(plain_pin)

        # Check if already taken
        if not User.objects.filter(pin_lookup=pin_lookup).exists():
            pin_hash = make_password(plain_pin)
            return plain_pin, pin_lookup, pin_hash, prefix

    raise PinExhaustedError(f"All PIN combinations for prefix '{prefix}' are currently allocated.")

def verify_user_pin(user, plain_pin: str) -> bool:
    """Verifies that the provided plain PIN matches the user's stored PIN hash."""
    if not user.pin_hash or not plain_pin:
        return False
    return check_password(plain_pin.strip(), user.pin_hash)

@transaction.atomic
def regenerate_user_pin(user) -> str:
    """
    ADMIN-only function: regenerates a backup PIN for any user.
    The previous PIN becomes invalid immediately.
    Returns the new plain PIN (shown only once).
    """
    plain_pin, pin_lookup, pin_hash, prefix = generate_unique_pin_for_role(user.role)
    user.pin_hash = pin_hash
    user.pin_lookup = pin_lookup
    user.pin_prefix = prefix
    user.pin_created_at = timezone.now()
    user.reset_pin_lockout()
    user.save(update_fields=['pin_hash', 'pin_lookup', 'pin_prefix', 'pin_created_at', 'failed_pin_attempts', 'locked_until'])
    return plain_pin

