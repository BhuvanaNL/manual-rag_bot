from django.urls import path
from inspections import views

app_name = 'inspections'

urlpatterns = [
    # Template Web Views
    path('inspections/station/', views.live_station_view, name='live_station'),
    path('inspections/specimen/', views.specimen_inspect_view, name='specimen_inspect'),
    path('inspections/batch/', views.batch_station_view, name='batch_station'),
    path('inspections/history/', views.history_view, name='history'),
    path('inspections/history/export/', views.export_history_csv_view, name='history_export_csv'),
    path('inspections/overrides/', views.overrides_ledger_view, name='overrides_ledger'),
    path('inspections/review-center/', views.review_center_view, name='review_center'),
    path('inspections/analytics/', views.analytics_view, name='analytics'),
    path('inspections/evaluation/', views.evaluation_view, name='evaluation'),
    path('inspections/audit-logs/', views.audit_logs_view, name='audit_logs'),
    path('inspections/products/', views.products_registry_view, name='products_registry'),
    path('inspections/incidents/', views.quality_incidents_view, name='quality_incidents'),
    path('inspections/incidents/<str:incident_id>/', views.quality_incident_detail_view, name='quality_incident_detail'),

    # Complete REST API Specification (/api/v1/...)
    path('api/v1/products', views.ProductListCreateAPIView.as_view(), name='api_products'),
    path('api/v1/inspections', views.InspectionCreateAPIView.as_view(), name='api_inspection_create'),
    path('api/v1/inspections/live-frame', views.LiveFrameInspectionAPIView.as_view(), name='api_live_frame'),
    path('api/v1/inspections/list', views.InspectionListAPIView.as_view(), name='api_inspections_list'),
    path('api/v1/inspections/<str:pk>', views.InspectionDetailAPIView.as_view(), name='api_inspection_detail'),
    path('api/v1/inspections/<str:pk>/review', views.InspectionReviewCreateAPIView.as_view(), name='api_inspection_review'),
    path('api/v1/batches', views.BatchCreateListAPIView.as_view(), name='api_batches'),
    path('api/v1/batches/<str:pk>/status', views.BatchStatusAPIView.as_view(), name='api_batch_status'),
    path('api/v1/overrides', views.OverridesLedgerAPIView.as_view(), name='api_overrides'),
    path('api/v1/reviews/<str:pk>/admin-approval', views.AdminOverrideApprovalAPIView.as_view(), name='api_admin_approval'),
    path('api/v1/analytics/overview', views.AnalyticsOverviewAPIView.as_view(), name='api_analytics_overview'),
    path('api/v1/analytics/trends', views.AnalyticsTrendsAPIView.as_view(), name='api_analytics_trends'),
    path('api/v1/evaluation/results', views.EvaluationResultsAPIView.as_view(), name='api_evaluation_results'),
    path('api/v1/evaluation/run', views.EvaluationResultsAPIView.as_view(), name='api_evaluation_run'),
    path('api/v1/model/integrity', views.ModelIntegrityAPIView.as_view(), name='api_model_integrity'),
    path('api/v1/audit-logs', views.AuditLogsAPIView.as_view(), name='api_audit_logs'),

    # Round 3: Quality Incident and Action Assistant APIs
    path('api/incidents/create/<str:pk>', views.IncidentCreateAPIView.as_view(), name='api_incident_create'),
    path('api/incidents/my', views.EngineerMyIncidentsAPIView.as_view(), name='api_incident_my'),
    path('api/incidents/demo/toggle-sop', views.DemoToggleSOPAPIView.as_view(), name='api_demo_toggle_sop'),
    path('api/incidents/<str:pk>/review', views.SupervisorIncidentReviewAPIView.as_view(), name='api_incident_review'),
    path('api/incidents/<str:pk>/sources', views.IncidentSourcesAPIView.as_view(), name='api_incident_sources'),
    path('api/incidents/<str:pk>', views.IncidentDetailAPIView.as_view(), name='api_incident_detail'),
    path('api/incidents', views.SupervisorIncidentsListAPIView.as_view(), name='api_incidents_list'),

    # v1 prefixes for interoperability
    path('api/v1/incidents/create/<str:pk>', views.IncidentCreateAPIView.as_view()),
    path('api/v1/incidents/my', views.EngineerMyIncidentsAPIView.as_view()),
    path('api/v1/incidents/<str:pk>/review', views.SupervisorIncidentReviewAPIView.as_view()),
    path('api/v1/incidents/<str:pk>/sources', views.IncidentSourcesAPIView.as_view()),
    path('api/v1/incidents/<str:pk>', views.IncidentDetailAPIView.as_view()),
    path('api/v1/incidents', views.SupervisorIncidentsListAPIView.as_view()),
]

