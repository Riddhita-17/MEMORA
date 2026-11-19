/**
 * Transform live backend /graph/entities and /graph/relationships payloads into
 * non-overlapping clustered ReactFlow nodes and edges while strictly preserving
 * ACCEPT vs REVIEW status and never fabricating entities or relationships.
 */

export const GRAPH_LAYOUT_METRICS = {
  curatedWidth: 228,
  targetWidth: 248,
  nodeHeight: 96,
  pairGapX: 350,
  rowGapY: 128,
  macroColGapX: 110,
  compGapY: 56,
  isolatedGapX: 276,
};

export function normalizeValidationStatus(rawStatus) {
  return String(rawStatus || "").trim().toUpperCase() === "ACCEPT" ? "ACCEPT" : "REVIEW";
}

function makeEvidenceEntry(rel) {
  return {
    relationshipId: rel.relationship_id || null,
    relationship: rel.relationship || "",
    source: rel.source || "",
    target: rel.target || "",
    validationStatus: normalizeValidationStatus(rel.validation_status),
    validationReason: rel.validation_reason || null,
    sourceDocument: rel.source_document || null,
    sourceDocId: rel.source_doc_id || null,
    sourceChunkId: rel.source_chunk_id || null,
    evidence: rel.evidence || "",
    confidence: rel.confidence ?? null,
    provenance: rel.provenance || (rel.company_id ? "company_uploaded" : "shared_baseline"),
  };
}

function sortNodesByDegreeAndLabel(nodes, degreeMap) {
  return [...nodes].sort((a, b) => {
    const degDiff = (degreeMap.get(b.id) || 0) - (degreeMap.get(a.id) || 0);
    if (degDiff !== 0) return degDiff;
    return a.data.label.localeCompare(b.data.label);
  });
}

/**
 * Partition visible nodes into connected components and pack them into balanced
 * left-to-right macro-columns with zero node or inter-cluster overlaps.
 */
