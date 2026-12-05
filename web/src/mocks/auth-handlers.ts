import { http, HttpResponse } from "msw";

export const AUTH_HANDLERS = [
  http.post("*/api/authenticate", async () =>
    HttpResponse.json({ message: "Authenticated" }),
  ),

  http.post("*/api/logout", () => HttpResponse.json(null, { status: 200 })),
];
