from datetime import date

from django import forms
from django.db import transaction

from .models import Cotisation, Depense, Exemption, Paiement, Participant

TAILLE_MAX_JUSTIFICATIF = 5 * 1024 * 1024


def _date_widget():
    return forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})


def _montant_widget():
    # step=1 : en cotisation libre, n'importe quel montant doit passer.
    return forms.NumberInput(attrs={'min': 1, 'step': 1, 'inputmode': 'numeric'})


def _valider_code(code, libelle):
    if len(code) < 4:
        raise forms.ValidationError(f"{libelle} : au moins 4 caractères.")
    if len(code) > 20:
        raise forms.ValidationError(f"{libelle} : 20 caractères au maximum.")
    if code == '1234':
        raise forms.ValidationError(f"{libelle} : 1234 est trop facile à deviner.")
    return code


class CotisationForm(forms.ModelForm):
    """Création et modification. Les codes sont saisis à part et jamais réaffichés."""

    nouveau_pin = forms.CharField(
        label="Code PIN gestionnaire", required=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    nouveau_code_membre = forms.CharField(
        label="Code membre (facultatif)", required=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
        help_text="Demandé pour consulter la cotisation. Sans code, toute personne qui a le lien peut la lire.",
    )
    retirer_code_membre = forms.BooleanField(label="Retirer le code membre", required=False)
    corriger_montant = forms.BooleanField(
        label="Le montant était faux : recalculer aussi les semaines passées", required=False,
    )

    class Meta:
        model = Cotisation
        fields = ['nom', 'type_cotisation', 'theme', 'date_depart', 'montant_hebdo']
        widgets = {
            'nom': forms.TextInput(attrs={'placeholder': 'Période 2027'}),
            'type_cotisation': forms.RadioSelect,
            'theme': forms.Select,
            'date_depart': _date_widget(),
            'montant_hebdo': forms.NumberInput(attrs={'min': 100, 'step': 100, 'inputmode': 'numeric'}),
        }
        labels = {
            'nom': 'Nom de la cotisation',
            'type_cotisation': 'Type',
            'theme': 'Thème',
            'date_depart': 'Première semaine',
            'montant_hebdo': 'Montant par semaine (FCFA)',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.creation = self.instance.pk is None
        # Lu avant la validation, qui écrit les nouvelles valeurs dans l'instance.
        self.ancien_montant = self.instance.montant_hebdo
        self.etait_fixe = not self.instance.est_libre
        self.nouveau_tarif_le = None  # renseigné par save() si le tarif change à une date
        self.fields['theme'].required = False
        # Obligatoires seulement en cotisation fixe : clean() les contrôle selon le type.
        self.fields['date_depart'].required = False
        self.fields['montant_hebdo'].required = False
        if self.creation:
            self.fields['nouveau_pin'].required = True
            self.fields['nouveau_pin'].help_text = "4 caractères minimum. À partager seulement avec les gestionnaires."
            del self.fields['retirer_code_membre']
            del self.fields['corriger_montant']
        else:
            self.fields['nouveau_pin'].label = "Nouveau code PIN"
            self.fields['nouveau_pin'].help_text = "Laisser vide pour garder le code actuel."
            if not self.instance.code_membre:
                del self.fields['retirer_code_membre']
            if Paiement.objects.filter(participant__cotisation=self.instance).exists():
                # disabled : Django ignore aussi toute valeur envoyée, pas seulement à l'écran.
                self.fields['type_cotisation'].disabled = True
                self.fields['type_cotisation'].help_text = (
                    "Le type ne peut plus changer : des paiements sont enregistrés.")

    def clean_theme(self):
        # Un envoi sans thème garde celui de la cotisation (ou Neutre à la création).
        return self.cleaned_data.get('theme') or self.instance.theme or Cotisation._meta.get_field('theme').default

    def clean_montant_hebdo(self):
        v = self.cleaned_data.get('montant_hebdo')
        if v is not None and v < 100:
            raise forms.ValidationError("Le montant hebdomadaire doit être d'au moins 100 FCFA.")
        return v

    def clean_nouveau_pin(self):
        pin = self.cleaned_data.get('nouveau_pin', '').strip()
        return _valider_code(pin, "Code PIN") if pin else ''

    def clean_nouveau_code_membre(self):
        code = self.cleaned_data.get('nouveau_code_membre', '').strip()
        return _valider_code(code, "Code membre") if code else ''

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('type_cotisation') == Cotisation.TYPE_LIBRE:
            # Pas de délai : date et montant gardent leur valeur actuelle ou neutre.
            cleaned['date_depart'] = self.instance.date_depart if not self.creation else date.today()
            cleaned['montant_hebdo'] = self.instance.montant_hebdo if not self.creation else 500
        else:
            if not cleaned.get('date_depart') and 'date_depart' not in self.errors:
                self.add_error('date_depart', "Indiquez la première semaine.")
            if not cleaned.get('montant_hebdo') and 'montant_hebdo' not in self.errors:
                self.add_error('montant_hebdo', "Indiquez le montant par semaine.")
        return cleaned

    def save(self, commit=True):
        cotisation = super().save(commit=False)
        if self.cleaned_data.get('nouveau_pin'):
            cotisation.pin_code = self.cleaned_data['nouveau_pin']
        if self.cleaned_data.get('retirer_code_membre'):
            cotisation.code_membre = ''
        elif self.cleaned_data.get('nouveau_code_membre'):
            cotisation.code_membre = self.cleaned_data['nouveau_code_membre']
        if commit:
            with transaction.atomic():
                cotisation.save()
                self._appliquer_tarif(cotisation)
        return cotisation

    def _appliquer_tarif(self, cotisation):
        if self.creation or cotisation.est_libre:
            return
        if self.cleaned_data.get('corriger_montant'):
            cotisation.corriger_tarif()
        elif self.etait_fixe and cotisation.montant_hebdo != self.ancien_montant:
            self.nouveau_tarif_le = cotisation.conserver_tarif(self.ancien_montant)


class _MontantPositif:
    def clean_montant(self):
        v = self.cleaned_data['montant']
        if v <= 0:
            raise forms.ValidationError("Le montant doit être supérieur à 0.")
        return v


class PaiementForm(_MontantPositif, forms.ModelForm):
    class Meta:
        model = Paiement
        fields = ['participant', 'montant', 'date_paiement']
        widgets = {'montant': _montant_widget(), 'date_paiement': _date_widget()}
        labels = {'participant': 'Participant', 'montant': 'Montant (FCFA)', 'date_paiement': 'Date du paiement'}

    def __init__(self, *args, cotisation, **kwargs):
        super().__init__(*args, **kwargs)
        # Seuls les participants actifs de la cotisation sont acceptés (affichage et envoi).
        self.fields['participant'].queryset = cotisation.participants.filter(actif=True)
        self.fields['participant'].empty_label = "Choisir un participant"


class PaiementParticipantForm(_MontantPositif, forms.ModelForm):
    """Paiement depuis la fiche (ou modification) : le participant ne change pas."""

    class Meta:
        model = Paiement
        fields = ['montant', 'date_paiement']
        widgets = {'montant': _montant_widget(), 'date_paiement': _date_widget()}
        labels = {'montant': 'Montant (FCFA)', 'date_paiement': 'Date du paiement'}


class DepenseForm(_MontantPositif, forms.ModelForm):
    class Meta:
        model = Depense
        fields = ['description', 'montant', 'categorie', 'date', 'justificatif']
        widgets = {
            'montant': _montant_widget(),
            'date': _date_widget(),
            'justificatif': forms.FileInput(attrs={'accept': 'image/jpeg,image/png,image/webp,application/pdf'}),
        }
        labels = {
            'description': 'Description',
            'montant': 'Montant (FCFA)',
            'categorie': 'Catégorie',
            'date': 'Date',
            'justificatif': 'Justificatif (facultatif)',
        }
        help_texts = {'justificatif': 'Photo de la facture ou PDF, 5 Mo au maximum.'}

    def clean_justificatif(self):
        fichier = self.cleaned_data.get('justificatif')
        # Fichier déjà enregistré (modification sans nouvel envoi) : rien à contrôler.
        if not fichier or not hasattr(fichier, 'content_type'):
            return fichier
        if fichier.size > TAILLE_MAX_JUSTIFICATIF:
            raise forms.ValidationError("Fichier trop lourd (5 Mo au maximum).")
        debut = fichier.read(12)
        fichier.seek(0)
        extension = fichier.name.rsplit('.', 1)[-1].lower()
        signatures = {
            'jpg': debut.startswith(b'\xff\xd8\xff'),
            'jpeg': debut.startswith(b'\xff\xd8\xff'),
            'png': debut.startswith(b'\x89PNG\r\n\x1a\n'),
            'webp': debut[:4] == b'RIFF' and debut[8:12] == b'WEBP',
            'pdf': debut.startswith(b'%PDF-'),
        }
        if not signatures.get(extension):
            raise forms.ValidationError("Format accepté : JPG, PNG, WEBP ou PDF.")
        return fichier


class ParticipantForm(forms.ModelForm):
    class Meta:
        model = Participant
        fields = ['nom', 'telephone']
        widgets = {
            'nom': forms.TextInput(attrs={'autocomplete': 'off'}),
            'telephone': forms.TextInput(attrs={'type': 'tel', 'placeholder': '07 00 00 00 00'}),
        }
        labels = {'nom': 'Nom complet', 'telephone': 'Numéro WhatsApp (facultatif)'}
        help_texts = {'telephone': 'Sert à ouvrir la relance directement dans la bonne conversation.'}

    def clean_telephone(self):
        numero = self.cleaned_data.get('telephone', '').strip()
        chiffres = ''.join(c for c in numero if c.isdigit())
        if numero and (len(chiffres) < 8 or any(c not in '0123456789 +.-' for c in numero)):
            raise forms.ValidationError("Numéro non reconnu.")
        return numero


class ExemptionForm(forms.ModelForm):
    class Meta:
        model = Exemption
        fields = ['motif', 'date_debut', 'date_fin']
        widgets = {
            'motif': forms.TextInput(attrs={'placeholder': 'Blessure, voyage'}),
            'date_debut': _date_widget(),
            'date_fin': _date_widget(),
        }
        labels = {'motif': 'Motif', 'date_debut': 'Absent à partir du', 'date_fin': 'Reprend le'}
        help_texts = {'date_fin': "Laisser vide si la date n'est pas connue. La semaine de reprise est due."}

    def clean(self):
        cleaned = super().clean()
        debut, fin = cleaned.get('date_debut'), cleaned.get('date_fin')
        if debut and fin and fin <= debut:
            self.add_error('date_fin', "La reprise doit être après le début.")
        return cleaned