function assignClusteredPositions(nodes, edges) {
  if (nodes.length === 0) return;

  const {
    curatedWidth,
    targetWidth,
    nodeHeight,
    pairGapX,
    rowGapY,
    macroColGapX,
    compGapY,
    isolatedGapX,
  } = GRAPH_LAYOUT_METRICS;

  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const adj = new Map(nodes.map((node) => [node.id, new Set()]));
  const degree = new Map(nodes.map((node) => [node.id, 0]));

  for (const edge of edges) {
    if (!nodeById.has(edge.source) || !nodeById.has(edge.target)) continue;
    adj.get(edge.source).add(edge.target);
    adj.get(edge.target).add(edge.source);
    degree.set(edge.source, (degree.get(edge.source) || 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) || 0) + 1);
  }

  const visited = new Set();
  const connectedComponents = [];
  const isolatedNodes = [];

  for (const startNode of nodes) {
    if (visited.has(startNode.id)) continue;
    const queue = [startNode.id];
    visited.add(startNode.id);
    const compNodeIds = [];

    while (queue.length > 0) {
      const currentId = queue.shift();
      compNodeIds.push(currentId);
      for (const neighborId of adj.get(currentId) || []) {
        if (!visited.has(neighborId)) {
          visited.add(neighborId);
          queue.push(neighborId);
        }
      }
    }

    if (compNodeIds.length === 1 && (adj.get(compNodeIds[0])?.size || 0) === 0) {
      isolatedNodes.push(nodeById.get(compNodeIds[0]));
    } else {
      const compIdSet = new Set(compNodeIds);
      const compNodes = compNodeIds.map((id) => nodeById.get(id));
      const compEdges = edges.filter(
        (edge) => compIdSet.has(edge.source) && compIdSet.has(edge.target),
      );
      connectedComponents.push({ nodes: compNodes, edges: compEdges });
    }
  }

  // Place richest connected hubs first, then multi-target stars, then clean pairs.
  connectedComponents.sort((a, b) => {
    const sizeDiff = b.nodes.length - a.nodes.length;
    if (sizeDiff !== 0) return sizeDiff;
    const edgeDiff = b.edges.length - a.edges.length;
    if (edgeDiff !== 0) return edgeDiff;
    const labelA = a.nodes[0]?.data?.label || "";
    const labelB = b.nodes[0]?.data?.label || "";
    return labelA.localeCompare(labelB);
  });

  const layouts = connectedComponents.map((comp) => {
    const rawLeft = comp.nodes.filter((n) => n.data.nodeKind !== "relationship_target");
    const rawRight = comp.nodes.filter((n) => n.data.nodeKind === "relationship_target");

    const leftNodes =
      rawLeft.length > 0
        ? sortNodesByDegreeAndLabel(rawLeft, degree)
        : sortNodesByDegreeAndLabel(comp.nodes, degree);
    const leftIdSet = new Set(leftNodes.map((n) => n.id));
    const leftIndex = new Map(leftNodes.map((n, idx) => [n.id, idx]));

    const remainingRight =
      rawLeft.length > 0
        ? rawRight.filter((n) => !leftIdSet.has(n.id))
        : [];

    // Order right-column target nodes by barycenter of left neighbors to avoid crossings.
    const rightNodes = [...remainingRight].sort((a, b) => {
      const aNeighbors = [...(adj.get(a.id) || [])].filter((id) => leftIndex.has(id));
      const bNeighbors = [...(adj.get(b.id) || [])].filter((id) => leftIndex.has(id));
      const aBary =
        aNeighbors.length > 0
          ? aNeighbors.reduce((sum, id) => sum + leftIndex.get(id), 0) / aNeighbors.length
          : 0;
      const bBary =
        bNeighbors.length > 0
          ? bNeighbors.reduce((sum, id) => sum + leftIndex.get(id), 0) / bNeighbors.length
          : 0;
      if (Math.abs(aBary - bBary) > 0.001) return aBary - bBary;
      return a.data.label.localeCompare(b.data.label);
    });

    const maxRows = Math.max(leftNodes.length, rightNodes.length, 1);
    const totalSpan = (maxRows - 1) * rowGapY;
    const leftOffsetY =
      leftNodes.length < maxRows
        ? Math.round((totalSpan - (leftNodes.length - 1) * rowGapY) / 2)
        : 0;
    const rightOffsetY =
      rightNodes.length < maxRows
        ? Math.round((totalSpan - (rightNodes.length - 1) * rowGapY) / 2)
        : 0;

    const placements = [];
    leftNodes.forEach((node, idx) => {
      placements.push({
        node,
        dx: 0,
        dy: leftOffsetY + idx * rowGapY,
      });
    });
    rightNodes.forEach((node, idx) => {
      placements.push({
        node,
        dx: pairGapX,
        dy: rightOffsetY + idx * rowGapY,
      });
    });

    const compWidth = rightNodes.length > 0 ? pairGapX + targetWidth : curatedWidth;
    const compHeight = Math.max(
      nodeHeight,
      ...placements.map((item) => item.dy + nodeHeight),
    );

    return { placements, compWidth, compHeight };
  });

  const macroColStride = pairGapX + targetWidth + macroColGapX;
  const numCols =
    layouts.length >= 9 ? 3 : layouts.length >= 3 ? 2 : 1;
  const colHeights = Array.from({ length: numCols }, () => 40);

  for (const layout of layouts) {
    let bestCol = 0;
    for (let c = 1; c < numCols; c += 1) {
      if (colHeights[c] < colHeights[bestCol]) {
        bestCol = c;
      }
    }
    const baseX = 40 + bestCol * macroColStride;
    const baseY = colHeights[bestCol];

    for (const item of layout.placements) {
      item.node.position = {
        x: baseX + item.dx,
        y: baseY + item.dy,
      };
    }
    colHeights[bestCol] = baseY + layout.compHeight + compGapY;
  }

  if (isolatedNodes.length > 0) {
    const sortedIsolated = [...isolatedNodes].sort((a, b) =>
      a.data.label.localeCompare(b.data.label),
    );
    const totalBandWidth =
      layouts.length > 0
        ? numCols * macroColStride - macroColGapX
        : Math.max(isolatedGapX * 3, curatedWidth);
    const isoCols = Math.max(
      1,
      Math.floor((totalBandWidth + 48) / isolatedGapX),
    );
    const isoStartY =
      layouts.length > 0 ? Math.max(...colHeights) + 16 : 40;

    sortedIsolated.forEach((node, idx) => {
      const col = idx % isoCols;
      const row = Math.floor(idx / isoCols);
      node.position = {
        x: 40 + col * isolatedGapX,
        y: isoStartY + row * rowGapY,
      };
    });
  }
}

