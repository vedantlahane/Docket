import { apiClient, parseErrorResponse } from "@/api/client";
import type { AuthPort } from "@/api/ports";
import { mapUser } from "@/api/real/mappers";
import { BootstrapStatusOutSchema, TokenOutSchema } from "@/api/schemas";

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

export const realAuthAdapter: AuthPort = {
  async login(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/login", {
      body: input,
      credentials: "include",
    });
    if (!data) {
      throw await parseErrorResponse(response);
    }
    return TokenOutSchema.parse({
      accessToken: data.access_token,
      tokenType: data.token_type,
      expiresInSeconds: data.expires_in_seconds,
      user: mapUser(data.user),
    });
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
    const csrfToken = readCookie("docket_csrf_token");
    if (!csrfToken) {
      return;
    }
    try {
      await apiClient.POST("/api/v1/auth/logout", {
        credentials: "include",
        headers: {
          "X-CSRF-Token": csrfToken,
        },
      });
    } catch {
      // Session clears cleanly client-side even if refresh cookie has already expired.
    }
  },
};
