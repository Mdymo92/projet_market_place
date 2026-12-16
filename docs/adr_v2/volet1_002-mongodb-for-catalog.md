# ADR-002 : MongoDB pour le catalogue produits
# Volet 1 : SQL & NoSQL
## Contexte

Les produits ont des champs différents selon la catégorie (pointures de chaussures, autonomie d'un casque, longueur de câble). Le catalogue est beaucoup plus lu qu'écrit, et l'onglet Catalogue a besoin d'une recherche par nom et par catégorie.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| PostgreSQL avec JSONB | Une seule base à faire tourner, transactions | Requêter et valider des attributs libres est moins pratique |
| MongoDB | Les documents collent naturellement aux produits, validation `$jsonSchema` des champs obligatoires, index texte | Une base de plus, pas de foreign key vers les commandes |
| Elasticsearch | Meilleure recherche | Pas un stockage principal, lourd à faire tourner |

## Décision

MongoDB 7, collection `catalog`, champs obligatoires validés par `$jsonSchema`, `attributes` souples, prix en centimes entiers. Le lien avec PostgreSQL est `product_id`, vérifié par le code.

## Conséquences

- BASE est acceptable ici : un prix affiché avec quelques secondes de retard n'est pas une perte, le service commandes relit le prix au moment de la commande.
- Pas de foreign key entre les bases : le service commandes doit vérifier qu'un `product_id` existe.
- Les modifications publient un événement `product_updated` pour que le lake garde l'historique des prix. MongoDB tourne sur un seul serveur (pas de replica set, donc pas de transaction multi-documents) : l'événement est ajouté dans un tableau `outbox` du document produit par le même update que la modification (un document = atomique), puis un relais du service catalogue l'envoie à Kafka et le retire.
