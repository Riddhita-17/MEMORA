import assert from "node:assert/strict";
import test from "node:test";

test("calculateVerificationRate handles normal, mixed, and zero total queries safely", () => {
  function calculateVerificationRate(verified, partiallyVerified, total) {
    if (!total || total <= 0) return 0.0;
    return Number((((verified + partiallyVerified) / total) * 100).toFixed(1));
  }

  assert.equal(calculateVerificationRate(0, 0, 0), 0.0);
  assert.equal(calculateVerificationRate(10, 0, 10), 100.0);
  assert.equal(calculateVerificationRate(5, 5, 20), 50.0);
  assert.equal(calculateVerificationRate(7, 3, 30), 33.3);
  assert.equal(calculateVerificationRate(0, 0, 5), 0.0);
});

test("computePercentiles handles empty, single, and multiple distributions without division by zero", () => {
  function computePercentiles(values) {
    if (!values || values.length === 0) {
      return { avg: 0.0, median: 0.0, p90: 0.0, p95: 0.0, min: 0.0, max: 0.0, count: 0 };
    }
    const sorted = [...values].sort((a, b) => a - b);
    const n = sorted.length;
    const p = (pct) => {
      const k = (n - 1) * (pct / 100);
      const f = Math.floor(k);
      const c = Math.min(f + 1, n - 1);
      const d = k - f;
      return Number((sorted[f] * (1 - d) + sorted[c] * d).toFixed(2));
    };
    const sum = sorted.reduce((acc, v) => acc + v, 0);
    return {
      avg: Number((sum / n).toFixed(2)),
      median: p(50),
      p90: p(90),
      p95: p(95),
      min: Number(sorted[0].toFixed(2)),
      max: Number(sorted[n - 1].toFixed(2)),
      count: n,
    };
  }

  // Empty
  const empty = computePercentiles([]);
  assert.equal(empty.avg, 0.0);
  assert.equal(empty.median, 0.0);
  assert.equal(empty.p95, 0.0);
  assert.equal(empty.count, 0);

  // Single value
  const single = computePercentiles([1250]);
  assert.equal(single.avg, 1250.0);
  assert.equal(single.median, 1250.0);
  assert.equal(single.min, 1250.0);
  assert.equal(single.max, 1250.0);

  // 10 values
  const vals = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000];
  const stats = computePercentiles(vals);
  assert.equal(stats.avg, 550.0);
  assert.equal(stats.median, 550.0);
  assert.equal(stats.min, 100.0);
  assert.equal(stats.max, 1000.0);
  assert.ok(stats.p95 >= 900.0);
});

test("timeSeriesFillGaps creates unbroken daily time series between start and end dates", () => {
  function fillGaps(seriesMap, startDateStr, endDateStr) {
    const result = [];
    const curr = new Date(startDateStr);
    const end = new Date(endDateStr);

    while (curr <= end) {
      const ds = curr.toISOString().slice(0, 10);
      if (seriesMap[ds]) {
        result.push(seriesMap[ds]);
      } else {
        result.push({
          date: ds,
          total_queries: 0,
          verified_queries: 0,
          unverified_queries: 0,
          avg_latency_ms: 0.0,
        });
      }
      curr.setUTCDate(curr.getUTCDate() + 1);
    }
    return result;
  }

  const rawMap = {
    "2026-11-01": { date: "2026-11-01", total_queries: 5, verified_queries: 3, unverified_queries: 2, avg_latency_ms: 850.0 },
    "2026-11-03": { date: "2026-11-03", total_queries: 10, verified_queries: 8, unverified_queries: 2, avg_latency_ms: 620.0 },
  };

  const filled = fillGaps(rawMap, "2026-11-01", "2026-11-03");
  assert.equal(filled.length, 3);
  assert.equal(filled[0].total_queries, 5);
  // Nov 2 gap filled with zeros
  assert.equal(filled[1].date, "2026-11-02");
  assert.equal(filled[1].total_queries, 0);
  assert.equal(filled[2].total_queries, 10);
});

