import { test, expect } from "./settings-fixture";
import { openSettings } from "./settings-navigation";

test("computer: explicit consent, private QR, replacement, expiry, devices and stop", async ({ page }, testInfo) => {
  const rpc = (method: string, args: unknown[] = []) => page.evaluate(async request => {
    const response = await fetch("/__test_rpc", { method: "POST", body: JSON.stringify(request) });
    const reply = await response.json();
    if (reply.error) throw reply.error;
    return reply.result;
  }, { method, args });
  await openSettings(page, "Dispositivos");
  expect((await rpc("snapshot")).computerState.enabled).toBe(false);
  await page.getByRole("button", { name: "Conectar celular", exact: true }).click();
  const pairing = page.getByRole("dialog", { name: "Conectar celular", exact: true });
  expect((await rpc("snapshot")).computerState.enabled).toBe(false);
  await page.getByRole("button", { name: "Ativar acesso e gerar QR", exact: true }).click();
  const qr = page.getByRole("img", { name: "QR para parear o iPhone", exact: true });
  await expect(qr).toBeVisible();
  await qr.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("computer-pairing-fixture.png"), fullPage: true });
  const first = await qr.getAttribute("src");
  const snapshot = JSON.stringify(await rpc("snapshot"));
  expect(snapshot).not.toContain("data:image");
  expect(snapshot).not.toContain("FAKE-QR");
  await page.getByRole("button", { name: "Gerar outro QR", exact: true }).click();
  await expect(qr).toBeVisible();
  await expect(qr).not.toHaveAttribute("src", first!);
  await pairing.getByRole("button", { name: "Fechar", exact: true }).click();
  await expect(qr).toHaveCount(0);
  await expect.poll(() => rpc("getComputerPairing")).toEqual({});
  // Not signed in: one state that says what works now and offers sign-in.
  await expect(page.getByText("Os celulares só conectam na mesma rede Wi-Fi. Entre na sua conta para usar em qualquer lugar.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Entrar ou criar conta", exact: true })).toBeVisible();
  // Options and paired phones are visible rows in two sibling panels, not a
  // disclosure with a card nested inside the access card.
  const devices = page.locator("section.settings-section").filter({ has: page.getByRole("heading", { name: "Celulares pareados", exact: true }) });
  await expect(devices.getByText("Nenhum celular pareado.", { exact: true })).toBeVisible();
  await expect(page.locator(".section-content .section-content")).toHaveCount(0);
  for (const width of [640, 820, 1040]) {
    await page.setViewportSize({ width, height: 760 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await devices.scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`computer-options-${width}.png`) });
  }
  await page.getByRole("switch", { name: "Manter acesso ao iniciar o Clarify", exact: true }).click();
  await expect(page.getByRole("switch", { name: "Manter acesso ao iniciar o Clarify", exact: true })).toBeChecked();
  // Empty uses the device name. Enter saves; Escape restores the saved name.
  const computerName = page.getByRole("textbox", { name: "Nome no iPhone", exact: true });
  await expect(computerName).toHaveAttribute("placeholder", "Fixture Mac");
  await computerName.fill("  Studio ");
  await computerName.press("Enter");
  await expect.poll(async () => (await rpc("snapshot")).computerState.computerName).toBe("Studio");
  await expect(computerName).toHaveValue("Studio");
  await computerName.fill("Discarded");
  await computerName.press("Escape");
  await expect(computerName).toHaveValue("Studio");
  await computerName.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("computer-name.png") });
  await computerName.fill("");
  await computerName.press("Enter");
  await expect.poll(async () => (await rpc("snapshot")).computerState.computerName).toBe("Fixture Mac");
  await page.getByRole("button", { name: "Conectar celular", exact: true }).click();
  await expect(qr).toBeVisible();
  await rpc("testComputer", ["expire"]);
  await expect(qr).toHaveCount(0);
  await expect(page.getByText("Gere um novo QR para conectar o celular.", { exact: true })).toBeVisible();
  await rpc("testComputer", ["paired"]);
  await pairing.getByRole("button", { name: "Fechar", exact: true }).click();
  await expect(devices.getByText("Fixture iPhone", { exact: true })).toBeVisible();
  await rpc("testComputer", ["internet"]);
  await expect(page.getByText("Os celulares pareados usam este computador em qualquer lugar.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Entrar ou criar conta", exact: true })).toHaveCount(0);
  await expect(page.getByText(/Wi-Fi/)).toHaveCount(0);
  const connection = page.locator("section.settings-section").filter({ has: page.getByRole("heading", { name: "Conectar iPhone", exact: true }) });
  for (const width of [640, 820, 1040]) {
    await page.setViewportSize({ width, height: 760 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await connection.screenshot({ path: testInfo.outputPath(`computer-connected-${width}.png`) });
    await devices.screenshot({ path: testInfo.outputPath(`computer-devices-${width}.png`) });
  }
  await page.getByRole("button", { name: "Revogar acesso de Fixture iPhone", exact: true }).click();
  await expect(page.getByText("Nenhum celular pareado.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Conectar celular", exact: true }).click();
  await expect(qr).toBeVisible();
  await rpc("testComputer", ["offline"]);
  await expect(page.getByText("O computador está offline. Pare o acesso e tente novamente.", { exact: true })).toBeVisible();
  await expect(qr).toHaveCount(0);
  await expect.poll(() => rpc("getComputerPairing")).toEqual({});
  await expect(pairing.getByRole("status")).toContainText("Pare o acesso");
  await expect(page.getByRole("button", { name: "Gerar outro QR", exact: true })).toBeDisabled();
  await pairing.getByRole("button", { name: "Parar acesso", exact: true }).click();
  await expect(qr).toHaveCount(0);
  await pairing.getByRole("button", { name: "Ativar acesso e gerar QR", exact: true }).click();
  await expect(qr).toBeVisible();
  await pairing.getByRole("button", { name: "Fechar", exact: true }).click();
  await expect(pairing).toHaveCount(0);
  await page.getByRole("button", { name: "Parar acesso", exact: true }).click();
  await expect(page.getByRole("button", { name: "Parar acesso", exact: true })).toHaveCount(0);
  expect((await rpc("snapshot")).computerState.durable).toBe(false);
});
