# ADR-009 : Deux instances du service commandes derrière Kong

- Statut : acceptée
- Date : 2026-12-15
- Responsable : Ilyes, Philip

## Contexte

Le service commandes porte la Saga (prix, réservation du stock, paiement, confirmation) : s'il tombe, plus personne ne peut commander. Le sujet demande une infrastructure résiliente et hautement disponible (C1.4).
Risque : avec une seule instance, un plantage ou un redémarrage rend les commandes impossibles le temps qu'elle revienne, et les commandes en cours sont coupées.

## Solutions possibles

| Solution | Pour | Contre |
| --- | --- | --- |
| Une seule instance, redémarrée automatiquement par Docker (`restart`) | Rien à ajouter | Coupure de quelques secondes à chaque panne ; pas de haute disponibilité |
| Deux instances derrière Kong, qui répartit les appels et écarte celle qui ne répond plus | Une instance tombe, l'autre continue ; Kong est déjà là, pas d'outil en plus | Deux copies sur la même base : il faut éviter les doublons (Saga, outbox) |
| Kubernetes avec plusieurs réplicas | Répartition, redémarrage et découverte des services fournis | Trop lourd pour le projet : un cluster à installer et à démontrer en local |

## Décision

Deux instances (`orders-service` et `orders-service-2`), même image et même base, derrière Kong. Kong répartit les appels à tour de rôle et vérifie `/health` toutes les 2 s : une instance qui ne répond plus sort de la rotation, puis y revient dès qu'elle répond à nouveau. Kong joint les instances par adresse IP fixe, pas par leur nom : Kong 3.7 ne redemande un nom en échec que toutes les 30 s, ce qui laissait une instance redémarrée hors rotation trop longtemps.

## Conséquences

- Une instance arrêtée ou plantée ne bloque plus les commandes : `make failover` arrête puis tue une instance pendant une charge réelle, sans aucune commande perdue.
- Pas de doublon avec deux instances : chaque commande a une `Idempotency-Key`, une commande coupée peut être renvoyée à l'autre instance, et un seul relais outbox publie à la fois (ADR-008).
- Un plantage coupe les appels en cours : Kong ne renvoie pas seul une commande déjà transmise, c'est au client de la renvoyer avec la même clé.
- Limites : les deux instances tournent sur la même machine, et PostgreSQL et Kong n'ont qu'un seul nœud (Kafka a 3 brokers depuis l'ADR-010). En production : plusieurs machines (Kubernetes), PostgreSQL répliqué.
- À surveiller : l'état des deux instances dans Grafana et dans l'onglet 5 (`orders-service` et `orders-service-2`).
