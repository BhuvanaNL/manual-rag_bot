import os
import sys
import django

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "manuvault.settings")
django.setup()

from django.test import Client
from django.contrib.auth import get_user_model
from inspections.models import QualityIncident

User = get_user_model()
eng = User.objects.get(username='engineer')
sup = User.objects.get(username='supervisor')

client_eng = Client()
client_eng.force_login(eng)

client_sup = Client()
client_sup.force_login(sup)

print("Checking Web Views Rendering:")

# 1. Specimen Inspect (Engineer) -> Check Remove button presence
r_spec_eng = client_eng.get('/inspections/specimen/')
print("Engineer /inspections/specimen/:", r_spec_eng.status_code)
assert r_spec_eng.status_code == 200
assert 'id="btnRemoveFile"' in r_spec_eng.content.decode('utf-8')
print("  [PASS] 'btnRemoveFile' is present for Engineer")

# 2. Specimen Inspect (Supervisor) -> Check Remove button absence
r_spec_sup = client_sup.get('/inspections/specimen/')
print("Supervisor /inspections/specimen/:", r_spec_sup.status_code)
assert r_spec_sup.status_code == 200
assert 'id="btnRemoveFile"' not in r_spec_sup.content.decode('utf-8')
print("  [PASS] 'btnRemoveFile' is strictly absent for Supervisor")

# 3. Incidents List
r_inc_eng = client_eng.get('/inspections/incidents/')
print("Engineer /inspections/incidents/:", r_inc_eng.status_code)
assert r_inc_eng.status_code == 200
assert 'My Quality Incidents' in r_inc_eng.content.decode('utf-8')
print("  [PASS] Incidents ledger renders for Engineer")

r_inc_sup = client_sup.get('/inspections/incidents/')
print("Supervisor /inspections/incidents/:", r_inc_sup.status_code)
assert r_inc_sup.status_code == 200
assert 'Plant-Wide Quality Incidents' in r_inc_sup.content.decode('utf-8')
print("  [PASS] Incidents ledger renders for Supervisor")

# 4. Incident Detail View
any_inc = QualityIncident.objects.first()
if any_inc:
    r_det_sup = client_sup.get(f'/inspections/incidents/{any_inc.incident_id}/')
    print(f"Supervisor /inspections/incidents/{any_inc.incident_id}/:", r_det_sup.status_code)
    assert r_det_sup.status_code == 200
    assert 'Section A: Immutable Inspection Snapshot' in r_det_sup.content.decode('utf-8')
    assert 'Section B: Grounded Incident Summary' in r_det_sup.content.decode('utf-8')
    assert 'Section C: Suggested Quality Actions' in r_det_sup.content.decode('utf-8')
    assert 'Section F: Supervisor Governance' in r_det_sup.content.decode('utf-8')
    print("  [PASS] Incident detail view renders all required sections")

# 5. History view
r_hist = client_eng.get('/inspections/history/')
print("Engineer /inspections/history/:", r_hist.status_code)
assert r_hist.status_code == 200
assert 'sortHistoryTable' in r_hist.content.decode('utf-8')
print("  [PASS] History view renders with sortable headers")

print("\nALL WEB VIEWS AND ROLE GATES VERIFIED SUCCESSFULLY!")

