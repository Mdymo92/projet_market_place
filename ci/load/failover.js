// Haute disponibilité du service commandes (critère 10) : les commandes continuent pendant qu'une instance tombe.
//
// Lancé par ci/load/failover.sh (make failover), qui arrête puis tue une instance orders-service pendant
// ce script et vérifie l'intégrité ensuite. Voir docs/haute-disponibilite.md.
//
// Contrairement à orders.js, chaque appel passe PAR KONG, comme un vrai client : Kong répartit entre
// orders-service et orders-service-2 et doit contourner celle qui est tombée.
//   orders  RATE commandes par seconde (5) pendant DURATION (90 s) : 70 % de paniers ordinaires, 30 % au-dessus de 200 EUR
//           (paiement refusé -> compensation). Le quota de Kong est de 600 appels par minute pour tous les tokens de
//           la plateforme : 5 commandes + 2 lectures par seconde = 420 par minute, nouvelles tentatives comprises on reste dessous.
//   reads   READ_RATE listes de commandes par seconde (2), aussi via Kong.
//
// Le client se comporte comme une application mobile prudente : sans réponse ou sur un 502/503/504, il renvoie la MÊME
// requête avec la MÊME Idempotency-Key (3 fois au plus, à 0,5 s d'intervalle). C'est sans risque : le serveur
// renvoie la commande qu'il a déjà créée et reprend son Saga si l'instance qui le menait est morte. Ces
// nouvelles tentatives sont comptées (gateway_errors_retried) et montrées dans le rapport ; la règle de réussite est que chaque
// commande FINIT avec une réponse (failed_after_retries == 0) et que les règles d'intégrité tiennent dans PostgreSQL.
import http from 'k6/http';
import { sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const GW = __ENV.GW_URL || 'http://kong:8000';
const RATE = parseInt(__ENV.RATE || '5', 10);
const READ_RATE = parseInt(__ENV.READ_RATE || '2', 10);
const DURATION = __ENV.DURATION || '90s';
const ORDERS_P95_MS = parseInt(__ENV.ORDERS_P95_MS || '3000', 10);
const EXPENSIVE = [11, 63, 147, 172]; // plus de 200 EUR pour 3 unités : paiement refusé

// 502/503/504 et l'absence de réponse sont retentés par le client ci-dessous : pas des échecs du test en eux-mêmes
http.setResponseCallback(http.expectedStatuses(200, 201, 409, 502, 503, 504));

const orderTime = new Trend('order_duration_with_retries', true);
const paid = new Counter('orders_paid');
const refused = new Counter('orders_payment_failed');
const cancelled = new Counter('orders_cancelled');
const retried = new Counter('gateway_errors_retried');
const failed = new Counter('failed_after_retries');
const readsFailed = new Counter('reads_failed_after_retries');
const servedBy = new Counter('answers_by_instance');  // tag instance = en-tête X-Instance

export const options = {
  scenarios: {
    orders: {
      executor: 'constant-arrival-rate', exec: 'order', rate: RATE, timeUnit: '1s', duration: DURATION,
      preAllocatedVUs: 30, maxVUs: 200,
    },
    reads: {
      executor: 'constant-arrival-rate', exec: 'read', rate: READ_RATE, timeUnit: '1s', duration: DURATION,
      preAllocatedVUs: 5, maxVUs: 50,
    },
  },
  thresholds: {
    failed_after_retries: ['count==0'],          // chaque commande a eu sa réponse
    reads_failed_after_retries: ['count==0'],
    order_duration_with_retries: [`p(95)<${ORDERS_P95_MS}`],
    orders_paid: ['count>0'],
    'answers_by_instance{instance:orders-1}': ['count>0'],  // Kong a bien utilisé les deux instances
    'answers_by_instance{instance:orders-2}': ['count>0'],
  },
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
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
  return { headers: h, timeout: '10s' };
}

// le même appel jusqu'à 4 fois tant que la passerelle répond 502/503/504 ou rien du tout
function withRetries(call, what) {
  let res;
  for (let attempt = 0; attempt < 4; attempt++) {
    res = call();
    if (res.status !== 0 && res.status < 502) return res;
    retried.add(1, { what });
    console.warn(`${what}: ${res.status || res.error} (attempt ${attempt + 1}), same request again in 0.5 s`);
    sleep(0.5);
  }
  return res;
}

export function order(data) {
  const items = Math.random() < 0.3
    ? [{ product_id: EXPENSIVE[Math.floor(Math.random() * EXPENSIVE.length)], quantity: 3 }]
    : [{ product_id: 1 + Math.floor(Math.random() * 198), quantity: 1 }];
  const body = JSON.stringify({ customer_id: 1 + Math.floor(Math.random() * 50), items });
  const key = `failover-${__VU}-${__ITER}-${Date.now()}`;

  const start = Date.now();
  const res = withRetries(() => http.post(`${GW}/v1/orders`, body, headers(data.token, key)), 'POST /v1/orders');
  orderTime.add(Date.now() - start);
  servedBy.add(1, { instance: res.headers['X-Instance'] || 'none' });
  if (res.status === 200 || res.status === 201) {
    const status = res.json('status');
    if (status === 'paid') paid.add(1);
    else if (status === 'payment_failed') refused.add(1);
    else if (status === 'cancelled') cancelled.add(1);
    else { failed.add(1); console.error(`${key}: order ended ${status}`); }
  } else if (res.status === 409) {
    cancelled.add(1); // cette souris était en rupture de stock : une réponse métier, pas une panne
  } else {
    failed.add(1);
    console.error(`${key}: POST /v1/orders -> ${res.status || res.error} ${res.body} after retries`);
  }
}

export function read(data) {
  const res = withRetries(() => http.get(`${GW}/v1/orders?limit=5`, headers(data.token)), 'GET /v1/orders');
  if (res.status !== 200) {
    readsFailed.add(1);
    console.error(`GET /v1/orders -> ${res.status || res.error} after retries`);
  }
}

export function handleSummary(data) {
  const m = (name, stat) => (data.metrics[name] ? data.metrics[name].values[stat] : 0);
  const lines = [
    `orders: paid ${m('orders_paid', 'count')}, payment refused ${m('orders_payment_failed', 'count')}, ` +
      `out of stock ${m('orders_cancelled', 'count')}, FAILED ${m('failed_after_retries', 'count')}; ` +
      `reads FAILED ${m('reads_failed_after_retries', 'count')}`,
    `answers by instance: ${Object.keys(data.metrics).filter((k) => k.startsWith('answers_by_instance{'))
      .map((k) => `${k.slice(29, -1)} ${data.metrics[k].values.count}`).join(', ')}`,
    `gateway errors absorbed by a client retry with the same Idempotency-Key: ${m('gateway_errors_retried', 'count')}`,
    `POST /v1/orders through Kong, retries included: med ${m('order_duration_with_retries', 'med').toFixed(0)} ms, ` +
      `p95 ${m('order_duration_with_retries', 'p(95)').toFixed(0)} ms, max ${m('order_duration_with_retries', 'max').toFixed(0)} ms ` +
      `(budget p95 < ${ORDERS_P95_MS} ms)`,
    `thresholds: ${Object.entries(data.metrics).filter(([, v]) => v.thresholds)
      .map(([k, v]) => `${k} ${Object.values(v.thresholds).every((t) => t.ok) ? 'ok' : 'FAILED'}`).join(', ')}`,
  ];
  return {
    stdout: `\n=== failover test summary\n${lines.join('\n')}\n`,
    '/results/failover-summary.json': JSON.stringify(data, null, 1),
  };
}
