import http from "k6/http";
import exec from "k6/execution";
import { Counter, Trend } from "k6/metrics";

const USERS = JSON.parse(open("./data/users.json"));
const IDENTITIES = JSON.parse(open("./data/identities.json"));
const PRODUCTS = JSON.parse(open("./data/products.json"));

const VUS = Number(__ENV.VUS || 10);
const WARMUP = Number(__ENV.WARMUP || 30);
const MEASURE = Number(__ENV.MEASURE || 120);
const COOLDOWN = Number(__ENV.COOLDOWN || 10);
const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const IDENTITY = __ENV.IDENTITY || "default";
const WORKLOAD = __ENV.WORKLOAD || "mix";

// default: 50 simulated client IPs shared by 100 signed users (shared NAT);
// other profiles spread user/tenant/API-key/IP/anonymous identities as documented.
const IP_COUNT = 50;

// Measurement-window metrics (one request per iteration; no sleep).
const mOk = new Trend("m_ok", true);
const m429 = new Trend("m_429", true);
const mOther = new Trend("m_other", true);
const m4xx = new Trend("m_4xx", true);
const mErr = new Trend("m_err", true);
const cOk = new Counter("c_ok");
const c429 = new Counter("c_429");
const cOther = new Counter("c_other");
const c4xx = new Counter("c_4xx");
const c5xx = new Counter("c_5xx");
const cTimeout = new Counter("c_timeout");
const cProducts = new Counter("ep_products");
const cMe = new Counter("ep_users_me");
const cOrdersGet = new Counter("ep_orders_get");
const cOrdersPost = new Counter("ep_orders_post");
const cDashboard = new Counter("ep_dashboard");
const cOtp = new Counter("ep_otp");

// Whole-k6-run counters (warm-up + measurement + cooldown); used for Redis
// ops/request and server-side provider-call reconciliation.
const rOk = new Counter("r_ok");
const r429 = new Counter("r_429");
const rOther = new Counter("r_other");
const r4xx = new Counter("r_4xx");
const r5xx = new Counter("r_5xx");
const rTimeout = new Counter("r_timeout");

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

function identityFor() {
  const vu = exec.vu.idInTest;
  const iter = exec.vu.iterationInScenario;
  if (IDENTITY === "default") {
    // 100 signed users sharing 50 client IPs (NAT), rotating per iteration.
    const slot = (vu - 1 + iter) % USERS.length;
    return {
      slot,
      token: USERS[slot].token,
      ip: `10.20.0.${(slot % IP_COUNT) + 1}`,
    };
  }
  const idx = (vu - 1 + iter) % IDENTITIES.length;
  const base = { slot: idx, token: IDENTITIES[idx].token };
  if (IDENTITY === "many_users") {
    // 1000 distinct users, each with its own IP (no NAT collision).
    return { ...base, ip: `10.30.${Math.floor(idx / 250)}.${(idx % 250) + 1}` };
  }
  if (IDENTITY === "nat") {
    // 1000 users behind 20 shared IPs (50 users per public IP).
    return { ...base, ip: `10.31.0.${(idx % 20) + 1}` };
  }
  if (IDENTITY === "tenants") {
    // 1000 users in 20 tenants (50 users/tenant), 200 client IPs.
    return { ...base, ip: `10.32.0.${(idx % 200) + 1}` };
  }
  if (IDENTITY === "api_keys") {
    // 1000 users mapped to 5 API keys (200 users/key), 200 client IPs.
    return { ...base, ip: `10.33.0.${(idx % 200) + 1}` };
  }
  if (IDENTITY === "mixed") {
    // 10% anonymous, 90% authenticated users; 250 shared IPs.
    return {
      ...base,
      token: idx % 10 === 0 ? null : base.token,
      ip: `10.35.0.${(idx % 250) + 1}`,
    };
  }
  if (IDENTITY === "anonymous") {
    return {
      slot: idx,
      token: null,
      ip: `10.36.${Math.floor(idx / 250)}.${(idx % 250) + 1}`,
    };
  }
  if (IDENTITY === "rotating_ip") {
    // A stable authenticated user moving across client IPs every request.
    const userSlot = (vu - 1) % IDENTITIES.length;
    return {
      slot: userSlot,
      token: IDENTITIES[userSlot].token,
      ip: `10.37.${Math.floor(iter / 250) % 250}.${(iter % 250) + 1}`,
    };
  }
  if (IDENTITY === "single") {
    // One user + one IP: deterministic quota contention.
    return { slot: 0, token: IDENTITIES[0].token, ip: "10.34.0.1" };
  }
  if (IDENTITY === "otp") {
    // 1000 accounts, 200 destinations, 200 client IPs; global budget is the
    // spending cap, destination/account/IP limits remain independently keyed.
    const dest = idx % 200;
    return {
      ...base,
      ip: `10.38.0.${(idx % 200) + 1}`,
      phone: `+1555${String(dest).padStart(7, "0")}`,
    };
  }
  throw new Error(`unknown IDENTITY profile: ${IDENTITY}`);
}

