# Design — Kotiz

## Direction

- **Produit** : le registre de caisse des cotisations d'un groupe
- **Caractère** : franc, précis, de terrain
- **Monde** : le terrain de quartier et son tableau d'affichage
- **Élément fort** : un tableau sombre avec les lignes du terrain, un seul par écran
- **Signature** : la bande de semaines, une case par semaine et par joueur

## Couleurs

Les valeurs sont définies dans `cotisation/templates/cotisation/_style.css`.

| Rôle | Valeur |
|---|---|
| Fond / surface / creux | `#f5f5f4` / `#ffffff` / `#ebebea` |
| Texte principal / secondaire / discret | `#171717` / `#454545` / `#666666` |
| Accent, réservé aux actions et à la courbe | `#c2410c` |
| À jour, avance | `#166534` |
| Retard, suppression | `#b91c1c` |
| Tableau d'affichage | `#171717` |

## Bande de semaines

| Case | Sens |
|---|---|
| Pleine, noire | semaine payée |
| Contour rouge | semaine due |
| Hachurée | pause générale ou individuelle |
| Pleine, verte | semaine payée d'avance |

Sur la liste des membres, une pause de plusieurs semaines tient dans une seule case et seules les 14 dernières cases sont affichées. La fiche d'un membre montre toute la période.

## Typographie

- Barlow pour l'interface, Barlow Condensed pour les titres et les montants
- Graisses 400, 500 et 600
- Chiffres tabulaires, montants en FCFA avec espace entre les milliers

## Règles

- Mobile d'abord : barre d'onglets en bas, barre latérale à partir de 960 px
- Zones tactiles de 44 px au minimum
- Un libellé visible au-dessus de chaque champ
- Un statut n'est jamais donné par la couleur seule
- Icônes Lucide en ligne (`{% icon "nom" %}`), pas d'emoji
- Pas de dégradé, pas de halo
