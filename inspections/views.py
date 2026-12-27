import io
import re
import csv
import json
import uuid
import base64
from pathlib import Path
from PIL import Image

from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.db.models import Count, Q, Avg
from django.conf import settings
from django.core.files.base import ContentFile

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions

from accounts.permissions import IsAdmin, IsSupervisor, IsEngineer, role_required
from inspections.models import Product, Inspection, InspectionBatch, InspectionReview, AuditLog, QualityIncident
from inspections.serializers import (
    ProductSerializer, InspectionSerializer, InspectionBatchSerializer,
    InspectionReviewSerializer, AuditLogSerializer, QualityIncidentSerializer
)
from inspections.services import sop_rag_service
from inspections.services.image_validation import validate_image_stream, ImageValidationException
from inspections.services.component_detector import detect_component_presence
from inspections.services.defect_localizer import localize_defects
from inspections.services.model_service import get_model_inference
from inspections.services.evaluation_service import run_ground_truth_evaluation, verify_model_checksums

def log_audit(user, action, details=None, request=None):
    ip = ''
    if request:
        ip = request.META.get('REMOTE_ADDR', '')
    AuditLog.objects.create(
        user=user if getattr(user, 'is_authenticated', False) else None,
        action=action,
        details=details or {},
        ip_address=ip
    )

# ==============================================================================
# REST API ENDPOINTS (/api/v1/...)
# ==============================================================================

