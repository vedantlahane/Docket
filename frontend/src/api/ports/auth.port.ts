import type {
  AdminCreateUserIn,
  BootstrapStatusOut,
  LoginIn,
  RegisterIn,
  TokenOut,
  UserOut,
} from "@/api/schemas";

export interface AuthPort {
  login(input: LoginIn): Promise<TokenOut>;
  register(input: RegisterIn): Promise<UserOut>;
  refresh(): Promise<TokenOut | null>;
  bootstrapStatus(): Promise<BootstrapStatusOut>;
  bootstrapAdmin(input: RegisterIn): Promise<UserOut>;
  me(): Promise<UserOut>;
  createUser(input: AdminCreateUserIn): Promise<UserOut>;
  logout(): Promise<void>;
}
