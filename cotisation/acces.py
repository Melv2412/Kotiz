"""Contrôle d'accès par cotisation : membre (consultation) et gestionnaire (écriture, exports)."""
from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import redirect

from .models import Action

ESSAIS_MAX = 5
BLOCAGE_SECONDES = 300

MEMBRE = 'membre'
GESTION = 'gestion'


def _empreinte(code_hache):
    # Liée au code actuel : changer le code déconnecte les anciennes sessions.
    return code_hache[-24:]


def est_gestionnaire(request, cotisation):
    return request.session.get(f'gestionnaire_{cotisation.pk}') == _empreinte(cotisation.pin_code)


def est_membre(request, cotisation):
    if not cotisation.code_membre or est_gestionnaire(request, cotisation):
        return True
    return request.session.get(f'membre_{cotisation.pk}') == _empreinte(cotisation.code_membre)


def ouvrir_gestion(request, cotisation, auteur=''):
    request.session.cycle_key()
    request.session[f'gestionnaire_{cotisation.pk}'] = _empreinte(cotisation.pin_code)
    request.session[f'auteur_{cotisation.pk}'] = auteur[:50]


def ouvrir_membre(request, cotisation):
    request.session.cycle_key()
    request.session[f'membre_{cotisation.pk}'] = _empreinte(cotisation.code_membre)


def fermer(request, cotisation):
    for prefixe in ('gestionnaire', 'membre', 'auteur'):
        request.session.pop(f'{prefixe}_{cotisation.pk}', None)


def _cle_essais(request, cotisation):
    return f"essais:{cotisation.pk}:{request.META.get('REMOTE_ADDR', '')}"


def essais_restants(request, cotisation):
    return max(ESSAIS_MAX - cache.get(_cle_essais(request, cotisation), 0), 0)


def noter_echec(request, cotisation):
    # Compteur côté serveur : effacer les cookies ne le remet pas à zéro.
    cle = _cle_essais(request, cotisation)
    cache.set(cle, cache.get(cle, 0) + 1, BLOCAGE_SECONDES)


def oublier_echecs(request, cotisation):
    cache.delete(_cle_essais(request, cotisation))


def controle(request, cotisation, role=MEMBRE, ecriture=False):
    """Retourne une redirection si l'accès est refusé, sinon None."""
    if role == GESTION and not est_gestionnaire(request, cotisation):
        messages.error(request, "Accès réservé au gestionnaire.")
        return redirect('cotisation_acces', c_pk=cotisation.pk)
    if role == MEMBRE and not est_membre(request, cotisation):
        return redirect('cotisation_acces', c_pk=cotisation.pk)
    if ecriture and cotisation.est_cloturee:
        messages.warning(request, "Cette cotisation est clôturée. Rouvrez-la pour la modifier.")
        return redirect('dashboard_cotisation', c_pk=cotisation.pk)
    return None


def journaliser(request, cotisation, texte):
    Action.objects.create(
        cotisation=cotisation,
        auteur=request.session.get(f'auteur_{cotisation.pk}', ''),
        texte=texte[:255],
    )
