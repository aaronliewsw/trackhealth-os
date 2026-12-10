import { ApiError } from "./api";

export type RunKind = "sync" | "history";

export interface RunResult {
  state: string;
  error: string | null;
}

export interface RunBanner {
  variant: "success" | "note";
  message: string;
}

const RUN_NAMES: Record<RunKind, string> = { sync: "Sync", history: "History sync" };

function garminSaid(error: string | null): string {
  return error ? ` Garmin said: ${error}` : "";
}

export function runBanner(kind: RunKind, result: RunResult): RunBanner {
  const name = RUN_NAMES[kind];

  if (result.state === "not_connected") {
    return { variant: "note", message: "Connect Garmin before syncing." };
  }

  if (result.state === "error") {
    return { variant: "note", message: `${name} failed and stored no data.${garminSaid(result.error)}` };
  }

  if (result.error) {
    return { variant: "note", message: `${name} stored some data, but part of it failed.${garminSaid(result.error)}` };
  }

  return { variant: "success", message: kind === "sync" ? "Sync finished." : "History synced." };
}

export function describeApiError(unknownError: unknown, fallback: string): string {
  if (unknownError instanceof ApiError) {
    if (unknownError.status === 429) {
      return "Garmin is cooling down requests right now. Wait a bit, then try again.";
    }

    if (unknownError.status === 503) {
      return unknownError.detail
        ? `TrackHealth needs a runtime setting before this can continue. ${unknownError.detail}`
        : "TrackHealth needs a runtime setting before this can continue.";
    }

    return unknownError.detail ? `${fallback} ${unknownError.detail}` : fallback;
  }

  return unknownError instanceof Error ? unknownError.message : fallback;
}

export function runFailureBanner(kind: RunKind, unknownError: unknown): RunBanner {
  const name = RUN_NAMES[kind];

  if (unknownError instanceof ApiError && unknownError.status === 429) {
    return {
      variant: "note",
      message: `${name} did not run because Garmin is cooling down requests. Try again in a few minutes.`,
    };
  }

  return { variant: "note", message: describeApiError(unknownError, `${name} did not start.`) };
}
