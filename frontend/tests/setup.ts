import "@testing-library/jest-dom";
import { configure } from "@testing-library/react";
import { beforeAll, afterEach, afterAll } from "vitest";
import { server } from "./mocks/server";

// How long findBy… and waitFor keep trying. The default second is too short on a busy machine.
configure({ asyncUtilTimeout: 5_000 });

beforeAll(() => server.listen({ onUnhandledRequest: "warn" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
