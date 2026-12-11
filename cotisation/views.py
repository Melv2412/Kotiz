import csv
import mimetypes
from datetime import date, datetime

from django.contrib import messages
from django.db import transaction
from django.db.models import ProtectedError, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import acces, services
from .acces import GESTION, controle, journaliser
from .forms import (CotisationForm, DepenseForm, ExemptionForm, PaiementForm, PaiementParticipantForm,
                    ParticipantForm)
from .models import SEMAINE, Cotisation, Depense, Exemption, Paiement, Participant, PauseGlobale, lundi_de
from .pdf_exports import build_caisse_pdf, build_etat_semaine_pdf, build_mouvements_pdf, build_participant_pdf
from .templatetags.cotisation_extras import fcfa


def _rendre(request, gabarit, cotisation, section, **contexte):
    gestion = bool(cotisation) and acces.est_gestionnaire(request, cotisation)
    contexte.update({
        'cotisation': cotisation,
        'section': section,
        'is_gestionnaire': gestion,
        'peut_ecrire': gestion and not cotisation.est_cloturee,
    })
    return render(request, f'cotisation/{gabarit}.html', contexte)


def _formulaire(request, cotisation, section, form, titre, bouton, retour, **contexte):
    return _rendre(request, 'formulaire', cotisation, section, form=form, titre=titre, bouton=bouton,
                   retour=retour, **contexte)


def _cotisation(pk):
    return get_object_or_404(Cotisation, pk=pk)


def _participant(pk):
    participant = get_object_or_404(Participant.objects.select_related('cotisation'), pk=pk,
                                    cotisation__isnull=False)
    return participant, participant.cotisation


def _parse_date(value):
    try:
        return datetime.strptime(value or '', "%Y-%m-%d").date()
    except ValueError:
        return None


def _url(name, **kwargs):
    return reverse(name, kwargs=kwargs)


# ── Cotisations ────────────────────────────────────────────────────────────

def cotisations_liste(request):
    cotisations = Cotisation.objects.prefetch_related('participants')
    return render(request, 'cotisation/cotisations_liste.html', {
        'ouvertes': [c for c in cotisations if not c.est_cloturee],
        'cloturees': [c for c in cotisations if c.est_cloturee],
    })


def cotisation_creer(request):
    source = None
    depuis = request.GET.get('depuis', '')
    if depuis.isdigit():
        source = _cotisation(depuis)
        if (refus := controle(request, source, GESTION)):
            return refus
    actifs = source.participants.filter(actif=True) if source else []

    if request.method == 'POST':
        form = CotisationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                cotisation = form.save()
                if source and request.POST.get('reprendre'):
                    Participant.objects.bulk_create([
                        Participant(cotisation=cotisation, nom=p.nom, telephone=p.telephone) for p in actifs
                    ])
            acces.ouvrir_gestion(request, cotisation)
            journaliser(request, cotisation, "Cotisation créée")
            messages.success(request, f"Cotisation « {cotisation.nom} » créée.")
            return redirect('dashboard_cotisation', c_pk=cotisation.pk)
    else:
        initial = {'date_depart': date.today(), 'montant_hebdo': 500, 'type_cotisation': Cotisation.TYPE_FIXE}
        if source:
            initial.update(montant_hebdo=source.montant_hebdo, type_cotisation=source.type_cotisation,
                           theme=source.theme)
        form = CotisationForm(initial=initial)
    return _formulaire(request, None, '', form, "Nouvelle cotisation", "Créer la cotisation",
                       _url('cotisations_liste'), source=source, nb_a_reprendre=len(actifs), champs_type=True)


def cotisation_acces(request, c_pk):
    cotisation = _cotisation(c_pk)
    erreur = None
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'visiteur' and not cotisation.code_membre:
            return redirect('dashboard_cotisation', c_pk=cotisation.pk)
        if action in ('membre', 'gestionnaire'):
            if not acces.essais_restants(request, cotisation):
                erreur = "Trop d'essais. Réessayez dans quelques minutes."
            elif action == 'gestionnaire' and cotisation.verifier_pin(request.POST.get('code', '').strip()):
                acces.oublier_echecs(request, cotisation)
                acces.ouvrir_gestion(request, cotisation, request.POST.get('auteur', '').strip())
                messages.success(request, "Mode gestionnaire activé.")
                return redirect('dashboard_cotisation', c_pk=cotisation.pk)
            elif action == 'membre' and cotisation.verifier_code_membre(request.POST.get('code', '').strip()):
                acces.oublier_echecs(request, cotisation)
                acces.ouvrir_membre(request, cotisation)
                return redirect('dashboard_cotisation', c_pk=cotisation.pk)
            else:
                acces.noter_echec(request, cotisation)
                restants = acces.essais_restants(request, cotisation)
                erreur = "Code incorrect." + (f" {restants} essai(s) restant(s)." if restants
                                              else " Accès bloqué 5 minutes.")
    return render(request, 'cotisation/cotisation_acces.html', {'c': cotisation, 'erreur': erreur})


