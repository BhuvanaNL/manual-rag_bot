import io
import re
import fitz
from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APIClient
from rest_framework import status

from accounts.models import User, Role, LoginAudit
from accounts.services.pin_service import (
    generate_unique_pin_for_role,
    verify_user_pin,
    regenerate_user_pin,
    PinExhaustedError,
    hash_pin_for_lookup
)
from manuals.models import Machine, Document, Passage, RevisionLabel, IndexStatus
from manuals.services.pdf_service import extract_pdf_content
from assistant.models import QuestionLog, QuestionStatus, EvidenceLevel
from assistant.services.rag_service import (
    ask_question,
    verify_safety_lock,
    verify_action_card,
    INSUFFICIENT_EVIDENCE_TEXT
)
from assistant.services.llm_client import get_embedding_client
from assistant.services.radar_service import compute_radar_metrics

class ManuVaultComprehensiveTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.embed_client = get_embedding_client()

        # Create demo users
        self.admin_user = User.objects.create_user(
            username='admin_test',
            password='password123',
            role=Role.ADMIN,
            pin_prefix='adm',
            pin_hash=hash_pin_for_lookup('adm999')
        )
        self.engineer_user = User.objects.create_user(
            username='engineer_test',
            password='password123',
            role=Role.ENGINEER,
            pin_prefix='eng',
            pin_hash=hash_pin_for_lookup('eng999'),
            face_descriptor=[0.1] * 128
        )
        self.supervisor_user = User.objects.create_user(
            username='supervisor_test',
            password='password123',
            role=Role.SUPERVISOR,
            pin_prefix='sup',
            pin_hash=hash_pin_for_lookup('sup999')
        )

        # Create test machines
        self.hp200 = Machine.objects.create(
            machine_id='M-HP200',
            name='HP-200',
            description='Hydraulic press'
        )
        self.ac90 = Machine.objects.create(
            machine_id='M-AC90',
            name='AC-90',
            description='Air compressor'
        )

    # --------------------------------------------------------------------------
    # 1. test_engineer_cannot_upload_manual
    # --------------------------------------------------------------------------
    def test_engineer_cannot_upload_manual(self):
        self.client.force_authenticate(user=self.engineer_user)
        initial_doc_count = Document.objects.count()

        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
        pdf_file = io.BytesIO(pdf_bytes)
        pdf_file.name = "test.pdf"

        res = self.client.post('/api/documents/', {
            'machine': self.hp200.id,
            'document_id': 'TEST-DOC-01',
            'title': 'Test Doc',
            'revision': '1.0',
            'file': pdf_file
        }, format='multipart')

        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Document.objects.count(), initial_doc_count)

    # --------------------------------------------------------------------------
    # 2. test_retrieval_excludes_other_machine_passages
    # --------------------------------------------------------------------------
    def test_retrieval_excludes_other_machine_passages(self):
        doc_hp = Document.objects.create(
            document_id='HP-DOC-TEST',
            machine=self.hp200,
            title='HP Manual',
            revision='1.0',
            index_status=IndexStatus.INDEXED
        )
        doc_ac = Document.objects.create(
            document_id='AC-DOC-TEST',
            machine=self.ac90,
            title='AC Manual',
            revision='1.0',
            index_status=IndexStatus.INDEXED
        )

        txt_hp = 'HP-200 hydraulic reservoir level must be checked before each shift.'
        txt_ac = 'AC-90 air compressor discharge temperature diagnostic limit is 95 degrees C.'

        Passage.objects.create(
            document_ref=doc_hp,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='HP-DOC-TEST',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text=txt_hp,
            embedding_json=self.embed_client.embed_text(txt_hp)
        )

        Passage.objects.create(
            document_ref=doc_ac,
            machine_ref=self.ac90,
            machine_id='M-AC90',
            document_id='AC-DOC-TEST',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text=txt_ac,
            embedding_json=self.embed_client.embed_text(txt_ac)
        )

        result = ask_question(self.hp200, "What is the check before each shift?")

        for s in result.get('sources', []):
            self.assertEqual(s['document_id'], 'HP-DOC-TEST')
            self.assertNotEqual(s['document_id'], 'AC-DOC-TEST')

    # --------------------------------------------------------------------------
    # 3. test_pin_format_and_uniqueness
    # --------------------------------------------------------------------------
    def test_pin_format_and_uniqueness(self):
        roles_prefixes = [('ADMIN', 'adm'), ('ENGINEER', 'eng'), ('SUPERVISOR', 'sup')]
        seen_lookups = set()

        for role, prefix in roles_prefixes:
            plain_pin, pin_lookup, pin_hash, ret_prefix = generate_unique_pin_for_role(role)
            self.assertEqual(ret_prefix, prefix)
            self.assertTrue(re.match(rf'^{prefix}\d{{3}}$', plain_pin))
            self.assertNotIn(pin_lookup, seen_lookups)
            seen_lookups.add(pin_lookup)

        # Test PinExhaustedError by simulating small exhaustion
        with patch('secrets.randbelow', return_value=123):
            User.objects.create(
                username='dummy_pin_user',
                pin_lookup=hash_pin_for_lookup('adm123')
            )
            with self.assertRaises(PinExhaustedError):
                generate_unique_pin_for_role('ADMIN', max_retries=3)

    # --------------------------------------------------------------------------
    # 4. test_pin_lockout_after_5_failures
    # --------------------------------------------------------------------------
    def test_pin_lockout_after_5_failures(self):
        plain_pin, pin_lookup, pin_hash, prefix = generate_unique_pin_for_role('ENGINEER')
        test_user = User.objects.create_user(
            username='lockout_user',
            password='pw',
            role=Role.ENGINEER,
            pin_hash=pin_hash,
            pin_lookup=pin_lookup,
            pin_prefix=prefix
        )

        # First 5 wrong PIN attempts
        for i in range(5):
            res = self.client.post('/api/auth/login/pin/', {
                'username': 'lockout_user',
                'pin': 'eng000'  # Wrong PIN
            })
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        test_user.refresh_from_db()
        self.assertEqual(test_user.failed_pin_attempts, 5)
        self.assertTrue(test_user.is_locked_out())

        # 6th attempt with CORRECT PIN must be blocked with 403
        res6 = self.client.post('/api/auth/login/pin/', {
            'username': 'lockout_user',
            'pin': plain_pin
        })
        self.assertEqual(res6.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Account locked", res6.data['detail'])

    # --------------------------------------------------------------------------
    # 5. test_face_login_rejects_wrong_descriptor
    # --------------------------------------------------------------------------
    def test_face_login_rejects_wrong_descriptor(self):
        # Enrolled face is [0.1] * 128
        # Send opposite vector [0.9] * 128 (distance > 0.5)
        wrong_descriptor = [0.9] * 128

        res = self.client.post('/api/auth/login/face/', {
            'username': 'engineer_test',
            'face_descriptor': wrong_descriptor
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Face scan did not match", res.data['detail'])

        # Audit log must record failure
        audit = LoginAudit.objects.filter(attempted_username='engineer_test', method='FACE').first()
        self.assertIsNotNone(audit)
        self.assertFalse(audit.success)

    # --------------------------------------------------------------------------
    # 6. test_supervisor_cannot_ask_or_upload
    # --------------------------------------------------------------------------
    def test_supervisor_cannot_ask_or_upload(self):
        self.client.force_authenticate(user=self.supervisor_user)

        # Cannot ask
        ask_res = self.client.post('/api/ask/', {
            'machine_id': 'M-HP200',
            'question': 'How to inspect HP-200?'
        })
        self.assertEqual(ask_res.status_code, status.HTTP_403_FORBIDDEN)

        # Cannot upload
        upload_res = self.client.post('/api/documents/', {
            'machine': self.hp200.id,
            'document_id': 'SUP-DOC',
            'title': 'Supervisor Manual',
            'revision': '1.0'
        })
        self.assertEqual(upload_res.status_code, status.HTTP_403_FORBIDDEN)

    # --------------------------------------------------------------------------
    # 7. test_safety_lock_drops_injected_foreign_passage
    # --------------------------------------------------------------------------
    def test_safety_lock_drops_injected_foreign_passage(self):
        doc_hp = Document.objects.create(document_id='HP-LEGIT', machine=self.hp200, revision='1.0')
        doc_ac = Document.objects.create(document_id='AC-FOREIGN', machine=self.ac90, revision='1.0')

        legit_passage = Passage(
            document_ref=doc_hp,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='HP-LEGIT',
            text='Legit passage'
        )
        injected_foreign_passage = Passage(
            document_ref=doc_ac,
            machine_ref=self.ac90,
            machine_id='M-AC90',
            document_id='AC-FOREIGN',
            text='Malicious foreign passage'
        )

        passages_pool = [legit_passage, injected_foreign_passage]
        verified = verify_safety_lock(passages_pool, 'M-HP200')

        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0].document_id, 'HP-LEGIT')

    # --------------------------------------------------------------------------
    # 8. test_insufficient_evidence_does_not_call_llm
    # --------------------------------------------------------------------------
    def test_insufficient_evidence_does_not_call_llm(self):
        # Empty DB for M-HP200: no passages clear threshold
        with patch('assistant.services.rag_service.get_llm_client') as mock_get_llm:
            result = ask_question(self.hp200, "Unanswerable query on empty machine")
            mock_get_llm.assert_not_called()
            self.assertEqual(result['status'], QuestionStatus.INSUFFICIENT_EVIDENCE)
            self.assertEqual(result['evidence_level'], EvidenceLevel.NONE)
            self.assertIn("The available manuals for this machine do not contain enough information", result['answer'])

    # --------------------------------------------------------------------------
    # 9. test_invalid_citation_ids_are_removed
    # --------------------------------------------------------------------------
    def test_invalid_citation_ids_are_removed(self):
        doc = Document.objects.create(document_id='HP-OPS-01', machine=self.hp200, revision='1.0')
        txt = 'Inspect oil level between MIN and MAX marks on HP-200.'
        Passage.objects.create(
            document_ref=doc,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='HP-OPS-01',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text=txt,
            embedding_json=self.embed_client.embed_text(txt)
        )

        fake_llm_response = {
            "status": "ANSWERED",
            "answer": "Check oil level [S1]. Also replace bearing [S99].",
            "used_source_ids": ["S1", "S99"],
            "action_card": None
        }

        with patch('assistant.services.rag_service.get_llm_client') as mock_get_llm:
            mock_llm_instance = MagicMock()
            mock_llm_instance.generate_rag_answer.return_value = fake_llm_response
            mock_get_llm.return_value = mock_llm_instance

            res = ask_question(self.hp200, "How to check oil level?")
            self.assertEqual(res['status'], QuestionStatus.ANSWERED)
            self.assertNotIn("[S99]", res['answer'])
            self.assertIn("[S1]", res['answer'])
            source_ids = [s['source_id'] for s in res['sources']]
            self.assertIn("S1", source_ids)
            self.assertNotIn("S99", source_ids)

    # --------------------------------------------------------------------------
    # 10. test_multi_document_answer_cites_both_documents
    # --------------------------------------------------------------------------
    def test_multi_document_answer_cites_both_documents(self):
        doc1 = Document.objects.create(document_id='HP-OPS-TEST', machine=self.hp200, revision='1.0')
        doc2 = Document.objects.create(document_id='HP-MNT-TEST', machine=self.hp200, revision='1.0')

        txt1 = 'Pre-cycle operator confirms the guard-closed indicator on HP-200.'
        txt2 = 'Every 50 operating hours, check return filter restriction indicator on HP-200.'

        Passage.objects.create(
            document_ref=doc1,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='HP-OPS-TEST',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text=txt1,
            embedding_json=self.embed_client.embed_text(txt1)
        )
        Passage.objects.create(
            document_ref=doc2,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='HP-MNT-TEST',
            revision='1.0',
            page_number=2,
            chunk_index=0,
            text=txt2,
            embedding_json=self.embed_client.embed_text(txt2)
        )

        fake_llm_response = {
            "status": "ANSWERED",
            "answer": "Confirm guard is closed [S1]. Check return filter indicator every 50 hours [S2].",
            "used_source_ids": ["S1", "S2"],
            "action_card": None
        }

        with patch('assistant.services.rag_service.get_llm_client') as mock_get_llm:
            mock_llm_instance = MagicMock()
            mock_llm_instance.generate_rag_answer.return_value = fake_llm_response
            mock_get_llm.return_value = mock_llm_instance

            res = ask_question(self.hp200, "Pre-cycle checks and 50 operating hours return filter indicator for HP-200")
            self.assertEqual(res['status'], QuestionStatus.ANSWERED)
            self.assertTrue(res['multi_source'])
            cited_docs = {s['document_id'] for s in res['sources']}
            self.assertIn('HP-OPS-TEST', cited_docs)
            self.assertIn('HP-MNT-TEST', cited_docs)

    # --------------------------------------------------------------------------
    # 11. test_engineer_sees_only_own_history
    # --------------------------------------------------------------------------
    def test_engineer_sees_only_own_history(self):
        other_eng = User.objects.create_user(username='other_eng', password='pw', role=Role.ENGINEER)

        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.hp200,
            question="My private question",
            answer="Answer",
            status=QuestionStatus.ANSWERED
        )
        QuestionLog.objects.create(
            user=other_eng,
            machine=self.hp200,
            question="Other engineer's question",
            answer="Answer",
            status=QuestionStatus.ANSWERED
        )

        self.client.force_authenticate(user=self.engineer_user)
        res = self.client.get('/api/history/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        results = res.data.get('results', res.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['question'], "My private question")

    # --------------------------------------------------------------------------
    # 12. test_supervisor_filters_and_unanswered_filter
    # --------------------------------------------------------------------------
    def test_supervisor_filters_and_unanswered_filter(self):
        self.client.force_authenticate(user=self.supervisor_user)

        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.hp200,
            question="Answered HP query",
            answer="Answer",
            status=QuestionStatus.ANSWERED
        )
        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.ac90,
            question="Unanswered AC query",
            answer=INSUFFICIENT_EVIDENCE_TEXT,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE
        )

        # Unanswered filter
        res_unans = self.client.get('/api/logs/?unanswered=1')
        results = res_unans.data.get('results', res_unans.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['question'], "Unanswered AC query")

        # Machine filter
        res_mach = self.client.get('/api/logs/?machine=M-HP200')
        mach_results = res_mach.data.get('results', res_mach.data)
        self.assertEqual(len(mach_results), 1)
        self.assertEqual(mach_results[0]['machine_id'], "M-HP200")

    # --------------------------------------------------------------------------
    # 13. test_radar_counts_match_logs
    # --------------------------------------------------------------------------
    def test_radar_counts_match_logs(self):
        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.hp200,
            question="Gap query 1",
            answer=INSUFFICIENT_EVIDENCE_TEXT,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE
        )
        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.hp200,
            question="Gap query 1",  # Repeated
            answer=INSUFFICIENT_EVIDENCE_TEXT,
            status=QuestionStatus.INSUFFICIENT_EVIDENCE
        )
        QuestionLog.objects.create(
            user=self.engineer_user,
            machine=self.hp200,
            question="Answered query",
            answer="Valid response",
            status=QuestionStatus.ANSWERED
        )

        metrics = compute_radar_metrics()
        self.assertEqual(metrics['totals']['total_questions'], 3)
        self.assertEqual(metrics['totals']['answered'], 1)
        self.assertEqual(metrics['totals']['unanswered'], 2)
        self.assertAlmostEqual(metrics['totals']['answer_rate'], 33.3, places=1)

        # Check repeated gap count
        gap = next((g for g in metrics['top_unanswered'] if 'gap query 1' in g['raw_question'].lower()), None)
        self.assertIsNotNone(gap)
        self.assertEqual(gap['count'], 2)

    # --------------------------------------------------------------------------
    # 14. test_duplicate_face_rejected_on_signup
    # --------------------------------------------------------------------------
    def test_duplicate_face_rejected_on_signup(self):
        # engineer_test already has face_descriptor [0.1] * 128
        res = self.client.post('/api/auth/signup/', {
            'username': 'imposter_user',
            'password': 'password123',
            'role': 'ENGINEER',
            'face_descriptor': [0.1001] * 128  # Almost identical
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already enrolled", str(res.data['detail']))

    # --------------------------------------------------------------------------
    # 15. test_signup_requires_face_descriptor
    # --------------------------------------------------------------------------
    def test_signup_requires_face_descriptor(self):
        res = self.client.post('/api/auth/signup/', {
            'username': 'noface_user',
            'password': 'password123',
            'role': 'ENGINEER'
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    # --------------------------------------------------------------------------
    # 16. test_action_card_lines_without_valid_sources_are_dropped
    # --------------------------------------------------------------------------
    def test_action_card_lines_without_valid_sources_are_dropped(self):
        valid_source_ids = {"S1"}
        cited_text = "Check the hydraulic reservoir sight-glass before each shift and confirm the level is between MIN and MAX marks."

        raw_card = {
            "task": "Inspection",
            "steps": [
                {"text": "Check hydraulic reservoir sight-glass level.", "source_ids": ["S1"]},
                {"text": "Invented step with no sources.", "source_ids": []},
                {"text": "Invented step with invalid source.", "source_ids": ["S999"]}
            ],
            "warnings": [
                {"text": "Do not operate below MIN mark.", "source_ids": ["S1"]}
            ],
            "limits": []
        }

        cleaned = verify_action_card(raw_card, valid_source_ids, cited_text)
        self.assertIsNotNone(cleaned)
        self.assertEqual(len(cleaned['steps']), 1)
        self.assertEqual(cleaned['steps'][0]['source_ids'], ["S1"])

    # --------------------------------------------------------------------------
    # 17. test_admin_regenerate_pin_invalidates_old_pin
    # --------------------------------------------------------------------------
    def test_admin_regenerate_pin_invalidates_old_pin(self):
        self.client.force_authenticate(user=self.admin_user)
        old_pin, _, old_hash, _ = generate_unique_pin_for_role('ENGINEER')
        test_user = User.objects.create_user(username='pin_regen_test', role=Role.ENGINEER, pin_hash=old_hash)

        res = self.client.post(f'/api/admin/users/{test_user.id}/regenerate-pin/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        new_pin = res.data['plain_pin']

        test_user.refresh_from_db()
        # Old PIN fails
        self.assertFalse(verify_user_pin(test_user, old_pin))
        # New PIN succeeds
        self.assertTrue(verify_user_pin(test_user, new_pin))

    # --------------------------------------------------------------------------
    # 18. test_llm_failure_falls_back_to_extractive_not_500
    # --------------------------------------------------------------------------
    def test_llm_failure_falls_back_to_extractive_not_500(self):
        doc = Document.objects.create(document_id='DOC-HP', machine=self.hp200, revision='1.0')
        txt = 'Before each shift, verify hydraulic oil level.'
        Passage.objects.create(
            document_ref=doc,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='DOC-HP',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text=txt,
            embedding_json=self.embed_client.embed_text(txt)
        )

        with patch('assistant.services.rag_service.get_llm_client') as mock_get_llm:
            broken_llm = MagicMock()
            broken_llm.generate_rag_answer.side_effect = TimeoutError("OpenAI gateway timed out")
            mock_get_llm.return_value = broken_llm

            # Must NOT raise exception or return 500
            res = ask_question(self.hp200, "What to verify before shift?")
            self.assertEqual(res['status'], QuestionStatus.ANSWERED)
            self.assertTrue(res['degraded_mode'])
            self.assertTrue(len(res['sources']) > 0)

    # --------------------------------------------------------------------------
    # 19. test_pdf_ingestion_keeps_one_based_page_numbers
    # --------------------------------------------------------------------------
    def test_pdf_ingestion_keeps_one_based_page_numbers(self):
        # Dynamically generate a 3-page test PDF in memory using PyMuPDF
        doc = fitz.open()
        for i in range(3):
            page = doc.new_page()
            page.insert_text((50, 50), f"Test manual content for page {i+1}")
        pdf_bytes = doc.tobytes()
        doc.close()

        chunks, total_pages, warnings = extract_pdf_content(pdf_bytes)
        self.assertEqual(total_pages, 3)
        self.assertEqual(len(chunks), 3)

        pages = [c['page_number'] for c in chunks]
        self.assertEqual(pages, [1, 2, 3])

    # --------------------------------------------------------------------------
    # 20. test_admin_can_delete_document_and_engineer_forbidden
    # --------------------------------------------------------------------------
    def test_admin_can_delete_document_and_engineer_forbidden(self):
        doc = Document.objects.create(
            document_id='DOC-TO-DELETE',
            machine=self.hp200,
            title='Delete Me',
            revision='1.0'
        )
        Passage.objects.create(
            document_ref=doc,
            machine_ref=self.hp200,
            machine_id='M-HP200',
            document_id='DOC-TO-DELETE',
            revision='1.0',
            page_number=1,
            chunk_index=0,
            text='Passage for delete test',
            embedding_json=[0.1] * 384
        )

        # 1. Engineer attempt should be 403 Forbidden
        self.client.force_authenticate(user=self.engineer_user)
        res_eng = self.client.delete('/api/documents/DOC-TO-DELETE/')
        self.assertEqual(res_eng.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Document.objects.filter(document_id='DOC-TO-DELETE').exists())
        self.assertTrue(Passage.objects.filter(document_id='DOC-TO-DELETE').exists())

        # 2. Supervisor attempt should also be 403 Forbidden
        self.client.force_authenticate(user=self.supervisor_user)
        res_sup = self.client.delete('/api/documents/DOC-TO-DELETE/')
        self.assertEqual(res_sup.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Admin attempt should succeed with 200 OK
        self.client.force_authenticate(user=self.admin_user)
        res_adm = self.client.delete('/api/documents/DOC-TO-DELETE/')
        self.assertEqual(res_adm.status_code, status.HTTP_200_OK)
        self.assertFalse(Document.objects.filter(document_id='DOC-TO-DELETE').exists())
        self.assertFalse(Passage.objects.filter(document_id='DOC-TO-DELETE').exists())

    # --------------------------------------------------------------------------
    # 21. test_admin_can_delete_machine_and_non_admin_forbidden
    # --------------------------------------------------------------------------
    def test_admin_can_delete_machine_and_non_admin_forbidden(self):
        temp_mach = Machine.objects.create(
            machine_id='M-TEMP99',
            name='Temp Machine',
            description='To be deleted'
        )
        doc = Document.objects.create(
            document_id='DOC-TEMP99',
            machine=temp_mach,
            title='Temp Manual',
            revision='1.0'
        )

        # 1. Engineer attempt should be 403 Forbidden
        self.client.force_authenticate(user=self.engineer_user)
        res_eng = self.client.delete('/api/machines/M-TEMP99/')
        self.assertEqual(res_eng.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Machine.objects.filter(machine_id='M-TEMP99').exists())

        # 2. Supervisor attempt should be 403 Forbidden
        self.client.force_authenticate(user=self.supervisor_user)
        res_sup = self.client.delete('/api/machines/M-TEMP99/')
        self.assertEqual(res_sup.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Admin attempt should succeed with 200 OK and cascade delete docs
        self.client.force_authenticate(user=self.admin_user)
        res_adm = self.client.delete('/api/machines/M-TEMP99/')
        self.assertEqual(res_adm.status_code, status.HTTP_200_OK)
        self.assertFalse(Machine.objects.filter(machine_id='M-TEMP99').exists())
        self.assertFalse(Document.objects.filter(document_id='DOC-TEMP99').exists())

    # --------------------------------------------------------------------------
    # 22. test_exact_manual_statement_for_unsupported_topics_no_hallucination
    # --------------------------------------------------------------------------
    def test_exact_manual_statement_for_unsupported_topics_no_hallucination(self):
        doc = Document.objects.create(
            document_id='AC-OM-01',
            machine=self.ac90,
            title='Air Compressor Manual',
            revision='1.0'
        )
        p_text = (
            "here. The supervisor records any return-to-service decision.\n"
            "Information not provided\n"
            "This manual does not supply maintenance costs, spare-part prices, supplier contacts, "
            "electrical diagrams, tightening torques, motor rewinding steps, compressor-element "
            "replacement steps, expected remaining life, or a guaranteed repair time. Do not invent these details."
        )
        Passage.objects.create(
            document_ref=doc,
            machine_ref=self.ac90,
            machine_id='M-AC90',
            document_id='AC-OM-01',
            revision='1.0',
            page_number=3,
            chunk_index=0,
            text=p_text,
            embedding_json=self.embed_client.embed_text(p_text)
        )

        res = ask_question(self.ac90, "ac90 rewinding")
        self.assertEqual(res['status'], QuestionStatus.ANSWERED)
        self.assertIn("📋 Manual Statement:", res['answer'])
        self.assertIn("motor rewinding steps", res['answer'])
        self.assertIn("Page 3", res['answer'])
        self.assertNotIn("Procedure Steps:", res['answer'])

    # --------------------------------------------------------------------------
    # 23. test_unmentioned_topic_returns_insufficient_evidence
    # --------------------------------------------------------------------------
    def test_unmentioned_topic_returns_insufficient_evidence(self):
        doc = Document.objects.create(
            document_id='AC-OM-01',
            machine=self.ac90,
            title='Air Compressor Manual',
            revision='1.0'
        )
        p_text = "Every 600 operating hours replace the AF-10 air intake filter."
        Passage.objects.create(
            document_ref=doc,
            machine_ref=self.ac90,
            machine_id='M-AC90',
            document_id='AC-OM-01',
            revision='1.0',
            page_number=3,
            chunk_index=0,
            text=p_text,
            embedding_json=self.embed_client.embed_text(p_text)
        )

        res = ask_question(self.ac90, "ac90 spray painting")
        self.assertEqual(res['status'], QuestionStatus.INSUFFICIENT_EVIDENCE)
        self.assertIn(INSUFFICIENT_EVIDENCE_TEXT, res['answer'])
