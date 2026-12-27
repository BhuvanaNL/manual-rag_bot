import logging
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.pagination import PageNumberPagination

from manuals.models import Machine
from assistant.models import QuestionLog, QuestionStatus
from assistant.serializers import AskQuestionInputSerializer, QuestionLogSerializer
from assistant.services.rag_service import ask_question
from assistant.services.radar_service import compute_radar_metrics
from accounts.permissions import IsEngineer, IsSupervisor, role_required

logger = logging.getLogger('manuvault')

# ==============================================================================
# Template Views
# ==============================================================================

@login_required
@role_required(['ENGINEER'])
def assistant_view(request):
    machines = Machine.objects.all().order_by('machine_id')
    return render(request, 'assistant/assistant.html', {
        'machines': machines,
        'user': request.user
    })

@login_required
@role_required(['SUPERVISOR', 'ADMIN'])
def supervisor_view(request):
    machines = Machine.objects.all().order_by('machine_id')
    return render(request, 'assistant/supervisor.html', {
        'machines': machines,
        'user': request.user
    })


# ==============================================================================
# API Endpoints
# ==============================================================================

class AskQuestionAPIView(APIView):
    """
    ENGINEER-only endpoint to ask maintenance questions grounded in machine manuals.
    Admins and Supervisors receive 403 Forbidden.
    """
    permission_classes = [IsEngineer]

    def post(self, request):
        serializer = AskQuestionInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'detail': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        machine_id = serializer.validated_data['machine_id']
        question = serializer.validated_data['question']

        machine = Machine.objects.get(machine_id=machine_id)
        result = ask_question(machine, question, user=request.user)

        return Response(result, status=status.HTTP_200_OK)


class EngineerHistoryAPIView(APIView):
    """
    Returns question history for the requesting ENGINEER only.
    Supports optional ?machine= filter.
    """
    permission_classes = [IsEngineer]

    def get(self, request):
        machine_filter = request.query_params.get('machine')
        qs = QuestionLog.objects.filter(user=request.user).select_related('machine').order_by('-created_at')

        if machine_filter:
            qs = qs.filter(machine__machine_id=machine_filter)

        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(qs, request)
        serializer = QuestionLogSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class SupervisorLogsAPIView(APIView):
    """
    SUPERVISOR-only endpoint to view and filter ALL question logs across the plant.
    Supports filters: machine, status, date_from, date_to, unanswered=1.
    """
    permission_classes = [IsSupervisor]

    def get(self, request):
        qs = QuestionLog.objects.select_related('machine', 'user').all().order_by('-created_at')

        # Filters
        machine_id = request.query_params.get('machine')
        if machine_id:
            qs = qs.filter(machine__machine_id=machine_id)

        stat = request.query_params.get('status')
        if stat:
            qs = qs.filter(status=stat)

        unanswered = request.query_params.get('unanswered')
        if unanswered in ('1', 'true', 'True'):
            qs = qs.filter(status=QuestionStatus.INSUFFICIENT_EVIDENCE)

        date_from = request.query_params.get('date_from')
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)

        date_to = request.query_params.get('date_to')
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        paginator = PageNumberPagination()
        paginator.page_size = 25
        page = paginator.paginate_queryset(qs, request)
        serializer = QuestionLogSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class SupervisorLogDetailAPIView(APIView):
    """SUPERVISOR detail view of a single question log."""
    permission_classes = [IsSupervisor]

    def get(self, request, log_id):
        log_obj = get_object_or_404(QuestionLog.objects.select_related('machine', 'user'), id=log_id)
        serializer = QuestionLogSerializer(log_obj)
        return Response(serializer.data)


class SupervisorRadarAPIView(APIView):
    """
    SUPERVISOR Knowledge Gap Radar analytics data.
    """
    permission_classes = [IsSupervisor]

    def get(self, request):
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')
        data = compute_radar_metrics(date_from=date_from, date_to=date_to)
        return Response(data)


class HealthCheckAPIView(APIView):
    """
    Public system health check reporting database, vector backend,
    embedding provider, and LLM configuration.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        # Test DB connection
        db_ok = False
        db_err = None
        try:
            from django.db import connection
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            db_ok = True
        except Exception as e:
            db_err = str(e)

        # Check face model files
        models_dir = settings.BASE_DIR / 'static' / 'models'
        required_models = [
            "tiny_face_detector_model-weights_manifest.json",
            "face_landmark_68_model-weights_manifest.json",
            "face_recognition_model-weights_manifest.json",
        ]
        models_present = all((models_dir / f).exists() for f in required_models)

        return Response({
            "status": "healthy" if db_ok else "unhealthy",
            "database": {
                "engine": settings.DB_ENGINE,
                "connected": db_ok,
                "error": db_err
            },
            "vector_backend": settings.VECTOR_BACKEND,
            "embedding": {
                "provider": settings.EMBEDDING_PROVIDER,
                "dimension": settings.EMBEDDING_DIM,
            },
            "llm": {
                "provider": settings.LLM_PROVIDER,
                "model": settings.LLM_MODEL if settings.LLM_PROVIDER == 'openai' else 'extractive-synthesizer'
            },
            "face_models_present": models_present,
            "allow_admin_signup": getattr(settings, 'ALLOW_ADMIN_SIGNUP', True)
        })

