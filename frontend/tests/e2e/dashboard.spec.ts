import { test, expect } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';

const SCREENSHOT_DIR = path.resolve(process.cwd(), '../reports/screenshots');
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });

test.describe('VoiceOps AI — Full 8-Page E2E & Genuine Screenshots', () => {
  test('visits all 8 pages, toggles dark mode, interacts with Live Agent & captures screenshots', async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    // 1. Executive Overview
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Executive Overview' })).toBeVisible();
    await expect(page.getByRole('banner').getByText('Mock Mode (Synthetic)')).toBeVisible();
    // Wait for live observability probe to resolve (no "checking" badge)
    await expect(page.getByText('checking')).toHaveCount(0, { timeout: 10_000 });
    await page.waitForTimeout(300);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '01_executive_overview_light.png'),
      fullPage: true,
    });

    // Toggle dark theme briefly & screenshot
    await page.getByRole('button', { name: /Switch to dark theme/i }).click();
    await expect(page.locator('html')).toHaveClass(/dark/);
    await page.waitForTimeout(300);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '01_executive_overview_dark.png'),
      fullPage: true,
    });
    await page.getByRole('button', { name: /Switch to light theme/i }).click();

    // 2. Live Voice Agent (start manual conversation + send text turn)
    await page.getByRole('link', { name: 'Live Voice Agent' }).click();
    await expect(page.getByRole('heading', { name: 'Live Voice Agent' })).toBeVisible();
    await page.getByRole('button', { name: 'Start Conversation' }).click();
    await expect(page.getByText(/Transcript — CONV_/i)).toBeVisible();
    await page.getByLabel('Borrower message input').fill('Yes, speaking.');
    await page.getByRole('button', { name: 'Send' }).click();
    await expect(page.getByText(/Identity Verification/i).first()).toBeVisible();
    await page.waitForTimeout(400);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '02_live_voice_agent.png'),
      fullPage: true,
    });

    // 3. Simulation Centre
    await page.getByRole('link', { name: 'Simulation Centre' }).click();
    await expect(page.getByRole('heading', { name: 'Simulation Centre' })).toBeVisible();
    await expect(page.getByText('Estimated API Budget')).toBeVisible();
    await page.waitForTimeout(500);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '03_simulation_centre.png'),
      fullPage: true,
    });

    // 4. Funnel Analytics
    await page.getByRole('link', { name: 'Funnel Analytics' }).click();
    await expect(page.getByRole('heading', { name: 'Funnel Analytics' })).toBeVisible();
    await expect(page.getByText('Stage-by-Stage Conversion & Drop-off')).toBeVisible();
    await page.waitForTimeout(600);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '04_funnel_analytics.png'),
      fullPage: true,
    });

    // 5. Conversation Explorer — pick a completed evaluated conversation
    await page.getByRole('link', { name: 'Conversation Explorer' }).click();
    await expect(page.getByRole('heading', { name: 'Conversation Explorer' })).toBeVisible();
    const evalConvBtn = page.locator('button').filter({ hasText: /Verification Failed/ }).first();
    if (await evalConvBtn.isVisible()) {
      await evalConvBtn.click();
      await page.waitForTimeout(700);
    }
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '05_conversation_explorer.png'),
      fullPage: true,
    });

    // 6. Prompt Experimentation
    await page.getByRole('link', { name: 'Prompt Experiments' }).click();
    await expect(page.getByRole('heading', { name: 'Prompt Experimentation' })).toBeVisible();
    await expect(page.getByText('Locked by V1')).toBeVisible();
    await page.waitForTimeout(500);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '06_prompt_experimentation.png'),
      fullPage: true,
    });

    // 7. Client Reports
    await page.getByRole('link', { name: 'Client Reports' }).click();
    await expect(page.getByRole('heading', { name: 'Client Reports' })).toBeVisible();
    await page.waitForTimeout(500);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '07_client_reports.png'),
      fullPage: true,
    });

    // 8. System Observability
    await page.getByRole('link', { name: 'System Observability' }).click();
    await expect(page.getByRole('heading', { name: 'System Observability' })).toBeVisible();
    await expect(page.getByText('Service & Worker Health')).toBeVisible();
    await page.waitForTimeout(600);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '08_system_observability.png'),
      fullPage: true,
    });

    // Mobile responsive check on Overview
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await expect(page.getByRole('button', { name: 'Open menu' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Executive Overview' })).toBeVisible();
    await page.waitForTimeout(500);
    await page.screenshot({
      path: path.join(SCREENSHOT_DIR, '09_mobile_overview.png'),
      fullPage: false,
    });

    expect(consoleErrors, `Console errors found: ${consoleErrors.join('; ')}`).toEqual([]);
  });
});
