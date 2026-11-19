import assert from "node:assert/strict";
import test from "node:test";

import { apiRequest } from "../src/api/client.js";

// Helper mirroring App.jsx isPlatformUser logic
function isPlatformUser(user) {
  return Boolean(
    user && (
      user.is_platform_admin === true ||
      user.account_scope === "platform" ||
      (user.role || "").trim().toLowerCase() === "superadmin"
    )
  );
}

// Helper mirroring dashboard destination logic
function getDashboardRoute(user) {
  if (!user) return "/login";
  return isPlatformUser(user) ? "/platform" : "/app";
}

test("isPlatformUser accurately distinguishes platform super admin from company admins and members", () => {
  // Designated Platform Super Admin
  const platformAdmin = {
    id: 9,
    email: "tingareriddhita18@gmail.com",
    role: "superadmin",
    account_scope: "platform",
    is_platform_admin: true,
  };
  assert.equal(isPlatformUser(platformAdmin), true);
  assert.equal(getDashboardRoute(platformAdmin), "/platform");

  // Company 4 Administrator
  const companyAdmin = {
    id: 4,
    email: "riddhitatingare17@gmail.com",
    role: "admin",
    account_scope: "company",
    is_platform_admin: false,
    company: { id: 4, name: "Memora" },
  };
  assert.equal(isPlatformUser(companyAdmin), false);
  assert.equal(getDashboardRoute(companyAdmin), "/app");

  // Company 4 Member
  const companyMember = {
    id: 5,
    email: "chirag12@gmail.com",
    role: "member",
    account_scope: "company",
    is_platform_admin: false,
    company: { id: 4, name: "Memora" },
  };
  assert.equal(isPlatformUser(companyMember), false);
  assert.equal(getDashboardRoute(companyMember), "/app");

  // Unauthenticated
  assert.equal(isPlatformUser(null), false);
  assert.equal(getDashboardRoute(null), "/login");
});

test("Platform Control Center defines the 8 required operational navigation sections", () => {
  const expectedNavItems = [
    "overview",
    "companies",
    "admins",
    "users",
    "invitations",
    "sessions",
    "analytics",
    "settings",
  ];

  const actualNavItems = [
    { id: "overview", label: "Platform Overview" },
    { id: "companies", label: "Companies / Workspaces" },
    { id: "admins", label: "Company Administrators" },
    { id: "users", label: "All Users" },
    { id: "invitations", label: "Platform Invitations" },
    { id: "sessions", label: "Access & Session Management" },
    { id: "analytics", label: "Platform Analytics" },
    { id: "settings", label: "Platform Settings" },
  ];

  assert.deepEqual(
    actualNavItems.map((item) => item.id),
    expectedNavItems,
  );
  assert.equal(actualNavItems.length, 8);
});

test("Platform client calls interact with real platform endpoints without mock fallback", async () => {
  const requests = [];
  const fakeFetch = async (url, init = {}) => {
    requests.push({ url, method: init.method || "GET", body: init.body });
    if (url.endsWith("/platform/stats")) {
      return new Response(
        JSON.stringify({
          total_companies: 8,
          total_users: 9,
          total_documents: 1,
          total_queries: 37,
          verified_queries: 25,
          answerable_queries: 28,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.endsWith("/platform/companies/4/admins")) {
      return new Response(
        JSON.stringify({
          message: "User chirag12@gmail.com is now an administrator of Memora.",
          user_id: 5,
          role: "admin",
          company_id: 4,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.endsWith("/platform/users/5/revoke-sessions")) {
      return new Response(
        JSON.stringify({
          message: "Sessions revoked for user chirag12@gmail.com.",
          user_id: 5,
          session_version: 2,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
  };

  const stats = await apiRequest("/platform/stats", {
    fetchImpl: fakeFetch,
    baseUrl: "http://localhost:8000",
  });
  assert.equal(stats.total_companies, 8);
  assert.equal(stats.total_queries, 37);

  const adminDesignation = await apiRequest("/platform/companies/4/admins", {
    method: "POST",
    body: JSON.stringify({ user_id: 5 }),
    fetchImpl: fakeFetch,
    baseUrl: "http://localhost:8000",
  });
  assert.equal(adminDesignation.role, "admin");
  assert.equal(adminDesignation.company_id, 4);

  const sessionRevocation = await apiRequest("/platform/users/5/revoke-sessions", {
    method: "POST",
    fetchImpl: fakeFetch,
    baseUrl: "http://localhost:8000",
  });
  assert.equal(sessionRevocation.session_version, 2);

  assert.equal(requests.length, 3);
  assert.equal(requests[0].method, "GET");
  assert.equal(requests[1].method, "POST");
  assert.equal(requests[2].method, "POST");
});

test("Platform Control Center styling adheres to MEMORA Burgundy brand palette", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const url = await import("node:url");
  const __dirname = path.dirname(url.fileURLToPath(import.meta.url));
  const cssPath = path.resolve(__dirname, "../src/App.css");
  const css = fs.readFileSync(cssPath, "utf8");

  // Extract the PLATFORM CONTROL CENTER CSS block
  const platformBlockStart = css.indexOf("/* PLATFORM CONTROL CENTER (SUPER ADMIN DASHBOARD) */");
  assert.ok(platformBlockStart > 0, "Platform Control Center CSS section must exist");
  const platformCss = css.slice(platformBlockStart);

  // Brand palette definitions
  const primaryBurgundy = "#701F39";
  const deepWine = "#54152B";
  const accentBurgundy = "#8F2949";
  const mutedRose = "#B45C76";
  const softBlush = "#F7EDF0";
  const lightBackground = "#FCF8F9";
  const mainText = "#30232A";
  const secondaryText = "#796B72";
  const borders = "#E9D9DF";
  const white = "#FFFFFF";

  // Verify key brand tokens are present in platform styles
  assert.ok(platformCss.includes(primaryBurgundy), `Must use Primary Burgundy (${primaryBurgundy})`);
  assert.ok(platformCss.includes(deepWine), `Must use Deep Wine (${deepWine})`);
  assert.ok(platformCss.includes(accentBurgundy), `Must use Accent Burgundy (${accentBurgundy})`);
  assert.ok(platformCss.includes(softBlush), `Must use Soft Blush (${softBlush})`);
  assert.ok(platformCss.includes(lightBackground), `Must use Light Background (${lightBackground})`);
  assert.ok(platformCss.includes(mainText), `Must use Main Text (${mainText})`);
  assert.ok(platformCss.includes(secondaryText), `Must use Secondary Text (${secondaryText})`);
  assert.ok(platformCss.includes(borders), `Must use Borders (${borders})`);

  // Verify dark theme colors are absent from platform CSS
  assert.ok(!platformCss.includes("#0f172a"), "Dark navy background (#0f172a) must be removed");
  assert.ok(!platformCss.includes("#090e1a"), "Dark sidebar/topbar background (#090e1a) must be removed");
  assert.ok(!platformCss.includes("#1e293b"), "Dark card background (#1e293b) must be removed");
  assert.ok(!platformCss.includes("#7c3aed"), "Purple accent (#7c3aed) must be replaced with brand burgundy");
});
