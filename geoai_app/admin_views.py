"""
admin_views.py — geoai_app
View untuk autentikasi admin dan halaman dashboard.
"""
import json
import logging

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)


# =============================================================================
# HALAMAN HTML
# =============================================================================

def admin_login_page(request):
    """Halaman login admin."""
    # Jika sudah login Django, langsung ke dashboard
    if request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser):
        return redirect('admin_dashboard')
    return render(request, 'login.html')


def is_admin(user):
    return user.is_staff or user.is_superuser


@login_required(login_url='/admin-panel/')
@user_passes_test(is_admin, login_url='/admin-panel/')
def admin_dashboard_page(request):
    """Halaman dashboard admin — dilindungi Django session."""
    return render(request, 'admin_dashboard.html')


# =============================================================================
# API AUTENTIKASI
# =============================================================================

@csrf_exempt
@require_http_methods(['POST'])
def api_admin_login(request):
    """
    POST /api/admin/login/
    Body JSON: { "username": "...", "password": "..." }
    """
    try:
        body     = json.loads(request.body)
        username = body.get('username', '').strip()
        password = body.get('password', '')

        if not username or not password:
            return JsonResponse(
                {'sukses': False, 'pesan': 'Username dan password wajib diisi.'},
                status=400
            )

        user = authenticate(request, username=username, password=password)

        if user is None:
            logger.warning(f'[admin_login] Gagal login: username={username}')
            return JsonResponse(
                {'sukses': False, 'pesan': 'Username atau password salah.'},
                status=401
            )

        if not user.is_staff and not user.is_superuser:
            return JsonResponse(
                {'sukses': False, 'pesan': 'Akun ini tidak memiliki akses admin.'},
                status=403
            )

        login(request, user)
        logger.info(f'[admin_login] Login berhasil: {username}')

        return JsonResponse({
            'sukses':   True,
            'pesan':    'Login berhasil.',
            'token':    'session',
            'username': user.username,
            'nama':     user.get_full_name() or user.username,
            'email':    user.email,
        })

    except (json.JSONDecodeError, ValueError):
        return JsonResponse(
            {'sukses': False, 'pesan': 'Format request tidak valid.'},
            status=400
        )
    except Exception as e:
        logger.error(f'[admin_login] Error: {e}', exc_info=True)
        return JsonResponse(
            {'sukses': False, 'pesan': 'Terjadi kesalahan server.'},
            status=500
        )


@csrf_exempt
@require_http_methods(['POST'])
def api_admin_logout(request):
    """POST /api/admin/logout/"""
    logout(request)
    return JsonResponse({'sukses': True, 'pesan': 'Logout berhasil.'})