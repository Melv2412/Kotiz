import uuid
from datetime import date, timedelta
from pathlib import Path

from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.db import models

SEMAINE = timedelta(weeks=1)


def lundi_de(jour):
    return jour - timedelta(days=jour.weekday())


def _est_hache(valeur):
    try:
        identify_hasher(valeur)
    except ValueError:
        return False
    return True


def _semaines_couvertes_par(periodes, jusqu_a):
    """Lundis neutralisés par des périodes (date_debut, date_fin).

    La semaine de la date de fin est de nouveau due. Une période ouverte
    couvre jusqu'à la semaine de référence incluse.
    """
    lundis = set()
    for periode in periodes:
        courant = lundi_de(periode.date_debut)
        fin = lundi_de(periode.date_fin) if periode.date_fin else lundi_de(jusqu_a) + SEMAINE
        while courant < fin:
            lundis.add(courant)
            courant += SEMAINE
    return lundis


class Cotisation(models.Model):
    TYPE_FIXE = 'fixe'
    TYPE_LIBRE = 'libre'
    TYPE_CHOICES = [
        (TYPE_FIXE, 'Fixe'),
        (TYPE_LIBRE, 'Libre'),
    ]

    THEMES = [
        ('basket', 'Basket'),
        ('sport', 'Sport'),
        ('neutre', 'Neutre'),
        ('entreprise', 'Entreprise'),
        ('tontine', 'Tontine'),
        ('association', 'Association'),
        ('evenement', 'Événement'),
    ]

    nom = models.CharField(max_length=100)
    type_cotisation = models.CharField(max_length=10, choices=TYPE_CHOICES, default=TYPE_FIXE)
    theme = models.CharField(max_length=20, choices=THEMES, default='basket')
    date_depart = models.DateField(default=date.today)
    montant_hebdo = models.PositiveIntegerField(default=500)
    # Les deux codes sont stockés hachés (voir save()).
    pin_code = models.CharField(max_length=128)
    code_membre = models.CharField(max_length=128, blank=True)
    cloturee_le = models.DateField(null=True, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']

    def __str__(self):
        if self.est_libre:
            return f"{self.nom} (libre)"
        return f"{self.nom} ({self.montant_hebdo} F/sem)"

    def save(self, *args, **kwargs):
        # Filet de sécurité : aucun code en clair en base, y compris depuis l'admin.
        for champ in ('pin_code', 'code_membre'):
            valeur = getattr(self, champ)
            if valeur and not _est_hache(valeur):
                setattr(self, champ, make_password(valeur))
        super().save(*args, **kwargs)

    def verifier_pin(self, saisie):
        return bool(self.pin_code) and check_password(saisie, self.pin_code)

    def verifier_code_membre(self, saisie):
        return bool(self.code_membre) and check_password(saisie, self.code_membre)

    @property
    def est_libre(self):
        return self.type_cotisation == self.TYPE_LIBRE

    @property
    def est_cloturee(self):
        return self.cloturee_le is not None

    def date_reference(self):
        """Aujourd'hui, ou la date de clôture : les comptes sont figés après clôture."""
        return min(date.today(), self.cloturee_le) if self.cloturee_le else date.today()

    def semaines_ecoulees(self):
        """Lundis de toutes les semaines depuis le départ jusqu'à la référence."""
        courant = lundi_de(self.date_depart)
        dernier = lundi_de(self.date_reference())
        semaines = []
        while courant <= dernier:
            semaines.append(courant)
            courant += SEMAINE
        return semaines

    def semaine_courante(self):
        lundi = lundi_de(self.date_reference())
        numero = (lundi - lundi_de(self.date_depart)).days // 7 + 1
        return numero, lundi, lundi + timedelta(days=6)

    def pause_active(self):
        return self.pauses.filter(date_fin__isnull=True).first()

    def a_commence(self):
        return self.date_reference() >= self.date_depart

    def lundis_en_pause(self):
        # Mis en cache : appelé une fois par participant sur le tableau de bord.
        if not hasattr(self, '_lundis_en_pause'):
            self._lundis_en_pause = _semaines_couvertes_par(self.pauses.all(), self.date_reference())
        return self._lundis_en_pause


class Participant(models.Model):
    cotisation = models.ForeignKey(Cotisation, on_delete=models.CASCADE, related_name='participants', null=True)
    nom = models.CharField(max_length=100)
    telephone = models.CharField(max_length=20, blank=True)
    actif = models.BooleanField(default=True)
    date_ajout = models.DateField(auto_now_add=True)

    class Meta:
        ordering = ['nom']

    def __str__(self):
        return self.nom

    def total_paye(self):
        # Valeur pré-calculée par annotate() quand disponible (évite une requête par participant).
        if hasattr(self, 'total_annote'):
            return self.total_annote or 0
        return self.paiements.aggregate(total=models.Sum('montant'))['total'] or 0

    def montant_hebdo(self):
        return self.cotisation.montant_hebdo if self.cotisation else 500

    @property
    def _sans_echeance(self):
        return self.cotisation is None or self.cotisation.est_libre

    def semaines_payees(self):
        if self._sans_echeance:
            return 0
        hebdo = self.montant_hebdo()
        return self.total_paye() // hebdo if hebdo > 0 else 0

    def semaines_neutralisees(self):
        reference = self.cotisation.date_reference()
        return self.cotisation.lundis_en_pause(), _semaines_couvertes_par(self.exemptions.all(), reference)

    def semaines_dues(self):
        if self._sans_echeance:
            return 0
        pauses, exemptions = self.semaines_neutralisees()
        return sum(1 for s in self.cotisation.semaines_ecoulees() if s not in pauses and s not in exemptions)

    def bande_semaines(self):
        """Une case par semaine : payee, retard, pause, exempt, puis les semaines payées d'avance."""
        if self._sans_echeance:
            return []
        pauses, exemptions = self.semaines_neutralisees()
        credit = self.semaines_payees()
        cases = []
        for lundi in self.cotisation.semaines_ecoulees():
            if lundi in pauses:
                etat = 'pause'
            elif lundi in exemptions:
                etat = 'exempt'
            elif credit > 0:
                etat = 'payee'
                credit -= 1
            else:
                etat = 'retard'
            cases.append({'lundi': lundi, 'etat': etat})
        suivant = lundi_de(self.cotisation.date_reference())
        suivant = max(suivant + SEMAINE, lundi_de(self.cotisation.date_depart))
        for _ in range(min(credit, 52)):
            cases.append({'lundi': suivant, 'etat': 'avance'})
            suivant += SEMAINE
        return cases

    def statut(self):
        """Retourne (code, n) : code = 'jour' | 'avance' | 'retard' | 'libre'"""
        if self.cotisation and self.cotisation.est_libre:
            return ('libre', 0)
        dues = self.semaines_dues()
        payees = self.semaines_payees()
        if payees > dues:
            return ('avance', payees - dues)
        if payees < dues:
            return ('retard', dues - payees)
        return ('jour', 0)

    def montant_du(self):
        code, n = self.statut()
        return n * self.montant_hebdo() if code == 'retard' else 0


class Exemption(models.Model):
    """Période pendant laquelle un participant précis ne doit rien."""
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name='exemptions')
    date_debut = models.DateField(default=date.today)
    date_fin = models.DateField(null=True, blank=True)
    motif = models.CharField(max_length=100, blank=True)
    sortie = models.BooleanField(default=False)  # créée par la désactivation du participant

    class Meta:
        ordering = ['-date_debut', '-pk']

    def __str__(self):
        return f"{self.participant.nom} exempté depuis le {self.date_debut}"


