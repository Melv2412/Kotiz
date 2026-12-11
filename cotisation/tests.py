import shutil
import tempfile
from datetime import date, timedelta

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .forms import CotisationForm
from .models import Action, AncienTarif, Cotisation, Depense, Exemption, Paiement, Participant, PauseGlobale
from .services import bande_resumee, numero_whatsapp


def lundi(d):
    return d - timedelta(days=d.weekday())


def il_y_a(semaines):
    return lundi(date.today()) - timedelta(weeks=semaines)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        # Démarrage il y a exactement 3 semaines : 4 semaines dues, la courante incluse.
        self.c = Cotisation.objects.create(nom="Période", date_depart=il_y_a(3), montant_hebdo=500, pin_code="4321")
        self.p = Participant.objects.create(nom="Awa Diallo", cotisation=self.c, telephone="0701020304")

    def connecter(self, cotisation=None, pin="4321", **extra):
        cotisation = cotisation or self.c
        return self.client.post(reverse('cotisation_acces', args=[cotisation.pk]),
                                {'action': 'gestionnaire', 'code': pin, **extra})

    def frais(self):
        return Participant.objects.get(pk=self.p.pk)


class CalculTests(Base):
    def test_retard(self):
        Paiement.objects.create(participant=self.p, montant=1000)
        self.assertEqual(self.p.semaines_dues(), 4)
        self.assertEqual(self.p.statut(), ('retard', 2))
        self.assertEqual(self.p.montant_du(), 1000)
        self.assertEqual([c['etat'] for c in self.p.bande_semaines()], ['payee', 'payee', 'retard', 'retard'])

    def test_a_jour_et_avance(self):
        Paiement.objects.create(participant=self.p, montant=2000)
        self.assertEqual(self.p.statut(), ('jour', 0))
        Paiement.objects.create(participant=self.p, montant=500)
        self.assertEqual(self.p.statut(), ('avance', 1))
        self.assertEqual(self.p.bande_semaines()[-1]['etat'], 'avance')

    def test_pause_en_cours_compte_semaine_courante(self):
        PauseGlobale.objects.create(cotisation=self.c, date_debut=date.today())
        self.assertEqual(self.p.semaines_dues(), 3)

    def test_cotisation_future(self):
        self.c.date_depart = date.today() + timedelta(weeks=2)
        self.c.save()
        self.assertEqual(self.p.semaines_dues(), 0)

    def test_exemption_sans_double_compte_avec_la_pause(self):
        PauseGlobale.objects.create(cotisation=self.c, date_debut=il_y_a(3), date_fin=il_y_a(2))
        Exemption.objects.create(participant=self.p, date_debut=il_y_a(3), date_fin=il_y_a(1))
        p = Participant.objects.get(pk=self.p.pk)
        self.assertEqual(p.semaines_dues(), 2)
        self.assertEqual([c['etat'] for c in p.bande_semaines()], ['pause', 'exempt', 'retard', 'retard'])

    def test_bande_resumee_regroupe_les_pauses(self):
        bande = [{'etat': e} for e in ['payee', 'pause', 'pause', 'pause', 'retard']]
        self.assertEqual([c['etat'] for c in bande_resumee(bande)], ['payee', 'pause', 'retard'])

    def test_cloture_fige_les_dettes(self):
        self.c.cloturee_le = il_y_a(2)
        self.c.save()
        self.assertEqual(Participant.objects.get(pk=self.p.pk).semaines_dues(), 2)


