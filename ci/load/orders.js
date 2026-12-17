// Test de charge du Saga de commande et de ses bases (critère 4 : intégrité et performance sous charge).
//
// Lancement (stack démarrée, `make seed` fait) :   make load
//   = docker compose --profile load run --rm k6 run /scripts/orders.js
// Ensuite ci/load/integrity.sql vérifie, dans PostgreSQL, que rien n'a été perdu, dupliqué ou survendu.
//
// Scénarios :
//   quota    d'abord, seul : via Kong, 1300 listes de commandes en quelques secondes : la passerelle doit répondre 429
//            au-delà de son quota de 600 appels par minute. Kong compte par minute d'horloge (fenêtre fixe) : une rafale
//            à cheval sur hh:mm:59 est coupée en deux fenêtres, donc 700 appels passaient à 378 par minute au plus sans
//            un seul 429. 1300 = plus de deux fois le quota : une des deux fenêtres dépasse toujours 600.
//   orders   RATE commandes par seconde (12 = le rythme de passage en caisse de la démo black friday, 750 par minute)
//            pendant DURATION, directement au service commandes (pas via Kong : son
//            quota de 600 appels par minute est une protection testée à part, pas la capacité qu'on mesure).
//            Mélange : 60 % de paniers ordinaires, 25 % au-dessus de 200 EUR (paiement refusé -> compensation du Saga),
//            15 % d'une unité du produit HOT, dont le stock est mis bas avant le test : les acheteurs se disputent
//            les dernières unités (SELECT ... FOR UPDATE), les retardataires reçoivent 409. 5 % des appels sont envoyés deux fois
//            avec la même Idempotency-Key et doivent renvoyer la même commande (200).
//   reads    READ_RATE lectures par seconde en même temps : liste des commandes (PostgreSQL) et stock d'un produit.
// Des rythmes plus élevés trouvent la limite de la plateforme : RATE=25 make load (voir docs/performance.md).
import http from 'k6/http';
import { check } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const ORDERS = __ENV.ORDERS_URL || 'http://orders-service:8000';
const STOCK = __ENV.STOCK_URL || 'http://stock-service:8000';
const GW = __ENV.GW_URL || 'http://kong:8000';
const RATE = parseInt(__ENV.RATE || '12', 10);
const READ_RATE = parseInt(__ENV.READ_RATE || '15', 10);
const DURATION = __ENV.DURATION || '60s';
const HOT = parseInt(__ENV.HOT_PRODUCT || '42', 10);
const QUOTA_CALLS = 1300;  // plus de deux fois les 600 par minute de Kong : voir le scénario quota plus haut
// budgets de latence (p95, ms). Les valeurs par défaut sont pour une machine dédiée (portable : p95 des commandes vers 130 ms).
// Le smoke test en passe de plus larges : sur le runner GitHub partagé, Spark, Kafka et toute la stack se partagent
// 4 cœurs et le p95 passe de 0,3 à 5,2 s d'un lancement à l'autre ; les erreurs et l'intégrité restent strictes.
const ORDERS_P95_MS = parseInt(__ENV.ORDERS_P95_MS || '1000', 10);
const READS_P95_MS = parseInt(__ENV.READS_P95_MS || '500', 10);

// souris entre 89,99 et 159,99 EUR : 3 d'entre elles coûtent plus de 200 EUR, le paiement est refusé
const EXPENSIVE = [11, 63, 147, 172];

http.setResponseCallback(http.expectedStatuses(200, 201, 409, 429));

const sagaTime = new Trend('saga_duration', true);
const paid = new Counter('orders_paid');
const refused = new Counter('orders_payment_failed');
const outOfStock = new Counter('orders_out_of_stock');
const replays = new Counter('orders_replayed');
const unexpected = new Counter('unexpected_responses');
const quota429 = new Counter('gateway_429');
const quotaLeft = new Trend('gateway_quota_remaining');  // X-RateLimit-Remaining-Minute envoyé par Kong

