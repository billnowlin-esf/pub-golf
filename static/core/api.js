// JSON API client. Every request carries X-Client-Build; every response's
// X-Min-Client-Build is checked, so an outdated client blocks itself.
Core.api = (() => {
  class ApiError extends Error {
    constructor(kind, status, detail, retryAfter) {
      super(detail || kind);
      this.kind = kind;            // "network" | "timeout" | "http"
      this.status = status;        // HTTP status, 0 when no response
      this.detail = detail;
      this.retryAfter = retryAfter || 0;
    }
    // Retryable: the change may still succeed later. Anything else is final.
    get retryable() {
      if (this.kind !== "http") return true;
      return [408, 425, 429].includes(this.status) || this.status >= 500;
    }
  }

  function detailOf(data) {
    if (data && typeof data === "object") {
      if (typeof data.detail === "string") return data.detail;
      if (Array.isArray(data.detail)) return data.detail.map((d) => d.msg).join("; ");
      if (data.error) return data.error;
    }
    return typeof data === "string" ? data : "";
  }

  async function request(method, path, { body, headers = {}, timeoutMs = 10000 } = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const sendHeaders = { "X-Client-Build": CLIENT_BUILD, ...headers };
    if (body !== undefined) sendHeaders["Content-Type"] = "application/json";
    let response;
    try {
      response = await fetch(path, {
        method,
        headers: sendHeaders,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        credentials: "same-origin",
        signal: controller.signal,
      });
    } catch (err) {
      throw new ApiError(err.name === "AbortError" ? "timeout" : "network", 0, err.message);
    } finally {
      clearTimeout(timer);
    }
    const min = response.headers.get("X-Min-Client-Build");
    if (min && Core.update) Core.update.checkMin(min);
    const servedBy = response.headers.get("X-Served-By");
    const text = await response.text();
    let data = null;
    if (text) { try { data = JSON.parse(text); } catch (e) { data = text; } }
    if (servedBy === "sw-offline") throw new ApiError("network", 0, "offline");
    if (!response.ok) {
      if (response.status === 401) Core.emit("auth:unauthorized");
      throw new ApiError("http", response.status, detailOf(data), Number(response.headers.get("Retry-After")) || 0);
    }
    return { status: response.status, data, fromCache: servedBy === "sw-cache" };
  }

  return {
    ApiError,
    request,
    get: (path, opts) => request("GET", path, opts),
    post: (path, body, opts) => request("POST", path, { ...opts, body }),
    put: (path, body, opts) => request("PUT", path, { ...opts, body }),
    del: (path, opts) => request("DELETE", path, opts),
  };
})();
