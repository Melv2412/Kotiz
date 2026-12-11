from django.contrib import admin

from .models import Action, AncienTarif, Cotisation, Depense, Exemption, Paiement, Participant, PauseGlobale

admin.site.register([Cotisation, Participant, Paiement, Depense, PauseGlobale, Exemption, Action, AncienTarif])
