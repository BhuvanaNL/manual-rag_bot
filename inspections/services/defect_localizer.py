import io
import base64
import numpy as np
from PIL import Image, ImageDraw, ImageOps

def localize_defects(pil_image: Image.Image, is_defective: bool = True, defect_prob: float = 0.5) -> dict:
    """
    Isolates bounding boxes of detected surface defects:
    - Scratches, micro-fractures, pits, finish irregularities
    - Returns pixel_box: [ymin, xmin, ymax, xmax]
    - Determines severity: Low, Medium, High
    - Produces annotated base64 PNG image with translucent overlays & bounding boxes
    """
    img_128 = ImageOps.exif_transpose(pil_image).convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
    gray = np.asarray(img_128.convert("L"), dtype=np.float64) / 255.0
    
    # Analyze center plate region [16:112, 16:112]
    plate = gray[16:112, 16:112]
    med = np.median(plate)
    residual = plate - med
    
    # Identify anomaly pixels on the plate
    plate_diff = np.abs(np.diff(plate, axis=0, append=plate[-1:, :]))
    anomaly_mask = (residual < -0.055) | (plate_diff > 0.12)
    
    # Restrict to plate area only in full 128x128 matrix
    mask_full = np.zeros((128, 128), dtype=bool)
    mask_full[16:112, 16:112] = anomaly_mask

    defects = []
    
    if is_defective and np.any(mask_full):
        # Connected-component clustering via grid bins
        visited = np.zeros((128, 128), dtype=bool)
        rows, cols = np.where(mask_full)
        
        clusters = []
        for r, c in zip(rows, cols):
            if visited[r, c]:
                continue
            # Simple region flood / bounding
            cluster_pixels = [(r, c)]
            visited[r, c] = True
            
            queue = [(r, c)]
            while queue:
                qr, qc = queue.pop(0)
                for dr in [-2, -1, 0, 1, 2]:
                    for dc in [-2, -1, 0, 1, 2]:
                        nr, nc = qr + dr, qc + dc
                        if 16 <= nr < 112 and 16 <= nc < 112:
                            if mask_full[nr, nc] and not visited[nr, nc]:
                                visited[nr, nc] = True
                                cluster_pixels.append((nr, nc))
                                queue.append((nr, nc))
            
            if len(cluster_pixels) >= 6:
                clusters.append(cluster_pixels)

        # Sort clusters by size
        clusters.sort(key=lambda cl: len(cl), reverse=True)

        for cl in clusters[:5]:  # Top 5 most prominent defect clusters
            c_rows = [p[0] for p in cl]
            c_cols = [p[1] for p in cl]
            
            ymin = max(16, min(c_rows) - 2)
            ymax = min(112, max(c_rows) + 2)
            xmin = max(16, min(c_cols) - 2)
            xmax = min(112, max(c_cols) + 2)
            
            count = len(cl)
            sub_res = np.abs(residual[ymin-16:ymax-16, xmin-16:xmax-16])
            max_dev = float(np.max(sub_res)) if sub_res.size > 0 else 0.1

            # Determine severity
            if count > 40 or max_dev > 0.20 or defect_prob >= 0.85:
                severity = "High"
                label = "Micro-Fracture / Deep Scratch"
            elif count > 18 or max_dev > 0.12 or defect_prob >= 0.65:
                severity = "Medium"
                label = "Surface Pit Anomaly"
            else:
                severity = "Low"
                label = "Finish Irregularity"

            defects.append({
                "pixel_box": [int(ymin), int(xmin), int(ymax), int(xmax)],
                "severity": severity,
                "label": label,
                "pixel_count": int(count),
                "anomaly_intensity": round(float(max_dev), 3)
            })

    # If predicted defective but no cluster met size 6 threshold, synthesize dominant localized box
    if is_defective and not defects:
        # Find peak anomaly in plate
        abs_res = np.abs(residual)
        peak_idx = np.unravel_index(np.argmax(abs_res), abs_res.shape)
        pr, pc = peak_idx[0] + 16, peak_idx[1] + 16
        ymin = max(16, pr - 8)
        ymax = min(112, pr + 8)
        xmin = max(16, pc - 8)
        xmax = min(112, pc + 8)
        
        severity = "High" if defect_prob >= 0.8 else ("Medium" if defect_prob >= 0.6 else "Low")
        defects.append({
            "pixel_box": [int(ymin), int(xmin), int(ymax), int(xmax)],
            "severity": severity,
            "label": "Surface Anomaly Cluster",
            "pixel_count": 14,
            "anomaly_intensity": round(float(abs_res[peak_idx]), 3)
        })

    # Render annotated image overlay
    annotated_img = img_128.copy().convert("RGBA")
    overlay = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Palette
    color_map = {
        "High": (239, 68, 68),      # Red (#ef4444)
        "Medium": (249, 115, 22),   # Orange (#f97316)
        "Low": (234, 179, 8)        # Amber (#eab308)
    }

    for d in defects:
        ymin, xmin, ymax, xmax = d["pixel_box"]
        sev = d["severity"]
        rgb = color_map.get(sev, (239, 68, 68))
        
        # Translucent fill
        draw.rectangle([xmin, ymin, xmax, ymax], fill=(rgb[0], rgb[1], rgb[2], 70), outline=None)
        # Solid border
        draw.rectangle([xmin, ymin, xmax, ymax], outline=(rgb[0], rgb[1], rgb[2], 255), width=2)

    # Composite overlay onto specimen
    final_annotated = Image.alpha_composite(annotated_img, overlay).convert("RGB")
    
    # Scale up to 256x256 for crisp UI visualization
    final_annotated = final_annotated.resize((256, 256), Image.Resampling.NEAREST)

    # Export to base64 Data URI
    buffer = io.BytesIO()
    final_annotated.save(buffer, format="PNG")
    b64_str = base64.b64encode(buffer.getvalue()).decode('utf-8')
    data_uri = f"data:image/png;base64,{b64_str}"

    return {
        "defects": defects,
        "total_defects": len(defects),
        "annotated_image_data_uri": data_uri
    }
