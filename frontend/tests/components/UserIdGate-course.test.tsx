import { beforeEach, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { UserIdGate } from "@/components/UserIdGate";
import { getStoredUserId, setCurrentUserId } from "@/lib/user-id";
import { server } from "../mocks/server";
import { renderWithProviders } from "../utils";

const OWN_ID = "own-user-id";
const OTHER_ID = "other-user-id";

beforeEach(() => {
  localStorage.clear();
  setCurrentUserId(OWN_ID);
  server.use(
    http.get(`/api/u/${OTHER_ID}/conversations`, () =>
      HttpResponse.json({ conversations: [], total: 0, page: 1, page_size: 1 })
    )
  );
});

function visitOther(course: object | null) {
  server.use(
    http.get(`/api/u/${OTHER_ID}/status`, () => HttpResponse.json({ has_profile: false, course }))
  );
  renderWithProviders(
    <UserIdGate userId={OTHER_ID}>
      <div>chat content</div>
    </UserIdGate>
  );
}

it("knows a person by their Course alone, with no profile or conversation", async () => {
  visitOther({ id: "course-1", tutor_engine: "agent", tutor_available: false });

  expect(await screen.findByText("chat content")).toBeInTheDocument();
  expect(getStoredUserId()).toBe(OTHER_ID);
});

it("doesn't know a person without a Course, a profile or a conversation", async () => {
  visitOther(null);

  expect(await screen.findByText(/couldn.t find that session/i)).toBeInTheDocument();
  expect(getStoredUserId()).toBe(OWN_ID);
});
