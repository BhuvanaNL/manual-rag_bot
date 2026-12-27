#!/usr/bin/env bash
# Download face-api.js neural models into static/models/
set -e
python manage.py download_face_models

