from django.urls import path
from manuals import views

app_name = 'manuals'

urlpatterns = [
    # API endpoints
    path('api/machines/', views.MachineListCreateAPIView.as_view(), name='api_machines'),
    path('api/machines/<str:machine_id>/', views.MachineDetailDeleteAPIView.as_view(), name='api_machine_detail'),
    path('api/documents/', views.DocumentListCreateAPIView.as_view(), name='api_documents'),
    path('api/documents/<str:document_id>/', views.DocumentDetailUpdateAPIView.as_view(), name='api_document_detail'),
    path('api/documents/<str:document_id>/file/', views.DocumentFileStreamAPIView.as_view(), name='api_document_file'),

    # Template View
    path('documents/<str:document_id>/view/', views.document_view_page, name='document_view'),
]

