import { expect, test } from "@playwright/test";

const NAV_IDS = [
  "dashboard",
  "depot",
  "generate",
  "choreography",
  "speech",
  "music",
  "chat",
  "scripts",
  "settings",
  "logs",
  "queue",
  "help",
];

test.beforeEach(async ({ page }) => {
  // Force dark theme regardless of any persisted light-mode toggle (fleet
  // CUA/e2e standard: dark-mode-only baseline for screenshots/assertions).
  await page.addInitScript(() => {
    document.documentElement.classList.add("dark");
  });
});

test("dashboard loads with the hero and backend status indicator", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("dashboard")).toBeVisible();
  await expect(page.getByTestId("dashboard-hero")).toBeVisible();
  await expect(page.getByTestId("backend-dot")).toBeVisible();
});

test("every sidebar nav item navigates to its page", async ({ page }) => {
  await page.goto("/");
  for (const id of NAV_IDS) {
    await page.getByTestId(`nav-${id}`).click();
    await expect(page.getByTestId(`${id}-page`)).toBeVisible();
  }
});

test("sidebar entries are links, also in a new window", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("sidebar").getByRole("link")).toHaveCount(NAV_IDS.length);
  const queue = page.getByRole("link", { name: "Queue", exact: true });
  await queue.click();
  await expect(queue).toHaveAttribute("aria-current", "page");
  await page.goto("about:blank");
  await page.goto("/#scripts");
  await expect(page.getByTestId("scripts-page")).toBeVisible();
});

test("the dashboard shows what recording needs", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("prerequisites")).toContainText("FFmpeg");
  await expect(page.getByTestId("prerequisites")).toContainText("Videos are saved in");
});

test("any webapp can be a target, and a refused name is explained", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("nav-generate").click();
  await expect(page.getByTestId("generate-btn")).toBeDisabled();
  await page.getByTestId("other-name").fill("not a name");
  await page.getByTestId("other-address").fill("http://127.0.0.1:9");
  await page.getByTestId("generate-btn").click();
  await expect(page.getByTestId("generate-result")).toContainText("not a valid repo name");
});

test("pages say so when the backend is gone", async ({ page }) => {
  await page.route("**/api/**", (route) => route.abort());
  await page.goto("/");
  await page.getByTestId("nav-scripts").click();
  await expect(page.getByTestId("offline-banner")).toBeVisible();
});

test("the last sidebar entry is reachable in a small window", async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 400 });
  await page.goto("/");
  await page.getByTestId("nav-help").scrollIntoViewIfNeeded();
  await expect(page.getByTestId("nav-help")).toBeInViewport();
  await expect(page.getByTestId("sidebar-backend-dot")).toBeInViewport();
});
