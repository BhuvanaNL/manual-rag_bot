import io
from pathlib import Path
import numpy as np
from PIL import Image
from django.conf import settings

MODEL_DIR = settings.BASE_DIR / 'Model'
CLASSIFIER_PATH = MODEL_DIR / 'classifier.npz'

def get_model_inference(image: Image.Image | str | Path) -> dict:
    """
    Executes the supplied BIT-PLATE-CV-1.0 classifier:
    1. Standardizes 128x128 grayscale surface matrix in center [16:112, 16:112]
    2. Extracts 17 normalized morphological and intensity features
    3. Evaluates logistic regression decision threshold = 0.50
    """
    if isinstance(image, (str, Path)):
        pil_img = Image.open(image)
    else:
        pil_img = image

    from Model.inference import features, MODEL_VERSION, CLASS_NAMES

    # Extract 17 features
    x = features(pil_img)
    
    # Load weights
    with np.load(CLASSIFIER_PATH, allow_pickle=False) as model:
        mean = model["mean"]
        scale = model["scale"]
        coef = model["coef"]
        intercept = model["intercept"].item()
        
        z = float(((x - mean) / scale) @ coef + intercept)

    # Logistic sigmoid
    probability = float(1 / (1 + np.exp(-np.clip(z, -50, 50))))
    index = int(probability >= 0.50)
    predicted_class = CLASS_NAMES[index]
    confidence = probability if index else (1.0 - probability)

    # Feature names
    feature_names = [
        "intensity_mean", "intensity_std",
        "q01_residual", "q05_residual", "q10_residual", "q25_residual",
        "q75_residual", "q90_residual", "q95_residual", "q99_residual",
        "neg_dev_03_freq", "neg_dev_06_freq", "neg_dev_10_freq", "neg_dev_15_freq", "neg_dev_20_freq",
        "gradient_y_mean", "gradient_x_mean"
    ]
    features_dict = {name: round(float(val), 5) for name, val in zip(feature_names, x)}

    return {
        "predicted_class": predicted_class,
        "confidence": round(confidence, 4),
        "defect_probability": round(probability, 4),
        "model_version": MODEL_VERSION,
        "decision_threshold": 0.50,
        "features": features_dict,
        "z_score": round(z, 4)
    }

