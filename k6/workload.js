import http from "k6/http";
import exec from "k6/execution";
import { Counter, Trend } from "k6/metrics";

const USERS = JSON.parse(open("./data/users.json"));
const PRODUCTS = JSON.parse(open("./data/products.json"));

const VUS = Number(__ENV.VUS || 10);
const WARMUP = Number(__ENV.WARMUP || 30);
const MEASURE = Number(__ENV.MEASURE || 120);
const COOLDOWN = Number(__ENV.COOLDOWN || 10);
const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";

// 50 simulated client IPs shared by 100 users (shared NAT) so per-IP and
// per-user buckets are both exercised by the same identity mix.
const IP_COUNT = 50;

const mOk = new Trend("m_ok", true);
const m429 = new Trend("m_429", true);
const mOther = new Trend("m_other", true);
const cOk = new Counter("c_ok");
const c429 = new Counter("c_429");
const cOther = new Counter("c_other");
const cProducts = new Counter("ep_products");
const cMe = new Counter("ep_users_me");
const cOrdersGet = new Counter("ep_orders_get");
const cOrdersPost = new Counter("ep_orders_post");
const cDashboard = new Counter("ep_dashboard");

export const options = {
  scenarios: {
    load: {
      executor: "ramping-vus",
      startVUs: VUS,
      stages: [
        { duration: `${WARMUP}s`, target: VUS },
        { duration: `${MEASURE}s`, target: VUS },
        { duration: `${COOLDOWN}s`, target: VUS },
      ],
      gracefulRampDown: "1s",
    },
  },
  summaryTrendStats: ["count", "avg", "med", "min", "max", "p(90)", "p(95)", "p(99)"],
  discardResponseBodies: true,
  thresholds: {},
};

function inMeasureWindow() {
  const elapsed = Date.now() - exec.scenario.startTime;
  return elapsed >= WARMUP * 1000 && elapsed < (WARMUP + MEASURE) * 1000;
}

function pick(endpoint) {
  // round-robin over users/iterations keeps per-user and per-IP load even
  const slot = (exec.vu.idInTest - 1 + exec.vu.iterationInScenario) % USERS.length;
  const user = USERS[slot];
  const ip = `10.20.${Math.floor(slot / IP_COUNT)}.${(slot % IP_COUNT) + 1}`;
  const headers = {
    Authorization: `Bearer ${user.token}`,
    "X-Forwarded-For": ip,
  };
  if (endpoint === "products") {
    return ["GET", `${BASE_URL}/products?page_size=5`, null, headers];
  }
  if (endpoint === "me") {
    return ["GET", `${BASE_URL}/users/me`, null, headers];
  }
  if (endpoint === "orders_get") {
    return ["GET", `${BASE_URL}/orders?page_size=5`, null, headers];
  }
  if (endpoint === "orders_post") {
    headers["Content-Type"] = "application/json";
    const a = PRODUCTS[slot % PRODUCTS.length];
    const b = PRODUCTS[(slot * 7 + 3) % PRODUCTS.length];
    const body = JSON.stringify({
      items: [
        { product_id: a, quantity: 1 + (slot % 3) },
        { product_id: b, quantity: 1 + (slot % 2) },
      ],
    });
    return ["POST", `${BASE_URL}/orders`, body, headers];
  }
  return ["GET", `${BASE_URL}/dashboard`, null, headers];
}

export default function () {
  // weighted mix: products 35%, users/me 20%, GET orders 20%, POST orders 10%, dashboard 15%
  const r = Math.random();
  let endpoint;
  if (r < 0.35) endpoint = "products";
  else if (r < 0.55) endpoint = "me";
  else if (r < 0.75) endpoint = "orders_get";
  else if (r < 0.85) endpoint = "orders_post";
  else endpoint = "dashboard";

  const [method, url, body, headers] = pick(endpoint);
  const res = http.request(method, url, body, {
    headers,
    tags: { endpoint },
  });
  const duration = res.timings.duration;

  if (!inMeasureWindow()) return;

  if (endpoint === "products") cProducts.add(1);
  else if (endpoint === "me") cMe.add(1);
  else if (endpoint === "orders_get") cOrdersGet.add(1);
  else if (endpoint === "orders_post") cOrdersPost.add(1);
  else cDashboard.add(1);

  if (res.status === 429) {
    c429.add(1);
    m429.add(duration);
  } else if (res.status >= 200 && res.status < 300) {
    cOk.add(1);
    mOk.add(duration);
  } else {
    cOther.add(1);
    mOther.add(duration);
  }
}

function trend(m, name) {
  const t = m[name];
  if (!t) return { count: 0 };
  const v = t.values;
  return {
    count: v.count || 0,
    avg: v.avg || 0,
    min: v.min || 0,
    med: v.med || 0,
    max: v.max || 0,
    p90: v["p(90)"] || 0,
    p95: v["p(95)"] || 0,
    p99: v["p(99)"] || 0,
  };
}

function count(m, name) {
  const c = m[name];
  return c && c.values ? c.values.count || 0 : 0;
}

export function handleSummary(data) {
  const m = data.metrics;
  const ok = count(m, "c_ok");
  const limited = count(m, "c_429");
  const other = count(m, "c_other");
  const total = ok + limited + other;
  const summary = {
    scenario: __ENV.SCENARIO || "",
    vus: VUS,
    warmup_s: WARMUP,
    measure_s: MEASURE,
    cooldown_s: COOLDOWN,
    measured_requests: total,
    ok: ok,
    limited_429: limited,
    other: other,
    rps_total: total / MEASURE,
    rps_ok: ok / MEASURE,
    rps_429: limited / MEASURE,
    lat_ok_ms: trend(m, "m_ok"),
    lat_429_ms: trend(m, "m_429"),
    lat_other_ms: trend(m, "m_other"),
    endpoints: {
      products: count(m, "ep_products"),
      users_me: count(m, "ep_users_me"),
      orders_get: count(m, "ep_orders_get"),
      orders_post: count(m, "ep_orders_post"),
      dashboard: count(m, "ep_dashboard"),
    },
    iterations: count(m, "iterations"),
    test_run_duration_ms: data.state ? data.state.testRunDurationMs : null,
  };
  const out = { stdout: `${__ENV.SCENARIO || "run"} vus=${VUS} rps=${summary.rps_total.toFixed(1)} ok=${ok} 429=${limited} other=${other}\n` };
  out[__ENV.OUT || "summary.json"] = JSON.stringify(summary, null, 2);
  return out;
}
