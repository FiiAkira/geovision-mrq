"""
Management command untuk mengisi data laporan kerusakan jalan dummy (demo)
di sekitar Kota Merauke. Tidak memuat data pribadi atau data asli.

Penggunaan:
    python manage.py seed_demo
    python manage.py seed_demo --count 20
    python manage.py seed_demo --clear
"""

import io
import random
import secrets
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand
from django.utils import timezone
from PIL import Image, ImageDraw

from geoai_app.models import (
    JenisKerusakan,
    KelasJalan,
    LaporanJalan,
    StatusLaporan,
    TingkatKeparahan,
)

DEMO_NAMA_PELAPOR = [
    'Pelapor Demo 01',
    'Pelapor Demo 02',
    'Pelapor Demo 03',
    'Pelapor Demo 04',
    'Pelapor Demo 05',
    'Warga Merauke Demo',
]

DEMO_JALAN_MERAUKE = [
    'Jl. Raya Mandala, Merauke',
    'Jl. Brawijaya, Merauke',
    'Jl. TMP Trikora, Merauke',
    'Jl. Ahmad Yani, Merauke',
    'Jl. Parakomando, Merauke',
    'Jl. Ermasu, Merauke',
    'Jl. Prajurit, Merauke',
    'Jl. Missi, Merauke',
    'Jl. Biak, Merauke',
    'Jl. Seringgu, Merauke',
]


def _buat_gambar_placeholder(jenis: str) -> SimpleUploadedFile:
    """Membuat gambar placeholder sederhana secara programatik tanpa file eksternal."""
    warna_bg = {
        JenisKerusakan.RETAK: (70, 75, 85),
        JenisKerusakan.LUBANG: (55, 60, 68),
        JenisKerusakan.DEGRADASI: (85, 88, 95),
    }.get(jenis, (65, 70, 78))

    img = Image.new('RGB', (640, 480), color=warna_bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([180, 140, 460, 340], outline=(245, 158, 11), width=4)
    draw.text((200, 225), f'DEMO {jenis}', fill=(255, 255, 255))

    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=80)
    nama_file = f'demo_{jenis.lower()}_{secrets.token_hex(4)}.jpg'
    return SimpleUploadedFile(nama_file, buf.getvalue(), content_type='image/jpeg')


class Command(BaseCommand):
    help = 'Membuat data laporan kerusakan jalan dummy di sekitar Kota Merauke untuk keperluan demo.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--count',
            type=int,
            default=15,
            help='Jumlah laporan dummy yang akan dibuat (default: 15).',
        )
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Hapus data dummy sebelumnya (yang beralamat [DEMO]) sebelum membuat data baru.',
        )

    def handle(self, *args, **options):
        count = max(1, options['count'])

        if options['clear']:
            deleted, _ = LaporanJalan.objects.filter(alamat__startswith='[DEMO]').delete()
            self.stdout.write(self.style.WARNING(f'Menghapus {deleted} data demo lama.'))

        tahun = timezone.now().year
        jenis_choices = [c[0] for c in JenisKerusakan.choices]
        keparahan_choices = [c[0] for c in TingkatKeparahan.choices]
        status_choices = [c[0] for c in StatusLaporan.choices]
        kelas_choices = [c[0] for c in KelasJalan.choices]

        dibuat = 0
        for _ in range(count):
            jenis = random.choice(jenis_choices)
            keparahan = random.choice(keparahan_choices)
            status = random.choice(status_choices)
            kelas = random.choice(kelas_choices)

            # Koordinat acak di sekitar wilayah perkotaan Merauke
            lat = Decimal(f'{random.uniform(-8.5250, -8.4650):.9f}')
            lng = Decimal(f'{random.uniform(140.3750, 140.4350):.9f}')

            kode = f'GVM-{tahun}-{secrets.token_hex(3).upper()}'
            while LaporanJalan.objects.filter(kode_tracking=kode).exists():
                kode = f'GVM-{tahun}-{secrets.token_hex(3).upper()}'

            LaporanJalan.objects.create(
                nama_pelapor=random.choice(DEMO_NAMA_PELAPOR),
                foto=_buat_gambar_placeholder(jenis),
                jenis_kerusakan=jenis,
                tingkat_keparahan=keparahan,
                latitude=lat,
                longitude=lng,
                alamat=f'[DEMO] {random.choice(DEMO_JALAN_MERAUKE)}',
                status=status,
                kode_tracking=kode,
                kelas_jalan=kelas,
                skor_prioritas=round(random.uniform(0.25, 0.95), 4),
            )
            dibuat += 1

        self.stdout.write(
            self.style.SUCCESS(f'Berhasil membuat {dibuat} data laporan demo di sekitar Kota Merauke.')
        )
