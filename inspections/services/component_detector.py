import numpy as np
from PIL import Image, ImageOps

def detect_component_presence(image: Image.Image) -> dict:
    """
    Pre-inspection spatial validator analyzing center region coordinates [16:112, 16:112].
    Verifies that the physical component (Industrial Metal Plate P-PLATE01) is centered
    and present before allowing AI classification.
    """
    img_resized = ImageOps.exif_transpose(image).convert("L").resize((128, 128), Image.Resampling.BILINEAR)
    arr = np.asarray(img_resized, dtype=np.float64) / 255.0

    # Center specimen region [16:112, 16:112] (96x96 pixels)
    center = arr[16:112, 16:112]
    
    # Outer background margins
    top_margin = arr[:14, :]
    bottom_margin = arr[114:, :]
    left_margin = arr[:, :14]
    right_margin = arr[:, 114:]
    
    center_mean = float(center.mean())
    center_std = float(center.std())
    
    margin_mean = float(np.mean([top_margin.mean(), bottom_margin.mean(), left_margin.mean(), right_margin.mean()]))

    # Contrast between component plate and dark background
    contrast = center_mean - margin_mean

    # Component is present if center has sufficient brightness & texture, distinct from dark background
    # Empty background / missing component check
    is_present = True
    reason = "Component P-PLATE01 centered and verified in inspection reticle."

    if center_mean < 0.12 and center_std < 0.05:
        is_present = False
        reason = "Component Not Found! Please Place the Component in the optical reticle."
    elif center_std < 0.008:
        # Completely uniform flat blank color
        is_present = False
        reason = "Component Not Found! Uniform blank frame detected."
    elif contrast < -0.15:
        # Inverted / blocked sensor
        is_present = False
        reason = "Component Not Found! Alignment contrast failure."

    confidence = round(min(1.0, max(0.0, center_mean * 1.5 + center_std * 2.0)), 2) if is_present else 0.0

    return {
        "present": is_present,
        "message": reason,
        "confidence": confidence,
        "center_mean": round(center_mean, 3),
        "center_std": round(center_std, 3),
        "contrast": round(contrast, 3)
    }