/**
 * Convert live KG backend records into ReactFlow nodes, edges, and transparent counts.
 */
export function buildLiveGraphData({
  entities = [],
  relationships = [],
  search = "",
  typeFilter = "All",
  relTypeFilter = "All",
  statusFilter = "All",
  provenanceFilter = "All",
  expandNeighborsOnFilter = true,
} = {}) {
  const nodeMap = new Map();
  const curatedByName = new Map();

  for (const entity of entities) {
    const label = String(
      entity.canonical_name || entity.surface_form || entity.entity_id || "",
    ).trim();
    if (!label) {
      continue;
    }
    const id = entity.entity_id
      ? String(entity.entity_id)
      : `entity:${label.toLowerCase().replace(/\s+/g, " ")}`;
    const validationStatus = normalizeValidationStatus(entity.validation_status);
    const provenance = entity.provenance || (entity.company_id ? "company_uploaded" : "shared_baseline");
    const node = {
      id,
      type: "memoraNode",
      position: { x: 0, y: 0 },
      data: {
        label,
        category: String(entity.entity_type || "ENTITY").trim(),
        validationStatus,
        isReview: validationStatus === "REVIEW",
        nodeKind: "curated_entity",
        entityId: entity.entity_id || null,
        surfaceForm: entity.surface_form || null,
        provenance,
        sourceDocument: entity.source_document || null,
        sourceDocId: entity.source_doc_id || null,
        validationReason: entity.validation_reason || null,
        confidence: entity.confidence ?? null,
        aliasCount: entity.alias_count ?? 1,
        linkCount: 0,
        evidenceItems: [],
      },
    };
    nodeMap.set(id, node);
    curatedByName.set(label.toLowerCase().replace(/\s+/g, " "), id);
  }

  const allEdges = [];

  relationships.forEach((rel, index) => {
    const relLabel = String(rel.relationship || "").trim();
    const sourceName = String(rel.source || "").trim();
    const targetName = String(rel.target || "").trim();
    if (!relLabel || !sourceName || !targetName) {
      return;
    }

    const edgeStatus = normalizeValidationStatus(rel.validation_status);
    const normSourceName = sourceName.toLowerCase().replace(/\s+/g, " ");
    const normTargetName = targetName.toLowerCase().replace(/\s+/g, " ");

    let sourceId =
      rel.source_entity_id && nodeMap.has(String(rel.source_entity_id))
        ? String(rel.source_entity_id)
        : curatedByName.get(normSourceName) || null;

    if (!sourceId) {
      sourceId = `rel-source:${String(rel.source_type || "ENTITY")}:${normSourceName}`;
      if (!nodeMap.has(sourceId)) {
        nodeMap.set(sourceId, {
          id: sourceId,
          type: "memoraNode",
          position: { x: 0, y: 0 },
          data: {
            label: sourceName,
            category: String(rel.source_type || "ENTITY").trim(),
            validationStatus: edgeStatus,
            isReview: edgeStatus === "REVIEW",
            nodeKind: "relationship_source",
            entityId: rel.source_entity_id || null,
            surfaceForm: sourceName,
            sourceDocument: rel.source_document || null,
            sourceDocId: rel.source_doc_id || null,
            validationReason: rel.validation_reason || null,
            confidence: rel.confidence ?? null,
            aliasCount: 1,
            linkCount: 0,
            evidenceItems: [],
          },
        });
      }
    }

    let targetId =
      rel.target_entity_id && nodeMap.has(String(rel.target_entity_id))
        ? String(rel.target_entity_id)
        : curatedByName.get(normTargetName) || null;

    if (!targetId) {
      targetId = `concept:${String(rel.target_type || "CONCEPT")}:${normTargetName}`;
      if (!nodeMap.has(targetId)) {
        nodeMap.set(targetId, {
          id: targetId,
          type: "memoraNode",
          position: { x: 0, y: 0 },
          data: {
            label: targetName,
            category: String(rel.target_type || "CONCEPT").trim(),
            validationStatus: edgeStatus,
            isReview: edgeStatus === "REVIEW",
            nodeKind: "relationship_target",
            entityId: rel.target_entity_id || null,
            surfaceForm: targetName,
            sourceDocument: rel.source_document || null,
            sourceDocId: rel.source_doc_id || null,
            validationReason: rel.validation_reason || null,
            confidence: rel.confidence ?? null,
            aliasCount: 1,
            linkCount: 0,
            evidenceItems: [],
          },
        });
      } else {
        const existingTarget = nodeMap.get(targetId);
        if (edgeStatus === "ACCEPT" && existingTarget.data.validationStatus === "REVIEW") {
          existingTarget.data.validationStatus = "ACCEPT";
          existingTarget.data.isReview = false;
        }
      }
    }

    const sourceNode = nodeMap.get(sourceId);
    const targetNode = nodeMap.get(targetId);
    const evidenceEntry = makeEvidenceEntry(rel);
    sourceNode.data.evidenceItems.push(evidenceEntry);
    targetNode.data.evidenceItems.push(evidenceEntry);
    sourceNode.data.linkCount += 1;
    targetNode.data.linkCount += 1;

    allEdges.push({
      id: rel.relationship_id ? String(rel.relationship_id) : `edge-${index + 1}`,
      source: sourceId,
      target: targetId,
      type: "smoothstep",
      label: edgeStatus === "REVIEW" ? `[REVIEW] ${relLabel}` : relLabel,
      data: {
        ...evidenceEntry,
        sourceLabel: sourceNode.data.label,
        targetLabel: targetNode.data.label,
      },
    });
  });

  const allNodes = Array.from(nodeMap.values());
  const entityTypes = Array.from(
    new Set(allNodes.map((node) => node.data.category).filter(Boolean)),
  ).sort();
  const relationshipTypes = Array.from(
    new Set(allEdges.map((edge) => edge.data.relationship).filter(Boolean)),
  ).sort();

  const normalizedQuery = search.trim().toLowerCase();
  const isFilterActive =
    Boolean(normalizedQuery) ||
    typeFilter !== "All" ||
    relTypeFilter !== "All" ||
    provenanceFilter !== "All";

  const statusEligibleNodes = allNodes.filter((node) => {
    const matchesStatus = statusFilter === "All" || node.data.validationStatus === statusFilter;
    const matchesProv =
      provenanceFilter === "All" ||
      (provenanceFilter === "shared" && node.data.provenance === "shared_baseline") ||
      (provenanceFilter === "company" && node.data.provenance === "company_uploaded") ||
      node.data.provenance === provenanceFilter;
    return matchesStatus && matchesProv;
  });
  const statusEligibleIds = new Set(statusEligibleNodes.map((n) => n.id));

  const statusEligibleEdges = allEdges.filter((edge) => {
    const matchesStatus = statusFilter === "All" || edge.data.validationStatus === statusFilter;
    const matchesRelType = relTypeFilter === "All" || edge.data.relationship === relTypeFilter;
    const matchesEndpoints =
      statusEligibleIds.has(edge.source) && statusEligibleIds.has(edge.target);
    const matchesProv =
      provenanceFilter === "All" ||
      (provenanceFilter === "shared" && edge.data.provenance === "shared_baseline") ||
      (provenanceFilter === "company" && edge.data.provenance === "company_uploaded") ||
      edge.data.provenance === provenanceFilter;
    return matchesEndpoints && matchesStatus && matchesRelType && matchesProv;
  });

  const directMatchedNodes = statusEligibleNodes.filter((node) => {
    const matchesType =
      typeFilter === "All" || node.data.category === typeFilter;
    if (!matchesType) {
      return false;
    }
    if (!normalizedQuery) {
      return true;
    }

    const evidenceText = node.data.evidenceItems
      .flatMap((ev) => [
        ev.relationship,
        ev.source,
        ev.target,
        ev.evidence,
        ev.sourceDocument,
        ev.sourceDocId,
      ])
      .filter(Boolean)
      .join(" ");

    const searchable = [
      node.data.label,
      node.data.category,
      node.data.entityId,
      node.data.sourceDocument,
      node.data.sourceDocId,
      node.data.validationStatus,
      evidenceText,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();

    return searchable.includes(normalizedQuery);
  });

  const visibleNodeIdSet = new Set(directMatchedNodes.map((node) => node.id));
  if (isFilterActive && expandNeighborsOnFilter && directMatchedNodes.length > 0) {
    for (const edge of statusEligibleEdges) {
      if (visibleNodeIdSet.has(edge.source) && statusEligibleIds.has(edge.target)) {
        visibleNodeIdSet.add(edge.target);
      } else if (visibleNodeIdSet.has(edge.target) && statusEligibleIds.has(edge.source)) {
        visibleNodeIdSet.add(edge.source);
      }
    }
  }

  const filteredNodes = statusEligibleNodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      isDirectMatch: directMatchedNodes.some((matched) => matched.id === node.id),
    },
  })).filter((node) => visibleNodeIdSet.has(node.id));

  const filteredEdges = statusEligibleEdges.filter(
    (edge) => visibleNodeIdSet.has(edge.source) && visibleNodeIdSet.has(edge.target),
  );

  assignClusteredPositions(filteredNodes, filteredEdges);

  const curatedAllNodes = allNodes.filter((n) => n.data.nodeKind === "curated_entity");
  const conceptAllNodes = allNodes.filter((n) => n.data.nodeKind !== "curated_entity");

  return {
    allNodes,
    allEdges,
    nodes: filteredNodes,
    edges: filteredEdges,
    entityTypes,
    relationshipTypes,
    counts: {
      totalEntities: entities.length,
      totalRelationships: relationships.length,
      curatedEntitiesAll: curatedAllNodes.length,
      conceptTargetsAll: conceptAllNodes.length,
      visibleCuratedEntities: filteredNodes.filter(
        (node) => node.data.nodeKind === "curated_entity",
      ).length,
      visibleConceptTargets: filteredNodes.filter(
        (node) => node.data.nodeKind !== "curated_entity",
      ).length,
      acceptCuratedEntities: curatedAllNodes.filter(
        (node) => node.data.validationStatus === "ACCEPT",
      ).length,
      reviewCuratedEntities: curatedAllNodes.filter(
        (node) => node.data.validationStatus === "REVIEW",
      ).length,
      acceptNodes: allNodes.filter((node) => node.data.validationStatus === "ACCEPT").length,
      reviewNodes: allNodes.filter((node) => node.data.validationStatus === "REVIEW").length,
      acceptEdges: allEdges.filter((edge) => edge.data.validationStatus === "ACCEPT").length,
      reviewEdges: allEdges.filter((edge) => edge.data.validationStatus === "REVIEW").length,
    },
  };
}
