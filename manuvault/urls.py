"""
URL configuration for MANUVAULT – Manufacturing Manual Assistant.
"""

from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
from django.conf import settings
from django.conf.urls.static import static

def home_redirect(request):
    if not request.user.is_authenticated:
        return redirect('accounts:login')
    if request.user.role == 'ADMIN':
        return redirect('accounts:admin_panel')
    elif request.user.role == 'SUPERVISOR':
        return redirect('assistant:supervisor')
    else:
        return redirect('assistant:assistant')

urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('', home_redirect, name='home'),
    path('', include('accounts.urls')),
    path('', include('manuals.urls')),
    path('', include('assistant.urls')),
    path('', include('inspections.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)


