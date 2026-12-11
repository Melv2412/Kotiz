from django.contrib.auth.hashers import identify_hasher, make_password
from django.db import migrations


def hacher(apps, schema_editor):
    Cotisation = apps.get_model('cotisation', 'Cotisation')
    for cotisation in Cotisation.objects.all():
        try:
            identify_hasher(cotisation.pin_code)
        except ValueError:
            cotisation.pin_code = make_password(cotisation.pin_code)
            cotisation.save(update_fields=['pin_code'])


class Migration(migrations.Migration):

    dependencies = [('cotisation', '0006_gestion_complete')]

    operations = [migrations.RunPython(hacher, migrations.RunPython.noop)]
