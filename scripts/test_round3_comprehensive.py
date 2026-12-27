import os
import sys
import json
import shutil
import django

# Setup Django environment
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "manuvault.settings")
django.setup()

from django.test import Client
from django.contrib.auth import get_user_model
from django.conf import settings
from inspections.models import Product, Inspection, QualityIncident

User = get_user_model()

def run_tests():
    print("============================================================")
    print("STARTING ROUND 3 COMPREHENSIVE AUTOMATED TEST SUITE")
    print("============================================================\n")

    # 1. Setup Users
    engineer_user, _ = User.objects.get_or_create(username='engineer', defaults={'role': 'ENGINEER', 'is_active': True})
    engineer_user.role = 'ENGINEER'
    engineer_user.set_password('Inspect@123')
    engineer_user.save()

    supervisor_user, _ = User.objects.get_or_create(username='supervisor', defaults={'role': 'SUPERVISOR', 'is_active': True})
    supervisor_user.role = 'SUPERVISOR'
    supervisor_user.set_password('Super@123')
    supervisor_user.save()

    product, _ = Product.objects.get_or_create(product_id='P-PLATE01', defaults={'name': 'Demonstration metal plate'})

    # 2. Setup Test Inspections
    # Defective inspection
    insp_defective, _ = Inspection.objects.get_or_create(
        inspection_id='INSP-TEST-DEF-001',
        defaults={
            'product': product,
            'inspector': engineer_user,
            'original_filename': 'sample_plate_defective.png',
            'image_hash': 'abcdef1234567890',
            'status': 'COMPLETED',
            'predicted_class': 'Defective',
            'confidence': 0.945,
            'defect_probability': 0.962,
            'model_version': 'BIT-PLATE-CV-1.0'
        }
    )
    # Ensure properties match
    insp_defective.status = 'COMPLETED'
    insp_defective.predicted_class = 'Defective'
    insp_defective.confidence = 0.945
    insp_defective.defect_probability = 0.962
    insp_defective.save()

    # Normal inspection
    insp_normal, _ = Inspection.objects.get_or_create(
        inspection_id='INSP-TEST-NORM-002',
        defaults={
            'product': product,
            'inspector': engineer_user,
            'original_filename': 'sample_plate_normal.png',
            'image_hash': '123456abcdef7890',
            'status': 'COMPLETED',
            'predicted_class': 'Normal',
            'confidence': 0.985,
            'defect_probability': 0.015,
            'model_version': 'BIT-PLATE-CV-1.0'
        }
    )
    insp_normal.status = 'COMPLETED'
    insp_normal.predicted_class = 'Normal'
    insp_normal.save()

    # Clean existing test incidents
    QualityIncident.objects.filter(inspection__in=[insp_defective, insp_normal]).delete()

    client_eng = Client()
    client_eng.force_login(engineer_user)

    client_sup = Client()
    client_sup.force_login(supervisor_user)

    results = []

    # -------------------------------------------------------------
    # TEST 1: Select a completed Defective inspection -> Incident created successfully
    # -------------------------------------------------------------
    resp = client_eng.post(f'/api/incidents/create/{insp_defective.inspection_id}')
    t1_pass = (resp.status_code == 201)
    data1 = resp.json() if t1_pass else {}
    inc1_id = data1.get('incident_id')
    t1_details = f"HTTP {resp.status_code}, Incident ID: {inc1_id}, Status: {data1.get('incident', {}).get('evidence_status')}"
    if t1_pass and data1.get('incident', {}).get('evidence_status') == 'Sufficient' and len(data1.get('incident', {}).get('suggested_actions', [])) > 0:
        results.append(("TEST 1: Completed Defective inspection creates quality incident", True, t1_details))
    else:
        results.append(("TEST 1: Completed Defective inspection creates quality incident", False, t1_details))

    # -------------------------------------------------------------
    # TEST 2: Request incident again for the same inspection -> Duplicate prevention
    # -------------------------------------------------------------
    count_before = QualityIncident.objects.filter(inspection=insp_defective).count()
    resp2 = client_eng.post(f'/api/incidents/create/{insp_defective.inspection_id}')
    count_after = QualityIncident.objects.filter(inspection=insp_defective).count()
    data2 = resp2.json()
    t2_pass = (resp2.status_code == 200 and data2.get('incident_id') == inc1_id and count_before == count_after == 1)
    results.append(("TEST 2: Repeat request returns existing incident without duplicates", t2_pass, f"HTTP {resp2.status_code}, Returned ID: {data2.get('incident_id')}, DB Record Count: {count_after}"))

    # -------------------------------------------------------------
    # TEST 3: Select a Normal inspection -> Rejected, no incident created
    # -------------------------------------------------------------
    resp3 = client_eng.post(f'/api/incidents/create/{insp_normal.inspection_id}')
    t3_pass = (resp3.status_code == 400 and QualityIncident.objects.filter(inspection=insp_normal).count() == 0)
    results.append(("TEST 3: Normal inspection rejected from incident creation", t3_pass, f"HTTP {resp3.status_code}, Message: {resp3.json().get('detail')}"))

    # -------------------------------------------------------------
    # TEST 4: Temporarily remove one required SOP -> Insufficient evidence & manual review required
    # -------------------------------------------------------------
    # Create another defective inspection for SOP gap testing
    insp_sop_gap, _ = Inspection.objects.get_or_create(
        inspection_id='INSP-TEST-GAP-003',
        defaults={
            'product': product,
            'inspector': engineer_user,
            'original_filename': 'sample_plate_gap.png',
            'image_hash': 'gap1234567890',
            'status': 'COMPLETED',
            'predicted_class': 'Defective',
            'confidence': 0.91,
            'defect_probability': 0.92,
            'model_version': 'BIT-PLATE-CV-1.0'
        }
    )
    QualityIncident.objects.filter(inspection=insp_sop_gap).delete()

    sop_file = os.path.join(settings.BASE_DIR, 'sops', 'Q_PLATE_02_Review_Rev1_0.pdf')
    sop_backup = sop_file + '.bak'
    t4_pass = False
    try:
        if os.path.exists(sop_file):
            shutil.move(sop_file, sop_backup)

        resp4 = client_eng.post(f'/api/incidents/create/{insp_sop_gap.inspection_id}')
        data4 = resp4.json()
        inc4 = data4.get('incident', {})
        t4_pass = (
            resp4.status_code == 201 and
            inc4.get('evidence_status') == 'Insufficient' and
            'missing' in inc4.get('evidence_reason', '').lower() and
            len(inc4.get('suggested_actions', [])) == 0
        )
        results.append(("TEST 4: Missing SOP document results in Insufficient evidence & manual review", t4_pass, f"HTTP {resp4.status_code}, Evidence: {inc4.get('evidence_status')}, Reason: {inc4.get('evidence_reason')}"))
    finally:
        if os.path.exists(sop_backup):
            shutil.move(sop_backup, sop_file)

    # -------------------------------------------------------------
    # TEST 5: Temporarily remove product mapping -> Insufficient evidence
    # -------------------------------------------------------------
    insp_map_gap, _ = Inspection.objects.get_or_create(
        inspection_id='INSP-TEST-MAP-004',
        defaults={
            'product': product,
            'inspector': engineer_user,
            'original_filename': 'sample_plate_map.png',
            'image_hash': 'map1234567890',
            'status': 'COMPLETED',
            'predicted_class': 'Defective',
            'confidence': 0.90,
            'defect_probability': 0.91,
            'model_version': 'BIT-PLATE-CV-1.0'
        }
    )
    QualityIncident.objects.filter(inspection=insp_map_gap).delete()

    mapping_file = os.path.join(settings.BASE_DIR, 'sops', 'product_sop_mapping.csv')
    mapping_backup = mapping_file + '.bak'
    t5_pass = False
    try:
        if os.path.exists(mapping_file):
            shutil.move(mapping_file, mapping_backup)

        resp5 = client_eng.post(f'/api/incidents/create/{insp_map_gap.inspection_id}')
        data5 = resp5.json()
        inc5 = data5.get('incident', {})
        t5_pass = (
            resp5.status_code == 201 and
            inc5.get('evidence_status') == 'Insufficient' and
            'mapping' in inc5.get('evidence_reason', '').lower()
        )
        results.append(("TEST 5: Missing product mapping results in Insufficient evidence", t5_pass, f"HTTP {resp5.status_code}, Evidence: {inc5.get('evidence_status')}, Reason: {inc5.get('evidence_reason')}"))
    finally:
        if os.path.exists(mapping_backup):
            shutil.move(mapping_backup, mapping_file)

    # -------------------------------------------------------------
    # TEST 6: Engineer attempts Supervisor review -> 403 Forbidden
    # -------------------------------------------------------------
    resp6 = client_eng.post(f'/api/incidents/{inc1_id}/review', data=json.dumps({
        'decision': 'Approved for follow-up',
        'comment': 'Engineer attempting unauthorized review.'
    }), content_type='application/json')
    t6_pass = (resp6.status_code == 403)
    results.append(("TEST 6: Engineer role attempting supervisor review returns 403 Forbidden", t6_pass, f"HTTP {resp6.status_code}, Response: {resp6.json().get('detail')}"))

    # -------------------------------------------------------------
    # TEST 7: Supervisor reviews and saves valid decision
    # -------------------------------------------------------------
    resp7 = client_sup.post(f'/api/incidents/{inc1_id}/review', data=json.dumps({
        'decision': 'Approved for follow-up',
        'comment': 'Documented visual evidence and Q-PLATE-01 citations verified. Item hold approved for quality follow-up.'
    }), content_type='application/json')
    t7_pass = (resp7.status_code == 200 and resp7.json().get('incident', {}).get('review_status') == 'Approved for follow-up')
    results.append(("TEST 7: Supervisor can submit review and save decision", t7_pass, f"HTTP {resp7.status_code}, Review Status: {resp7.json().get('incident', {}).get('review_status')}"))

    # -------------------------------------------------------------
    # TEST 8: Attempt approval with Insufficient evidence -> Approval rejected
    # -------------------------------------------------------------
    inc_insufficient = QualityIncident.objects.filter(inspection=insp_sop_gap).first()
    t8_pass = False
    if inc_insufficient:
        resp8 = client_sup.post(f'/api/incidents/{inc_insufficient.incident_id}/review', data=json.dumps({
            'decision': 'Approved for follow-up',
            'comment': 'Attempting to approve despite insufficient evidence.'
        }), content_type='application/json')
        t8_pass = (resp8.status_code == 400 and 'prohibited' in resp8.json().get('detail', '').lower())
        results.append(("TEST 8: Approval strictly prohibited when evidence is Insufficient", t8_pass, f"HTTP {resp8.status_code}, Message: {resp8.json().get('detail')}"))
    else:
        results.append(("TEST 8: Approval strictly prohibited when evidence is Insufficient", False, "Insufficient incident missing"))

    # -------------------------------------------------------------
    # TEST 9: Submit a review without a comment -> Validation error
    # -------------------------------------------------------------
    resp9 = client_sup.post(f'/api/incidents/{inc1_id}/review', data=json.dumps({
        'decision': 'Needs more information',
        'comment': ''  # empty
    }), content_type='application/json')
    t9_pass = (resp9.status_code == 400 and 'comment is mandatory' in resp9.json().get('detail', '').lower())
    results.append(("TEST 9: Review submission without comment is rejected", t9_pass, f"HTTP {resp9.status_code}, Message: {resp9.json().get('detail')}"))

    # -------------------------------------------------------------
    # TEST 10: Reload an already reviewed incident -> All fields remain intact & immutable
    # -------------------------------------------------------------
    resp10 = client_sup.get(f'/api/incidents/{inc1_id}')
    data10 = resp10.json()
    t10_pass = (
        resp10.status_code == 200 and
        data10.get('incident_id') == inc1_id and
        data10.get('review_status') == 'Approved for follow-up' and
        data10.get('reviewer_username') == 'supervisor' and
        len(data10.get('review_comment', '')) > 0 and
        data10.get('original_prediction', {}).get('predicted_class') == 'Defective' and
        data10.get('evidence_status') == 'Sufficient' and
        len(data10.get('suggested_actions', [])) == 5
    )
    results.append(("TEST 10: Reloaded reviewed incident preserves immutable inspection, prediction, summary & review", t10_pass, f"HTTP {resp10.status_code}, Actions: {len(data10.get('suggested_actions', []))}, Reviewer: {data10.get('reviewer_username')}"))

    # Print summary
    print("\n=================== TEST RESULTS ===================")
    all_passed = True
    for name, passed, detail in results:
        status_str = "[PASS]" if passed else "[FAIL]"
        if not passed:
            all_passed = False
        print(f"{status_str} {name}")
        print(f"       Details: {detail}")

    print("====================================================")
    if all_passed:
        print("ALL 10 MANDATORY TEST CASES PASSED SUCCESSFULLY!")
    else:
        print("SOME TESTS FAILED! Review details above.")
    print("====================================================\n")

if __name__ == '__main__':
    run_tests()
