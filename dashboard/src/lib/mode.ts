import "server-only";

/** Dev-only made-up data (src/lib/fixtures.ts). Off in every production build. */
export const FIXTURES = process.env.NODE_ENV !== "production" && process.env.DASHBOARD_FIXTURES === "1";
