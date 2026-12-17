# ADR-010 : Kafka en cluster de 3 brokers

- Statut : acceptée
- Date : 2026-12-17
- Responsable : Ilyes

## Contexte

Kafka transporte tous les événements (commandes, paiements, stock, expéditions, clics, alertes) vers le lac et le job temps réel. Avec un seul broker et des topics à 1 copie, l'arrêt du broker coupait tout le flux : plus d'alertes, plus de KPI temps réel, plus d'ingestion dans le lac jusqu'à son retour. Les commandes continuaient grâce à l'outbox (ADR-008), mais le sujet demande une infrastructure hautement disponible (C1.4, critère 10), et le service commandes était la seule brique redondante (ADR-009).

## Solutions possibles

| Solution | Pour | Contre |
| --- | --- | --- |
| Un broker, redémarré automatiquement par Docker | Le moins de mémoire (1 Go) | Flux coupé à chaque panne ; pas de haute disponibilité |
| 3 brokers, 3 copies par partition, `min.insync.replicas=2`, `acks=all` | Un broker peut tomber sans coupure ni perte ; c'est la configuration de référence de Kafka en production | Environ 1 Go de mémoire en plus sur le portable ; 3 conteneurs à démarrer |
| 2 brokers, 2 copies | Moins de mémoire | Avec `min.insync.replicas=2`, la perte d'un broker bloque les écritures ; avec 1, une écriture confirmée sur un seul disque peut être perdue. Et pas de majorité possible pour les contrôleurs KRaft |
| Profil Compose optionnel (1 broker par défaut, 3 sur demande) | Le lancement par défaut ne change pas | Deux configurations à tenir à jour (topics, adresses des clients) ; le jury verrait la version sans haute disponibilité |

## Décision

Trois brokers KRaft (`kafka`, `kafka-2`, `kafka-3`), chacun broker et contrôleur, dans la configuration par défaut. Chaque topic a 3 copies et `min.insync.replicas=2`, les producteurs écrivent avec `acks=all`, l'élection d'un leader en retard est interdite. Tous les clients reçoivent la liste des 3 brokers.

## Conséquences

- Un broker arrêté ne coupe rien : `make kafka-failover` arrête le broker 1, passe 5 commandes, vérifie que leurs événements partent sans attendre son retour, puis qu'il se resynchronise (11 s au premier passage).
- Deux brokers arrêtés : les écritures sont refusées (pas assez de copies), les événements attendent dans l'outbox des services et partent au retour d'un broker. On préfère attendre que perdre un paiement (CP).
- Mémoire : 3 × 768 Mo au plus au lieu d'1 Go (environ 300 Mo utilisés par broker au repos).
- Passage depuis un seul broker : arrêt complet de la stack une fois, nouveaux volumes, topics recréés vides (voir `docs/haute-disponibilite.md`, section 5).
- À surveiller : les alertes Prometheus `KafkaBrokerDown` et `KafkaUnderReplicatedPartitions`.
- Limite : les 3 brokers sont sur la même machine. En production, un broker par machine ou par zone, avec `broker.rack`.
