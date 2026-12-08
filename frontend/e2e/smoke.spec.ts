import { expect, test } from "@playwright/test";
import { formatDamage, formatStress, formatTemperature } from "../src/lib/format";

function transient(n: number) {
  const t0 = Date.UTC(2026, 11, 8, 10, 0, 0);
  return Array.from({ length: n }, (_, k) => ({
    timestamp: new Date(t0 + k * 1000).toISOString(),
    tube: { flow_kg_s: 12, pressure_bar_g: 20, temperature_c: 150 + 30 * Math.sin(k / 8) },
    shell: { flow_kg_s: 30, pressure_bar_g: 6, temperature_c: 95 },
  }));
}

test("empty dashboard, then a posted transient shows up live", async ({ page, request }) => {
  await page.goto("/");
  await expect(page.getByTestId("no-data")).toContainText("No measurements received");
  await expect(page.getByTestId("status-text")).toHaveText("No data");

  const post = await request.post("/api/measurements", { data: { measurements: transient(60) } });
  expect(post.status()).toBe(202);

  await expect(page.getByTestId("status-text")).toHaveText("Live", { timeout: 20_000 });
  await expect(page.getByTestId("no-data")).toHaveCount(0, { timeout: 20_000 });

  // the panel shows the same values as GET /api/state for the selected (first) location
  await expect(async () => {
    const state = await (await request.get("/api/state")).json();
    const loc = state.locations[0];
    expect(loc.timestamp).toBe("2026-12-08T10:00:59Z");
    await expect(page.getByTestId("panel-stress")).toContainText(formatStress(loc.sigma_eq_mpa), {
      timeout: 1000,
    });
    await expect(page.getByTestId("panel-metal")).toHaveText(
      formatTemperature(loc.metal_temperature_c),
      {
        timeout: 1000,
      },
    );
    await expect(page.getByTestId("panel-total")).toContainText(formatDamage(loc.damage_total), {
      timeout: 1000,
    });
  }).toPass({ timeout: 20_000 });

  // the chart received the points and the 3D view rendered
  await expect(page.locator(".u-legend")).toContainText("Stress (MPa)");
  await expect(page.getByTestId("view3d").locator("canvas")).toBeVisible();
  await page.screenshot({ path: "test-results/smoke-live.png", fullPage: true });
});