function pick(endpoint, who) {
  const headers = { "X-Forwarded-For": who.ip };
  if (who.token) headers.Authorization = `Bearer ${who.token}`;
  const slot = who.slot;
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
  if (endpoint === "otp") {
    return [
      "POST",
      `${BASE_URL}/otp/request?phone=${encodeURIComponent(who.phone)}`,
      null,
      headers,
    ];
  }
  return ["GET", `${BASE_URL}/dashboard`, null, headers];
}

export default function () {
  let endpoint;
  if (WORKLOAD === "otp") {
    endpoint = "otp";
  } else {
    // weighted mix: products 35%, users/me 20%, GET orders 20%, POST orders 10%, dashboard 15%
    const r = Math.random();
    if (r < 0.35) endpoint = "products";
    else if (r < 0.55) endpoint = "me";
    else if (r < 0.75) endpoint = "orders_get";
    else if (r < 0.85) endpoint = "orders_post";
    else endpoint = "dashboard";
  }

  const who = identityFor();
  const [method, url, body, headers] = pick(endpoint, who);
  const res = http.request(method, url, body, {
    headers,
    tags: { endpoint },
  });
  const duration = res.timings.duration;
  const status = res.status;

  // Whole-run classification.
  if (status === 0) {
    rTimeout.add(1);
    rOther.add(1);
  } else if (status === 429) {
    r429.add(1);
  } else if (status >= 200 && status < 300) {
    rOk.add(1);
  } else {
    rOther.add(1);
    if (status >= 500) r5xx.add(1);
    else if (status >= 400) r4xx.add(1);
  }

  if (!inMeasureWindow()) return;

  if (endpoint === "products") cProducts.add(1);
  else if (endpoint === "me") cMe.add(1);
  else if (endpoint === "orders_get") cOrdersGet.add(1);
  else if (endpoint === "orders_post") cOrdersPost.add(1);
  else if (endpoint === "otp") cOtp.add(1);
  else cDashboard.add(1);

  if (status === 0) {
    cTimeout.add(1);
    cOther.add(1);
    mOther.add(duration);
    mErr.add(duration);
  } else if (status === 429) {
    c429.add(1);
    m429.add(duration);
  } else if (status >= 200 && status < 300) {
    cOk.add(1);
    mOk.add(duration);
  } else {
    cOther.add(1);
    mOther.add(duration);
    if (status >= 500) {
      c5xx.add(1);
      mErr.add(duration);
    } else if (status >= 400) {
      c4xx.add(1);
      m4xx.add(duration);
    } else {
      // unexpected 1xx/3xx are treated as errors
      mErr.add(duration);
    }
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
  const other4xx = count(m, "c_4xx");
  const other5xx = count(m, "c_5xx");
  const timeouts = count(m, "c_timeout");
  const total = ok + limited + other;
  const error = other - other4xx; // 5xx + timeouts + unexpected non-4xx failures
  const rOkCount = count(m, "r_ok");
  const r429Count = count(m, "r_429");
  const rOtherCount = count(m, "r_other");
  const rTotal = rOkCount + r429Count + rOtherCount;
  const summary = {
    scenario: __ENV.SCENARIO || "",
    identity: IDENTITY,
    workload: WORKLOAD,
    vus: VUS,
    warmup_s: WARMUP,
    measure_s: MEASURE,
    cooldown_s: COOLDOWN,
    measured_requests: total,
    ok: ok,
    limited_429: limited,
    other: other,
    other_4xx: other4xx,
    other_5xx: other5xx,
    timeouts: timeouts,
    error: error,
    rps_total: total / MEASURE,
    rps_ok: ok / MEASURE,
    rps_429: limited / MEASURE,
    rps_error: error / MEASURE,
    rps_4xx_other: other4xx / MEASURE,
    rps_5xx: other5xx / MEASURE,
    lat_ok_ms: trend(m, "m_ok"),
    lat_429_ms: trend(m, "m_429"),
    lat_other_ms: trend(m, "m_other"),
    lat_4xx_ms: trend(m, "m_4xx"),
    lat_error_ms: trend(m, "m_err"),
    endpoints: {
      products: count(m, "ep_products"),
      users_me: count(m, "ep_users_me"),
      orders_get: count(m, "ep_orders_get"),
      orders_post: count(m, "ep_orders_post"),
      dashboard: count(m, "ep_dashboard"),
      otp: count(m, "ep_otp"),
    },
    iterations: count(m, "iterations"),
    run_total: rTotal,
    run_ok: rOkCount,
    run_429: r429Count,
    run_other: rOtherCount,
    run_4xx: count(m, "r_4xx"),
    run_5xx: count(m, "r_5xx"),
    run_timeouts: count(m, "r_timeout"),
    test_run_duration_ms: data.state ? data.state.testRunDurationMs : null,
  };
  const out = {
    stdout:
      `${__ENV.SCENARIO || "run"} vus=${VUS} identity=${IDENTITY} workload=${WORKLOAD} ` +
      `rps=${summary.rps_total.toFixed(1)} ok=${ok} 429=${limited} ` +
      `other=${other} (4xx=${other4xx} 5xx=${other5xx} timeout=${timeouts})\n`,
  };
  out[__ENV.OUT || "summary.json"] = JSON.stringify(summary, null, 2);
  if (__ENV.RAW_OUT) {
    out[__ENV.RAW_OUT] = JSON.stringify(
      { metrics: data.metrics, state: data.state || null },
      null,
      1,
    );
  }
  return out;
}
