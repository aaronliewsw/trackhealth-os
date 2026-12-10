import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import { runBanner, runFailureBanner } from "./syncBanner";

describe("sync result banners", () => {
  it("says a run that stored nothing failed, instead of finishing with a note", () => {
    expect(runBanner("sync", { state: "error", error: "sleep: timeout; hrv: timeout" })).toEqual({
      variant: "note",
      message: "Sync failed and stored no data. Garmin said: sleep: timeout; hrv: timeout",
    });
    expect(runBanner("history", { state: "error", error: null })).toEqual({
      variant: "note",
      message: "History sync failed and stored no data.",
    });
  });

  it("names a partial run as partial", () => {
    expect(runBanner("history", { state: "idle", error: "steps: 500" })).toEqual({
      variant: "note",
      message: "History sync stored some data, but part of it failed. Garmin said: steps: 500",
    });
  });

  it("reports a clean run as finished", () => {
    expect(runBanner("sync", { state: "idle", error: null })).toEqual({ variant: "success", message: "Sync finished." });
    expect(runBanner("history", { state: "idle", error: null })).toEqual({ variant: "success", message: "History synced." });
  });

  it("asks for a connection when Garmin is not connected", () => {
    expect(runBanner("sync", { state: "not_connected", error: null })).toEqual({
      variant: "note",
      message: "Connect Garmin before syncing.",
    });
  });
});

describe("sync request failures", () => {
  it("says which run waits for the Garmin cooldown when the second request gets 429", () => {
    expect(runFailureBanner("history", new ApiError("POST", "/api/backfill", new Response(null, { status: 429 }), "cooldown"))).toEqual({
      variant: "note",
      message: "History sync did not run because Garmin is cooling down requests. Try again in a few minutes.",
    });
  });

  it("keeps the server's reason for other failures", () => {
    expect(runFailureBanner("sync", new ApiError("POST", "/api/sync", new Response(null, { status: 500 }), "boom"))).toEqual({ variant: "note", message: "Sync did not start. boom" });
  });
});