test("filterQueryHistory correctly applies search query and status filters", () => {
  const queries = [
    { query_id: "q1", query_text: "What is rollback hook?", answer_status: "verified", user_name: "Alice" },
    { query_id: "q2", query_text: "Who approved cloud migration?", answer_status: "insufficient_evidence", user_name: "Bob" },
    { query_id: "q3", query_text: "What is the day-2 procedure?", answer_status: "unverified", user_name: "Alice" },
    { query_id: "q4", query_text: "Rollback database procedure", answer_status: "verified", user_name: "Bob" },
  ];

  function filterHistory(items, search, status) {
    return items.filter((item) => {
      if (status && status !== "all" && item.answer_status !== status) {
        return false;
      }
      if (search && search.trim()) {
        const s = search.trim().toLowerCase();
        const textMatch = (item.query_text || "").toLowerCase().includes(s);
        const userMatch = (item.user_name || "").toLowerCase().includes(s);
        const idMatch = (item.query_id || "").toLowerCase().includes(s);
        if (!textMatch && !userMatch && !idMatch) return false;
      }
      return true;
    });
  }

  // All filter
  assert.equal(filterHistory(queries, "", "all").length, 4);

  // Status filter
  const verified = filterHistory(queries, "", "verified");
  assert.equal(verified.length, 2);
  assert.deepEqual(verified.map((q) => q.query_id), ["q1", "q4"]);

  // Search filter
  const searchRollback = filterHistory(queries, "rollback", "all");
  assert.equal(searchRollback.length, 2);

  // Combined search + status
  const combined = filterHistory(queries, "rollback", "unverified");
  assert.equal(combined.length, 0);
});

test("formatLatency handles zero, null, undefined, milliseconds, and seconds gracefully", () => {
  function formatLatency(ms) {
    if (typeof ms !== "number" || isNaN(ms) || ms < 0) return "—";
    if (ms === 0) return "0 ms";
    if (ms < 1000) return `${Math.round(ms)} ms`;
    return `${(ms / 1000).toFixed(2)} s`;
  }

  assert.equal(formatLatency(null), "—");
  assert.equal(formatLatency(undefined), "—");
  assert.equal(formatLatency(-10), "—");
  assert.equal(formatLatency(0), "0 ms");
  assert.equal(formatLatency(85.4), "85 ms");
  assert.equal(formatLatency(750), "750 ms");
  assert.equal(formatLatency(1500), "1.50 s");
  assert.equal(formatLatency(4929.54), "4.93 s");
});

test("KPICardExtractors safely extract metrics or clear No data state on empty or legacy payloads", () => {
  function extractKPIs(summary) {
    if (!summary) return null;
    const total = summary.total_queries ?? summary.kpis?.total_queries ?? 0;
    const rate = summary.verification_rate ?? summary.verification_rate_pct ?? summary.kpis?.verification_rate_pct;
    const p95 = summary.p95_total_latency_ms ?? summary.p95_latency_ms ?? summary.kpis?.p95_latency_ms;
    const avg = summary.avg_total_latency_ms ?? summary.avg_latency_ms ?? summary.kpis?.avg_latency_ms;

    return {
      totalQuestions: total,
      verificationRateDisplay: total > 0 && rate != null ? `${rate}%` : "No data",
      p95Display: total > 0 && p95 > 0 ? `${Math.round(p95)} ms` : "No data",
      avgDisplay: total > 0 && avg > 0 ? `${Math.round(avg)} ms` : "No data",
      activeUsers: summary.active_users ?? summary.kpis?.active_users ?? 0,
      unanswered: summary.unanswered_queries ?? summary.unanswered_count ?? summary.kpis?.unanswered_count ?? 0,
      totalDocs: summary.total_documents ?? summary.active_documents ?? summary.kpis?.active_documents ?? 0,
    };
  }

  // 1. Empty company dataset (0 queries)
  const empty = extractKPIs({ total_queries: 0, verification_rate: 0.0, kpis: { total_queries: 0, verification_rate_pct: 0.0 } });
  assert.equal(empty.totalQuestions, 0);
  assert.equal(empty.verificationRateDisplay, "No data");
  assert.equal(empty.p95Display, "No data");

  // 2. Populated company dataset
  const populated = extractKPIs({
    total_queries: 32,
    verification_rate: 71.9,
    p95_total_latency_ms: 4930,
    avg_total_latency_ms: 2758,
    active_users: 1,
    unanswered_queries: 0,
    total_documents: 1,
  });
  assert.equal(populated.totalQuestions, 32);
  assert.equal(populated.verificationRateDisplay, "71.9%");
  assert.equal(populated.p95Display, "4930 ms");
  assert.equal(populated.activeUsers, 1);

  // 3. Nested legacy kpis object
  const legacy = extractKPIs({
    kpis: {
      total_queries: 5,
      verification_rate_pct: 60.0,
      p95_latency_ms: 1250,
      active_users: 2,
    },
  });
  assert.equal(legacy.totalQuestions, 5);
  assert.equal(legacy.verificationRateDisplay, "60%");
  assert.equal(legacy.p95Display, "1250 ms");
  assert.equal(legacy.activeUsers, 2);
});

