"""
management command: export_dataset
Ekspor laporan tervalidasi (validasi_ai = BENAR/KOREKSI) ke format dataset YOLOv8.

Penggunaan:
  python manage.py export_dataset               # ekspor ke /tmp/yolo_dataset_export/
  python manage.py export_dataset --output /path/ke/folder
  python manage.py export_dataset --dry-run     # tampilkan statistik tanpa menulis file
"""

import os
import shutil
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from geoai_app.models import JenisKerusakan, LaporanJalan, ValidasiAI

# Pemetaan JenisKerusakan → class_id YOLOv8
KELAS_MAP = {
    JenisKerusakan.RETAK:    0,
    JenisKerusakan.LUBANG:   1,
    JenisKerusakan.DEGRADASI: 2,
}

NAMA_KELAS = ['retak', 'lubang', 'degradasi']


class Command(BaseCommand):
    help = 'Ekspor laporan tervalidasi ke dataset YOLOv8 (images/ + labels/ + data.yaml)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output',
            type=str,
            default=str(Path(settings.BASE_DIR) / 'exports' / 'yolo_dataset'),
            help='Folder tujuan output dataset (default: <BASE_DIR>/exports/yolo_dataset/)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Tampilkan statistik tanpa menulis file',
        )
        parser.add_argument(
            '--zip',
            action='store_true',
            help='Kompres output menjadi file ZIP setelah ekspor',
        )

    def handle(self, *args, **options):
        output_dir = Path(options['output'])
        dry_run    = options['dry_run']

        # Query: hanya laporan dengan validasi BENAR atau KOREKSI yang punya foto
        qs = LaporanJalan.objects.filter(
            validasi_ai__in=[ValidasiAI.BENAR, ValidasiAI.KOREKSI]
        ).exclude(foto='').order_by('id')

        total = qs.count()
        self.stdout.write(f'Laporan tervalidasi ditemukan: {total}')

        if total == 0:
            self.stdout.write(self.style.WARNING('Tidak ada laporan untuk diekspor.'))
            return

        # Hitung statistik breakdown
        benar   = qs.filter(validasi_ai=ValidasiAI.BENAR).count()
        koreksi = qs.filter(validasi_ai=ValidasiAI.KOREKSI).count()
        tanpa_bbox = qs.filter(deteksi_boxes__isnull=True).count()

        self.stdout.write(f'  - Validasi BENAR  : {benar}')
        self.stdout.write(f'  - Validasi KOREKSI: {koreksi}')
        self.stdout.write(f'  - Tanpa bbox (pakai fallback full-image): {tanpa_bbox}')

        if dry_run:
            self.stdout.write(self.style.SUCCESS('[DRY RUN] Selesai — tidak ada file yang ditulis.'))
            return

        # Bersihkan dan buat direktori
        images_dir = output_dir / 'images'
        labels_dir = output_dir / 'labels'
        if output_dir.exists():
            shutil.rmtree(output_dir)
        images_dir.mkdir(parents=True)
        labels_dir.mkdir(parents=True)

        sukses = 0
        lewat  = 0

        for laporan in qs:
            # Tentukan label yang benar
            if laporan.validasi_ai == ValidasiAI.KOREKSI:
                jenis_label = laporan.jenis_koreksi
            else:
                jenis_label = laporan.jenis_kerusakan

            if not jenis_label or jenis_label not in KELAS_MAP:
                self.stdout.write(
                    self.style.WARNING(f'  [SKIP] Laporan #{laporan.id}: jenis label tidak diketahui.')
                )
                lewat += 1
                continue

            class_id = KELAS_MAP[jenis_label]

            # Salin foto asli
            try:
                foto_src = Path(settings.MEDIA_ROOT) / laporan.foto.name
                if not foto_src.exists():
                    self.stdout.write(
                        self.style.WARNING(f'  [SKIP] Laporan #{laporan.id}: file foto tidak ditemukan ({foto_src}).')
                    )
                    lewat += 1
                    continue

                ekstensi = foto_src.suffix.lower() or '.jpg'
                nama_file = f'{laporan.id}{ekstensi}'
                foto_dst = images_dir / nama_file
                shutil.copy2(foto_src, foto_dst)
            except Exception as e:
                self.stdout.write(self.style.WARNING(f'  [SKIP] Laporan #{laporan.id}: gagal salin foto — {e}'))
                lewat += 1
                continue

            # Buat file label .txt
            label_path = labels_dir / f'{laporan.id}.txt'
            baris_label = []

            if laporan.deteksi_boxes:
                # Pakai bbox tersimpan (format YOLOv8: class x_center y_center width height)
                for box in laporan.deteksi_boxes:
                    x1, y1, x2, y2 = box['x1'], box['y1'], box['x2'], box['y2']
                    x_center = (x1 + x2) / 2
                    y_center = (y1 + y2) / 2
                    width    = x2 - x1
                    height   = y2 - y1
                    baris_label.append(
                        f'{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}'
                    )
            else:
                # Fallback: full-image box (kurang ideal tapi tetap valid untuk klasifikasi)
                baris_label.append(f'{class_id} 0.500000 0.500000 1.000000 1.000000')

            label_path.write_text('\n'.join(baris_label), encoding='utf-8')
            sukses += 1

        # Tulis data.yaml
        yaml_path = output_dir / 'data.yaml'
        yaml_content = (
            f'path: ./\n'
            f'train: images\n'
            f'val: images\n'
            f'\n'
            f'nc: {len(NAMA_KELAS)}\n'
            f'names: {NAMA_KELAS}\n'
        )
        yaml_path.write_text(yaml_content, encoding='utf-8')

        self.stdout.write(self.style.SUCCESS(
            f'\nEkspor selesai: {sukses} sampel berhasil, {lewat} dilewati.'
        ))
        self.stdout.write(f'Output: {output_dir}')

        if options['zip']:
            zip_path = output_dir.with_suffix('.zip')
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for f in output_dir.rglob('*'):
                    zf.write(f, f.relative_to(output_dir.parent))
            self.stdout.write(self.style.SUCCESS(f'ZIP: {zip_path}'))
