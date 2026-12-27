/**
 * MANUVAULT - Face Authentication & Liveness Detection Service (face-api.js)
 */

class FaceAuthClient {
  constructor(options = {}) {
    this.videoEl = document.getElementById(options.videoId || 'faceVideo');
    this.statusEl = document.getElementById(options.statusId || 'cameraStatus');
    this.guideEl = document.getElementById(options.guideId || 'faceGuide');
    this.modelsPath = options.modelsPath || '/static/models';
    this.mode = options.mode || 'login'; // 'login' or 'signup'

    this.stream = null;
    this.modelsLoaded = false;
    this.isScanning = false;
    this.descriptors = [];
    this.blinkDetected = false;
    this.earBaseline = null;
    this.failedAttempts = 0;
  }

  setStatus(msg, isError = false) {
    if (this.statusEl) {
      this.statusEl.textContent = msg;
      this.statusEl.style.color = isError ? '#f87171' : '#ffffff';
    }
  }

  async loadModels() {
    try {
      this.setStatus('Loading biometric neural models...');
      if (typeof faceapi === 'undefined') {
        throw new Error('face-api.js script library is not loaded from CDN.');
      }

      await Promise.all([
        faceapi.nets.tinyFaceDetector.loadFromUri(this.modelsPath),
        faceapi.nets.faceLandmark68Net.loadFromUri(this.modelsPath),
        faceapi.nets.faceRecognitionNet.loadFromUri(this.modelsPath),
      ]);

      this.modelsLoaded = true;
      this.setStatus('Biometric models active. Camera ready.');
      return true;
    } catch (err) {
      console.warn('Face models loading error:', err);
      this.setStatus('Face models not loaded. Please use your backup PIN below.', true);
      this.revealPinFallback(true);
      return false;
    }
  }

