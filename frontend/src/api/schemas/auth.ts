import { z } from "zod";
import { UserRoleSchema } from "@/api/schemas/common";

export const UserOutSchema = z.object({
  id: z.string(),
  email: z.string().email(),
  fullName: z.string(),
  role: UserRoleSchema,
  isActive: z.boolean(),
  createdAt: z.string(),
});
export type UserOut = z.infer<typeof UserOutSchema>;

export const LoginInSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(1, "Password is required."),
});
export type LoginIn = z.infer<typeof LoginInSchema>;

export const RegisterInSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  fullName: z.string().min(2, "Full name must be at least 2 characters.").max(120),
  password: z.string().min(8, "Password must be at least 8 characters.").max(128),
});
export type RegisterIn = z.infer<typeof RegisterInSchema>;

export const AdminCreateUserInSchema = RegisterInSchema.extend({
  role: UserRoleSchema,
});
export type AdminCreateUserIn = z.infer<typeof AdminCreateUserInSchema>;

export const TokenOutSchema = z.object({
  accessToken: z.string(),
  tokenType: z.string().default("bearer"),
  expiresInSeconds: z.number().int().positive(),
  user: UserOutSchema,
});
export type TokenOut = z.infer<typeof TokenOutSchema>;

export const BootstrapStatusOutSchema = z.object({
  adminExists: z.boolean(),
  bootstrapAvailable: z.boolean(),
});
export type BootstrapStatusOut = z.infer<typeof BootstrapStatusOutSchema>;
