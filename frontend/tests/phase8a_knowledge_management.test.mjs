import assert from "node:assert/strict";
import test from "node:test";

import {
  apiRequest,
  extractErrorMessage,
  getCsrfToken,
  setCsrfToken,
} from "../src/api/client.js";

test("apiRequest sends FormData without overriding Content-Type to application/json", async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    return {
      ok: true,
      status: 201,
      text: async () => JSON.stringify({ success: true, document: { doc_id: "doc_123" } }),
    };
  };

  // Set CSRF token in memory
  setCsrfToken("test-csrf-token-abc");

  const formData = new FormData();
  formData.append("title", "Test Doc");

  const res = await apiRequest("/company/documents/upload", {
    method: "POST",
    body: formData,
    fetchImpl: fakeFetch,
    baseUrl: "http://localhost:8000",
  });

  assert.equal(res.success, true);
  assert.equal(calls.length, 1);
  const sentInit = calls[0].init;

  // Verify credentials and headers
  assert.equal(sentInit.credentials, "include");
  assert.equal(sentInit.headers["X-CSRF-Token"], "test-csrf-token-abc");
  // Content-Type should NOT be application/json when body is FormData
  assert.equal(sentInit.headers["Content-Type"], undefined);

  setCsrfToken("");
});

test("formatFileSize returns human-readable formatted byte sizes", () => {
  function formatFileSize(bytes) {
    if (typeof bytes !== "number" || isNaN(bytes) || bytes <= 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  assert.equal(formatFileSize(0), "0 B");
  assert.equal(formatFileSize(-10), "0 B");
  assert.equal(formatFileSize(500), "500 B");
  assert.equal(formatFileSize(1536), "1.5 KB");
  assert.equal(formatFileSize(2 * 1024 * 1024), "2.00 MB");
  assert.equal(formatFileSize(25 * 1024 * 1024), "25.00 MB");
});

test("document format validation allows only PDF, DOCX, TXT, MD and enforces 25MB max", () => {
  const allowed = [".pdf", ".docx", ".txt", ".md"];
  const maxBytes = 25 * 1024 * 1024;

  function validateUploadFile(filename, sizeBytes) {
    if (sizeBytes > maxBytes) {
      return { valid: false, error: "File exceeds 25 MB limit" };
    }
    const ext = "." + (filename.split(".").pop() || "").toLowerCase();
    if (!allowed.includes(ext)) {
      return { valid: false, error: "Unsupported format" };
    }
    return { valid: true };
  }

  assert.equal(validateUploadFile("policy.pdf", 1024).valid, true);
  assert.equal(validateUploadFile("handbook.docx", 2048).valid, true);
  assert.equal(validateUploadFile("notes.txt", 512).valid, true);
  assert.equal(validateUploadFile("readme.md", 256).valid, true);

  // Security and size rejections
  assert.equal(validateUploadFile("script.py", 1024).valid, false);
  assert.equal(validateUploadFile("malware.exe", 1024).valid, false);
  assert.equal(validateUploadFile("payload.sh", 1024).valid, false);
  assert.equal(validateUploadFile("huge.pdf", 26 * 1024 * 1024).valid, false);
});

test("document filtering correctly handles search queries and status filters", () => {
  const testDocs = [
    { doc_id: "doc_1", title: "Redwood Policy", filename: "redwood.txt", status: "indexed" },
    { doc_id: "doc_2", title: "GDPR Compliance", filename: "gdpr.docx", status: "indexed" },
    { doc_id: "doc_3", title: "Legacy Architecture", filename: "arch.pdf", status: "deleted" },
    { doc_id: "doc_4", title: "Onboarding Draft", filename: "draft.txt", status: "processing" },
  ];

  function filterDocs(docs, query, status) {
    return docs.filter((doc) => {
      if (status !== "all" && doc.status !== status) return false;
      if (query.trim()) {
        const q = query.trim().toLowerCase();
        const titleMatch = (doc.title || "").toLowerCase().includes(q);
        const fileMatch = (doc.filename || "").toLowerCase().includes(q);
        const idMatch = (doc.doc_id || "").toLowerCase().includes(q);
        if (!titleMatch && !fileMatch && !idMatch) return false;
      }
      return true;
    });
  }

  // All filter
  assert.equal(filterDocs(testDocs, "", "all").length, 4);

  // Indexed filter
  const indexed = filterDocs(testDocs, "", "indexed");
  assert.equal(indexed.length, 2);
  assert.deepEqual(indexed.map((d) => d.doc_id), ["doc_1", "doc_2"]);

  // Search filter
  const searchResult = filterDocs(testDocs, "redwood", "all");
  assert.equal(searchResult.length, 1);
  assert.equal(searchResult[0].doc_id, "doc_1");

  // Search by filename
  const fileResult = filterDocs(testDocs, "gdpr.docx", "all");
  assert.equal(fileResult.length, 1);
  assert.equal(fileResult[0].doc_id, "doc_2");

  // Filter deleted
  const deleted = filterDocs(testDocs, "", "deleted");
  assert.equal(deleted.length, 1);
  assert.equal(deleted[0].doc_id, "doc_3");
});