@require_POST
def cotisation_logout(request, c_pk):
    cotisation = _cotisation(c_pk)
    acces.fermer(request, cotisation)
    messages.info(request, "Vous avez quitté le mode gestionnaire.")
    return redirect('cotisation_acces', c_pk=cotisation.pk)


def dashboard(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation)):
        return refus

    numero, lundi, dimanche = cotisation.semaine_courante()
    lignes = services.membres_avec_statut(cotisation)
    actifs = [x for x in lignes if x['participant'].actif]
    entre, depense, solde = services.totaux_caisse(cotisation)
    nb_retard = sum(1 for x in actifs if x['statut_code'] == 'retard')
    relance = services.message_groupe(cotisation, actifs)

    return _rendre(
        request, 'dashboard', cotisation, 'accueil',
        actifs=actifs,
        anciens=[x for x in lignes if not x['participant'].actif],
        semaine_numero=numero, semaine_lundi=lundi, semaine_dimanche=dimanche,
        total_collecte=entre, solde=solde,
        total_du=sum(x['montant_du'] for x in actifs),
        nb_retard=nb_retard,
        nb_a_jour=len(actifs) - nb_retard,
        pause=cotisation.pause_active(),
        message_relance=relance,
        lien_relance=services.lien_whatsapp(relance) if relance else '',
    )


