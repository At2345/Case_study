import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// findBy*/waitFor wait up to 5 s: the suite runs ~160 tests in parallel and slow machines need more than the 1 s default.
configure({ asyncUtilTimeout: 5000 });
