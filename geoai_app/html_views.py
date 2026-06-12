from django.shortcuts import render


def index(request):
    """Landing page utama GeoAI Merauke."""
    return render(request, 'index.html')


def peta(request):
    """Halaman peta interaktif Leaflet.js."""
    # Placeholder — akan diisi nanti
    return render(request, 'peta.html')


def laporan(request):
    """Halaman form pelaporan kerusakan jalan."""
    # Placeholder — akan diisi nanti
    return render(request, 'laporan.html')


def dashboard(request):
    """Halaman dashboard statistik dan daftar laporan."""
    # Placeholder — akan diisi nanti
    return render(request, 'admin_dashboard.html')

def login_page(request):
    """Halaman login admin."""
    return render(request, 'login.html')


def cek_status(request):
    """Halaman publik cek status laporan via kode tracking."""
    return render(request, 'cek_status.html')