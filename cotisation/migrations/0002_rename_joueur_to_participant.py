from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('cotisation', '0001_initial'),
    ]

    operations = [
        migrations.RenameModel(old_name='Joueur', new_name='Participant'),
        migrations.RenameField(model_name='paiement', old_name='joueur', new_name='participant'),
    ]
