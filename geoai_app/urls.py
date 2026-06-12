from django.urls import path
from . import views
from . import html_views
from . import admin_views

urlpatterns = [
    # === Halaman HTML ===
    path('',              html_views.index,      name='index'),
    path('peta/',         html_views.peta,       name='peta'),
    path('laporkan/',     html_views.laporan,    name='laporan'),
    path('dashboard/',    html_views.dashboard,  name='dashboard'),
    path('cek-status/',   html_views.cek_status, name='cek_status'),
    path('api/laporan/<int:laporan_id>/hapus/', views.laporan_hapus, name='laporan_hapus'),

    # Halaman admin
    path('admin-panel/',           admin_views.admin_login_page,     name='admin_login'),
    path('admin-panel/dashboard/', admin_views.admin_dashboard_page, name='admin_dashboard'),
]