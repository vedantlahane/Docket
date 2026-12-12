import { apiClient, parseErrorResponse } from "@/api/client";
import type { AuthPort } from "@/api/ports";
import { mapUser } from "@/api/real/mappers";
import { BootstrapStatusOutSchema, TokenOutSchema } from "@/api/schemas";

const CSRF_STORAGE_KEY = "docket.csrf_token";

function readCookie(name: string): string | null {
  if (typeof document === "undefined") {
    return null;
  }
  const prefix = `${encodeURIComponent(name)}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

function readStoredCsrfToken(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.sessionStorage.getItem(CSRF_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredCsrfToken(token: string): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.sessionStorage.setItem(CSRF_STORAGE_KEY, token);
  } catch {
    // Ignore storage failures in restricted browsing modes.
  }
}

function clearStoredCsrfToken(): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.sessionStorage.removeItem(CSRF_STORAGE_KEY);
  } catch {
    // Ignore storage failures in restricted browsing modes.
  }
}

function getCsrfToken(): string | null {
  return readCookie("docket_csrf_token") ?? readStoredCsrfToken();
}

function syncCsrfFromResponse(response: Response): void {
  const token = response.headers.get("X-CSRF-Token")?.trim();
  if (token) {
    writeStoredCsrfToken(token);
  }
}

function parseTokenOut(data: {
  access_token: string;
  token_type?: string;
  expires_in_seconds: number;
  user: Parameters<typeof mapUser>[0];
}) {
  return TokenOutSchema.parse({
    accessToken: data.access_token,
    tokenType: data.token_type,
    expiresInSeconds: data.expires_in_seconds,
    user: mapUser(data.user),
  });
}

export const realAuthAdapter: AuthPort = {
  async login(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/login", {
      body: input,
      credentials: "include",
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    syncCsrfFromResponse(response);
    return parseTokenOut(data);
  },

  async register(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/register", {
      body: {
        email: input.email,
        full_name: input.fullName,
        password: input.password,
        role: "employee",
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapUser(data);
  },

  async refresh() {
    const csrfToken = getCsrfToken();
    if (!csrfToken) {
      return null;
    }
    try {
      const { data, response } = await apiClient.POST("/api/v1/auth/refresh", {
        credentials: "include",
        headers: {
          "X-CSRF-Token": csrfToken,
        },
      });
      if (!data) {
        if (response.status === 401 || response.status === 403) {
          clearStoredCsrfToken();
        }
        return null;
      }
      syncCsrfFromResponse(response);
      return parseTokenOut(data);
    } catch {
      return null;
    }
  },

  async bootstrapStatus() {
    const { data, response } = await apiClient.GET("/api/v1/auth/bootstrap-status");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return BootstrapStatusOutSchema.parse({
      adminExists: data.admin_exists,
      bootstrapAvailable: data.bootstrap_available,
    });
  },

  async bootstrapAdmin(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/bootstrap-admin", {
      body: {
        email: input.email,
        full_name: input.fullName,
        password: input.password,
        role: "admin",
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapUser(data);
  },

  async me() {
    const { data, response } = await apiClient.GET("/api/v1/auth/me");
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapUser(data);
  },

  async createUser(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/users", {
      body: {
        email: input.email,
        full_name: input.fullName,
        password: input.password,
        role: input.role,
      },
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return mapUser(data);
  },

  async logout() {
    const csrfToken = getCsrfToken();
    try {
      if (!csrfToken) {
        return;
      }
      await apiClient.POST("/api/v1/auth/logout", {
        credentials: "include",
        headers: {
          "X-CSRF-Token": csrfToken,
        },
      });
    } catch {
      // Session clears cleanly client-side even if refresh cookie has already expired.
    } finally {
      clearStoredCsrfToken();
    }
  },
};
