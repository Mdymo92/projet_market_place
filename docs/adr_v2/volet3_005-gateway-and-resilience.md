# ADR-005 : Kong comme API gateway, résilience dans chaque service
# Volet 3 : Platform & API

## Contexte

Six services doivent être joignables par un point d'entrée unique qui vérifie qui appelle (JWT) et limite les appels. Un service de paiement lent ou en panne ne doit pas bloquer la prise de commande, et une requête rejouée (retry) ne doit pas créer deux commandes.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Kong (DB-less) | Plugins JWT et rate limiting, config déclarative dans Git, plugin Prometheus | Plus lourd qu'un simple proxy |
| Traefik | Léger, auto-discovery depuis Docker | Pas de vérification JWT complète sans middleware en plus |
| NGINX | Très rapide, bien connu | JWT et rate limiting par route à écrire à la main |

Pour la résilience : un service mesh (Istio) ou une petite librairie partagée.

## Décision

- Kong vérifie le token (401) et limite les appels ; chaque service vérifie le rôle (403).
- Un `ResilientClient` partagé (httpx + tenacity + pybreaker + sémaphore) pour chaque appel sortant : timeout de 2 s, 3 retries sur les erreurs réseau et les 502/503/504, circuit breaker qui s'ouvre après 5 échecs pendant 30 s, au plus 10 appels simultanés par dépendance.
- Saga orchestrée dans Orders ; header `Idempotency-Key` sur chaque POST qui change un état.

## Conséquences

- La disponibilité plutôt que l'attente : quand le breaker est ouvert, l'API répond 503 immédiatement.
- Démo : arrêter le conteneur de paiement, passer des commandes, le breaker s'ouvre et Grafana montre le service dégradé.
- Un mesh sortirait cette logique du code ; écarté car trop lourd pour une démo sur un portable.