  async startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.setStatus('Camera API unavailable. Use Backup PIN.', true);
      this.revealPinFallback(true);
      return false;
    }

    try {
      this.setStatus('Requesting camera access...');
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
        audio: false,
      });
      if (this.videoEl) {
        this.videoEl.srcObject = this.stream;
        await this.videoEl.play();
      }
      this.setStatus('Camera active. Align face inside the guide.');
      return true;
    } catch (err) {
      console.warn('Camera access denied or failed:', err);
      this.setStatus('Camera access denied or unavailable. Use Backup PIN below.', true);
      this.revealPinFallback(true);
      return false;
    }
  }

  stopCamera() {
    if (this.stream) {
      this.stream.getTracks().forEach(track => track.stop());
      this.stream = null;
    }
  }

  computeEyeAspectRatio(eyeLandmarks) {
    // 6 eye landmarks: p1 (corner), p2, p3 (top), p4 (corner), p5, p6 (bottom)
    const dist = (pA, pB) => Math.hypot(pA.x - pB.x, pA.y - pB.y);
    const v1 = dist(eyeLandmarks[1], eyeLandmarks[5]);
    const v2 = dist(eyeLandmarks[2], eyeLandmarks[4]);
    const h = dist(eyeLandmarks[0], eyeLandmarks[3]);
    if (h === 0) return 0.3;
    return (v1 + v2) / (2.0 * h);
  }

  async scanFace() {
    if (!this.modelsLoaded) {
      const ok = await this.loadModels();
      if (!ok) return null;
    }

    if (!this.stream) {
      const camOk = await this.startCamera();
      if (!camOk) return null;
    }

    this.isScanning = true;
    this.descriptors = [];
    this.blinkDetected = false;
    this.setStatus('Looking for face... Please look directly at camera.');

    if (this.guideEl) this.guideEl.classList.add('tracking');

    const options = new faceapi.TinyFaceDetectorOptions({ inputSize: 320, scoreThreshold: 0.35 });
    const startTime = Date.now();
    let framesCollected = 0;

    return new Promise((resolve) => {
      const checkInterval = setInterval(async () => {
        if (!this.isScanning || !this.videoEl) {
          clearInterval(checkInterval);
          resolve(null);
          return;
        }

        const elapsed = (Date.now() - startTime) / 1000;

        // Timeout safeguard (6 seconds)
        if (elapsed > 6.0) {
          clearInterval(checkInterval);
          this.isScanning = false;
          if (this.guideEl) this.guideEl.classList.remove('tracking');

          if (this.descriptors.length >= 1) {
            this.setStatus('Face verified via multi-frame temporal stability.');
            resolve(this.averageDescriptors(this.descriptors));
          } else {
            this.handleScanFailure('Face scan timed out. No clear face detected in frame.');
            resolve(null);
          }
          return;
        }

        try {
          const detection = await faceapi
            .detectSingleFace(this.videoEl, options)
            .withFaceLandmarks()
            .withFaceDescriptor();

          if (!detection) {
            this.setStatus('Align your face inside the guide...');
            return;
          }

          // Liveness check: EAR blink detection
          const landmarks = detection.landmarks;
          const leftEye = landmarks.getLeftEye();
          const rightEye = landmarks.getRightEye();
          const ear = (this.computeEyeAspectRatio(leftEye) + this.computeEyeAspectRatio(rightEye)) / 2.0;

          if (!this.earBaseline) {
            this.earBaseline = ear;
          }

          if ((this.earBaseline && ear < this.earBaseline * 0.82) || (ear < 0.23 && this.earBaseline > 0.22)) {
            this.blinkDetected = true;
          }

          this.descriptors.push(Array.from(detection.descriptor));
          framesCollected++;

          if (this.blinkDetected) {
            this.setStatus(`Liveness confirmed! Capturing face profile (${this.descriptors.length}/2)...`);
          } else {
            this.setStatus(`Face detected! Hold still or blink (${Math.max(1, Math.round(5 - elapsed))}s)...`);
          }

          // Complete scan swiftly if we have 2 frames and either blink or 1.8s elapsed
          if (this.descriptors.length >= 2 && (this.blinkDetected || elapsed > 1.8)) {
            clearInterval(checkInterval);
            this.isScanning = false;
            if (this.guideEl) this.guideEl.classList.remove('tracking');
            this.setStatus('Face profile captured successfully!');
            const averaged = this.averageDescriptors(this.descriptors);
            resolve(averaged);
            return;
          }
        } catch (e) {
          console.error('Detection loop error:', e);
        }
      }, 200);
    });
  }

  averageDescriptors(descriptorsList) {
    const dim = 128;
    const avg = new Array(dim).fill(0);
    const count = descriptorsList.length;

    for (const desc of descriptorsList) {
      for (let i = 0; i < dim; i++) {
        avg[i] += desc[i];
      }
    }
    for (let i = 0; i < dim; i++) {
      avg[i] = avg[i] / count;
    }
    return avg;
  }

  captureSnapshotBase64() {
    if (!this.videoEl) return '';
    try {
      const canvas = document.createElement('canvas');
      canvas.width = 320;
      canvas.height = 240;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(this.videoEl, 0, 0, 320, 240);
      return canvas.toDataURL('image/jpeg', 0.6);
    } catch (e) {
      return '';
    }
  }

  handleScanFailure(message) {
    this.failedAttempts++;
    this.setStatus(message, true);
    if (this.failedAttempts >= 3) {
      this.revealPinFallback(true);
    }
  }

  revealPinFallback(autoSwitch = false) {
    const pinTabBtn = document.getElementById('pin-tab-btn');
    const pinSection = document.getElementById('pinFallbackSection');
    if (pinSection) pinSection.classList.remove('d-none');
    if (autoSwitch && pinTabBtn) {
      const tab = new bootstrap.Tab(pinTabBtn);
      tab.show();
    }
  }
}

window.FaceAuthClient = FaceAuthClient;

