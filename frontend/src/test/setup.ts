import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Pages are lazy route chunks: the first render in a test file waits for a cold module transform.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear(); // persisted dataset selection must not leak between tests
});

import { useDatasetStore } from "../store/datasetStore";

afterEach(() => {
  useDatasetStore.setState({ datasetId: null });
});
