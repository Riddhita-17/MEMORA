import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  ApiError,
  apiRequest,
  extractErrorMessage,
  getApiBaseUrl,
  getCookieValue,
  getCsrfToken,
  setCsrfToken,
  setUnauthorizedHandler,
} from "../src/api/client.js";
import {
  buildLiveGraphData,
  GRAPH_LAYOUT_METRICS,
  normalizeValidationStatus,
} from "../src/utils/graphTransform.js";
import {
  extractTokenFromSearch,
  validateNewPasswordPair,
} from "../src/utils/authTokenUrl.js";

test("getApiBaseUrl defaults to FastAPI localhost:8000 and strips trailing slashes", () => {
  assert.equal(getApiBaseUrl({}), "http://localhost:8000");
  assert.equal(getApiBaseUrl({ VITE_API_URL: "http://127.0.0.1:8080/" }), "http://127.0.0.1:8080");
  // Phase 6C Stage 2: relative same-origin support
  assert.equal(getApiBaseUrl({ VITE_API_URL: "" }), "");
  assert.equal(getApiBaseUrl({ VITE_API_URL: "/" }), "");
  assert.equal(getApiBaseUrl({ VITE_API_URL: "/api" }), "/api");
  assert.equal(getApiBaseUrl({ VITE_API_URL: "/api/" }), "/api");
});

test("extractErrorMessage supports unified error, FastAPI detail strings, and lists", () => {
  assert.equal(extractErrorMessage({ error: "Invalid email or password." }), "Invalid email or password.");
  assert.equal(extractErrorMessage({ detail: "Authentication required." }), "Authentication required.");
  assert.equal(
    extractErrorMessage({ detail: [{ msg: "Field required" }] }),
    "Field required",
  );
  assert.equal(extractErrorMessage(null, "Fallback error"), "Fallback error");
});

test("apiRequest sends cookie credentials, parses FastAPI errors, and invokes 401 handler", async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith("/experts")) {
      return new Response(
        JSON.stringify({ total: 1, experts: [{ name: "Support" }] }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.endsWith("/decisions")) {
      return new Response(
        JSON.stringify({ error: "Authentication required." }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      );
    }
    throw new TypeError("connect ECONNREFUSED");
  };

  let unauthorizedEvents = 0;
  setUnauthorizedHandler(() => {
    unauthorizedEvents += 1;
  });

  try {
    const ok = await apiRequest("/experts", {
      fetchImpl: fakeFetch,
      baseUrl: "http://localhost:8000",
    });
    assert.equal(ok.total, 1);
    assert.equal(calls[0].init.credentials, "include");

    await assert.rejects(
      apiRequest("/decisions", {
        fetchImpl: fakeFetch,
        baseUrl: "http://localhost:8000",
        skipUnauthorizedHandler: true,
      }),
      (err) => err instanceof ApiError && err.status === 401,
    );
    assert.equal(unauthorizedEvents, 0);

    await assert.rejects(
      apiRequest("/decisions", {
        fetchImpl: fakeFetch,
        baseUrl: "http://localhost:8000",
      }),
      (err) =>
        err instanceof ApiError &&
        err.status === 401 &&
        err.message === "Authentication required.",
    );
    assert.equal(unauthorizedEvents, 1);

    await assert.rejects(
      apiRequest("/risks", {
        fetchImpl: fakeFetch,
        baseUrl: "http://localhost:8000",
      }),
      /Unable to reach the MEMORA server/,
    );
  } finally {
    setUnauthorizedHandler(null);
  }
});

