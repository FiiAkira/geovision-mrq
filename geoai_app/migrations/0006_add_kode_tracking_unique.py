from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('geoai_app', '0005_populate_kode_tracking'),
    ]

    operations = [
        migrations.AlterField(
            model_name='laporanjalan',
            name='kode_tracking',
            field=models.CharField(
                blank=True,
                db_index=True,
                max_length=20,
                unique=True,
                verbose_name='Kode Tracking',
            ),
        ),
    ]
