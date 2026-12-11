from django.urls import path

from . import views

urlpatterns = [
    path('', views.cotisations_liste, name='cotisations_liste'),
    path('cotisations/creer/', views.cotisation_creer, name='cotisation_creer'),

    path('cotisation/<int:c_pk>/', views.dashboard, name='dashboard_cotisation'),
    path('cotisation/<int:c_pk>/acces/', views.cotisation_acces, name='cotisation_acces'),
    path('cotisation/<int:c_pk>/logout/', views.cotisation_logout, name='cotisation_logout'),
    path('cotisation/<int:c_pk>/reglages/', views.cotisation_reglages, name='cotisation_reglages'),
    path('cotisation/<int:c_pk>/historique/', views.cotisation_historique, name='cotisation_historique'),
    path('cotisation/<int:c_pk>/pause/', views.cotisation_pause, name='cotisation_pause'),
    path('cotisation/<int:c_pk>/reprise/', views.cotisation_reprise, name='cotisation_reprise'),
    path('cotisation/<int:c_pk>/cloturer/', views.cotisation_cloturer, name='cotisation_cloturer'),
    path('cotisation/<int:c_pk>/rouvrir/', views.cotisation_rouvrir, name='cotisation_rouvrir'),

    path('cotisation/<int:c_pk>/participant/ajouter/', views.participant_ajouter,
         name='participant_ajouter_cotisation'),
    path('participant/<int:pk>/', views.participant_detail, name='participant_detail'),
    path('participant/<int:pk>/modifier/', views.participant_modifier, name='participant_modifier'),
    path('participant/<int:pk>/supprimer/', views.participant_supprimer, name='participant_supprimer'),
    path('participant/<int:pk>/desactiver/', views.participant_desactiver, name='participant_desactiver'),
    path('participant/<int:pk>/reactiver/', views.participant_reactiver, name='participant_reactiver'),
    path('participant/<int:pk>/pause/', views.exemption_ajouter, name='exemption_ajouter'),
    path('pause-individuelle/<int:pk>/terminer/', views.exemption_terminer, name='exemption_terminer'),
    path('pause-individuelle/<int:pk>/supprimer/', views.exemption_supprimer, name='exemption_supprimer'),

    path('participant/<int:participant_pk>/paiement/', views.paiement_ajouter, name='paiement_participant'),
    path('cotisation/<int:c_pk>/paiement/ajouter/', views.paiement_ajouter, name='paiement_ajouter_cotisation'),
    path('paiement/<int:pk>/modifier/', views.paiement_modifier, name='paiement_modifier'),
    path('paiement/<int:pk>/supprimer/', views.paiement_supprimer, name='paiement_supprimer'),
    path('cotisation/<int:c_pk>/paiements/', views.journal_paiements, name='journal_paiements_cotisation'),

    path('cotisation/<int:c_pk>/caisse/', views.caisse, name='caisse_cotisation'),
    path('cotisation/<int:c_pk>/depenses/', views.depenses, name='depenses_cotisation'),
    path('cotisation/<int:c_pk>/depenses/ajouter/', views.depense_ajouter, name='depense_ajouter_cotisation'),
    path('depenses/<int:pk>/modifier/', views.depense_modifier, name='depense_modifier'),
    path('depenses/<int:pk>/supprimer/', views.depense_supprimer, name='depense_supprimer'),
    path('depenses/<int:pk>/justificatif/', views.depense_justificatif, name='depense_justificatif'),

    path('cotisation/<int:c_pk>/exports/etat-semaine.pdf', views.export_etat_semaine_pdf,
         name='export_etat_semaine_pdf_cotisation'),
    path('cotisation/<int:c_pk>/exports/caisse.pdf', views.export_caisse_pdf, name='export_caisse_pdf_cotisation'),
    path('cotisation/<int:c_pk>/exports/mouvements.pdf', views.export_mouvements_pdf,
         name='export_mouvements_pdf_cotisation'),
    path('cotisation/<int:c_pk>/exports/journal.csv', views.export_journal_csv, name='export_journal_csv'),
    path('cotisation/<int:c_pk>/exports/membres.csv', views.export_membres_csv, name='export_membres_csv'),
    path('exports/participant/<int:pk>.pdf', views.export_participant_pdf, name='export_participant_pdf'),
]