test("buildLiveGraphData preserves ACCEPT/REVIEW distinctions and never fabricates data", () => {
  const empty = buildLiveGraphData({ entities: [], relationships: [] });
  assert.equal(empty.allNodes.length, 0);
  assert.equal(empty.nodes.length, 0);
  assert.equal(empty.edges.length, 0);

  assert.equal(normalizeValidationStatus("accept"), "ACCEPT");
  assert.equal(normalizeValidationStatus("REVIEW"), "REVIEW");
  assert.equal(normalizeValidationStatus(""), "REVIEW");

  const sampleEntities = [
    {
      entity_id: "E002",
      canonical_name: "Support",
      entity_type: "TEAM",
      validation_status: "ACCEPT",
      source_document: "Hosted Comms Runbook",
      source_doc_id: "doc_comms_1",
    },
    {
      entity_id: "E006",
      canonical_name: "Unverified Team",
      entity_type: "TEAM",
      validation_status: "REVIEW",
      validation_reason: "Low confidence ambiguity",
      source_document: "Draft Note",
      source_doc_id: "doc_draft_1",
    },
  ];
  const sampleRelationships = [
    {
      relationship_id: "R002",
      source_entity_id: "E002",
      source: "Support",
      source_type: "TEAM",
      relationship: "OWNS",
      target_entity_id: "",
      target: "Hosted Customer Updates",
      target_type: "PROCESS",
      validation_status: "ACCEPT",
      source_document: "Hosted Comms Runbook",
      source_doc_id: "doc_comms_1",
      source_chunk_id: "doc_comms_1_0",
      evidence: "Support owns hosted customer updates during outages.",
    },
    {
      relationship_id: "R035",
      source_entity_id: "E006",
      source: "Unverified Team",
      source_type: "TEAM",
      relationship: "REVIEWS",
      target_entity_id: "",
      target: "Legacy Procedure",
      target_type: "PROCESS",
      validation_status: "REVIEW",
      validation_reason: "Needs human verification",
      source_document: "Draft Note",
      source_doc_id: "doc_draft_1",
      source_chunk_id: "doc_draft_1_0",
      evidence: "Possibly outdated draft note.",
    },
  ];

  const allGraph = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
  });
  assert.equal(allGraph.counts.acceptNodes, 2);
  assert.equal(allGraph.counts.reviewNodes, 2);
  assert.equal(allGraph.counts.acceptEdges, 1);
  assert.equal(allGraph.counts.reviewEdges, 1);
  assert.equal(allGraph.edges.find((e) => e.id === "R002").label, "OWNS");
  assert.equal(allGraph.edges.find((e) => e.id === "R035").label, "[REVIEW] REVIEWS");

  const acceptOnly = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
    statusFilter: "ACCEPT",
  });
  assert.equal(acceptOnly.nodes.length, 2);
  assert.ok(acceptOnly.nodes.every((n) => n.data.validationStatus === "ACCEPT"));
  assert.equal(acceptOnly.edges.length, 1);
  assert.equal(acceptOnly.edges[0].id, "R002");

  const reviewSearch = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
    search: "doc_draft_1",
  });
  assert.equal(reviewSearch.nodes.length, 2);
  assert.equal(reviewSearch.edges.length, 1);
  assert.equal(reviewSearch.edges[0].id, "R035");
});

