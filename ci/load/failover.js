// High availability of the order service (criterion 10): orders keep flowing while an instance goes down.
//
// Run with ci/load/failover.sh (make failover), which stops then kills an orders-service instance during
// this script and checks integrity afterwards. See docs/haute-disponibilite.md.
//
// Unlike orders.js, every call goes THROUGH KONG, as a real client would: Kong balances between
// orders-service and orders-service-2 and must route around the one that is down.
//   orders  RATE orders per second (5) for DURATION (90 s): 70 % ordinary carts, 30 % carts above 200 EUR
//           (payment refused -> compensation). Kong's quota is 600 calls per minute for all tokens of
//           the platform: 5 orders + 2 reads per second = 420 per minute, retries included stay under it.
//   reads   READ_RATE order lists per second (2), also through Kong.
//
// The client behaves like a careful mobile app: if it gets no answer or a 502/503/504, it sends the SAME
// request again with the SAME Idempotency-Key (at most 3 times, 0.5 s apart). That is safe: the server
// returns the order it already created and resumes its Saga if the instance running it died. These
// retries are counted (gateway_errors_retried) and shown in the report; the pass rule is that every
// order ENDS with an answer (failed_after_retries == 0) and the integrity rules hold in PostgreSQL.
import http from 'k6/http';
import { sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const GW = __ENV.GW_URL || 'http://kong:8000';
const RATE = parseInt(__ENV.RATE || '5', 10);
const READ_RATE = parseInt(__ENV.READ_RATE || '2', 10);
const DURATION = __ENV.DURATION || '90s';
const ORDERS_P95_MS = parseInt(__ENV.ORDERS_P95_MS || '3000', 10);
const EXPENSIVE = [11, 63, 147, 172]; // more than 200 EUR for 3 units: payment refused

// 502/503/504 and no answer are retried by the client below: not failures of the run by themselves
http.setResponseCallback(http.expectedStatuses(200, 201, 409, 502, 503, 504));

const orderTime = new Trend('order_duration_with_retries', true);
const paid = new Counter('orders_paid');
const refused = new Counter('orders_payment_failed');
const cancelled = new Counter('orders_cancelled');
const retried = new Counter('gateway_errors_retried');
const failed = new Counter('failed_after_retries');
const readsFailed = new Counter('reads_failed_after_retries');
const servedBy = new Counter('answers_by_instance');  // tag instance = X-Instance header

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
    failed_after_retries: ['count==0'],          // every order got its answer
    reads_failed_after_retries: ['count==0'],
    order_duration_with_retries: [`p(95)<${ORDERS_P95_MS}`],
    orders_paid: ['count>0'],
    'answers_by_instance{instance:orders-1}': ['count>0'],  // Kong did use both instances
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

// the same call up to 4 times while the gateway answers 502/503/504 or nothing at all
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
    cancelled.add(1); // that mouse was out of stock: a business answer, not an outage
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
