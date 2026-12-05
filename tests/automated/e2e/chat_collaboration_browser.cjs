// Offline acceptance against analyst_browser_host.py. No bundled browser dependency.
const fs = require('node:fs');
const path = require('node:path');
const { chromium, _electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OPSMIND_BROWSER_BASE || 'http://127.0.0.1:3000';
const metadata = process.env.OPSMIND_BROWSER_METADATA || '.test-artifacts/analyst-browser/metadata.json';
const output = path.dirname(metadata);
const browserTmp = path.resolve(output, 'browser-tmp');
fs.mkdirSync(browserTmp, { recursive: true });
process.env.TEMP = process.env.TMP = browserTmp;
const assert = (value, message) => { if (!value) throw new Error(message); };
let page, browser, electron;
const responses = [];
(async () => {
  const { project_id } = JSON.parse(fs.readFileSync(metadata, 'utf8'));
  if (process.env.ELECTRON_PATH) {
    const main = path.resolve(output, 'collaboration-electron-host.cjs');
    const preload = path.resolve('desktop/preload.js');
    fs.writeFileSync(main, `const {app,BrowserWindow,ipcMain}=require('electron');
      app.setPath('userData',${JSON.stringify(path.resolve(output,'electron-profile-' + Date.now()))});
      ipcMain.handle('opsmind-desktop:get-status',()=>({phase:'ready',message:'Synthetic acceptance'}));
      ipcMain.handle('opsmind-desktop:set-task-running',()=>true);
      app.whenReady().then(()=>{const w=new BrowserWindow({title:'OpsMind 协作验收（合成数据）',width:1440,height:1000,show:true,webPreferences:{preload:${JSON.stringify(preload)},sandbox:true,contextIsolation:true,nodeIntegration:false,backgroundThrottling:false}});w.loadURL(${JSON.stringify(base + '/login')});});`);
    const childEnv = { ...process.env };
    for (const key of Object.keys(childEnv)) if (key.toUpperCase() === 'ELECTRON_RUN_AS_NODE') delete childEnv[key];
    electron = await _electron.launch({ executablePath: process.env.ELECTRON_PATH, args: [main], env: childEnv });
    page = await electron.firstWindow();
  } else {
    browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH });
    page = await browser.newPage({ viewport: { width: 1440, height: 1050 } });
    await page.goto(base + '/login');
  }
  const errors = [];
  page.on('response', response => { if (response.url().includes('/api/')) responses.push({ url: new URL(response.url()).pathname, status: response.status() }); });
  page.on('pageerror', error => errors.push(error.message));
  await page.locator('input[type=email]').fill('analyst-browser@local.test');
  await page.locator('input[type=password]').fill('Synthetic-Only-12345');
  await page.locator('button[type=submit]').click();
  await page.waitForURL(url => !url.pathname.endsWith('/login'));
  await page.waitForTimeout(1500);
  await page.goto(`${base}/database/${project_id}`);
  await page.getByRole('heading', { name: '先说你要解决的问题' }).waitFor();
  assert(await page.getByLabel('SQL · 只读').count() === 0, 'professional form shown on entry');
  if (!electron) await page.screenshot({ path: path.join(output, 'web-collaboration-entry.png'), fullPage: true });
  const message = page.getByLabel('分析目标或后续要求');
  async function send(text, count) {
    await message.fill(text);
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await page.waitForFunction(n => document.querySelectorAll('section[aria-label$="成果卡片"]').length >= n, count);
    await page.waitForFunction(() => ![...document.querySelectorAll('button')].some(b => b.textContent === '停止'));
    await page.locator('[role="alert"]:not(#__next-route-announcer__)').waitFor({ state: 'hidden' });
  }
  await send('比较渠道收入，先只返回表格', 1);
  assert(await page.locator('iframe').count() === 0, 'SQL-only rendered a chart');
  await page.getByRole('button', { name: '查看与编辑', exact: true }).last().click();
  await page.getByLabel('最低金额', { exact: true }).fill('60');
  await send('按我修改后的参数继续查询', 2); // Flushes the same server draft before the model.
  await page.getByRole('row', { name: /社交\s+90/ }).last().waitFor();
  await send('把当前结果画成柱状图', 3);
  await page.locator('iframe').last().waitFor();
  await page.getByRole('button', { name: '查看与编辑', exact: true }).last().click();
  await page.getByLabel('颜色', { exact: true }).fill('#dc2626');
  await send('保留我调整的颜色，改成折线图', 4);
  await page.getByRole('button', { name: '查看与编辑', exact: true }).last().click();
  assert(await page.getByLabel('图表类型', { exact: true }).inputValue() === 'line', 'chart type not shared');
  assert(await page.getByLabel('颜色', { exact: true }).inputValue() === '#dc2626', 'manual chart color lost');
  await send('把这两张图组合成看板', 5);
  await page.getByRole('button', { name: '查看与编辑', exact: true }).last().click();
  await page.getByRole('button', { name: '审阅并保存', exact: true }).click();
  await page.waitForFunction(() => [...document.querySelectorAll('section[aria-label$="成果卡片"]')].some(s => s.textContent.includes('看板') && s.textContent.includes('已保存')));
  await page.locator('[role="alert"]:not(#__next-route-announcer__)').waitFor({ state: 'hidden' });
  const url = page.url();
  await page.reload();
  await page.getByRole('button', { name: '查看与编辑', exact: true }).last().waitFor();
  assert(page.url() === url, 'conversation not restored');
  assert(await page.getByLabel('专业编辑面板').count() === 0, 'editor opened without request');
  // An older proposal card can reopen the saved dashboard through its applied reference.
  await page.getByRole('button', { name: '查看与编辑', exact: true }).nth(4).click();
  await page.getByLabel('列数', { exact: true }).waitFor();
  await page.getByRole('button', { name: '收起编辑面板' }).click();
  const overflow = [];
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    const target = path.join(output, `${electron ? 'electron' : 'web'}-collaboration-${width}.png`);
    if (electron) {
      const png = await electron.evaluate(async ({ BrowserWindow }) => (await BrowserWindow.getAllWindows()[0].capturePage()).toPNG().toString('base64'));
      fs.writeFileSync(target, Buffer.from(png, 'base64'));
    } else await page.screenshot({ path: target, fullPage: true });
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) overflow.push(width);
  }
  assert(!errors.length && !overflow.length, JSON.stringify({ errors, overflow }));
  const result = { journey: 'passed', shell: electron ? 'Electron isolated window with real preload' : 'Web', syntheticModel: true,
    sharedParameter: 60, colorPreserved: '#dc2626', dashboardSavedAndReopened: true, viewports: [1440,768,390], errors };
  fs.writeFileSync(path.join(output, `${electron ? 'electron' : 'web'}-collaboration-result.json`), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
})().catch(async error => {
  console.error(error);
  console.error(JSON.stringify(responses.slice(-35)));
  if (page) { await page.screenshot({ path: path.join(output, 'collaboration-failure.png'), fullPage: true }); console.error((await page.locator('body').innerText()).slice(-6000)); }
  process.exitCode = 1;
}).finally(async () => { if (browser) await browser.close(); if (electron) await electron.close(); });