function parseCsvRows(csvText) {
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;

  for (let i = 0; i < csvText.length; i += 1) {
    const ch = csvText[i];
    if (inQuotes) {
      if (ch === '"' && csvText[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n") {
      row.push(field.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      field = "";
    } else {
      field += ch;
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field.replace(/\r$/, ""));
    rows.push(row);
  }
  const [header, ...body] = rows;
  return body
    .filter((cols) => cols.some((val) => val.trim().length > 0))
    .map((cols) =>
      Object.fromEntries(header.map((col, idx) => [col.trim(), (cols[idx] ?? "").trim()])),
    );
}

function assertZeroNodeOverlaps(nodes) {
  const rects = nodes.map((node) => ({
    id: node.id,
    x1: node.position.x,
    y1: node.position.y,
    x2:
      node.position.x +
      (node.data.nodeKind === "relationship_target"
        ? GRAPH_LAYOUT_METRICS.targetWidth
        : GRAPH_LAYOUT_METRICS.curatedWidth),
    y2: node.position.y + GRAPH_LAYOUT_METRICS.nodeHeight,
  }));

  for (let i = 0; i < rects.length; i += 1) {
    for (let j = i + 1; j < rects.length; j += 1) {
      const a = rects[i];
      const b = rects[j];
      const overlapX = a.x1 < b.x2 + 12 && a.x2 + 12 > b.x1;
      const overlapY = a.y1 < b.y2 + 12 && a.y2 + 12 > b.y1;
      assert.equal(
        overlapX && overlapY,
        false,
        `Nodes ${a.id} and ${b.id} overlap or sit too close`,
      );
    }
  }
}

test("real curated KG dataset yields transparent counts and zero node overlaps", () => {
  const testDir = path.dirname(fileURLToPath(import.meta.url));
  const dataDir = path.resolve(testDir, "..", "..", "backend", "data");
  const entityRows = parseCsvRows(
    fs.readFileSync(path.join(dataDir, "MEMORA_graph_entities.csv"), "utf8"),
  );
  const relRows = parseCsvRows(
    fs.readFileSync(path.join(dataDir, "MEMORA_graph_relationships.csv"), "utf8"),
  ).map((row, idx) => ({
    ...row,
    relationship_id: row.relationship_id || `R${String(idx + 1).padStart(3, "0")}`,
    source: row.source_entity,
    target: row.target_entity,
  }));

  const acceptEntities = entityRows.filter((e) => e.validation_status === "ACCEPT");
  const acceptRels = relRows.filter((r) => r.validation_status === "ACCEPT");

  const defaultGraph = buildLiveGraphData({
    entities: acceptEntities,
    relationships: acceptRels,
  });
  assert.equal(defaultGraph.counts.curatedEntitiesAll, 25);
  assert.equal(defaultGraph.counts.conceptTargetsAll, 31);
  assert.equal(defaultGraph.counts.visibleCuratedEntities, 25);
  assert.equal(defaultGraph.counts.visibleConceptTargets, 31);
  assert.equal(defaultGraph.counts.acceptEdges, 33);
  assert.equal(defaultGraph.nodes.length, 56);
  assert.equal(defaultGraph.edges.length, 33);
  assertZeroNodeOverlaps(defaultGraph.nodes);

  const reviewGraph = buildLiveGraphData({
    entities: entityRows,
    relationships: relRows,
  });
  assert.equal(reviewGraph.counts.curatedEntitiesAll, 27);
  assert.equal(reviewGraph.counts.reviewCuratedEntities, 2);
  assert.equal(reviewGraph.counts.reviewEdges, 2);
  assertZeroNodeOverlaps(reviewGraph.nodes);

  const roleFiltered = buildLiveGraphData({
    entities: entityRows,
    relationships: relRows,
    typeFilter: "ROLE",
    statusFilter: "ACCEPT",
  });
  assert.ok(roleFiltered.counts.visibleCuratedEntities > 0);
  assert.ok(roleFiltered.edges.length > 0);
  assert.ok(roleFiltered.nodes.every((n) => n.data.validationStatus === "ACCEPT"));
  assertZeroNodeOverlaps(roleFiltered.nodes);
});

test("CSRF helper parses memora_csrf cookie, attaches X-CSRF-Token on unsafe methods, and clears cache", async () => {
  setCsrfToken("");
  assert.equal(getCookieValue("memora_csrf", "foo=bar; memora_csrf=tok%20123; z=1"), "tok 123");
  assert.equal(getCsrfToken("memora_csrf=cookie-tok-1"), "cookie-tok-1");

  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    if (url.endsWith("/auth/login")) {
      return new Response(
        JSON.stringify({ user: { email: "a@b.com" }, csrf_token: "body-csrf-tok" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.endsWith("/company/settings")) {
      return new Response(
        JSON.stringify({ company: { name: "Updated" } }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.endsWith("/experts")) {
      return new Response(
        JSON.stringify({ experts: [] }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.endsWith("/auth/logout")) {
      return new Response(
        JSON.stringify({ message: "Logged out" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    return new Response(
      JSON.stringify({ detail: "Authentication required." }),
      { status: 401, headers: { "Content-Type": "application/json" } },
    );
  };

  setUnauthorizedHandler(null);

  await apiRequest("/auth/login", {
    fetchImpl: fakeFetch,
    method: "POST",
    body: { email: "a@b.com", password: "secret" },
  });
  assert.equal(getCsrfToken(""), "body-csrf-tok");

  await apiRequest("/experts", {
    fetchImpl: fakeFetch,
    method: "GET",
  });
  assert.equal(calls[1].init.headers["X-CSRF-Token"], undefined);

  await apiRequest("/company/settings", {
    fetchImpl: fakeFetch,
    method: "PATCH",
    body: { name: "Updated" },
  });
  assert.equal(calls[2].init.headers["X-CSRF-Token"], "body-csrf-tok");

  await apiRequest("/company/settings", {
    fetchImpl: fakeFetch,
    method: "PATCH",
    cookieHeader: "memora_csrf=cookie-override-tok",
    body: { name: "Updated" },
  });
  assert.equal(calls[3].init.headers["X-CSRF-Token"], "cookie-override-tok");

  await apiRequest("/auth/logout", {
    fetchImpl: fakeFetch,
    method: "POST",
  });
  assert.equal(calls[4].init.headers["X-CSRF-Token"], "body-csrf-tok");
  assert.equal(getCsrfToken(""), "");

  setCsrfToken("ephemeral-tok");
  await assert.rejects(
    () => apiRequest("/ask", { fetchImpl: fakeFetch, method: "POST", body: { question: "hi" } }),
    (err) => err instanceof ApiError && err.status === 401,
  );
  assert.equal(getCsrfToken(""), "");
});

test("Phase 6B authTokenUrl helpers extract query tokens and validate password pairs", () => {
  assert.equal(extractTokenFromSearch("?token=abc"), "abc");
  assert.equal(extractTokenFromSearch("?foo=bar&token=%20tok123%20"), "tok123");
  assert.equal(extractTokenFromSearch(""), "");

  assert.notEqual(validateNewPasswordPair("short", "short"), "");
  assert.notEqual(validateNewPasswordPair("validpass1", "validpass2"), "");
  assert.equal(validateNewPasswordPair("validpass1", "validpass1"), "");
});

test("Phase 6B account endpoints attach X-CSRF-Token when CSRF token is present", async () => {
  const seen = [];
  const fakeFetch = async (url, init) => {
    seen.push({ url, method: init.method, csrf: init.headers["X-CSRF-Token"] });
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      text: async () => JSON.stringify({ status: "ok" }),
    };
  };

  setCsrfToken("phase6b-csrf-token");
  try {
    await apiRequest("/company/invitations", {
      fetchImpl: fakeFetch,
      method: "POST",
      body: { email: "teammate@example.com", role: "member" },
    });
    await apiRequest("/company/invitations/1", {
      fetchImpl: fakeFetch,
      method: "DELETE",
    });
    await apiRequest("/auth/forgot-password", {
      fetchImpl: fakeFetch,
      method: "POST",
      body: { email: "user@example.com" },
    });
    await apiRequest("/auth/invitations/accept", {
      fetchImpl: fakeFetch,
      method: "POST",
      body: { token: "tok", password: "NewPassword123!" },
    });
  } finally {
    setCsrfToken("");
  }

  assert.equal(seen.length, 4);
  for (const req of seen) {
    assert.equal(req.csrf, "phase6b-csrf-token");
  }
});