export const options = {
  scenarios: {
    // d'abord, seul : sous charge, les appels seraient trop lents pour atteindre 600 en une minute
    quota: { executor: 'shared-iterations', exec: 'quota', vus: 50, iterations: QUOTA_CALLS, maxDuration: '25s' },
    orders: {
      executor: 'constant-arrival-rate', exec: 'order', rate: RATE, timeUnit: '1s', duration: DURATION,
      preAllocatedVUs: 50, maxVUs: 300, startTime: '30s',
    },
    reads: {
      executor: 'constant-arrival-rate', exec: 'read', rate: READ_RATE, timeUnit: '1s', duration: DURATION,
      preAllocatedVUs: 10, maxVUs: 100, startTime: '30s',
    },
  },
  thresholds: {
    'unexpected_responses': ['count==0'],          // seulement 200, 201 ou 409 (rupture de stock) venant du Saga
    'http_req_failed{scenario:orders}': ['rate<0.01'],
    'http_req_failed{scenario:reads}': ['rate<0.01'],
    'http_req_duration{scenario:orders}': [`p(95)<${ORDERS_P95_MS}`],
    'http_req_duration{scenario:reads}': [`p(95)<${READS_P95_MS}`],
    'orders_out_of_stock': ['count>0'],           // le produit disputé a bien été épuisé
    'gateway_429': ['count>0'],                   // quota Kong appliqué
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export function setup() {
  const login = http.post(`${GW}/v1/auth/login`,
    JSON.stringify({ email: 'admin@market.local', password: __ENV.ADMIN_PASSWORD }),
    { headers: { 'Content-Type': 'application/json' } });
  if (login.status !== 200) throw new Error(`login failed: ${login.status} ${login.body}`);
  return { token: login.json('access_token') };
}

function headers(token, key) {
  const h = { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` };
  if (key) h['Idempotency-Key'] = key;
  return { headers: h };
}

function pick(list) { return list[Math.floor(Math.random() * list.length)]; }
function product() { return 1 + Math.floor(Math.random() * 198); }

export function order(data) {
  const r = Math.random();
  let items;
  if (r < 0.15) items = [{ product_id: HOT, quantity: 1 }];
  else if (r < 0.40) items = [{ product_id: pick(EXPENSIVE), quantity: 3 }];
  else items = [{ product_id: product(), quantity: 1 }];
  const body = JSON.stringify({ customer_id: 1 + Math.floor(Math.random() * 50), items });
  const key = `load-${__VU}-${__ITER}-${Date.now()}`;

  const res = http.post(`${ORDERS}/v1/orders`, body, headers(data.token, key));
  sagaTime.add(res.timings.duration);
  if (res.status === 201) {
    const status = res.json('status');
    if (status === 'paid') paid.add(1);
    else if (status === 'payment_failed') refused.add(1);
    else unexpected.add(1, { reason: `status ${status}` });
  } else if (res.status === 409) {
    outOfStock.add(1);
  } else {
    unexpected.add(1, { reason: `http ${res.status}` });
    console.error(`POST /v1/orders -> ${res.status} ${res.body}`);
  }

  if (res.status === 201 && Math.random() < 0.05) {  // le client n'a pas reçu la réponse et réessaie
    const again = http.post(`${ORDERS}/v1/orders`, body, headers(data.token, key));
    replays.add(1);
    if (!check(again, { 'same key -> same order (200)': (a) => a.status === 200 && a.json('id') === res.json('id') })) {
      unexpected.add(1, { reason: 'replay' });
      console.error(`replay of ${key} -> ${again.status} ${again.body} (first answer: order ${res.json('id')})`);
    }
  }
}

export function read(data) {
  if (Math.random() < 0.5) {
    check(http.get(`${ORDERS}/v1/orders?limit=20`, headers(data.token)), { 'order list 200': (r) => r.status === 200 });
  } else {
    check(http.get(`${STOCK}/v1/inventory/stock?product_id=${product()}`, headers(data.token)),
      { 'stock 200': (r) => r.status === 200 });
  }
}

export function quota(data) {
  const res = http.get(`${GW}/v1/orders?limit=1`, headers(data.token));
  const left = res.headers['X-Ratelimit-Remaining-Minute'];
  if (left !== undefined) quotaLeft.add(parseInt(left, 10));
  if (res.status === 429) quota429.add(1);
  else if (res.status !== 200) {
    unexpected.add(1, { reason: `gateway ${res.status}` });
    console.error(`GET /v1/orders through Kong -> ${res.status} ${res.body}`);
  }
}

export function handleSummary(data) {
  const m = (name, stat) => (data.metrics[name] ? data.metrics[name].values[stat] : 0);
  const lines = [
    `orders sent: ${m('http_reqs', 'count')} requests in total`,
    `saga: paid ${m('orders_paid', 'count')}, payment refused ${m('orders_payment_failed', 'count')}, ` +
      `out of stock ${m('orders_out_of_stock', 'count')}, replays ${m('orders_replayed', 'count')}, ` +
      `unexpected ${m('unexpected_responses', 'count')}`,
    `POST /v1/orders (whole Saga): med ${m('saga_duration', 'med').toFixed(0)} ms, ` +
      `p95 ${m('saga_duration', 'p(95)').toFixed(0)} ms, p99 ${m('saga_duration', 'p(99)').toFixed(0)} ms, ` +
      `max ${m('saga_duration', 'max').toFixed(0)} ms (budget p95 < ${ORDERS_P95_MS} ms)`,
    `reads during the load: med ${m('http_req_duration{scenario:reads}', 'med').toFixed(0)} ms, ` +
      `p95 ${m('http_req_duration{scenario:reads}', 'p(95)').toFixed(0)} ms (budget p95 < ${READS_P95_MS} ms)`,
    `throughput: ${(m('orders_paid', 'count') + m('orders_payment_failed', 'count') + m('orders_out_of_stock', 'count')) /
      (parseInt(DURATION, 10) || 60)} orders/s`,
    `gateway quota: ${m('gateway_429', 'count')} answers 429 out of ${QUOTA_CALLS} calls ` +
      `(lowest X-RateLimit-Remaining-Minute seen: ${data.metrics.gateway_quota_remaining ? m('gateway_quota_remaining', 'min') : 'no header'})`,
    `thresholds: ${Object.entries(data.metrics).filter(([, v]) => v.thresholds)
      .map(([k, v]) => `${k} ${Object.values(v.thresholds).every((t) => t.ok) ? 'ok' : 'FAILED'}`).join(', ')}`,
  ];
  return {
    stdout: `\n=== load test summary\n${lines.join('\n')}\n`,
    '/results/summary.json': JSON.stringify(data, null, 1),
  };
}
