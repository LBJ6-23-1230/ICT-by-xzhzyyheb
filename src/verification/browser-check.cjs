const { chromium } = require(process.env.ICT_PLAYWRIGHT);
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { createInterface } = require('node:readline');
const path = require('node:path');
const base = 'http://ict-local.test';
const sse = events => events.map(event => `data: ${JSON.stringify(event)}\r\n\r\n`).join('');
const capture = name => path.join(__dirname, name);

(async () => {
  const backend = spawn(process.env.ICT_PYTHON, [capture('local_demo.py'), '--stdio', '--exercise-fixture']);
  const rows = createInterface({input: backend.stdout});
  let pending = [];
  rows.on('line', line => { if (line.startsWith('{')) pending.shift()?.resolve(JSON.parse(line)); });
  backend.stderr.on('data', data => process.stderr.write(data));
  backend.on('exit', code => { for (const p of pending.splice(0)) p.reject(new Error('Backend exited ' + code)); });
  function tap(path, method='GET', body=null) {
    return new Promise((resolve, reject) => {
      pending.push({resolve,reject});
      backend.stdin.write(JSON.stringify({path,method,body})+'\n');
    });
  }
  async function bridge(route) {
    const request = route.request(), url = new URL(request.url());
    const response = await tap(url.pathname+url.search,request.method(),request.postData());
    return route.fulfill({...response, body: Buffer.from(response.body,'base64')});
  }
  const browser = await chromium.launch({ executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', args: ['--disable-extensions', '--no-first-run'] });
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    await page.route(base + '/**', bridge);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(base + '/demo');
    await page.locator('#badge').getByText('AgentArts 未就绪').waitFor();
    const button = page.locator('#scopeChip');
    await button.click();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'obClose');
    await page.keyboard.press('Shift+Tab');
    assert.ok(await page.evaluate(() => !!document.activeElement.closest('#onboard')));
    const course = '数据结构';
    await page.locator('#obCourse').fill(course);
    await page.locator('#obAddCourse').click();
    await page.locator('#catalogStatus').getByText('当前课程：' + course).waitFor();
    await page.locator('#obPointsText').fill('二叉树后序遍历');
    await page.locator('#obAddPoints').click();
    await page.locator('#obPoints').getByText('二叉树后序遍历', {exact:true}).first().waitFor();
    await page.route('**/api/v2/agent/courses', route => route.fulfill({status: 409, json: {message: '课程保存被拒绝'}}));
    await page.locator('#obCourse').fill('未保存的课程');
    await page.locator('#obAddCourse').click();
    await page.locator('#catalogStatus').getByText('课程保存被拒绝').waitFor();
    assert.equal(await page.locator('#obCourse').inputValue(), '未保存的课程');
    await page.unroute('**/api/v2/agent/courses');
    await page.keyboard.press('Escape');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'scopeChip');
    await page.locator('#studyDeadline').click();
    await page.locator('#impText').fill(course + ' 树遍历实验 2026-12-01');
    await page.locator('#impSave').click();
    await page.locator('#study').getByText('树遍历实验', {exact:false}).waitFor();
    await page.locator('#fileInput').setInputFiles({name:'空讲义.txt',mimeType:'text/plain',buffer:Buffer.alloc(0)});
    await page.locator('#tip').getByText('上传失败：文件为空').waitFor();
    await page.locator('#fileInput').setInputFiles({name:'数据结构讲义.md',mimeType:'text/markdown',buffer:Buffer.from('# 二叉树遍历\n\n后序遍历：先访问左子树，再访问右子树，最后访问根节点。')});
    await page.locator('#tip').getByText(/已解析：数据结构讲义.md/).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 1440);
    await page.screenshot({path:capture('current-ui.png')});

    // Real missing-runtime response; then deliberately inject transport outcomes.
    await page.locator('#input').fill('我今晚只有60分钟怎么安排');
    await page.locator('#btnSend').click();
    await page.locator('#chat').getByText(/AGENTARTS_DISABLED/).waitFor();
    await page.waitForFunction(() => !$('btnSend').disabled);
    await page.screenshot({path:capture('current-local.png')});
    await page.route('**/api/v2/agent/chat', async route => {
      const q = route.request().postDataJSON().message;
      if (q === 'HTTP失败') return route.fulfill({status:503,json:{message:'暂不可用'}});
      if (q === '连接断开') return route.fulfill({contentType:'text/event-stream',body:sse([{type:'agent_message',delta:'这只是部分结果'}])});
      if (q === '本地分数复验') {
        await tap('/__fixture/seed');
        return route.fulfill({contentType:'text/event-stream',body:sse([{type:'run_finished',output:'本地测试题：二叉树后序遍历。'}])});
      }
      return route.fulfill({contentType:'text/event-stream',body:sse([{type:'run_finished',output:'结束结果'}, {type:'run_finished',output:'重复结束'}])});
    });
    for (const [q, expected] of [['HTTP失败','调用失败：503'], ['连接断开','本轮未完成'], ['重复帧','结束结果']]) {
      await page.locator('#input').fill(q);
      await page.locator('#btnSend').click();
      await page.locator('#chat').getByText(expected, {exact:false}).waitFor();
      await page.waitForFunction(() => !$('btnSend').disabled && window.__waitTimer === null);
      if (q !== '重复帧') assert.equal(await page.locator('#input').inputValue(), q);
    }
    assert.equal(await page.locator('#timeline').getByText('运行结束', {exact:true}).count(),1);
    assert.equal(await page.locator('#chat').getByText('重复结束', {exact:true}).count(),0);
    const practice = await browser.newPage({viewport:{width:1440,height:900}});
    await practice.route(base + '/**', bridge);
    await practice.route('**/api/v2/agent/chat', async route => {
      await tap('/__fixture/seed');
      return route.fulfill({contentType:'text/event-stream',body:sse([{type:'run_finished',output:'本地测试题：二叉树后序遍历。'}])});
    });
    await practice.goto(base+'/demo');
    await practice.locator('#input').fill('本地分数复验');
    await practice.locator('#btnSend').click();
    const submit = practice.getByRole('button',{name:'提交作答'});
    await submit.waitFor();
    assert.ok(await submit.isDisabled());
    await practice.getByRole('button',{name:'A. 根节点'}).click();
    assert.ok(await submit.isDisabled());
    await practice.getByRole('button',{name:'A. 先右后左'}).click();
    await submit.click();
    await practice.locator('#chat').getByText(/本次得分 50 分/).waitFor();
    await practice.screenshot({path:capture('current-grade.png')});
    await practice.locator('#wrongChip').click();
    await practice.locator('#wrongList').getByText(/左子树和右子树的访问顺序/).waitFor();
    await practice.close();
    const mobile = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1});
    await mobile.route(base + '/**', bridge);
    await mobile.goto(base + '/demo');
    await mobile.locator('#study').getByText('树遍历实验', {exact:false}).waitFor();
    assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth),390);
    await mobile.screenshot({path:capture('current-mobile.png'),fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('PASS desktop/mobile, focus and Escape, actual course/point/deadline/attachment/grading/wrongbook logic, unconfigured runtime, declined save, empty upload, missing and duplicate terminal SSE');
  } finally { await browser.close(); backend.stdin.end(); }
})().catch(error => {console.error(error); process.exitCode = 1;});
