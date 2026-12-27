import csv
import hashlib
from pathlib import Path
from django.conf import settings
from PIL import Image
from inspections.services.model_service import get_model_inference

def verify_model_checksums() -> dict:
    base_dir = settings.BASE_DIR
    model_dir = base_dir / 'Model'
    
    sums_file = base_dir / 'SHA256SUMS.txt'
    expected = {
        'Model/classifier.npz': 'd05a524ac10d6cb864e82da5adb69c0762308ddc05f833fd96eac336c4984ed2',
        'Model/inference.py': '322647cb2e9b5466fe675af56564114532a3c50366ea4fad2961d69a88089ffc'
    }
    
    if sums_file.exists():
        with open(sums_file, 'r', encoding='utf-8') as f:
            for line in f:
                parts = line.strip().split()
                if len(parts) >= 2 and parts[1] in expected:
                    expected[parts[1]] = parts[0].lower()

    details = {}
    all_matched = True
    
    for rel_path, exp_hash in expected.items():
        f_path = base_dir / rel_path
        if not f_path.exists():
            details[rel_path] = {"verified": False, "error": "File missing"}
            all_matched = False
            continue
            
        h = hashlib.sha256()
        with open(f_path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        act_hash = h.hexdigest().lower()
        matched = (act_hash == exp_hash.lower())
        if not matched:
            all_matched = False
            
        details[rel_path] = {
            "verified": matched,
            "actual_hash": act_hash,
            "expected_hash": exp_hash
        }

    return {
        "verified": all_matched,
        "details": details,
        "modelVersion": "BIT-PLATE-CV-1.0",
        "productId": "P-PLATE01",
        "decisionThreshold": 0.50
    }

def run_ground_truth_evaluation() -> dict:
    """
    Evaluates classifier against 60 ground-truth samples (30 Defective, 30 Normal).
    Computes 2x2 confusion matrix, accuracy, recall, precision, F1-score.
    """
    samples_dir = settings.BASE_DIR / 'Samples'
    labels_csv = samples_dir / 'labels.csv'
    
    if not labels_csv.exists():
        return {
            "error": "Samples/labels.csv not found"
        }

    tp = 0
    tn = 0
    fp = 0
    fn = 0
    results = []

    with open(labels_csv, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            img_id = row['image_id']
            rel_path = row['relative_path']
            actual_label = row['label'].strip()
            
            full_img_path = samples_dir / rel_path
            if not full_img_path.exists():
                continue
                
            pred = get_model_inference(full_img_path)
            predicted_class = pred['predicted_class']
            conf = pred['confidence']
            defect_prob = pred['defect_probability']
            
            is_correct = (predicted_class == actual_label)
            
            if actual_label == 'Defective' and predicted_class == 'Defective':
                tp += 1
            elif actual_label == 'Normal' and predicted_class == 'Normal':
                tn += 1
            elif actual_label == 'Normal' and predicted_class == 'Defective':
                fp += 1
            elif actual_label == 'Defective' and predicted_class == 'Normal':
                fn += 1
                
            results.append({
                "imageId": img_id,
                "filename": rel_path.split('/')[-1],
                "actual": actual_label,
                "predicted": predicted_class,
                "confidence": conf,
                "defectProbability": defect_prob,
                "correct": is_correct
            })

    total = tp + tn + fp + fn
    accuracy = (tp + tn) / total if total > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

    integrity = verify_model_checksums()

    return {
        "totalSamples": total,
        "confusionMatrix": {
            "truePositives": tp,
            "trueNegatives": tn,
            "falsePositives": fp,
            "falseNegatives": fn
        },
        "metrics": {
            "accuracy": round(accuracy * 100, 1),
            "defectRecall": round(recall * 100, 1),
            "defectPrecision": round(precision * 100, 1),
            "f1Score": round(f1, 3)
        },
        "sampleBreakdown": {
            "defectiveCount": tp + fn,
            "normalCount": tn + fp
        },
        "modelIntegrity": integrity,
        "samples": results
    }

