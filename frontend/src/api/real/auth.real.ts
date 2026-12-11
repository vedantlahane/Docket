import { apiClient, parseErrorResponse } from "@/api/client";
import type { AuthPort } from "@/api/ports";
import { mapUser } from "@/api/real/mappers";
import { TokenOutSchema } from "@/api/schemas";

export const realAuthAdapter: AuthPort = {
  async login(input) {
    const { data, response } = await apiClient.POST("/api/v1/auth/login", {
      body: input,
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
    try {
      await apiClient.POST("/api/v1/auth/logout", {
        credentials: "include",
      });
    } catch {
      // Session clears cleanly client-side even if refresh cookie has already expired.
    }
  },
};