test("formatAnswerabilityBreakdown accounts for all query classes and percentages consistently", () => {
  function extractAnswerability(quality) {
    if (!quality || !quality.answerability) {
      return {
        answerable: { count: 0, percentage: 0.0 },
        partiallyAnswerable: { count: 0, percentage: 0.0 },
        unanswerable: { count: 0, percentage: 0.0 },
        unclassified: { count: 0, percentage: 0.0 },
        totalCount: 0,
        hasUnclassified: false,
      };
    }
    const ans = quality.answerability;
    const aCount = ans.answerable?.count ?? 0;
    const pCount = ans.partially_answerable?.count ?? 0;
    const uCount = ans.unanswerable?.count ?? 0;
    const uncCount = ans.unclassified?.count ?? 0;
    const total = aCount + pCount + uCount + uncCount;

    return {
      answerable: { count: aCount, percentage: ans.answerable?.percentage ?? 0.0 },
      partiallyAnswerable: { count: pCount, percentage: ans.partially_answerable?.percentage ?? 0.0 },
      unanswerable: { count: uCount, percentage: ans.unanswerable?.percentage ?? 0.0 },
      unclassified: { count: uncCount, percentage: ans.unclassified?.percentage ?? 0.0 },
      totalCount: total,
      hasUnclassified: uncCount > 0,
    };
  }

  // 1. Populated company 4 (32 queries: 20 answerable, 12 partially answerable, 0 unanswerable)
  const comp4 = extractAnswerability({
    answerability: {
      answerable: { count: 20, percentage: 62.5, label: "Directly Answerable" },
      partially_answerable: { count: 12, percentage: 37.5, label: "Partially Answerable" },
      unanswerable: { count: 0, percentage: 0.0, label: "Not Answerable (Abstention)" },
      unclassified: { count: 0, percentage: 0.0, label: "Unclassified" },
    },
  });
  assert.equal(comp4.totalCount, 32);
  assert.equal(comp4.answerable.count, 20);
  assert.equal(comp4.answerable.percentage, 62.5);
  assert.equal(comp4.partiallyAnswerable.count, 12);
  assert.equal(comp4.partiallyAnswerable.percentage, 37.5);
  assert.equal(comp4.unanswerable.count, 0);
  assert.equal(comp4.unclassified.count, 0);
  assert.equal(comp4.hasUnclassified, false);

  // 2. Mixed dataset with unclassified records
  const mixed = extractAnswerability({
    answerability: {
      answerable: { count: 5, percentage: 41.7 },
      partially_answerable: { count: 3, percentage: 25.0 },
      unanswerable: { count: 2, percentage: 16.7 },
      unclassified: { count: 2, percentage: 16.7 },
    },
  });
  assert.equal(mixed.totalCount, 12);
  assert.equal(mixed.hasUnclassified, true);
  assert.equal(mixed.unclassified.count, 2);

  // 3. Empty or null quality payload
  const empty = extractAnswerability(null);
  assert.equal(empty.totalCount, 0);
  assert.equal(empty.answerable.count, 0);
  assert.equal(empty.hasUnclassified, false);
});
