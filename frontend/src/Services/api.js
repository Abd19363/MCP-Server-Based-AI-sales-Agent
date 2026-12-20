export function getApiBaseUrl() {
  const envUrl = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\\+$/,"");
  const isBrowser = typeof window !== "undefined";
  const host = isBrowser ? window.location.hostname : "";
  const isLocal = !isBrowser || host === "localhost" || host === "127.0.0.1";

  if (!isLocal) {
    if (envUrl && !/vercel\.app/i.test(envUrl)) {
      return envUrl;
    }
    return "/backend";
  }

  return envUrl || "http://127.0.0.1:8000";
}

export function htmlApiMisconfigMessage() {
  return "The login request hit the Vercel website instead of the Railway API. On Vercel set BACKEND_URL (and NEXT_PUBLIC_API_URL) to your Railway URL with no trailing slash, then Redeploy.";
}

export async function apiFetch(endpoint, options = {}) {
  let accessToken = typeof window !== "undefined" ? localStorage.getItem("accessToken") : null;
  if (
    typeof window !== "undefined" &&
    window.shopify &&
    typeof window.shopify.idToken === "function"
  ) {
    try {
      const shopifyToken = await window.shopify.idToken();
      if (shopifyToken) {
        accessToken = shopifyToken;
      }
    } catch {
      // Fall back to ERP JWT if not in an embedded Shopify session
    }
  }
  const formattedEndpoint = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
  const fullUrl = `${getApiBaseUrl()}${formattedEndpoint}`;

  let response = await fetch(fullUrl, {
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      ...options.headers,
    },
  });

  if (response.status === 401 && typeof window !== "undefined") {
    try {
      const { refreshAccessToken } = await import("./authService");
      const newToken = await refreshAccessToken();
      if (newToken) {
        response = await fetch(fullUrl, {
          ...options,
          headers: {
            ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
            Authorization: `Bearer ${newToken}`,
            ...options.headers,
          },
        });
      }
    } catch (err) {
      console.warn("apiFetch auto-refresh failed:", err);
    }
  }

  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("text/html")) {
    throw new Error(htmlApiMisconfigMessage());
  }

  const data = await response.json().catch(() => null);

  if (!response.ok) {
    throw new Error(data?.detail || `Request failed with status ${response.status}`);
  }

  return data;
}

// Convenience wrapper for common HTTP verbs
export const api = {
  get: (endpoint, opts = {}) => apiFetch(endpoint, { method: "GET", ...opts }),
  post: (endpoint, data, opts = {}) =>
    apiFetch(endpoint, { method: "POST", body: JSON.stringify(data), ...opts }),
  put: (endpoint, data, opts = {}) =>
    apiFetch(endpoint, { method: "PUT", body: JSON.stringify(data), ...opts }),
  delete: (endpoint, opts = {}) => apiFetch(endpoint, { method: "DELETE", ...opts }),
};

export default api;
