# ADR-3bis : Saga orchestrée avec outbox transactionnelle
# Volet 3 : Platform & API
- Statut : acceptée (2026-12-15). Reprend la Saga de l'ADR-005 et l'ADR-008.
- Responsable : Philip (Saga), Ilyes et Philip (outbox)

## Contexte

Une commande touche quatre services qui ont chacun leur base : catalogue, stock, paiement, commandes. Il n'y a donc pas de transaction SQL commune. Un paiement refusé doit rendre le stock, et une demande envoyée deux fois ne doit réserver et payer qu'une fois. Chaque changement d'état doit aussi partir vers Kafka (alertes, lake) sans jamais être perdu.

- **Volume :** 12 commandes/s au rythme du Black Friday, limite mesurée vers 25/s.
- **Vitesse :** le client attend la réponse (p95 mesuré : 1,5 s à 12/s).
- **Exactitude :** jamais de vente sans stock, de double paiement, ni de commande sans son événement.
- **Coût :** aucun outil en plus sur un portable.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Transaction distribuée (2PC) | Tout ou rien | Bloque tout si un service ne répond plus ; impossible avec MongoDB |
| Saga chorégraphiée par événements | Services très découplés | Déroulé éparpillé, difficile à suivre et à reprendre |
| **Saga orchestrée + outbox** | Étapes et compensation au même endroit, visibles dans `saga_log` et Jaeger | Service commandes central (d'où deux instances, ADR-009) |

Pour l'envoi des événements, deux autres solutions ont été écartées. L'envoi direct à Kafka perd l'événement si Kafka est en panne. Debezium ajoute Kafka Connect à faire tourner.

## Décision

L'orchestrateur est `orders-service` :
1. prix lus au catalogue ;
2. commande `pending`, lignes, clé d'idempotence et événement, écrits dans **une seule transaction** ;
3. réservation du stock (`FOR UPDATE`), sinon annulation et 409 ;
4. paiement, et en cas de refus, **compensation** : le stock est rendu ;
5. confirmation.

Chaque appel porte une `Idempotency-Key` dérivée. Une Saga coupée reprend avec le même POST, ou via `recover_stuck_orders` après 15 s. Un relais envoie la table `outbox` à Kafka toutes les 0,5 s, un seul relais à la fois (verrou consultatif).

**CAP/BASE :** cohérence forte (ACID) dans chaque service, parce que l'argent et le stock doivent être exacts. Entre services, cohérence à terme (BASE) : une commande reste `pending` quelques millisecondes, plutôt qu'un blocage général en cas de panne.

## Conséquences

- **Apport :** 0 violation sur 11 règles d'intégrité sous charge (`make load`). Kafka arrêté ne bloque plus les commandes (`make smoke`).
- **Coût :** une table `outbox` et un relais par service.
- **Risques :**
  - un événement peut partir deux fois : il porte un `event_id`, que le lake dédoublonne ;
  - l'outbox n'est jamais purgée, alors que Kafka ne garde que 7 jours : une purge est à prévoir.
- **Plan B :** Debezium à la place du relais si le nombre de services augmente ; chorégraphie si l'orchestrateur devient un goulot.
