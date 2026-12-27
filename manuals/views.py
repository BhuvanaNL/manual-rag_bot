import logging
from django.shortcuts import get_object_or_404, render
from django.http import FileResponse, Http404
from django.contrib.auth.decorators import login_required
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.utils.decorators import method_decorator
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.pagination import PageNumberPagination

from manuals.models import Machine, Document, RevisionLabel
from manuals.serializers import MachineSerializer, DocumentSerializer, DocumentUploadSerializer, DocumentRevisionLabelSerializer
from manuals.services.indexing_service import index_document
from accounts.permissions import IsAdmin

logger = logging.getLogger('manuvault')

class MachineListCreateAPIView(APIView):
    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAdmin()]
        return [permissions.IsAuthenticated()]

    def get(self, request):
        machines = Machine.objects.all().order_by('machine_id')
        serializer = MachineSerializer(machines, many=True)
        return Response(serializer.data)

    def post(self, request):
        serializer = MachineSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response({'detail': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)


class MachineDetailDeleteAPIView(APIView):
    def get_permissions(self):
        if self.request.method in ['DELETE', 'PUT', 'PATCH']:
            return [IsAdmin()]
        return [permissions.IsAuthenticated()]

    def get(self, request, machine_id):
        machine = get_object_or_404(Machine, machine_id=machine_id)
        return Response(MachineSerializer(machine).data)

    def delete(self, request, machine_id):
        machine = get_object_or_404(Machine, machine_id=machine_id)
        mach_name = machine.name
        mach_id = machine.machine_id

        # Delete physical files of all documents for this machine
        for doc in machine.documents.all():
            if doc.file:
                try:
                    doc.file.delete(save=False)
                except Exception as e:
                    logger.warning(f"Could not delete physical file for document {doc.document_id}: {e}")

        # Delete the machine (cascades to documents, passages, question_logs)
        machine.delete()
        logger.info(f"Admin {request.user.username} deleted machine {mach_name} ({mach_id})")
        return Response({
            'detail': f'Machine {mach_name} ({mach_id}) and all associated manuals/data deleted successfully.'
        }, status=status.HTTP_200_OK)


class DocumentListCreateAPIView(APIView):
    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAdmin()]
        return [permissions.IsAuthenticated()]

    def get(self, request):
        machine_id = request.query_params.get('machine')
        qs = Document.objects.select_related('machine', 'uploaded_by').all().order_by('document_id')
        if machine_id:
            qs = qs.filter(machine__machine_id=machine_id)

        paginator = PageNumberPagination()
        paginator.page_size = 25
        page = paginator.paginate_queryset(qs, request)
        serializer = DocumentSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        serializer = DocumentUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'detail': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        doc = serializer.save(uploaded_by=request.user)

        # Synchronously index document
        try:
            index_document(doc)
        except Exception as e:
            logger.warning(f"Indexing completed with error for {doc.document_id}: {e}")
            # The document is still saved with status=FAILED and index_error recorded

        # Return updated document details
        res_serializer = DocumentSerializer(doc)
        return Response(res_serializer.data, status=status.HTTP_201_CREATED)


class DocumentDetailUpdateAPIView(APIView):
    def get_permissions(self):
        if self.request.method in ['PATCH', 'PUT', 'DELETE']:
            return [IsAdmin()]
        return [permissions.IsAuthenticated()]

    def get(self, request, document_id):
        doc = get_object_or_404(Document.objects.select_related('machine', 'uploaded_by'), document_id=document_id)
        serializer = DocumentSerializer(doc)
        return Response(serializer.data)

    def patch(self, request, document_id):
        doc = get_object_or_404(Document, document_id=document_id)
        serializer = DocumentRevisionLabelSerializer(doc, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(DocumentSerializer(doc).data)
        return Response({'detail': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, document_id):
        doc = get_object_or_404(Document, document_id=document_id)
        doc_id = doc.document_id
        # Delete physical file on disk if exists
        if doc.file:
            try:
                doc.file.delete(save=False)
            except Exception as e:
                logger.warning(f"Could not delete physical file for document {doc_id}: {e}")

        # Delete DB record (cascades to passages)
        doc.delete()
        logger.info(f"Admin {request.user.username} deleted document {doc_id}")
        return Response({
            'detail': f'Document {doc_id} and all related passages deleted successfully.'
        }, status=status.HTTP_200_OK)


@method_decorator(xframe_options_sameorigin, name='dispatch')
class DocumentFileStreamAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, document_id):
        doc = get_object_or_404(Document, document_id=document_id)
        if not doc.file:
            raise Http404("Document file not found on disk.")

        try:
            file_handle = doc.file.open('rb')
            response = FileResponse(file_handle, content_type='application/pdf')
            # Inline display for PDF viewer / iframe
            response['Content-Disposition'] = f'inline; filename="{doc.document_id}.pdf"'
            response['X-Frame-Options'] = 'SAMEORIGIN'
            return response
        except FileNotFoundError:
            raise Http404("Document physical file does not exist.")


@login_required
@xframe_options_sameorigin
def document_view_page(request, document_id):
    doc = get_object_or_404(Document.objects.select_related('machine'), document_id=document_id)
    response = render(request, 'manuals/pdf_viewer.html', {
        'document': doc,
        'pdf_url': f"/api/documents/{doc.document_id}/file/"
    })
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return response

