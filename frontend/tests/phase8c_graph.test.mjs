import assert from "node:assert/strict";
import test from "node:test";
import {
  buildLiveGraphData,
  normalizeValidationStatus,
} from "../src/utils/graphTransform.js";

test("normalizeValidationStatus strictly validates ACCEPT and flags anything else as REVIEW", () => {
  assert.equal(normalizeValidationStatus("ACCEPT"), "ACCEPT");
  assert.equal(normalizeValidationStatus("accept"), "ACCEPT");
  assert.equal(normalizeValidationStatus(" Accept "), "ACCEPT");
  assert.equal(normalizeValidationStatus("REVIEW"), "REVIEW");
  assert.equal(normalizeValidationStatus("PENDING"), "REVIEW");
  assert.equal(normalizeValidationStatus(""), "REVIEW");
  assert.equal(normalizeValidationStatus(null), "REVIEW");
  assert.equal(normalizeValidationStatus(undefined), "REVIEW");
});

test("buildLiveGraphData constructs graph with provenance, categories, and relationship types", () => {
  const sampleEntities = [
    {
      entity_id: "E001",
      canonical_name: "Solution Engineer",
      entity_type: "ROLE",
      validation_status: "ACCEPT",
      provenance: "shared_baseline",
    },
    {
      entity_id: "E002",
      canonical_name: "Customer Support",
      entity_type: "DEPARTMENT",
      validation_status: "ACCEPT",
      company_id: 1, // provenance inferred as company_uploaded
    },
    {
      entity_id: "E003",
      canonical_name: "Audit Service",
      entity_type: "TECHNOLOGY",
      validation_status: "REVIEW",
      provenance: "company_uploaded",
    },
  ];

  const sampleRelationships = [
    {
      relationship_id: "R001",
      source: "Solution Engineer",
      source_entity_id: "E001",
      source_type: "ROLE",
      relationship: "ESCALATES_TO",
      target: "Customer Support",
      target_entity_id: "E002",
      target_type: "DEPARTMENT",
      validation_status: "ACCEPT",
      provenance: "shared_baseline",
      evidence: "Solution Engineers escalate high-severity tickets to Support.",
    },
    {
      relationship_id: "R002",
      source: "Customer Support",
      source_entity_id: "E002",
      source_type: "DEPARTMENT",
      relationship: "INTEGRATES_WITH",
      target: "Audit Service",
      target_entity_id: "E003",
      target_type: "TECHNOLOGY",
      validation_status: "REVIEW",
      provenance: "company_uploaded",
      evidence: "Support connects to audit service in pilot phase.",
    },
  ];

  const result = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
  });

  assert.equal(result.allNodes.length, 3);
  assert.equal(result.allEdges.length, 2);
  assert.deepEqual(result.entityTypes, ["DEPARTMENT", "ROLE", "TECHNOLOGY"]);
  assert.deepEqual(result.relationshipTypes, ["ESCALATES_TO", "INTEGRATES_WITH"]);

  const nodeE1 = result.allNodes.find((n) => n.id === "E001");
  assert.ok(nodeE1);
  assert.equal(nodeE1.data.provenance, "shared_baseline");
  assert.equal(nodeE1.data.category, "ROLE");
  assert.equal(nodeE1.data.validationStatus, "ACCEPT");

  const nodeE2 = result.allNodes.find((n) => n.id === "E002");
  assert.ok(nodeE2);
  assert.equal(nodeE2.data.provenance, "company_uploaded");
});

test("buildLiveGraphData filters by relTypeFilter accurately", () => {
  const sampleEntities = [
    { entity_id: "E001", canonical_name: "Engineer", entity_type: "ROLE", validation_status: "ACCEPT" },
    { entity_id: "E002", canonical_name: "Support", entity_type: "ROLE", validation_status: "ACCEPT" },
    { entity_id: "E003", canonical_name: "Security", entity_type: "ROLE", validation_status: "ACCEPT" },
  ];

  const sampleRelationships = [
    {
      relationship_id: "R001",
      source: "Engineer",
      source_entity_id: "E001",
      relationship: "REPORTS_TO",
      target: "Support",
      target_entity_id: "E002",
      validation_status: "ACCEPT",
    },
    {
      relationship_id: "R002",
      source: "Support",
      source_entity_id: "E002",
      relationship: "CONSULTS",
      target: "Security",
      target_entity_id: "E003",
      validation_status: "ACCEPT",
    },
  ];

  const filtered = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
    relTypeFilter: "REPORTS_TO",
  });

  assert.equal(filtered.edges.length, 1);
  assert.equal(filtered.edges[0].data.relationship, "REPORTS_TO");
});

