from django.urls import path
from assistant import views

app_name = 'assistant'

urlpatterns = [
    # Template Views
    path('assistant/', views.assistant_view, name='assistant'),
    path('supervisor/', views.supervisor_view, name='supervisor'),

    # API Endpoints
    path('api/ask/', views.AskQuestionAPIView.as_view(), name='api_ask'),
    path('api/history/', views.EngineerHistoryAPIView.as_view(), name='api_history'),
    path('api/logs/', views.SupervisorLogsAPIView.as_view(), name='api_logs'),
    path('api/logs/<int:log_id>/', views.SupervisorLogDetailAPIView.as_view(), name='api_log_detail'),
    path('api/radar/', views.SupervisorRadarAPIView.as_view(), name='api_radar'),
    path('api/health/', views.HealthCheckAPIView.as_view(), name='api_health'),
]

