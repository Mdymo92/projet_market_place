# ADR-008 : Outbox transactionnelle pour les événements de la Saga

- Statut : acceptée
- Date : 2026-12-15
- Responsable : Ilyes, Philip

## Contexte

Quand une commande est payée, refusée ou annulée, le service l'enregistre dans PostgreSQL puis prévient Kafka, qui alimente les alertes en direct et le lake.
Risque : si Kafka tombe en panne, ou si le service plante juste après l'enregistrement, l'événement n'est jamais envoyé. Le tableau de bord rate des commandes, et on ne peut pas les rattraper.

## Solutions possibles

| Solution | Pour | Contre |
| --- | --- | --- |
| Envoyer à Kafka directement pendant la commande | Simple, rien à ajouter | Kafka en panne : l'événement est perdu, ou la commande est refusée ; chaque commande attend Kafka |
| Garder les événements dans une file en mémoire du service, et réessayer | Pas de table en plus | Perdus si le service redémarre ou plante |
| Capture des changements de la base (Debezium) | Aucun code dans les services | Un outil de plus à installer et à faire tourner (Kafka Connect) ; des événements à la forme des lignes SQL, pas de nos contrats |
| Outbox : écrire l'événement dans une table de la base, un relais l'envoie ensuite à Kafka | Zone tampon : rien n'est perdu, on rattrape quand Kafka revient | Une table de plus ; un événement peut partir deux fois |

## Décision

L'outbox. Chaque service écrit ses événements dans sa table `outbox`, dans la même transaction que la commande. Un relais en tâche de fond les envoie à Kafka, puis les marque comme envoyés.

## Conséquences

- Kafka en panne ne bloque plus les commandes : les événements attendent dans l'outbox et partent dès que Kafka revient (testé dans `make smoke`).
- Même transaction : jamais une commande sans son événement, ni l'inverse, même si le service plante.
- Un événement peut être envoyé deux fois : chaque événement a un `event_id`, et le lake supprime les doublons.
- À surveiller : le nombre d'événements en attente (`outbox_pending_events` dans Grafana).
