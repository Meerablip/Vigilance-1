import path from 'node:path';
import { fileURLToPath } from 'node:url';
import AxeBuilder from '@axe-core/playwright';
import { test, expect } from '@playwright/test';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SAMPLE_IMAGE = path.resolve(__dirname, '../public/videos/visdrone_sample.jpg');

const ALL_NAV_IDS = [
  'operations',
  'incidents',
  'authorization',
  'audit',
  'detection_lab',
  'model_health',
  'connected_systems',
  'demo',
  'settings',
] as const;

const VIEW_TESTID: Record<(typeof ALL_NAV_IDS)[number], string> = {
  operations: 'operations-view',
  incidents: 'incidents-view',
  authorization: 'authorization-view',
  audit: 'audit-view',
  detection_lab: 'detection-lab-view',
  model_health: 'model-health-view',
  connected_systems: 'connected-systems-view',
  demo: 'demo-view',
  settings: 'settings-view',
};

test.describe('VIGILANCE E2E & Accessibility', () => {
  test('boots without auth blocker, covers all 9 views, real ONNX detect, Demo replay + chain verify, Console citations, and 0 serious/critical a11y violations', async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));

    await page.goto('/');

    // 1. Lands directly in Operations with no Google Authenticator / bootstrap modal
    await expect(page.getByTestId('operations-view')).toBeVisible();
    await expect(page.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'live');
    await expect(page.getByTestId('backend-state')).toHaveAttribute('data-state', 'READY', {
      timeout: 30_000,
    });
    await expect(page.getByTestId('tactical-map')).toBeVisible();
    await expect(page.getByTestId('aerial-feed-panel')).toBeVisible();

    // 2. Demo tab: Recorded Walkthrough + Step + SubtleCrypto Verify Chain
    await page.getByTestId('nav-demo').click();
    await expect(page.getByTestId('demo-view')).toBeVisible();
    await expect(page.getByTestId('recorded-tag')).toBeVisible();
    await page.getByTestId('verify-chain').click();
    await expect(page.getByTestId('recorded-audit')).toContainText(/CHAIN VALID/i, {
      timeout: 10_000,
    });

    // Step forward in recorded walkthrough
    await expect(page.getByTestId('step-indicator')).toContainText('Step 1 /');
    await page.getByTestId('step').click();
    await expect(page.getByTestId('step-indicator')).toContainText('Step 2 /');

    // 3. Demo tab -> Live Aerial Runner: upload visdrone_sample.jpg, run real ONNX detect, raise source=demo incident, then purge
    await page.getByTestId('mode-live').click();
    await expect(page.getByTestId('live-runner')).toBeVisible();
    await page.getByTestId('feed-file-input').setInputFiles(SAMPLE_IMAGE);
    await page.getByRole('button', { name: 'DETECT NOW' }).click();

    await expect(page.getByTestId('stat-detections')).not.toHaveText('-', { timeout: 20_000 });
    await expect(page.getByTestId('stat-latency')).toContainText(/ms/);

    // Raise a demo-scoped incident (two-step safety confirm) and purge it cleanly
    const raiseBtn = page.getByTestId('raise-incident');
    if (await raiseBtn.isEnabled()) {
      await raiseBtn.click();
      await expect(raiseBtn).toContainText(/CONFIRM RAISE/i);
      await raiseBtn.click();
      await expect(page.getByTestId('demo-incident-ids')).toContainText(/INC-2026-/, {
        timeout: 10_000,
      });
      await page.getByTestId('purge-demo').click();
    }

    // 4. Operator Console drawer: /model, ungrounded query, citation navigation
    await page.getByTestId('console-launcher').click();
    await expect(page.getByTestId('console-drawer')).toBeVisible();
    await page.getByTestId('console-quick').getByRole('button', { name: '/model' }).click();
    await expect(page.getByTestId('console-grounded')).toBeVisible({ timeout: 10_000 });
    await expect(page.getByTestId('citations')).toBeVisible();

    const input = page.getByRole('textbox', { name: 'Console query' });
    await input.fill('tell me a random joke about cats');
    await input.press('Enter');
    await expect(page.getByTestId('console-ungrounded')).toBeVisible({ timeout: 10_000 });

    // Close console drawer so it stays clean for a11y scan across views
    await page.getByRole('button', { name: 'Close console' }).click();
    await expect(page.getByTestId('console-drawer')).toBeHidden();

    // 5. Visit all 9 views, verify ScopeBadge & run axe-core serious/critical check
    for (const id of ALL_NAV_IDS) {
      await page.getByTestId(`nav-${id}`).click();
      await expect(page.getByTestId(VIEW_TESTID[id])).toBeVisible();
      await expect(page.getByTestId('scope-badge')).toBeVisible();

      if (id === 'audit') {
        await page.getByTestId('verify-chain').click();
        await expect(page.getByTestId('verify-valid')).toBeVisible({ timeout: 10_000 });
      }
      if (id === 'connected_systems') {
        await expect(page.getByTestId('scope-badge')).toHaveAttribute('data-scope', 'simulated');
      }

      const axe = await new AxeBuilder({ page }).analyze();
      const seriousOrCritical = axe.violations.filter(
        (v) => v.impact === 'serious' || v.impact === 'critical',
      );
      expect(
        seriousOrCritical,
        `a11y violations on ${id}: ${JSON.stringify(seriousOrCritical.map((v) => v.id))}`,
      ).toEqual([]);
    }

    expect(pageErrors).toEqual([]);
  });
});