class ProductListCreateAPIView(APIView):
    """
    GET  /api/v1/products - List all products
    POST /api/v1/products - Admin only product creation
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        products = Product.objects.all()
        serializer = ProductSerializer(products, many=True)
        return Response(serializer.data)

    def post(self, request):
        if request.user.role != 'ADMIN':
            return Response(
                {"detail": "Only Administrators are authorized to register products."},
                status=status.HTTP_403_FORBIDDEN
            )
        p_id = request.data.get('productId') or request.data.get('product_id')
        name = request.data.get('name') or request.data.get('product_name')
        desc = request.data.get('description', '')

        if not p_id or not name:
            return Response({"detail": "productId and name are required."}, status=status.HTTP_400_BAD_REQUEST)

        product, created = Product.objects.get_or_create(
            product_id=p_id,
            defaults={'name': name, 'description': desc}
        )
        if not created:
            product.name = name
            product.description = desc
            product.save()

        log_audit(request.user, 'PRODUCT_REGISTERED', {'product_id': p_id, 'name': name}, request)
        return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class InspectionCreateAPIView(APIView):
    """
    POST /api/v1/inspections
    Inspects an uploaded file OR a preset sample:
    - Sample #001 (Defective Plate)
    - Sample #002 (Normal Plate)
    - Corrupted Image
    - Not An Image
    - Too Small (32x32px)
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        preset = request.data.get('preset')
        p_id = request.data.get('productId') or 'P-PLATE01'
        product = Product.objects.filter(product_id=p_id).first()
        if not product:
            product = Product.objects.create(product_id=p_id, name="Demonstration metal plate")

        file_bytes = None
        filename = "specimen.png"

        # Check for preset test cases
        if preset:
            base_dir = settings.BASE_DIR
            preset_map = {
                'sample_001': base_dir / 'Samples/images/inspection_001.png',
                'sample_002': base_dir / 'Samples/images/inspection_002.jpg',
                'corrupt': base_dir / 'Validation/corrupt_image.png',
                'not_an_image': base_dir / 'Validation/not_an_image.jpg',
                'too_small': base_dir / 'Validation/too_small.png'
            }
            target_path = preset_map.get(preset)
            if not target_path or not target_path.exists():
                return Response({"detail": f"Preset '{preset}' not found."}, status=status.HTTP_400_BAD_REQUEST)
            filename = target_path.name
            with open(target_path, 'rb') as f:
                file_bytes = f.read()
        elif 'file' in request.FILES:
            uploaded = request.FILES['file']
            filename = uploaded.name
            file_bytes = uploaded.read()
        else:
            return Response({"detail": "No file or preset provided."}, status=status.HTTP_400_BAD_REQUEST)

        # 1. Image Validation (Magic bytes, dimensions, size, SHA-256)
        try:
            val_result = validate_image_stream(file_bytes, filename=filename)
        except ImageValidationException as e:
            log_audit(request.user, 'SECURITY_REJECTION', {'filename': filename, 'reason': e.message, 'code': e.code}, request)
            return Response({
                "valid": False,
                "error": e.message,
                "code": e.code,
                "filename": filename
            }, status=status.HTTP_400_BAD_REQUEST)

        # Open valid PIL image
        pil_img = Image.open(io.BytesIO(file_bytes))

        # 2. Component Presence Verification [16:112, 16:112]
        presence = detect_component_presence(pil_img)
        if not presence['present']:
            return Response({
                "valid": True,
                "componentPresent": False,
                "message": presence['message'],
                "presenceDetails": presence
            }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        # 3. Model Inference (BIT-PLATE-CV-1.0)
        prediction = get_model_inference(pil_img)
        is_defective = (prediction['predicted_class'] == 'Defective')

        # 4. Defect Localization & Bounding Boxes
        localization = localize_defects(pil_img, is_defective=is_defective, defect_prob=prediction['defect_probability'])

        # 5. Persist Inspection Record
        insp_id = f"INSP-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
        inspection = Inspection.objects.create(
            inspection_id=insp_id,
            product=product,
            inspector=request.user,
            original_filename=filename,
            image_hash=val_result['sha256'],
            width=val_result['width'],
            height=val_result['height'],
            status='COMPLETED',
            predicted_class=prediction['predicted_class'],
            confidence=prediction['confidence'],
            defect_probability=prediction['defect_probability'],
            model_version=prediction['model_version'],
            decision_threshold=prediction['decision_threshold'],
            features=prediction['features'],
            localization=localization,
            annotated_image=localization['annotated_image_data_uri']
        )
        # Save image file
        inspection.image_file.save(filename, ContentFile(file_bytes), save=True)

        log_audit(request.user, 'INSPECTION_CREATED', {
            'inspection_id': insp_id,
            'predicted_class': prediction['predicted_class'],
            'confidence': prediction['confidence'],
            'defects_found': localization['total_defects']
        }, request)

        return Response({
            "inspection": InspectionSerializer(inspection).data,
            "validation": val_result,
            "prediction": prediction,
            "localization": localization
        }, status=status.HTTP_201_CREATED)


class LiveFrameInspectionAPIView(APIView):
    """
    POST /api/v1/inspections/live-frame
    Ingests live camera / simulated conveyor frame as base64 data URI:
    - Analyzes optical reticle [16:112, 16:112]
    - Returns component detection alert if plate is missing
    - Otherwise runs inference + localization and saves inspection
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        frame_data = request.data.get('frame', '')
        p_id = request.data.get('productId') or 'P-PLATE01'
        product = Product.objects.filter(product_id=p_id).first()
        if not product:
            product = Product.objects.create(product_id=p_id, name="Demonstration metal plate")

        if not frame_data:
            return Response({"detail": "Frame base64 payload is required."}, status=status.HTTP_400_BAD_REQUEST)

        # Strip header if present
        if ',' in frame_data:
            frame_data = frame_data.split(',', 1)[1]

        try:
            img_bytes = base64.b64decode(frame_data)
        except Exception as e:
            return Response({"detail": f"Invalid base64 payload: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            pil_img = Image.open(io.BytesIO(img_bytes))
        except Exception as e:
            return Response({"detail": "Failed to decode camera frame image."}, status=status.HTTP_400_BAD_REQUEST)

        # Check component presence
        presence = detect_component_presence(pil_img)
        if not presence['present']:
            return Response({
                "componentPresent": False,
                "message": presence['message'],
                "presence": presence
            }, status=status.HTTP_200_OK)

        # Run AI classification & defect localization
        prediction = get_model_inference(pil_img)
        is_defective = (prediction['predicted_class'] == 'Defective')
        localization = localize_defects(pil_img, is_defective=is_defective, defect_prob=prediction['defect_probability'])

        # Save inspection
        insp_id = f"LIVE-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
        inspection = Inspection.objects.create(
            inspection_id=insp_id,
            product=product,
            inspector=request.user,
            original_filename="live_reticle_capture.png",
            image_hash=uuid.uuid4().hex,
            width=pil_img.width,
            height=pil_img.height,
            status='COMPLETED',
            predicted_class=prediction['predicted_class'],
            confidence=prediction['confidence'],
            defect_probability=prediction['defect_probability'],
            model_version=prediction['model_version'],
            decision_threshold=prediction['decision_threshold'],
            features=prediction['features'],
            localization=localization,
            annotated_image=localization['annotated_image_data_uri']
        )
        inspection.image_file.save("live_frame.png", ContentFile(img_bytes), save=True)

        return Response({
            "componentPresent": True,
            "message": "Component P-PLATE01 verified and classified.",
            "inspection": InspectionSerializer(inspection).data,
            "prediction": prediction,
            "localization": localization
        }, status=status.HTTP_200_OK)


class InspectionListAPIView(APIView):
    """
    GET /api/v1/inspections
    Filters: predictedClass, status, reviewStatus, personal, search, productId
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = Inspection.objects.select_related('product', 'inspector', 'review').all()

        # Engineer personal filter
        if request.user.role == 'ENGINEER' or request.query_params.get('personal') == 'true':
            qs = qs.filter(inspector=request.user)

        # Filter by class
        p_class = request.query_params.get('predictedClass')
        if p_class:
            qs = qs.filter(predicted_class=p_class)

        # Filter by status
        s_val = request.query_params.get('status')
        if s_val:
            qs = qs.filter(status=s_val)

        # Filter by review status
        r_status = request.query_params.get('reviewStatus')
        if r_status:
            if r_status == 'UNREVIEWED':
                qs = qs.filter(review__isnull=True)
            elif r_status in ['CONFIRMED', 'CORRECTED']:
                qs = qs.filter(review__decision=r_status)

        # Search by filename or ID
        search = request.query_params.get('search')
        if search:
            qs = qs.filter(Q(inspection_id__icontains=search) | Q(original_filename__icontains=search))

        serializer = InspectionSerializer(qs[:100], many=True)
        return Response(serializer.data)


class InspectionDetailAPIView(APIView):
    """
    GET /api/v1/inspections/:id
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        insp = get_object_or_404(Inspection.objects.select_related('product', 'inspector', 'review'), Q(id=pk) | Q(inspection_id=pk))
        return Response(InspectionSerializer(insp).data)


class BatchCreateListAPIView(APIView):
    """
    POST /api/v1/batches - Upload up to 20 images
    GET  /api/v1/batches - List all batches
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        batches = InspectionBatch.objects.select_related('submitted_by', 'product').all()
        return Response(InspectionBatchSerializer(batches, many=True).data)

    def post(self, request):
        files = request.FILES.getlist('files')
        if not files:
            return Response({"detail": "No files provided. Submit 1 to 20 images in 'files'."}, status=status.HTTP_400_BAD_REQUEST)
        if len(files) > 20:
            return Response({"detail": "Exceeded maximum of 20 images per batch run."}, status=status.HTTP_400_BAD_REQUEST)

        p_id = request.data.get('productId') or 'P-PLATE01'
        product = Product.objects.filter(product_id=p_id).first()
        if not product:
            product = Product.objects.create(product_id=p_id, name="Demonstration metal plate")

        batch = InspectionBatch.objects.create(
            submitted_by=request.user,
            product=product,
            total_files=len(files),
            status='PROCESSING'
        )

        completed_items = []
        completed_count = 0
        rejected_count = 0

        for f in files:
            content = f.read()
            filename = f.name
            
            try:
                # Validation
                val = validate_image_stream(content, filename=filename)
                pil_img = Image.open(io.BytesIO(content))
                
                # Check component
                presence = detect_component_presence(pil_img)
                if not presence['present']:
                    # Reject with diagnosis
                    insp = Inspection.objects.create(
                        inspection_id=f"INSP-{uuid.uuid4().hex[:10].upper()}",
                        product=product,
                        inspector=request.user,
                        batch=batch,
                        original_filename=filename,
                        image_hash=val['sha256'],
                        width=val['width'],
                        height=val['height'],
                        status='REJECTED',
                        rejection_reason=presence['message']
                    )
                    rejected_count += 1
                    continue

                # Run inference
                pred = get_model_inference(pil_img)
                is_defective = (pred['predicted_class'] == 'Defective')
                loc = localize_defects(pil_img, is_defective=is_defective, defect_prob=pred['defect_probability'])

                insp = Inspection.objects.create(
                    inspection_id=f"INSP-{uuid.uuid4().hex[:10].upper()}",
                    product=product,
                    inspector=request.user,
                    batch=batch,
                    original_filename=filename,
                    image_hash=val['sha256'],
                    width=val['width'],
                    height=val['height'],
                    status='COMPLETED',
                    predicted_class=pred['predicted_class'],
                    confidence=pred['confidence'],
                    defect_probability=pred['defect_probability'],
                    model_version=pred['model_version'],
                    decision_threshold=pred['decision_threshold'],
                    features=pred['features'],
                    localization=loc,
                    annotated_image=loc['annotated_image_data_uri']
                )
                insp.image_file.save(filename, ContentFile(content), save=True)
                completed_items.append(insp)
                completed_count += 1

            except ImageValidationException as e:
                insp = Inspection.objects.create(
                    inspection_id=f"INSP-{uuid.uuid4().hex[:10].upper()}",
                    product=product,
                    inspector=request.user,
                    batch=batch,
                    original_filename=filename,
                    image_hash=uuid.uuid4().hex,
                    width=0,
                    height=0,
                    status='REJECTED',
                    rejection_reason=e.message
                )
                rejected_count += 1
            except Exception as ex:
                rejected_count += 1

        batch.completed_files = completed_count
        batch.rejected_files = rejected_count
        batch.status = 'COMPLETED' if rejected_count == 0 else 'COMPLETED_WITH_ERRORS'
        batch.save()

        log_audit(request.user, 'BATCH_INSPECTION_COMPLETED', {
            'batch_id': str(batch.id),
            'total': len(files),
            'completed': completed_count,
            'rejected': rejected_count
        }, request)

        return Response({
            "batch": InspectionBatchSerializer(batch).data,
            "items": InspectionSerializer(completed_items, many=True).data
        }, status=status.HTTP_201_CREATED)


class BatchStatusAPIView(APIView):
    """
    GET /api/v1/batches/:id/status
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        batch = get_object_or_404(InspectionBatch, id=pk)
        items = batch.items.all()
        return Response({
            "batchId": str(batch.id),
            "status": batch.status,
            "totalFiles": batch.total_files,
            "completedFiles": batch.completed_files,
            "rejectedFiles": batch.rejected_files,
            "failedFiles": batch.failed_files,
            "items": InspectionSerializer(items, many=True).data
        })


class InspectionReviewCreateAPIView(APIView):
    """
    POST /api/v1/inspections/:id/review
    Supervisor or Admin only. Engineer returns HTTP 403 Forbidden.
    Preserves original AI prediction immutable.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if request.user.role not in ['SUPERVISOR', 'ADMIN']:
            return Response(
                {"detail": "Forbidden: Only Supervisors and Administrators are authorized to review inspections."},
                status=status.HTTP_403_FORBIDDEN
            )

        insp = get_object_or_404(Inspection, Q(id=pk) | Q(inspection_id=pk))

        decision = request.data.get('decision', 'CONFIRMED')
        reviewed_class = request.data.get('reviewedClass') or insp.predicted_class
        comments = request.data.get('comments', '')

        if decision not in ['CONFIRMED', 'CORRECTED']:
            return Response({"detail": "Decision must be 'CONFIRMED' or 'CORRECTED'."}, status=status.HTTP_400_BAD_REQUEST)

        # Default adminApproval to PENDING if decision is CORRECTED
        admin_app = 'PENDING' if decision == 'CORRECTED' else 'APPROVED'

        # Update or create review
        review, created = InspectionReview.objects.update_or_create(
            inspection=insp,
            defaults={
                'reviewer': request.user,
                'decision': decision,
                'reviewed_class': reviewed_class,
                'comments': comments,
                'admin_approval': admin_app
            }
        )

        action_name = 'SUPERVISOR_CORRECTION' if decision == 'CORRECTED' else 'SUPERVISOR_CONFIRMATION'
        log_audit(request.user, action_name, {
            'inspection_id': insp.inspection_id,
            'ai_prediction': insp.predicted_class,
            'reviewed_class': reviewed_class,
            'decision': decision,
            'comments': comments
        }, request)

        return Response(InspectionReviewSerializer(review).data, status=status.HTTP_200_OK)


class OverridesLedgerAPIView(APIView):
    """
    GET /api/v1/overrides
    Accessible by Engineer, Supervisor, and Administrator.
    Query: adminApproval ("ALL" | "PENDING" | "APPROVED" | "REJECTED")
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        app_filter = request.query_params.get('adminApproval', 'ALL').upper()
        
        # Only reviews where supervisor corrected the AI decision
        qs = InspectionReview.objects.filter(decision='CORRECTED').select_related('inspection', 'reviewer', 'admin_approver', 'inspection__inspector')

        if app_filter in ['PENDING', 'APPROVED', 'REJECTED']:
            qs = qs.filter(admin_approval=app_filter)

        results = []
        for rev in qs:
            results.append({
                "id": str(rev.id),
                "inspectionId": rev.inspection.inspection_id,
                "originalFilename": rev.inspection.original_filename,
                "inspector": rev.inspection.inspector.username,
                "aiPrediction": rev.inspection.predicted_class,
                "aiConfidence": rev.inspection.confidence,
                "aiDefectProbability": rev.inspection.defect_probability,
                "supervisor": rev.reviewer.username,
                "supervisorDecision": rev.decision,
                "reviewedClass": rev.reviewed_class,
                "supervisorComments": rev.comments,
                "adminApproval": rev.admin_approval,
                "adminApprover": rev.admin_approver.username if rev.admin_approver else None,
                "adminNotes": rev.admin_notes,
                "adminDecidedAt": rev.admin_decided_at,
                "createdAt": rev.created_at,
                "thumbnail": rev.inspection.annotated_image or (rev.inspection.image_file.url if rev.inspection.image_file else "")
            })

        return Response(results)


class AdminOverrideApprovalAPIView(APIView):
    """
    POST /api/v1/reviews/:id/admin-approval
    Admin only: Supervisor or Engineer returns HTTP 403 Forbidden.
    Body: { "approval": "APPROVED" | "REJECTED", "notes": string }
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        if request.user.role != 'ADMIN':
            return Response(
                {"detail": "Forbidden: Only Administrators have the authority to approve or reject supervisor overrides."},
                status=status.HTTP_403_FORBIDDEN
            )

        review = get_object_or_404(InspectionReview, id=pk)
        approval = request.data.get('approval')
        notes = request.data.get('notes', '')

        if approval not in ['APPROVED', 'REJECTED']:
            return Response({"detail": "approval must be 'APPROVED' or 'REJECTED'."}, status=status.HTTP_400_BAD_REQUEST)

        review.admin_approval = approval
        review.admin_approver = request.user
        review.admin_notes = notes
        review.admin_decided_at = timezone.now()
        review.save()

        action = 'ADMIN_OVERRIDE_APPROVED' if approval == 'APPROVED' else 'ADMIN_OVERRIDE_REJECTED'
        log_audit(request.user, action, {
            'review_id': str(review.id),
            'inspection_id': review.inspection.inspection_id,
            'supervisor': review.reviewer.username,
            'approval': approval,
            'notes': notes
        }, request)

        return Response({
            "success": True,
            "review": InspectionReviewSerializer(review).data,
            "inspection": InspectionSerializer(review.inspection).data
        })


class AnalyticsOverviewAPIView(APIView):
    """
    GET /api/v1/analytics/overview
    Returns total inspections, normal/defective counts, defect rate, overrides stats.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        total = Inspection.objects.count()
        completed = Inspection.objects.filter(status='COMPLETED').count()
        normal = Inspection.objects.filter(predicted_class='Normal').count()
        defective = Inspection.objects.filter(predicted_class='Defective').count()
        rejected = Inspection.objects.filter(status='REJECTED').count()
        
        defect_rate = round((defective / completed * 100), 1) if completed > 0 else 0.0

        # Overrides stats
        overrides_qs = InspectionReview.objects.filter(decision='CORRECTED')
        total_overrides = overrides_qs.count()
        pending_app = overrides_qs.filter(admin_approval='PENDING').count()
        approved_app = overrides_qs.filter(admin_approval='APPROVED').count()
        rejected_app = overrides_qs.filter(admin_approval='REJECTED').count()

        reviews_qs = InspectionReview.objects.all()
        confirmed = reviews_qs.filter(decision='CONFIRMED').count()
        agreement_rate = round((confirmed / reviews_qs.count() * 100), 1) if reviews_qs.count() > 0 else 100.0

        return Response({
            "totalInspections": total,
            "completedInspections": completed,
            "normalCount": normal,
            "defectiveCount": defective,
            "defectRate": defect_rate,
            "rejectedCount": rejected,
            "pendingReviews": Inspection.objects.filter(review__isnull=True).count(),
            "confirmedReviews": confirmed,
            "correctedReviews": total_overrides,
            "agreementRate": agreement_rate,
            "totalBatches": InspectionBatch.objects.count(),
            "totalOverrides": total_overrides,
            "pendingAdminApprovals": pending_app,
            "approvedOverrides": approved_app,
            "rejectedOverrides": rejected_app
        })


class AnalyticsTrendsAPIView(APIView):
    """
    GET /api/v1/analytics/trends
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        # Group by date
        data = []
        for i in range(6, -1, -1):
            day = timezone.now().date() - timezone.timedelta(days=i)
            day_insps = Inspection.objects.filter(created_at__date=day)
            norm = day_insps.filter(predicted_class='Normal').count()
            defect = day_insps.filter(predicted_class='Defective').count()
            data.append({
                "date": day.strftime('%b %d'),
                "normal": norm,
                "defective": defect,
                "total": norm + defect
            })
        return Response(data)


class EvaluationResultsAPIView(APIView):
    """
    GET  /api/v1/evaluation/results
    POST /api/v1/evaluation/run
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(run_ground_truth_evaluation())

    def post(self, request):
        return Response(run_ground_truth_evaluation())


class ModelIntegrityAPIView(APIView):
    """
    GET /api/v1/model/integrity
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(verify_model_checksums())


class AuditLogsAPIView(APIView):
    """
    GET /api/v1/audit-logs (Admin and Supervisor only)
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ['ADMIN', 'SUPERVISOR']:
            return Response({"detail": "Forbidden: Audit logs are reserved for Administrators and Supervisors."}, status=status.HTTP_403_FORBIDDEN)
        logs = AuditLog.objects.select_related('user').all()[:150]
        return Response(AuditLogSerializer(logs, many=True).data)

# ==============================================================================
# TEMPLATE VIEWS (WEB UI)
# ==============================================================================

@role_required(['ENGINEER', 'ADMIN', 'SUPERVISOR'])
def live_station_view(request):
    """Live Optical Inspection Station (Webcam & Simulated Conveyor Feed)."""
    return render(request, 'inspections/live_station.html', {
        'product': Product.objects.filter(product_id='P-PLATE01').first() or Product.objects.create(product_id='P-PLATE01')
    })

@role_required(['ENGINEER', 'ADMIN', 'SUPERVISOR'])
def specimen_inspect_view(request):
    """Single Specimen Inspection with 5 Preset Test Buttons & Defect Localization."""
    return render(request, 'inspections/specimen_inspect.html', {
        'product': Product.objects.filter(product_id='P-PLATE01').first() or Product.objects.create(product_id='P-PLATE01')
    })

@role_required(['ENGINEER', 'ADMIN', 'SUPERVISOR'])
def batch_station_view(request):
    """Batch Inspection Station (Upload up to 20 images)."""
    return render(request, 'inspections/batch_station.html')

@role_required(['ENGINEER', 'ADMIN', 'SUPERVISOR'])
def history_view(request):
    """Inspection History with Filters & CSV Export."""
    return render(request, 'inspections/history.html')

def export_history_csv_view(request):
    """CSV Export of inspection history."""
    if not request.user.is_authenticated:
        return redirect('accounts:login')
    
    qs = Inspection.objects.select_related('product', 'inspector', 'review').all()
    if request.user.role == 'ENGINEER':
        qs = qs.filter(inspector=request.user)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="inspection_history_export.csv"'
    writer = csv.writer(response)
    writer.writerow([
        'Inspection ID', 'Date Time', 'Product', 'Inspector', 'Original File',
        'Status', 'AI Prediction', 'Confidence', 'Defect Probability',
        'Supervisor Decision', 'Reviewed Class', 'Admin Approval Status'
    ])
    for i in qs:
        rev_dec = i.review.decision if hasattr(i, 'review') else 'Unreviewed'
        rev_cls = i.review.reviewed_class if hasattr(i, 'review') else '-'
        adm_app = i.review.admin_approval if hasattr(i, 'review') else '-'
        writer.writerow([
            i.inspection_id, i.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            i.product.product_id, i.inspector.username, i.original_filename,
            i.status, i.predicted_class or '-', f"{i.confidence * 100:.2f}%" if i.confidence else '-',
            f"{i.defect_probability * 100:.2f}%" if i.defect_probability else '-',
            rev_dec, rev_cls, adm_app
        ])
    return response

@role_required(['ENGINEER', 'ADMIN', 'SUPERVISOR'])
def overrides_ledger_view(request):
    """Supervisor Overrides Ledger with Admin Governance Controls."""
    return render(request, 'inspections/overrides_ledger.html')

@role_required(['SUPERVISOR', 'ADMIN'])
def review_center_view(request):
    """Supervisor Review Center to audit plant-wide inspections."""
    return render(request, 'inspections/review_center.html')

@role_required(['SUPERVISOR', 'ADMIN'])
def analytics_view(request):
    """Quality Analytics Dashboard with Yield Rates and Trends."""
    return render(request, 'inspections/analytics.html')

@role_required(['SUPERVISOR', 'ADMIN'])
def evaluation_view(request):
    """Model Evaluation Benchmark Dashboard (60 ground-truth samples)."""
    return render(request, 'inspections/evaluation.html')

@role_required(['ADMIN', 'SUPERVISOR'])
def audit_logs_view(request):
    """Immutable System Audit Logs."""
    return render(request, 'inspections/audit_logs.html')

@role_required(['ADMIN'])
def products_registry_view(request):
    """Admin Product Registry Management."""
    return render(request, 'inspections/products.html')


# ==============================================================================
# ROUND 3: QUALITY INCIDENT AND ACTION ASSISTANT APIS & VIEWS
# ==============================================================================

class IncidentCreateAPIView(APIView):
    """
    POST /api/incidents/create/:inspection_id
    Create a quality incident from an eligible completed inspection.
    Enforces:
    - Must be COMPLETED.
    - Immutable original prediction must be Defective.
    - Normal predictions or uncompleted inspections are rejected.
    - Idempotent: returns existing incident without creating duplicates.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        # Look up inspection by inspection_id or id (UUID)
        inspection = Inspection.objects.filter(Q(inspection_id=pk) | Q(id=pk)).first()
        if not inspection:
            return Response({'detail': f"Inspection '{pk}' not found."}, status=status.HTTP_404_NOT_FOUND)

        # 1. Eligibility Check: Completed status
        if inspection.status != 'COMPLETED':
            return Response({
                'detail': f"Inspection {inspection.inspection_id} is in status '{inspection.status}'. Only COMPLETED inspections are eligible for incident creation."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 2. Eligibility Check: Immutable original prediction must be Defective
        if inspection.predicted_class != 'Defective':
            return Response({
                'detail': f"Inspection {inspection.inspection_id} has prediction '{inspection.predicted_class}'. Inspections with 'Normal' predictions cannot create quality incidents."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 3. Duplicate Prevention: Check if incident already exists
        existing_incident = QualityIncident.objects.filter(inspection=inspection).first()
        if existing_incident:
            return Response({
                'success': True,
                'message': 'Incident already exists for this inspection.',
                'incident_id': existing_incident.incident_id,
                'incident': QualityIncidentSerializer(existing_incident).data
            }, status=status.HTTP_200_OK)

        # 4. Generate Grounded Incident via SOP RAG Service
        try:
            payload = sop_rag_service.generate_incident_payload(inspection, request.user)
            incident = QualityIncident.objects.create(
                inspection=inspection,
                product=payload['product'],
                created_by=request.user,
                original_prediction=payload['original_prediction'],
                inspection_details=payload['inspection_details'],
                summary=payload['summary'],
                suggested_actions=payload['suggested_actions'],
                sop_sources=payload['sop_sources'],
                evidence_status=payload['evidence_status'],
                evidence_reason=payload['evidence_reason'],
                review_status=payload['review_status'],
            )

            log_audit(request.user, 'INCIDENT_CREATED', {
                'incident_id': incident.incident_id,
                'inspection_id': inspection.inspection_id,
                'product_id': inspection.product.product_id,
                'evidence_status': incident.evidence_status
            }, request)

            return Response({
                'success': True,
                'message': 'Quality incident generated successfully.',
                'incident_id': incident.incident_id,
                'incident': QualityIncidentSerializer(incident).data
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Failed to generate quality incident: {e}", exc_info=True)
            return Response({
                'detail': f"Failed to generate quality incident: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class EngineerMyIncidentsAPIView(APIView):
    """
    GET /api/incidents/my
    Retrieve quality incidents belonging to the logged-in Engineer.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role in ['SUPERVISOR', 'ADMIN']:
            qs = QualityIncident.objects.select_related('inspection', 'product', 'created_by', 'reviewer').all()
        else:
            qs = QualityIncident.objects.filter(created_by=request.user).select_related('inspection', 'product', 'created_by', 'reviewer')

        serializer = QualityIncidentSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class SupervisorIncidentsListAPIView(APIView):
    """
    GET /api/incidents
    Retrieve all quality incidents for authorized Supervisors and Administrators.
    Strictly returns 403 Forbidden for Engineers.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if request.user.role not in ['SUPERVISOR', 'ADMIN']:
            return Response({
                'detail': 'Forbidden: Only supervisors and administrators can view plant-wide quality incidents.'
            }, status=status.HTTP_403_FORBIDDEN)

        qs = QualityIncident.objects.select_related('inspection', 'product', 'created_by', 'reviewer').all()
        serializer = QualityIncidentSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


def _get_incident_or_none(pk, select_related=True):
    if not pk:
        return None
    qs = QualityIncident.objects
    if select_related:
        qs = qs.select_related('inspection', 'product', 'created_by', 'reviewer')
    inc = qs.filter(Q(incident_id=pk) | Q(inspection__inspection_id=pk)).first()
    if inc:
        return inc
    if str(pk).isdigit():
        return qs.filter(id=int(pk)).first()
    return None


class IncidentDetailAPIView(APIView):
    """
    GET /api/incidents/:incident_id
    Retrieve complete incident details with verifiable citations and review status.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        incident = _get_incident_or_none(pk, select_related=True)

        if not incident:
            return Response({'detail': f"Quality Incident '{pk}' not found."}, status=status.HTTP_404_NOT_FOUND)

        # RBAC Check: Engineer can view own incidents or if inspection was inspected by them
        if request.user.role == 'ENGINEER':
            if incident.created_by != request.user and incident.inspection.inspector != request.user:
                return Response({'detail': 'Forbidden: You can only view your own quality incidents.'}, status=status.HTTP_403_FORBIDDEN)

        return Response(QualityIncidentSerializer(incident).data, status=status.HTTP_200_OK)


class SupervisorIncidentReviewAPIView(APIView):
    """
    POST /api/incidents/:incident_id/review
    Supervisor submits review decision and mandatory comment.
    Enforces:
    - Engineer role strictly receives 403 Forbidden.
    - Decision must be 'Approved for follow-up' or 'Needs more information'.
    - Mandatory non-empty comment.
    - Prohibit approval if evidence_status is 'Insufficient'.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        # 1. RBAC Check: Engineer cannot review
        if request.user.role not in ['SUPERVISOR', 'ADMIN']:
            return Response({
                'detail': 'Forbidden: Only supervisors can review quality incidents.'
            }, status=status.HTTP_403_FORBIDDEN)

        incident = _get_incident_or_none(pk, select_related=True)

        if not incident:
            return Response({'detail': f"Quality Incident '{pk}' not found."}, status=status.HTTP_404_NOT_FOUND)

        decision = (request.data.get('decision') or '').strip()
        comment = (request.data.get('comment') or '').strip()

        # 2. Allowed decisions validation
        allowed_decisions = ['Approved for follow-up', 'Needs more information']
        if decision not in allowed_decisions:
            return Response({
                'detail': f"Invalid decision '{decision}'. Permitted options: {', '.join(allowed_decisions)}."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 3. Mandatory comment validation
        if not comment or len(comment) < 3:
            return Response({
                'detail': "A supervisor review comment is mandatory explaining the decision."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 4. Evidence Sufficiency Gating: Prohibit approval on Insufficient evidence
        if incident.evidence_status == 'Insufficient' and decision == 'Approved for follow-up':
            return Response({
                'detail': "Approval is strictly prohibited when evidence status is Insufficient. The permitted review decision is 'Needs more information'."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 5. Persist review decision without altering original inspection or prediction
        incident.review_status = decision
        incident.review_comment = comment
        incident.reviewer = request.user
        incident.reviewed_at = timezone.now()
        incident.save()

        log_audit(request.user, 'INCIDENT_REVIEWED', {
            'incident_id': incident.incident_id,
            'inspection_id': incident.inspection.inspection_id,
            'decision': decision,
            'comment': comment
        }, request)

        return Response({
            'success': True,
            'message': f"Supervisor review decision '{decision}' recorded successfully.",
            'incident': QualityIncidentSerializer(incident).data
        }, status=status.HTTP_200_OK)


class IncidentSourcesAPIView(APIView):
    """
    GET /api/incidents/:incident_id/sources
    Retrieve cited SOP source passages, document IDs, revisions, page numbers, and links.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        incident = _get_incident_or_none(pk, select_related=False)

        if not incident:
            return Response({'detail': f"Quality Incident '{pk}' not found."}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'incident_id': incident.incident_id,
            'product_id': incident.product.product_id,
            'evidence_status': incident.evidence_status,
            'evidence_reason': incident.evidence_reason,
            'sop_sources': incident.sop_sources,
            'suggested_actions': incident.suggested_actions
        }, status=status.HTTP_200_OK)


@role_required(['ENGINEER', 'SUPERVISOR', 'ADMIN'])
def quality_incidents_view(request):
    """
    Dashboard view for Quality Incidents:
    - Engineer: views their personal incidents and quick-create options.
    - Supervisor/Admin: views plant-wide quality incidents with sortable columns and review triggers.
    """
    return render(request, 'inspections/incidents_list.html')


@role_required(['ENGINEER', 'SUPERVISOR', 'ADMIN'])
def quality_incident_detail_view(request, incident_id):
    """
    Detailed Quality Incident View:
    Displays inspection snapshot, AI summary, numbered actions with verifiable citations,
    SOP links, evidence status, and interactive Supervisor review form.
    """
    incident = _get_incident_or_none(incident_id, select_related=True)

    if not incident:
        return redirect('inspections:quality_incidents')

    # RBAC protection for engineer
    if request.user.role == 'ENGINEER' and incident.created_by != request.user and incident.inspection.inspector != request.user:
        return HttpResponse("Forbidden: You can only view your own quality incidents.", status=403)

    return render(request, 'inspections/incident_detail.html', {'incident': incident})


class DemoToggleSOPAPIView(APIView):
    """
    GET/POST /api/incidents/demo/toggle-sop
    Demonstration tool: Toggles Q-PLATE-02 PDF availability to demonstrate Insufficient evidence.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        import os
        sop_file = os.path.join(settings.BASE_DIR, 'sops', 'Q_PLATE_02_Review_Rev1_0.pdf')
        return Response({'sop_available': os.path.exists(sop_file)})

    def post(self, request):
        import os, shutil
        sop_file = os.path.join(settings.BASE_DIR, 'sops', 'Q_PLATE_02_Review_Rev1_0.pdf')
        sop_bak = sop_file + '.bak'
        if os.path.exists(sop_file):
            shutil.move(sop_file, sop_bak)
            return Response({
                'sop_available': False,
                'message': 'Q-PLATE-02 is now UNAVAILABLE. Fresh incidents will demonstrate Insufficient evidence and manual review required.'
            })
        elif os.path.exists(sop_bak):
            shutil.move(sop_bak, sop_file)
            return Response({
                'sop_available': True,
                'message': 'Q-PLATE-02 is now RESTORED (Available). Standard procedural retrieval active.'
            })
        else:
            return Response({'detail': 'SOP file not found on disk.'}, status=status.HTTP_404_NOT_FOUND)



