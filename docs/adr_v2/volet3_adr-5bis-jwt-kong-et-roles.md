# ADR-5bis : JWT validé par Kong, six rôles vérifiés dans chaque service
# Volet 3 : Platform & API
- Statut : acceptée (2026-12-15). Complète l'ADR-005. L'ADR-003 porte sur un autre sujet : le rôle PostgreSQL des jobs du lake.
- Responsable : Philip

## Contexte

La plateforme doit savoir qui appelle (sinon 401) et ce qu'il a le droit de faire (sinon 403). Six rôles :
- `admin`, `catalog_manager`, `analyst` et `logistics` pour l'équipe ;
- `service_account` pour les appels entre services ;
- `customer` pour les clients de la boutique.

Les visiteurs lisent seulement le catalogue.

- **Volume :** chaque appel est contrôlé, jusqu'à 600 par minute et par route.
- **Vitesse :** quelques millisecondes, sans appel réseau en plus.
- **Exactitude :** respect de la matrice de l'énoncé ; un client ne voit que ses commandes.
- **Coût :** pas de serveur d'identité en plus.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Clés d'API | Très simple | Pas de rôle ni d'expiration |
| Sessions côté serveur | Révocation immédiate | Chaque service interroge la table des sessions |
| Keycloak (OIDC) | Complet : SSO, révocation | Lourd à installer pour le projet |
| **JWT vérifié par Kong puis par chaque service** | Sans état ; même jeton pour REST et GraphQL | Pas de révocation avant l'expiration |

## Décision

- **Jeton :** le service d'authentification vérifie le mot de passe (bcrypt). Il émet un JWT HS256 de 15 minutes, qui contient `sub`, `roles` et `exp`, sans données personnelles, plus un jeton de renouvellement de 7 jours.
- **Kong (401) :** il vérifie la signature et `exp`. Il limite aussi les appels : 600 par minute, et 20 par minute sur la connexion.
- **Chaque service (403) :** il vérifie le rôle avec `require("<action>")`, d'après la matrice `rbac.py`. Cette matrice est identique partout et testée ligne par ligne en CI ; chaque refus est journalisé. En GraphQL, chaque requête et chaque mutation est contrôlée.
- **Commandes d'un client :** « ses commandes » se déduit de `sub`, jamais de la requête.
- **Services et visiteurs :** les services utilisent un compte technique avec sa propre clé d'API. Les visiteurs passent par le consommateur `anonymous` de Kong, sur le catalogue seulement.

**CAP/BASE :** on choisit la disponibilité. Le jeton se vérifie sans contacter le service d'authentification, donc la plateforme répond même si ce service est en panne. En contrepartie, un rôle retiré reste actif jusqu'à 15 minutes : c'est une cohérence à terme des droits.

## Conséquences

- **Apport :** une seule logique pour REST et GraphQL. Les 401 et 403 se démontrent avec les comptes de `make seed` (`docs/rbac.md`).
- **Coût :**
  - reconnexion toutes les 15 minutes pour les scripts longs ;
  - une nouvelle action se déclare dans `rbac.py`, se recopie dans chaque service avec `sync_service_kit.py`, et se documente.
- **Risques :**
  - la clé HS256 est partagée entre Kong et les services (elle reste dans `.env`) ;
  - pas de révocation immédiate.
- **Plan B :** passer en RS256 (clé privée détenue par le seul service d'authentification), puis ajouter une liste de jetons révoqués, ou passer à Keycloak.
