"""
api_urls.py — geoai_app
URL routes untuk REST API sistem monitoring kerusakan jalan.

Semua endpoint diawali dengan /api/ (prefix di urls.py utama).
"""

from django.urls import path
from . import views
from . import admin_views

app_name = 'geoai_api'

urlpatterns = [
    # ------------------------------------------------------------------
    # Laporan
    # ------------------------------------------------------------------

    # GET  /api/laporan/          → daftar semua laporan (+ filter & pagination)
    path(
        'laporan/',
        views.laporan_list,
        name='laporan-list',
    ),

    # POST /api/laporan/buat/     → upload foto + deteksi YOLOv8 + simpan DB
    path(
        'laporan/buat/',
        views.laporan_buat,
        name='laporan-buat',
    ),

    # GET  /api/laporan/<id>/     → detail satu laporan
    path(
        'laporan/<int:laporan_id>/',
        views.laporan_detail,
        name='laporan-detail',
    ),

    # PUT  /api/laporan/<id>/update-status/  → update status oleh admin
    path(
        'laporan/<int:laporan_id>/update-status/',
        views.laporan_update_status,
        name='laporan-update-status',
    ),

    # ------------------------------------------------------------------
    # Statistik
    # ------------------------------------------------------------------

    # GET  /api/statistik/        → ringkasan per jenis, status, keparahan
    path(
        'statistik/',
        views.statistik,
        name='statistik',
    ),

    path('admin/login/',  views.admin_login,              name='admin-login'),
    path('admin/logout/', admin_views.api_admin_logout,   name='admin-logout'),
    path('admin/me/',     views.admin_me,                 name='admin-me'),

    # POST /api/deteksi-realtime/ → bounding box dari frame kamera (tidak simpan DB)
    path('deteksi-realtime/', views.deteksi_realtime, name='deteksi-realtime'),

    # POST /api/deteksi-layar/ → dual detection (kerusakan + kendaraan) untuk screen share
    path('deteksi-layar/', views.deteksi_layar, name='deteksi-layar'),

    # GET /api/laporan/cek-status/?kode=GVM-... → cek status publik
    path('laporan/cek-status/', views.cek_status_laporan, name='cek-status'),

    # GET /api/admin/prioritas/?n=10 → top-N laporan terurut skor SAW (admin)
    path('admin/prioritas/', views.admin_prioritas, name='admin-prioritas'),

    # GET /api/peta/heatmap/ → data heatmap publik [[lat, lng, intensitas]]
    path('peta/heatmap/', views.peta_heatmap, name='peta-heatmap'),

    # GET /api/admin/tren/ → laporan per bulan 12 bulan terakhir (admin)
    path('admin/tren/', views.admin_tren, name='admin-tren'),

    # POST /api/admin/laporan/<id>/validasi/ → simpan validasi AI (admin)
    path('admin/laporan/<int:laporan_id>/validasi/', views.admin_validasi_laporan, name='admin-validasi-laporan'),

    # GET /api/admin/validasi/statistik/ → statistik akurasi validasi AI (admin)
    path('admin/validasi/statistik/', views.admin_validasi_statistik, name='admin-validasi-statistik'),

    # DELETE /api/laporan/<id>/hapus/ → hapus laporan (admin)
    path('laporan/<int:laporan_id>/hapus/', views.laporan_hapus, name='laporan-hapus'),

    # GET /api/admin/export-dataset/ → unduh ZIP dataset YOLOv8 dari validasi admin
    path('admin/export-dataset/', views.admin_export_dataset, name='admin-export-dataset'),

    # POST /api/bantuan/ → kirim laporan masalah dari publik
    path('bantuan/', views.submit_bantuan, name='submit-bantuan'),

    # GET /api/bantuan/list/ → daftar semua laporan masalah (admin)
    path('bantuan/list/', views.bantuan_list, name='bantuan-list'),

    # PATCH /api/bantuan/<id>/update/ → ubah status laporan masalah (admin)
    path('bantuan/<int:masalah_id>/update/', views.bantuan_update_status, name='bantuan-update-status'),
]