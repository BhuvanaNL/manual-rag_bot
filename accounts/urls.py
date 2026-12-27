from django.urls import path
from accounts import views

app_name = 'accounts'

urlpatterns = [
    # Template Views
    path('signup/', views.signup_view, name='signup'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('admin-panel/', views.admin_panel_view, name='admin_panel'),

    # Auth APIs
    path('api/auth/signup/', views.SignupAPIView.as_view(), name='api_signup'),
    path('api/auth/login/face/', views.FaceLoginAPIView.as_view(), name='api_login_face'),
    path('api/auth/login/pin/', views.PinLoginAPIView.as_view(), name='api_login_pin'),
    path('api/auth/login/password/', views.PasswordLoginAPIView.as_view(), name='api_login_password'),
    path('api/auth/logout/', views.LogoutAPIView.as_view(), name='api_logout'),

    # REST API v1 Specification Auth
    path('api/v1/auth/login', views.ApiV1LoginView.as_view(), name='api_v1_login'),
    path('api/v1/auth/logout', views.ApiV1LogoutView.as_view(), name='api_v1_logout'),
    path('api/v1/auth/me', views.ApiV1MeView.as_view(), name='api_v1_me'),

    # Admin APIs
    path('api/admin/users/', views.AdminUsersListAPIView.as_view(), name='api_admin_users'),
    path('api/admin/users/<int:user_id>/regenerate-pin/', views.AdminRegeneratePinAPIView.as_view(), name='api_admin_regenerate_pin'),
    path('api/admin/login-audit/', views.AdminLoginAuditAPIView.as_view(), name='api_admin_login_audit'),
]

