from django.contrib import admin
from .models import LaporanJalan

# Mendaftarkan model LaporanJalan agar muncul di panel Admin
@admin.register(LaporanJalan)
class LaporanJalanAdmin(admin.ModelAdmin):
    # Mengatur kolom apa saja yang akan ditampilkan di tabel
    list_display = ('id', 'nama_pelapor', 'jenis_kerusakan', 'tingkat_keparahan', 'status', 'created_at')
    
    # Menambahkan fitur filter otomatis di sebelah kanan
    list_filter = ('status', 'jenis_kerusakan', 'tingkat_keparahan')
    
    # Menambahkan kolom pencarian berdasarkan nama dan alamat
    search_fields = ('nama_pelapor', 'alamat')
    
    # Membuat field tanggal hanya bisa dibaca (mencegah error saat diedit)
    readonly_fields = ('created_at', 'updated_at')