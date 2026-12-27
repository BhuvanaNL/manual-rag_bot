import math
import numpy as np
from django.conf import settings

class FaceValidationError(Exception):
    """Raised when a face descriptor format is invalid."""
    pass

class DuplicateFaceError(Exception):
    """Raised when a face descriptor is too close to an existing user."""
    pass

def validate_face_descriptor(descriptor) -> list[float]:
    """
    Validates that the descriptor is a list of exactly 128 finite floats.
    """
    if not isinstance(descriptor, (list, tuple)):
        raise FaceValidationError("Face descriptor must be a list of numbers.")
    if len(descriptor) != 128:
        raise FaceValidationError(f"Face descriptor must have exactly 128 dimensions (received {len(descriptor)}).")

    cleaned = []
    for i, val in enumerate(descriptor):
        try:
            f = float(val)
        except (ValueError, TypeError):
            raise FaceValidationError(f"Invalid numeric value at index {i}.")
        if math.isnan(f) or math.isinf(f):
            raise FaceValidationError(f"Descriptor contains NaN or infinite value at index {i}.")
        cleaned.append(f)
    return cleaned

def compute_euclidean_distance(desc_a, desc_b) -> float:
    """Computes the Euclidean distance between two 128-d vectors."""
    a = np.array(desc_a, dtype=np.float64)
    b = np.array(desc_b, dtype=np.float64)
    return float(np.linalg.norm(a - b))

def check_duplicate_face(candidate_descriptor, exclude_user_id=None, threshold=0.55):
    """
    STRICT 1-TO-1 FACE ENROLLMENT:
    Checks if candidate descriptor is within threshold (default 0.55) distance of ANY enrolled user.
    Prevents one person from registering under multiple user IDs.
    Raises DuplicateFaceError if a matching face already exists in the system.
    """
    from accounts.models import User

    cand = np.array(candidate_descriptor, dtype=np.float64)
    qs = User.objects.exclude(face_descriptor__isnull=True)
    if exclude_user_id:
        qs = qs.exclude(id=exclude_user_id)

    for user in qs.only('id', 'username', 'email', 'face_descriptor'):
        stored_desc = user.face_descriptor
        if not stored_desc or len(stored_desc) != 128:
            continue
        dist = float(np.linalg.norm(cand - np.array(stored_desc, dtype=np.float64)))
        if dist < threshold:
            identifier = user.email or user.username
            raise DuplicateFaceError(
                f"Biometric face already enrolled under account '{identifier}'. "
                f"Each face can only be registered to one user ID."
            )

def verify_face_match(candidate_descriptor, stored_descriptor, threshold=None) -> tuple[bool, float]:
    """
    Compares candidate against stored descriptor.
    Returns (is_match, distance).
    """
    if threshold is None:
        threshold = getattr(settings, 'FACE_MATCH_THRESHOLD', 0.5)

    dist = compute_euclidean_distance(candidate_descriptor, stored_descriptor)
    return (dist < threshold), dist