class AccesTests(Base):
    def test_codes_haches(self):
        self.assertNotEqual(self.c.pin_code, "4321")
        self.assertTrue(self.c.verifier_pin("4321"))
        self.assertFalse(self.c.verifier_pin("0000"))
        self.c.save()  # un second enregistrement ne rehache pas
        self.assertTrue(self.c.verifier_pin("4321"))

    def test_blocage_pin_survit_aux_cookies(self):
        for _ in range(5):
            self.connecter(pin="0000")
        self.client.cookies.clear()
        r = self.connecter()
        self.assertContains(r, "Réessayez dans quelques minutes")

    def test_changer_le_pin_deconnecte(self):
        self.connecter()
        self.c.pin_code = "9876"
        self.c.save()
        r = self.client.get(reverse('cotisation_reglages', args=[self.c.pk]))
        self.assertRedirects(r, reverse('cotisation_acces', args=[self.c.pk]))

    def test_exports_et_pages_de_gestion_reserves(self):
        depense = Depense.objects.create(cotisation=self.c, montant=100, description="Eau")
        urls = [reverse(n, args=[self.c.pk]) for n in (
            'export_etat_semaine_pdf_cotisation', 'export_caisse_pdf_cotisation',
            'export_mouvements_pdf_cotisation', 'export_journal_csv', 'export_membres_csv',
            'cotisation_historique', 'cotisation_reglages')]
        urls += [reverse('export_participant_pdf', args=[self.p.pk]),
                 reverse('depense_justificatif', args=[depense.pk])]
        for url in urls:
            self.assertRedirects(self.client.get(url), reverse('cotisation_acces', args=[self.c.pk]), msg_prefix=url)

    def test_visiteur_sans_telephone(self):
        r = self.client.get(reverse('participant_detail', args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "0701020304")

    def test_code_membre_protege_la_consultation(self):
        self.c.code_membre = "hoop"
        self.c.save()
        acces = reverse('cotisation_acces', args=[self.c.pk])
        for url in [reverse('dashboard_cotisation', args=[self.c.pk]),
                    reverse('caisse_cotisation', args=[self.c.pk]),
                    reverse('depenses_cotisation', args=[self.c.pk]),
                    reverse('journal_paiements_cotisation', args=[self.c.pk]),
                    reverse('participant_detail', args=[self.p.pk])]:
            self.assertRedirects(self.client.get(url), acces)
        self.client.post(acces, {'action': 'visiteur'})
        self.client.post(acces, {'action': 'membre', 'code': 'hoop'})
        self.assertEqual(self.client.get(reverse('dashboard_cotisation', args=[self.c.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('cotisation_reglages', args=[self.c.pk])).status_code, 302)

    def test_next_externe_ignore(self):
        self.connecter()
        pay = Paiement.objects.create(participant=self.p, montant=500)
        r = self.client.post(reverse('paiement_supprimer', args=[pay.pk]), {'next': 'https://evil.example.com/'})
        self.assertRedirects(r, reverse('participant_detail', args=[self.p.pk]))


class PagesTests(Base):
    def test_toutes_les_pages_s_affichent(self):
        self.connecter()
        paiement = Paiement.objects.create(participant=self.p, montant=500)
        depense = Depense.objects.create(cotisation=self.c, montant=100, description="Eau")
        pages = [('cotisations_liste', []), ('cotisation_creer', []), ('cotisation_acces', [self.c.pk]),
                 ('participant_detail', [self.p.pk]), ('participant_modifier', [self.p.pk]),
                 ('exemption_ajouter', [self.p.pk]), ('paiement_participant', [self.p.pk]),
                 ('paiement_modifier', [paiement.pk]), ('depense_modifier', [depense.pk]),
                 ('export_participant_pdf', [self.p.pk])]
        pages += [(n, [self.c.pk]) for n in (
            'dashboard_cotisation', 'caisse_cotisation', 'depenses_cotisation', 'journal_paiements_cotisation',
            'cotisation_reglages', 'cotisation_historique', 'paiement_ajouter_cotisation',
            'participant_ajouter_cotisation', 'depense_ajouter_cotisation', 'export_etat_semaine_pdf_cotisation',
            'export_caisse_pdf_cotisation', 'export_mouvements_pdf_cotisation', 'export_journal_csv',
            'export_membres_csv')]
        with tempfile.TemporaryDirectory() as dossier, override_settings(BASE_DIR=__import__('pathlib').Path(dossier)):
            for name, args in pages:
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_nom_avec_balises_dans_les_pdf(self):
        self.connecter()
        self.p.nom = "<b>Jo & Co"
        self.p.save()
        Paiement.objects.create(participant=self.p, montant=500)
        with tempfile.TemporaryDirectory() as dossier, override_settings(BASE_DIR=__import__('pathlib').Path(dossier)):
            r = self.client.get(reverse('export_participant_pdf', args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)


class FonctionsTests(Base):
    def setUp(self):
        super().setUp()
        self.connecter(auteur="Koffi")

    def test_paiement_et_historique(self):
        self.client.post(reverse('paiement_ajouter_cotisation', args=[self.c.pk]), {
            'participant': self.p.pk, 'montant': 500, 'date_paiement': date.today().isoformat()})
        self.assertEqual(self.frais().total_paye(), 500)
        action = Action.objects.get()
        self.assertEqual(action.auteur, "Koffi")
        self.assertIn("Awa Diallo", action.texte)

    def test_paiement_refuse_pour_autre_cotisation(self):
        autre = Cotisation.objects.create(nom="B", pin_code="2222")
        etranger = Participant.objects.create(nom="Deux", cotisation=autre)
        r = self.client.post(reverse('paiement_ajouter_cotisation', args=[self.c.pk]), {
            'participant': etranger.pk, 'montant': 500, 'date_paiement': date.today().isoformat()})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Paiement.objects.exists())

    def test_modifier_un_paiement(self):
        pay = Paiement.objects.create(participant=self.p, montant=5000)
        self.client.post(reverse('paiement_modifier', args=[pay.pk]), {
            'montant': 500, 'date_paiement': date.today().isoformat()})
        self.assertEqual(self.frais().total_paye(), 500)

    def test_desactiver_et_reactiver(self):
        self.client.post(reverse('participant_desactiver', args=[self.p.pk]))
        self.assertFalse(self.frais().actif)
        self.assertEqual(self.frais().semaines_dues(), 3)  # la semaine en cours n'est plus due
        r = self.client.get(reverse('dashboard_cotisation', args=[self.c.pk]))
        self.assertEqual(r.context['actifs'], [])
        self.assertEqual(len(r.context['anciens']), 1)
        self.client.post(reverse('participant_reactiver', args=[self.p.pk]))
        self.assertTrue(self.frais().actif)
        self.assertEqual(self.frais().semaines_dues(), 4)

    def test_pause_individuelle(self):
        self.client.post(reverse('exemption_ajouter', args=[self.p.pk]), {
            'motif': 'Blessure', 'date_debut': il_y_a(1).isoformat(), 'date_fin': ''})
        self.assertEqual(self.frais().semaines_dues(), 2)
        self.client.post(reverse('exemption_terminer', args=[Exemption.objects.get().pk]))
        self.assertEqual(self.frais().semaines_dues(), 3)

    def test_relance_whatsapp(self):
        r = self.client.get(reverse('participant_detail', args=[self.p.pk]))
        self.assertTrue(r.context['lien_relance'].startswith('https://wa.me/2250701020304?text='))
        self.assertIn("2 000 F", r.context['message_relance'])
        self.assertEqual(numero_whatsapp('+33 6 12 34 56 78'), '33612345678')

    def test_cloture_bloque_les_ecritures_puis_nouvelle_periode(self):
        self.client.post(reverse('cotisation_cloturer', args=[self.c.pk]))
        self.client.post(reverse('paiement_participant', args=[self.p.pk]), {
            'montant': 500, 'date_paiement': date.today().isoformat()})
        self.assertFalse(Paiement.objects.exists())
        Participant.objects.create(nom="Parti", cotisation=self.c, actif=False)
        self.client.post(reverse('cotisation_creer') + f'?depuis={self.c.pk}', {
            'nom': 'Période 2', 'type_cotisation': 'fixe', 'date_depart': date.today().isoformat(),
            'montant_hebdo': 1000, 'nouveau_pin': '5678', 'reprendre': '1'})
        nouvelle = Cotisation.objects.get(nom='Période 2')
        self.assertEqual([(p.nom, p.telephone) for p in nouvelle.participants.all()],
                         [('Awa Diallo', '0701020304')])
        self.client.post(reverse('cotisation_rouvrir', args=[self.c.pk]))
        self.connecter()
        self.client.post(reverse('cotisation_rouvrir', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertIsNone(self.c.cloturee_le)

    def test_rouvrir_ne_cree_pas_de_dette(self):
        self.c.cloturee_le = il_y_a(2)
        self.c.save()
        self.client.post(reverse('cotisation_rouvrir', args=[self.c.pk]))
        # 2 semaines avant clôture, la semaine en cours, mais pas la semaine fermée.
        self.assertEqual(self.frais().semaines_dues(), 3)

    def test_modifier_les_reglages(self):
        r = self.client.post(reverse('cotisation_reglages', args=[self.c.pk]), {
            'nom': 'Nouveau nom', 'type_cotisation': 'fixe', 'date_depart': il_y_a(3).isoformat(),
            'montant_hebdo': 1000, 'nouveau_pin': '8888', 'nouveau_code_membre': ''})
        self.assertRedirects(r, reverse('cotisation_reglages', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertEqual((self.c.nom, self.c.montant_hebdo), ('Nouveau nom', 1000))
        self.assertTrue(self.c.verifier_pin('8888'))

    def test_csv_neutralise_les_formules(self):
        self.p.nom = "=2+3"
        self.p.save()
        r = self.client.get(reverse('export_membres_csv', args=[self.c.pk]))
        contenu = r.content.decode('utf-8-sig')
        self.assertIn("'=2+3", contenu)
        self.assertIn(";", contenu)

    def test_justificatif(self):
        dossier = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, dossier, ignore_errors=True)
        url = reverse('depense_ajouter_cotisation', args=[self.c.pk])
        donnees = {'description': 'Ballons', 'montant': 3000, 'categorie': 'equipement',
                   'date': date.today().isoformat()}
        with override_settings(MEDIA_ROOT=dossier):
            r = self.client.post(url, {**donnees, 'justificatif': SimpleUploadedFile(
                'faux.jpg', b'<html>pas une image</html>', content_type='image/jpeg')})
            self.assertEqual(r.status_code, 200)
            self.assertFalse(Depense.objects.exists())
            self.client.post(url, {**donnees, 'justificatif': SimpleUploadedFile(
                'facture.pdf', b'%PDF-1.4 contenu', content_type='application/pdf')})
            d = Depense.objects.get()
            self.assertNotIn('facture', d.justificatif.name)
            r = self.client.get(reverse('depense_justificatif', args=[d.pk]))
            self.assertEqual(r['Content-Type'], 'application/pdf')
            self.assertEqual(b''.join(r.streaming_content), b'%PDF-1.4 contenu')
            r.close()
            stockage, nom = d.justificatif.storage, d.justificatif.name
            self.client.post(reverse('depense_supprimer', args=[d.pk]))
            self.assertFalse(stockage.exists(nom))

    def test_evolution_de_la_caisse(self):
        Paiement.objects.create(participant=self.p, montant=1000, date_paiement=il_y_a(2))
        Depense.objects.create(cotisation=self.c, montant=300, description="Eau", date=il_y_a(1))
        r = self.client.get(reverse('caisse_cotisation', args=[self.c.pk]))
        self.assertEqual([x['solde'] for x in r.context['evolution']], [1000, 700, 700])


class ChangementDeTarifTests(Base):
    def setUp(self):
        super().setUp()
        self.connecter()
        Paiement.objects.create(participant=self.p, montant=2000)  # à jour : 4 semaines à 500

    def regler(self, montant, **extra):
        return self.client.post(reverse('cotisation_reglages', args=[self.c.pk]), {
            'nom': 'Période', 'type_cotisation': 'fixe', 'date_depart': il_y_a(3).isoformat(),
            'montant_hebdo': montant, **extra})

    def test_les_semaines_passees_gardent_leur_prix(self):
        self.regler(1000)
        self.assertEqual(self.frais().statut(), ('jour', 0))
        self.assertEqual(self.frais().montant_du(), 0)
        tarif = AncienTarif.objects.get()
        self.assertEqual((tarif.jusqu_au, tarif.montant), (il_y_a(-1), 500))

    def test_dette_ancienne_au_prix_ancien(self):
        Paiement.objects.update(montant=1000)
        self.regler(1000)
        self.assertEqual(self.frais().statut(), ('retard', 2))
        self.assertEqual(self.frais().montant_du(), 1000)

    def test_avance_au_nouveau_prix(self):
        Paiement.objects.update(montant=4000)  # 4 semaines écoulées + 2 000 F d'avance
        self.regler(1000)
        self.assertEqual(self.frais().statut(), ('avance', 2))

    def test_plusieurs_tarifs(self):
        AncienTarif.objects.create(cotisation=self.c, jusqu_au=il_y_a(1), montant=200)
        Paiement.objects.update(montant=900)  # 200 + 200 + 500
        self.assertEqual(self.frais().statut(), ('retard', 1))
        self.assertEqual(self.frais().montant_du(), 500)

    def test_deux_changements_la_meme_semaine(self):
        self.regler(1000)
        self.regler(700)
        self.assertEqual(list(AncienTarif.objects.values_list('montant', flat=True)), [500])

    def test_correction_d_erreur(self):
        self.regler(1000)
        self.regler(1000, corriger_montant='on')
        self.assertFalse(AncienTarif.objects.exists())
        self.assertEqual(self.frais().statut(), ('retard', 2))


class TypeVerrouilleTests(Base):
    def setUp(self):
        super().setUp()
        self.connecter()
        self.url = reverse('cotisation_reglages', args=[self.c.pk])

    def passer_en_libre(self):
        self.client.post(self.url, {'nom': 'Période', 'type_cotisation': 'libre'})
        self.c.refresh_from_db()
        return self.c.type_cotisation

    def test_modifiable_sans_paiement(self):
        self.assertEqual(self.passer_en_libre(), 'libre')

    def test_verrouille_apres_un_paiement(self):
        Paiement.objects.create(participant=self.p, montant=500)
        self.assertContains(self.client.get(self.url), "Le type ne peut plus changer")
        self.assertEqual(self.passer_en_libre(), 'fixe')


class CotisationLibreTests(Base):
    def setUp(self):
        super().setUp()
        self.libre = Cotisation.objects.create(nom="Libre", type_cotisation=Cotisation.TYPE_LIBRE, pin_code="4321")
        self.membre = Participant.objects.create(nom="Marc Yao", cotisation=self.libre)

    def test_pas_de_retard_meme_sans_paiement(self):
        self.assertEqual(self.membre.statut(), ('libre', 0))
        self.assertEqual(self.membre.semaines_dues(), 0)
        self.assertEqual(self.membre.montant_du(), 0)
        self.assertEqual(self.membre.bande_semaines(), [])

    def test_montant_libre_et_semaines_absentes(self):
        paiement = Paiement.objects.create(participant=self.membre, montant=250)
        self.assertEqual(self.membre.total_paye(), 250)
        self.assertIsNone(paiement.semaines_couvertes())

    def test_pause_refusee_en_libre(self):
        self.connecter(self.libre)
        self.client.post(reverse('cotisation_pause', args=[self.libre.pk]))
        self.assertIsNone(self.libre.pause_active())

    def test_dashboard_libre_sans_retard(self):
        response = self.client.get(reverse('dashboard_cotisation', args=[self.libre.pk]))
        self.assertContains(response, "Cotisation libre")
        self.assertNotContains(response, "En retard")

    def test_formulaire_fixe_exige_date_et_montant(self):
        form = CotisationForm(data={'nom': 'X', 'type_cotisation': 'fixe', 'nouveau_pin': '5678'})
        self.assertFalse(form.is_valid())
        self.assertIn('date_depart', form.errors)
        self.assertIn('montant_hebdo', form.errors)

    def test_formulaire_libre_et_pin_faible(self):
        form = CotisationForm(data={'nom': 'X', 'type_cotisation': 'libre', 'nouveau_pin': '5678'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['date_depart'], date.today())
        for pin in ('', '1234', '12'):
            form = CotisationForm(data={'nom': 'X', 'type_cotisation': 'libre', 'nouveau_pin': pin})
            self.assertFalse(form.is_valid(), pin)