test("buildLiveGraphData filters by provenanceFilter (shared vs company)", () => {
  const sampleEntities = [
    { entity_id: "E001", canonical_name: "Shared Entity", entity_type: "ROLE", validation_status: "ACCEPT", provenance: "shared_baseline" },
    { entity_id: "E002", canonical_name: "Company Entity", entity_type: "ROLE", validation_status: "ACCEPT", provenance: "company_uploaded" },
  ];

  const sampleRelationships = [
    {
      relationship_id: "R001",
      source: "Shared Entity",
      source_entity_id: "E001",
      relationship: "CONNECTS",
      target: "Shared Entity",
      target_entity_id: "E001",
      validation_status: "ACCEPT",
      provenance: "shared_baseline",
    },
    {
      relationship_id: "R002",
      source: "Company Entity",
      source_entity_id: "E002",
      relationship: "CONNECTS",
      target: "Company Entity",
      target_entity_id: "E002",
      validation_status: "ACCEPT",
      provenance: "company_uploaded",
    },
  ];

  // Shared only
  const sharedOnly = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
    provenanceFilter: "shared",
  });
  assert.equal(sharedOnly.nodes.length, 1);
  assert.equal(sharedOnly.nodes[0].data.provenance, "shared_baseline");
  assert.equal(sharedOnly.edges.length, 1);
  assert.equal(sharedOnly.edges[0].data.provenance, "shared_baseline");

  // Company only
  const companyOnly = buildLiveGraphData({
    entities: sampleEntities,
    relationships: sampleRelationships,
    provenanceFilter: "company",
  });
  assert.equal(companyOnly.nodes.length, 1);
  assert.equal(companyOnly.nodes[0].data.provenance, "company_uploaded");
  assert.equal(companyOnly.edges.length, 1);
  assert.equal(companyOnly.edges[0].data.provenance, "company_uploaded");
});

test("neighbor discovery BFS traverses multi-hop graph without cycle loops", () => {
  // Graph: A -> B -> C -> A (cyclic triangle)
  const adj = {
    A: [{ target: "B", rel: "R1" }],
    B: [{ target: "C", rel: "R2" }],
    C: [{ target: "A", rel: "R3" }],
  };

  function bfsNeighbors(startNode, depthLimit = 2) {
    const visited = new Set([startNode]);
    const queue = [{ node: startNode, depth: 0 }];
    const discovered = [];

    while (queue.length > 0) {
      const { node, depth } = queue.shift();
      if (depth >= depthLimit) continue;

      for (const edge of adj[node] || []) {
        if (!visited.has(edge.target)) {
          visited.add(edge.target);
          discovered.push({ node: edge.target, depth: depth + 1 });
          queue.push({ node: edge.target, depth: depth + 1 });
        }
      }
    }
    return discovered;
  }

  // 1-hop from A should find B
  const hop1 = bfsNeighbors("A", 1);
  assert.equal(hop1.length, 1);
  assert.equal(hop1[0].node, "B");

  // 2-hop from A should find B and C, but stop without infinite cycle to A
  const hop2 = bfsNeighbors("A", 2);
  assert.equal(hop2.length, 2);
  assert.deepEqual(hop2.map((d) => d.node), ["B", "C"]);
});

test("degree mapping correctly identifies top hubs and isolated entities", () => {
  const nodeIds = ["N1", "N2", "N3", "N4"];
  const edges = [
    { source: "N1", target: "N2" },
    { source: "N1", target: "N3" },
    { source: "N2", target: "N3" },
  ]; // N4 is isolated

  const degreeMap = new Map(nodeIds.map((id) => [id, { in: 0, out: 0, total: 0 }]));
  for (const edge of edges) {
    degreeMap.get(edge.source).out += 1;
    degreeMap.get(edge.source).total += 1;
    degreeMap.get(edge.target).in += 1;
    degreeMap.get(edge.target).total += 1;
  }

  // N1 has out: 2, in: 0, total: 2
  assert.equal(degreeMap.get("N1").total, 2);
  // N2 has out: 1, in: 1, total: 2
  assert.equal(degreeMap.get("N2").total, 2);
  // N4 has total: 0
  assert.equal(degreeMap.get("N4").total, 0);

  const isolated = nodeIds.filter((id) => degreeMap.get(id).total === 0);
  assert.deepEqual(isolated, ["N4"]);
});