class Paiement(models.Model):
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name='paiements')
    montant = models.PositiveIntegerField()
    date_paiement = models.DateField(default=date.today)

    class Meta:
        ordering = ['-date_paiement', '-pk']

    def __str__(self):
        return f"{self.participant.nom} — {self.montant} F"

    def semaines_couvertes(self):
        """Nombre de semaines couvertes, ou None en cotisation libre (pas de semaines)."""
        cotisation = self.participant.cotisation
        if cotisation and cotisation.est_libre:
            return None
        hebdo = self.participant.montant_hebdo()
        return self.montant // hebdo if hebdo > 0 else 0


class PauseGlobale(models.Model):
    """Période où personne ne cotise (vacances, interruption de saison, etc.)."""
    cotisation = models.ForeignKey(Cotisation, on_delete=models.CASCADE, related_name='pauses', null=True)
    date_debut = models.DateField(default=date.today)
    date_fin = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-date_debut']

    def __str__(self):
        return f"Pause du {self.date_debut}" + (f" au {self.date_fin}" if self.date_fin else " (en cours)")


def chemin_justificatif(instance, nom_fichier):
    # Nom aléatoire : le nom d'origine n'est jamais réutilisé sur le disque.
    return f"justificatifs/{uuid.uuid4().hex}{Path(nom_fichier).suffix.lower()}"


class Depense(models.Model):
    CATEGORIES = [
        ('terrain', 'Terrain'),
        ('equipement', 'Équipement'),
        ('transport', 'Transport'),
        ('tournoi', 'Match et tournoi'),
        ('autre', 'Autre'),
    ]

    cotisation = models.ForeignKey(Cotisation, on_delete=models.CASCADE, related_name='depenses', null=True)
    montant = models.PositiveIntegerField()
    description = models.CharField(max_length=200)
    date = models.DateField(default=date.today)
    categorie = models.CharField(max_length=20, choices=CATEGORIES, default='autre')
    justificatif = models.FileField(upload_to=chemin_justificatif, blank=True)

    class Meta:
        ordering = ['-date', '-pk']

    def __str__(self):
        return f"{self.description} — {self.montant} F"


class Action(models.Model):
    """Historique des actions des gestionnaires."""
    cotisation = models.ForeignKey(Cotisation, on_delete=models.CASCADE, related_name='actions')
    auteur = models.CharField(max_length=50, blank=True)
    texte = models.CharField(max_length=255)
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-pk']

    def __str__(self):
        return self.texte
