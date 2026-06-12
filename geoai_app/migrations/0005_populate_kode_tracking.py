import secrets
from django.db import migrations
from django.utils import timezone


def populate_kode_tracking(apps, schema_editor):
    LaporanJalan = apps.get_model('geoai_app', 'LaporanJalan')
    existing_kodes = set(
        LaporanJalan.objects.exclude(kode_tracking='').values_list('kode_tracking', flat=True)
    )
    tahun = timezone.now().year
    to_update = []
    for lap in LaporanJalan.objects.filter(kode_tracking=''):
        while True:
            kode = f"GVM-{tahun}-{secrets.token_hex(3).upper()}"
            if kode not in existing_kodes:
                existing_kodes.add(kode)
                break
        lap.kode_tracking = kode
        to_update.append(lap)
    if to_update:
        LaporanJalan.objects.bulk_update(to_update, ['kode_tracking'])


class Migration(migrations.Migration):

    dependencies = [
        ('geoai_app', '0004_laporanjalan_divalidasi_oleh_and_more'),
    ]

    operations = [
        migrations.RunPython(populate_kode_tracking, migrations.RunPython.noop),
    ]
