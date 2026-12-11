"""Calculs et textes dérivés, sans dépendance à la requête."""
from datetime import timedelta
from urllib.parse import quote

from django.db.models import Sum

from .models import SEMAINE, Depense, Paiement, lundi_de
from .templatetags.cotisation_extras import fcfa


def bande_resumee(bande, taille=14):
    """Version courte pour les listes : une pause de plusieurs semaines tient dans une seule case."""
    resume = []
    for case in bande:
        if case['etat'] in ('pause', 'exempt') and resume and resume[-1]['etat'] == case['etat']:
            continue
        resume.append(case)
    return resume[-taille:]


def membres_avec_statut(cotisation):
    """Tous les participants avec leurs chiffres, triés par total payé."""
    participants = cotisation.participants.annotate(total_annote=Sum('paiements__montant')).prefetch_related('exemptions')
    lignes = []
    for p in participants:
        p.cotisation = cotisation  # partage le cache des pauses
        code, n = p.statut()
        bande = p.bande_semaines()
        lignes.append({
            'participant': p,
            'total_paye': p.total_paye(),
            'statut_code': code,
            'statut_n': n,
            'montant_du': p.montant_du(),
            'bande': bande_resumee(bande),
        })
    lignes.sort(key=lambda x: (-x['total_paye'], x['participant'].nom))
    return lignes


def totaux_caisse(cotisation):
    entre = Paiement.objects.filter(participant__cotisation=cotisation).aggregate(t=Sum('montant'))['t'] or 0
    depense = Depense.objects.filter(cotisation=cotisation).aggregate(t=Sum('montant'))['t'] or 0
    return entre, depense, entre - depense


def evolution_caisse(cotisation, limite=52):
    """Solde à la fin de chaque semaine où la caisse a existé."""
    mouvements = [(d, m) for d, m in Paiement.objects.filter(participant__cotisation=cotisation)
                  .values_list('date_paiement', 'montant')]
    mouvements += [(d, -m) for d, m in Depense.objects.filter(cotisation=cotisation).values_list('date', 'montant')]
    if not mouvements:
        return []
    par_semaine = {}
    for jour, montant in mouvements:
        entree, sortie = par_semaine.get(lundi_de(jour), (0, 0))
        if montant >= 0:
            entree += montant
        else:
            sortie -= montant
        par_semaine[lundi_de(jour)] = (entree, sortie)

    courant, dernier = min(par_semaine), max(max(par_semaine), lundi_de(cotisation.date_reference()))
    solde, points = 0, []
    while courant <= dernier:
        entree, sortie = par_semaine.get(courant, (0, 0))
        solde += entree - sortie
        points.append({'semaine': courant.strftime('%d/%m/%y'), 'entrees': entree, 'sorties': sortie, 'solde': solde})
        courant += SEMAINE
    return points[-limite:]


def depenses_par_categorie(cotisation):
    libelles = dict(Depense.CATEGORIES)
    lignes = list(Depense.objects.filter(cotisation=cotisation).order_by()
                  .values('categorie').annotate(total=Sum('montant')).order_by('-total'))
    maximum = lignes[0]['total'] if lignes else 0
    return [{'libelle': libelles.get(x['categorie'], x['categorie']), 'total': x['total'],
             'pct': round(100 * x['total'] / maximum) if maximum else 0} for x in lignes]


def numero_whatsapp(telephone):
    chiffres = ''.join(c for c in telephone if c.isdigit())
    if telephone.strip().startswith('+'):
        return chiffres
    if chiffres.startswith('00'):
        return chiffres[2:]
    if len(chiffres) == 10:  # numéro ivoirien à 10 chiffres
        return '225' + chiffres
    return chiffres


def lien_whatsapp(texte, telephone=''):
    return f"https://wa.me/{numero_whatsapp(telephone)}?text={quote(texte)}"


def message_relance(participant, montant, semaines):
    return (f"Salut {participant.nom}, pour la cotisation « {participant.cotisation.nom} » "
            f"il reste {fcfa(montant)} F à régler ({semaines} semaine{'s' if semaines > 1 else ''}). Merci.")


def message_groupe(cotisation, lignes):
    retards = sorted((x for x in lignes if x['montant_du']), key=lambda x: -x['montant_du'])
    if not retards:
        return ''
    dimanche = cotisation.semaine_courante()[1] + timedelta(days=6)
    corps = "\n".join(
        f"• {x['participant'].nom} : {fcfa(x['montant_du'])} F ({x['statut_n']} sem.)" for x in retards
    )
    total = sum(x['montant_du'] for x in retards)
    return (f"Cotisation « {cotisation.nom} », point au {dimanche.strftime('%d/%m')}\n"
            f"{corps}\nTotal attendu : {fcfa(total)} F")
