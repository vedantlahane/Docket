import { setupServer } from "msw/node";
import { handlers } from "@/mocks/handlers";
import { ensureMockSeeded } from "@/mocks/seed";

ensureMockSeeded();

export const mockServer = setupServer(...handlers);
