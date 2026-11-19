/**
 * Shared HTTP client for talking to the FastAPI unified backend
 * with HttpOnly cookie credentials and structured error parsing.
 */

export class ApiError extends Error {
  constructor(message, { status = 0, payload = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

let unauthorizedHandler = null;
let csrfTokenCache = "";
const _UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Register a callback invoked when any authenticated request returns 401.
 */
export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = typeof handler === "function" ? handler : null;
}

/**
 * Read a named cookie safely from document.cookie or a supplied cookie string.
 */
export function getCookieValue(name, cookieHeader = globalThis.document?.cookie) {
  if (!cookieHeader || typeof cookieHeader !== "string" || !name) {
    return "";
  }
  const prefix = `${name}=`;
  const parts = cookieHeader.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      const raw = trimmed.slice(prefix.length);
      try {
        return decodeURIComponent(raw);
      } catch {
        return raw;
      }
    }
  }
  return "";
}

/**
 * Return the active CSRF token from cookie or memory cache.
 */
export function getCsrfToken(cookieHeader = globalThis.document?.cookie) {
  return getCookieValue("memora_csrf", cookieHeader) || csrfTokenCache;
}

/**
 * Update or clear the in-memory CSRF token cache (helpful across localhost/127.0.0.1 ports).
 */
export function setCsrfToken(token) {
  csrfTokenCache = typeof token === "string" ? token.trim() : "";
}

/**
 * Resolve backend base URL from environment variables, defaulting to FastAPI port 8000.
 * Supports relative API URL ("" or "/") when frontend and backend share an origin.
 */
export function getApiBaseUrl(env = import.meta?.env) {
  if (env && typeof env.VITE_API_URL === "string") {
    const raw = env.VITE_API_URL.trim();
    if (raw === "/" || raw === "") {
      return "";
    }
    return raw.replace(/\/+$/, "");
  }
  return "http://localhost:8000";
}

/**
 * Extract a human-readable error message from FastAPI/unified error payloads.
 */
export function extractErrorMessage(payload, fallback = "Request failed") {
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  if (typeof payload.error === "string" && payload.error.trim()) {
    return payload.error.trim();
  }
  if (typeof payload.detail === "string" && payload.detail.trim()) {
    return payload.detail.trim();
  }
  if (Array.isArray(payload.detail) && payload.detail.length > 0) {
    const messages = payload.detail
      .map((item) => (item && typeof item.msg === "string" ? item.msg : ""))
      .filter(Boolean);
    if (messages.length > 0) {
      return messages.join("; ");
    }
  }
  return fallback;
}

/**
 * Send a JSON/cookie-authenticated request to the MEMORA Unified API.
 */
export async function apiRequest(path, options = {}) {
  const {
    fetchImpl = globalThis.fetch,
    baseUrl = getApiBaseUrl(),
    skipUnauthorizedHandler = false,
    cookieHeader = globalThis.document?.cookie,
    ...fetchOptions
  } = options;

  const method = String(fetchOptions.method || "GET").toUpperCase();
  const isFormData =
    typeof FormData !== "undefined" &&
    (fetchOptions.body instanceof FormData ||
      fetchOptions.body?.constructor?.name === "FormData");
  const headers = {
    ...(fetchOptions.body && !isFormData ? { "Content-Type": "application/json" } : {}),
    ...fetchOptions.headers,
  };
  if (_UNSAFE_METHODS.has(method) && !headers["X-CSRF-Token"] && !headers["x-csrf-token"]) {
    const csrfToken = getCsrfToken(cookieHeader);
    if (csrfToken) {
      headers["X-CSRF-Token"] = csrfToken;
    }
  }

  const normalizedPath = typeof path === "string" && !path.startsWith("/") ? `/${path}` : (path || "");
  let response;
  try {
    response = await fetchImpl(`${baseUrl}${normalizedPath}`, {
      ...fetchOptions,
      credentials: "include",
      headers,
    });
  } catch (networkErr) {
    throw new ApiError(
      networkErr?.message
        ? `Unable to reach the MEMORA server: ${networkErr.message}`
        : "Unable to reach the MEMORA server.",
      { status: 0, payload: null },
    );
  }

  let data;
  try {
    const rawText = await response.text();
    data = rawText ? JSON.parse(rawText) : null;
  } catch {
    data = null;
  }

  if (!response.ok) {
    const defaultMsg =
      response.status === 401
        ? "Authentication required. Your session may have expired."
        : `Request failed (${response.status})`;
    const message = extractErrorMessage(data, defaultMsg);
    const err = new ApiError(message, { status: response.status, payload: data });
    if (response.status === 401) {
      csrfTokenCache = "";
      if (!skipUnauthorizedHandler && unauthorizedHandler) {
        unauthorizedHandler(err);
      }
    }
    throw err;
  }

  if (data && typeof data.csrf_token === "string" && data.csrf_token.trim()) {
    csrfTokenCache = data.csrf_token.trim();
  } else if (path === "/auth/logout") {
    csrfTokenCache = "";
  }

  return data ?? {};
}

/**
 * Stream an SSE endpoint yielding real-time events.
 */
export async function apiStreamRequest(path, options = {}) {
  const {
    fetchImpl = globalThis.fetch,
    baseUrl = getApiBaseUrl(),
    onEvent,
    cookieHeader = globalThis.document?.cookie,
    ...fetchOptions
  } = options;

  const method = String(fetchOptions.method || "POST").toUpperCase();
  const headers = {
    ...(fetchOptions.body ? { "Content-Type": "application/json" } : {}),
    Accept: "text/event-stream",
    ...fetchOptions.headers,
  };
  if (_UNSAFE_METHODS.has(method) && !headers["X-CSRF-Token"] && !headers["x-csrf-token"]) {
    const csrfToken = getCsrfToken(cookieHeader);
    if (csrfToken) {
      headers["X-CSRF-Token"] = csrfToken;
    }
  }

  const normalizedPath = typeof path === "string" && !path.startsWith("/") ? `/${path}` : (path || "");
  const response = await fetchImpl(`${baseUrl}${normalizedPath}`, {
    ...fetchOptions,
    method,
    credentials: "include",
    headers,
  });

  if (!response.ok) {
    let errPayload = null;
    try {
      const txt = await response.text();
      errPayload = txt ? JSON.parse(txt) : null;
    } catch {
      // ignore
    }
    const message = extractErrorMessage(errPayload, `Stream failed (${response.status})`);
    throw new ApiError(message, { status: response.status, payload: errPayload });
  }

  if (!response.body || !response.body.getReader) {
    throw new Error("Streaming not supported by response environment.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    let currentEvent = "";
    for (const line of lines) {
      if (line.startsWith("event: ")) {
        currentEvent = line.slice(7).trim();
      } else if (line.startsWith("data: ")) {
        const rawData = line.slice(6).trim();
        try {
          const parsed = JSON.parse(rawData);
          if (typeof onEvent === "function") {
            onEvent(currentEvent || "message", parsed);
          }
        } catch {
          // ignore malformed line
        }
      }
    }
  }
}
