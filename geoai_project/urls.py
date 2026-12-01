"""
URL Configuration — GeoAI Merauke
Sistem Monitoring Deteksi Kerusakan Jalan
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import TemplateView

urlpatterns = [
    # -------------------------------------------------------------------------
    # Admin panel Django
    # -------------------------------------------------------------------------
    path('admin/', admin.site.urls),

    # -------------------------------------------------------------------------
    # App utama — geoai_app
    # (views & API routes akan ditambahkan di sini nanti)
    # -------------------------------------------------------------------------
    path('', include('geoai_app.urls')),

    # -------------------------------------------------------------------------
    # API endpoint (prefix /api/)
    # -------------------------------------------------------------------------
    path('api/', include('geoai_app.api_urls')),

    path('google749143d52793bc61.html', TemplateView.as_view(template_name='google749143d52793bc61.html', content_type='text/html')),
]

# -------------------------------------------------------------------------
# Serve media files saat development (DEBUG=True)
# -------------------------------------------------------------------------
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

# -------------------------------------------------------------------------
# Kustomisasi halaman admin
# -------------------------------------------------------------------------
admin.site.site_header  = 'GeoAI Merauke — Admin'
admin.site.site_title   = 'GeoAI Merauke'
admin.site.index_title  = 'Sistem Monitoring Kerusakan Jalan Kota Merauke'