def cotisation_reglages(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus

    if request.method == 'POST':
        if cotisation.est_cloturee:
            return controle(request, cotisation, GESTION, ecriture=True)
        form = CotisationForm(request.POST, instance=cotisation)
        if form.is_valid():
            champs = [form.fields[n].label.replace(' (facultatif)', '') for n in form.changed_data]
            form.save()
            acces.ouvrir_gestion(request, cotisation, request.session.get(f'auteur_{cotisation.pk}', ''))
            effet = form.nouveau_tarif_le
            if champs:
                detail = f" (nouveau montant à partir du {effet:%d/%m/%Y})" if effet else ""
                journaliser(request, cotisation, "Réglages modifiés : " + ", ".join(champs) + detail)
            messages.success(request, "Réglages enregistrés." + (
                f" Le nouveau montant s'applique à partir du {effet:%d/%m/%Y}." if effet else ""))
            return redirect('cotisation_reglages', c_pk=cotisation.pk)
        cotisation.refresh_from_db()
    else:
        form = CotisationForm(instance=cotisation)
    return _rendre(request, 'reglages', cotisation, 'reglages', form=form, pause=cotisation.pause_active())


def cotisation_historique(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    return _rendre(request, 'historique', cotisation, 'reglages', actions=cotisation.actions.all()[:200])


@require_POST
def cotisation_pause(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    if cotisation.est_libre:
        messages.info(request, "Une cotisation libre n'a pas de délai : rien à mettre en pause.")
    elif not cotisation.pause_active():
        PauseGlobale.objects.create(cotisation=cotisation)
        journaliser(request, cotisation, "Pause générale démarrée")
        messages.success(request, "Cotisation mise en pause pour tout le monde.")
    return redirect('dashboard_cotisation', c_pk=cotisation.pk)


@require_POST
def cotisation_reprise(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    pause = cotisation.pause_active()
    if pause:
        pause.date_fin = date.today()
        pause.save()
        journaliser(request, cotisation, "Pause générale terminée")
        messages.success(request, "Cotisation relancée pour tout le monde.")
    return redirect('dashboard_cotisation', c_pk=cotisation.pk)


@require_POST
def cotisation_cloturer(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    cotisation.cloturee_le = date.today()
    cotisation.save(update_fields=['cloturee_le'])
    journaliser(request, cotisation, "Cotisation clôturée")
    messages.success(request, "Cotisation clôturée. Les comptes sont figés.")
    return redirect('dashboard_cotisation', c_pk=cotisation.pk)


@require_POST
def cotisation_rouvrir(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    if cotisation.est_cloturee:
        # La période fermée ne doit pas devenir une dette : elle est enregistrée comme pause.
        # La semaine de clôture a déjà été comptée : la pause commence la semaine suivante.
        debut = lundi_de(cotisation.cloturee_le) + SEMAINE
        if not cotisation.est_libre and not cotisation.pause_active() and debut < lundi_de(date.today()):
            PauseGlobale.objects.create(cotisation=cotisation, date_debut=debut, date_fin=date.today())
        cotisation.cloturee_le = None
        cotisation.save(update_fields=['cloturee_le'])
        journaliser(request, cotisation, "Cotisation rouverte")
        messages.success(request, "Cotisation rouverte.")
    return redirect('dashboard_cotisation', c_pk=cotisation.pk)


# ── Participants ───────────────────────────────────────────────────────────

def participant_detail(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation)):
        return refus
    paiements = participant.paiements.all()
    for p in paiements:
        p.participant = participant
    code, n = participant.statut()
    du = participant.montant_du()
    relance = services.message_relance(participant, du, n) if du else ''
    return _rendre(
        request, 'participant_detail', cotisation, 'accueil',
        participant=participant,
        paiements=paiements,
        exemptions=participant.exemptions.all(),
        bande=participant.bande_semaines(),
        statut_code=code, statut_n=n, montant_du=du,
        total_paye=participant.total_paye(),
        semaines_dues=participant.semaines_dues(),
        semaines_payees=participant.semaines_payees(),
        message_relance=relance,
        lien_relance=services.lien_whatsapp(relance, participant.telephone) if relance else '',
    )


def participant_ajouter(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    form = ParticipantForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        participant = form.save(commit=False)
        participant.cotisation = cotisation
        participant.save()
        journaliser(request, cotisation, f"{participant.nom} ajouté")
        messages.success(request, f"{participant.nom} a été ajouté.")
        return redirect('dashboard_cotisation', c_pk=cotisation.pk)
    note = '' if cotisation.est_libre else (
        f"Le nouveau participant devra toutes les semaines depuis le {cotisation.date_depart:%d/%m/%Y}.")
    return _formulaire(request, cotisation, 'accueil', form, "Ajouter un participant", "Ajouter",
                       _url('dashboard_cotisation', c_pk=cotisation.pk), note=note)


def participant_modifier(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    ancien = participant.nom
    form = ParticipantForm(request.POST or None, instance=participant)
    if request.method == 'POST' and form.is_valid():
        participant = form.save()
        detail = f" (avant : {ancien})" if ancien != participant.nom else ""
        journaliser(request, cotisation, f"Fiche de {participant.nom} modifiée{detail}")
        messages.success(request, "Fiche mise à jour.")
        return redirect('participant_detail', pk=participant.pk)
    return _formulaire(request, cotisation, 'accueil', form, "Modifier la fiche", "Enregistrer",
                       _url('participant_detail', pk=participant.pk))


@require_POST
def participant_supprimer(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    if participant.paiements.exists():
        messages.warning(request, "Ce participant a déjà payé : désactivez-le plutôt que de le supprimer.")
        return redirect('participant_detail', pk=participant.pk)
    nom = participant.nom
    try:
        participant.delete()
    except ProtectedError:
        messages.error(request, "Suppression impossible.")
        return redirect('participant_detail', pk=pk)
    journaliser(request, cotisation, f"{nom} supprimé")
    messages.success(request, f"{nom} a été supprimé.")
    return redirect('dashboard_cotisation', c_pk=cotisation.pk)


@require_POST
def participant_desactiver(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    if participant.actif:
        with transaction.atomic():
            participant.actif = False
            participant.save(update_fields=['actif'])
            Exemption.objects.create(participant=participant, motif="A quitté le groupe", sortie=True)
        journaliser(request, cotisation, f"{participant.nom} désactivé")
        messages.success(request, f"{participant.nom} ne doit plus de nouvelles semaines.")
    return redirect('participant_detail', pk=participant.pk)


@require_POST
def participant_reactiver(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    if not participant.actif:
        with transaction.atomic():
            participant.actif = True
            participant.save(update_fields=['actif'])
            participant.exemptions.filter(sortie=True, date_fin__isnull=True).update(date_fin=date.today())
        journaliser(request, cotisation, f"{participant.nom} réactivé")
        messages.success(request, f"{participant.nom} a rejoint le groupe à nouveau.")
    return redirect('participant_detail', pk=participant.pk)


def exemption_ajouter(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    retour = _url('participant_detail', pk=participant.pk)
    if cotisation.est_libre or not participant.actif:
        return redirect(retour)
    form = ExemptionForm(request.POST or None, initial={'date_debut': date.today()})
    if request.method == 'POST' and form.is_valid():
        exemption = form.save(commit=False)
        exemption.participant = participant
        exemption.save()
        journaliser(request, cotisation,
                    f"Pause individuelle de {participant.nom} à partir du {exemption.date_debut:%d/%m/%Y}")
        messages.success(request, f"Pause enregistrée pour {participant.nom}.")
        return redirect(retour)
    return _formulaire(request, cotisation, 'accueil', form, f"Pause de {participant.nom}",
                       "Enregistrer la pause", retour,
                       note="Les semaines de cette période ne seront pas dues. Les autres membres ne changent pas.")


@require_POST
def exemption_terminer(request, pk):
    exemption = get_object_or_404(Exemption, pk=pk, sortie=False)
    participant, cotisation = _participant(exemption.participant_id)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    if not exemption.date_fin or exemption.date_fin > date.today():
        exemption.date_fin = max(date.today(), exemption.date_debut)
        exemption.save(update_fields=['date_fin'])
        journaliser(request, cotisation, f"Pause individuelle de {participant.nom} terminée")
        messages.success(request, f"{participant.nom} reprend la cotisation.")
    return redirect('participant_detail', pk=participant.pk)


@require_POST
def exemption_supprimer(request, pk):
    exemption = get_object_or_404(Exemption, pk=pk, sortie=False)
    participant, cotisation = _participant(exemption.participant_id)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    exemption.delete()
    journaliser(request, cotisation, f"Pause individuelle de {participant.nom} supprimée")
    messages.success(request, "Pause supprimée.")
    return redirect('participant_detail', pk=participant.pk)


# ── Paiements ──────────────────────────────────────────────────────────────

def _formulaire_paiement(request, cotisation, form, titre, bouton, retour, participant=None):
    return _formulaire(request, cotisation, 'paiements', form, titre, bouton, retour, participant=participant,
                       montants_rapides=[] if cotisation.est_libre else
                       [(n, cotisation.montant_hebdo * n) for n in (1, 2, 4, 8)])


def paiement_ajouter(request, participant_pk=None, c_pk=None):
    if participant_pk:
        participant, cotisation = _participant(participant_pk)
    else:
        participant, cotisation = None, _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus

    donnees = request.POST or None
    initial = {'date_paiement': date.today()}
    if participant:
        form = PaiementParticipantForm(donnees, initial=initial)
        retour = _url('participant_detail', pk=participant.pk)
    else:
        form = PaiementForm(donnees, initial=initial, cotisation=cotisation)
        retour = _url('dashboard_cotisation', c_pk=cotisation.pk)

    if request.method == 'POST' and form.is_valid():
        paiement = form.save(commit=False)
        if participant:
            paiement.participant = participant
        paiement.save()
        nom = paiement.participant.nom
        journaliser(request, cotisation, f"Paiement de {fcfa(paiement.montant)} F pour {nom}")
        messages.success(request, f"Paiement de {fcfa(paiement.montant)} F enregistré pour {nom}.")
        return redirect(retour)
    return _formulaire_paiement(request, cotisation, form, "Nouveau paiement", "Enregistrer le paiement",
                                retour, participant)


def paiement_modifier(request, pk):
    paiement = get_object_or_404(Paiement, pk=pk)
    participant, cotisation = _participant(paiement.participant_id)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    ancien = paiement.montant
    form = PaiementParticipantForm(request.POST or None, instance=paiement)
    retour = _url('participant_detail', pk=participant.pk)
    if request.method == 'POST' and form.is_valid():
        paiement = form.save()
        journaliser(request, cotisation, f"Paiement de {participant.nom} corrigé : {fcfa(ancien)} F → "
                                         f"{fcfa(paiement.montant)} F au {paiement.date_paiement:%d/%m/%Y}")
        messages.success(request, "Paiement corrigé.")
        return redirect(retour)
    return _formulaire_paiement(request, cotisation, form, "Modifier le paiement", "Enregistrer", retour,
                                participant)


@require_POST
def paiement_supprimer(request, pk):
    paiement = get_object_or_404(Paiement, pk=pk)
    participant, cotisation = _participant(paiement.participant_id)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    montant = paiement.montant
    paiement.delete()
    journaliser(request, cotisation, f"Paiement de {fcfa(montant)} F de {participant.nom} annulé")
    messages.success(request, f"Paiement de {fcfa(montant)} F annulé pour {participant.nom}.")
    suivant = request.POST.get('next')
    if suivant and url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return redirect(suivant)
    return redirect('participant_detail', pk=participant.pk)


def journal_paiements(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation)):
        return refus
    paiements = Paiement.objects.filter(participant__cotisation=cotisation).select_related('participant')
    total = paiements.aggregate(t=Sum('montant'))['t'] or 0
    return _rendre(request, 'journal_paiements', cotisation, 'paiements', paiements=paiements,
                   total_paiements=total)


# ── Caisse et dépenses ─────────────────────────────────────────────────────

def caisse(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation)):
        return refus
    entre, depense, solde = services.totaux_caisse(cotisation)
    return _rendre(request, 'caisse', cotisation, 'caisse',
                   total_entre=entre, total_depense=depense, solde=solde,
                   evolution=services.evolution_caisse(cotisation),
                   categories=services.depenses_par_categorie(cotisation))


def depenses(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation)):
        return refus
    toutes = Depense.objects.filter(cotisation=cotisation)
    total = toutes.aggregate(t=Sum('montant'))['t'] or 0
    return _rendre(request, 'depenses', cotisation, 'depenses', depenses=toutes, total_depense=total)


def depense_ajouter(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    form = DepenseForm(request.POST or None, request.FILES or None, initial={'date': date.today()})
    retour = _url('depenses_cotisation', c_pk=cotisation.pk)
    if request.method == 'POST' and form.is_valid():
        d = form.save(commit=False)
        d.cotisation = cotisation
        d.save()
        journaliser(request, cotisation, f"Dépense de {fcfa(d.montant)} F : {d.description}")
        messages.success(request, f"Dépense de {fcfa(d.montant)} F enregistrée.")
        return redirect(retour)
    return _formulaire(request, cotisation, 'depenses', form, "Nouvelle dépense", "Enregistrer la dépense", retour)


def depense_modifier(request, pk):
    depense = get_object_or_404(Depense, pk=pk, cotisation__isnull=False)
    cotisation = depense.cotisation
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    ancien_fichier = depense.justificatif.name
    form = DepenseForm(request.POST or None, request.FILES or None, instance=depense)
    retour = _url('depenses_cotisation', c_pk=cotisation.pk)
    if request.method == 'POST' and form.is_valid():
        d = form.save()
        if ancien_fichier and ancien_fichier != d.justificatif.name:
            d.justificatif.storage.delete(ancien_fichier)
        journaliser(request, cotisation, f"Dépense « {d.description} » modifiée ({fcfa(d.montant)} F)")
        messages.success(request, "Dépense mise à jour.")
        return redirect(retour)
    return _formulaire(request, cotisation, 'depenses', form, "Modifier la dépense", "Enregistrer", retour,
                       fichier_actuel=_url('depense_justificatif', pk=depense.pk) if ancien_fichier else '')


@require_POST
def depense_supprimer(request, pk):
    depense = get_object_or_404(Depense, pk=pk, cotisation__isnull=False)
    cotisation = depense.cotisation
    if (refus := controle(request, cotisation, GESTION, ecriture=True)):
        return refus
    montant, description = depense.montant, depense.description
    if depense.justificatif:
        depense.justificatif.delete(save=False)
    depense.delete()
    journaliser(request, cotisation, f"Dépense « {description} » de {fcfa(montant)} F annulée")
    messages.success(request, f"Dépense de {fcfa(montant)} F annulée.")
    return redirect('depenses_cotisation', c_pk=cotisation.pk)


def depense_justificatif(request, pk):
    depense = get_object_or_404(Depense, pk=pk, cotisation__isnull=False)
    if (refus := controle(request, depense.cotisation, GESTION)):
        return refus
    if not depense.justificatif:
        raise Http404
    try:
        fichier = depense.justificatif.open('rb')
    except FileNotFoundError:
        raise Http404
    type_mime = mimetypes.guess_type(depense.justificatif.name)[0] or 'application/octet-stream'
    return FileResponse(fichier, content_type=type_mime)


# ── Exports (gestionnaire uniquement) ──────────────────────────────────────

def export_etat_semaine_pdf(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    numero, lundi, dimanche = cotisation.semaine_courante()
    actifs = [x for x in services.membres_avec_statut(cotisation) if x['participant'].actif]
    entre = services.totaux_caisse(cotisation)[0]
    return build_etat_semaine_pdf(cotisation, numero, lundi, dimanche, entre, actifs)


def export_participant_pdf(request, pk):
    participant, cotisation = _participant(pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    code, n = participant.statut()
    return build_participant_pdf(
        participant=participant, cotisation=cotisation, statut_code=code, statut_n=n,
        total_paye=participant.total_paye(), semaines_dues=participant.semaines_dues(),
        semaines_payees=participant.semaines_payees(), montant_du=participant.montant_du(),
        paiements=participant.paiements.all(),
    )


def export_caisse_pdf(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    date_debut = _parse_date(request.GET.get('date_debut'))
    date_fin = _parse_date(request.GET.get('date_fin'))
    paiements = Paiement.objects.filter(participant__cotisation=cotisation)
    liste = Depense.objects.filter(cotisation=cotisation)
    if date_debut:
        paiements = paiements.filter(date_paiement__gte=date_debut)
        liste = liste.filter(date__gte=date_debut)
    if date_fin:
        paiements = paiements.filter(date_paiement__lte=date_fin)
        liste = liste.filter(date__lte=date_fin)
    entre = paiements.aggregate(t=Sum('montant'))['t'] or 0
    sorti = liste.aggregate(t=Sum('montant'))['t'] or 0
    return build_caisse_pdf(cotisation, entre, sorti, entre - sorti, liste, date_debut, date_fin)


def export_mouvements_pdf(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    paiements = Paiement.objects.filter(participant__cotisation=cotisation).select_related('participant')
    return build_mouvements_pdf(cotisation, paiements, Depense.objects.filter(cotisation=cotisation))


def _cellule(valeur):
    # Empêche un texte saisi d'être exécuté comme formule par le tableur.
    if isinstance(valeur, str) and valeur.startswith(('=', '+', '-', '@', '\t', '\r')):
        return "'" + valeur
    return valeur


def _csv(nom, entetes, lignes):
    reponse = HttpResponse(content_type='text/csv; charset=utf-8')
    reponse['Content-Disposition'] = f'attachment; filename="{nom}_{date.today():%Y-%m-%d}.csv"'
    reponse.write('﻿')  # Excel reconnaît ainsi l'UTF-8
    ecrivain = csv.writer(reponse, delimiter=';')
    ecrivain.writerow(entetes)
    ecrivain.writerows([[_cellule(v) for v in ligne] for ligne in lignes])
    return reponse


def export_journal_csv(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    categories = dict(Depense.CATEGORIES)
    lignes = [(p.date_paiement, 'Paiement', p.participant.nom, '', p.montant)
              for p in Paiement.objects.filter(participant__cotisation=cotisation).select_related('participant')]
    lignes += [(d.date, 'Dépense', d.description, categories.get(d.categorie, ''), -d.montant)
               for d in Depense.objects.filter(cotisation=cotisation)]
    lignes.sort(key=lambda x: x[0], reverse=True)
    return _csv('journal', ['Date', 'Type', 'Participant ou motif', 'Catégorie', 'Montant FCFA'],
                [(f'{j:%d/%m/%Y}', *reste) for j, *reste in lignes])


def export_membres_csv(request, c_pk):
    cotisation = _cotisation(c_pk)
    if (refus := controle(request, cotisation, GESTION)):
        return refus
    statuts = {'jour': 'À jour', 'avance': "En avance", 'retard': 'En retard', 'libre': 'Libre'}
    lignes = [(x['participant'].nom, x['participant'].telephone, 'Oui' if x['participant'].actif else 'Non',
               x['total_paye'], statuts[x['statut_code']], x['statut_n'], x['montant_du'])
              for x in services.membres_avec_statut(cotisation)]
    return _csv('membres', ['Nom', 'Téléphone', 'Actif', 'Total payé FCFA', 'Statut', 'Semaines d\'écart',
                            'Reste dû FCFA'], lignes)
