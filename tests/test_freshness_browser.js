/* Real Chrome, synthetic video only. Never opens the real viewer, camera, target or HID.
   node tests/test_freshness_browser.js
   A fresh isolated profile and fake capture device test actual hidden-tab behavior.
   Only timing metadata is printed; image bytes remain inside the test browser. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawn} = require('node:child_process');

async function main() {
  let playwright;
  try { playwright = require('playwright-core'); }
  catch { playwright = require(path.join(process.env.APPDATA, 'npm/node_modules/gsd-pi/node_modules/playwright-core')); }
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'localkvm-freshness-'));
  const flags = ['--disable-background-timer-throttling', '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows', '--disable-background-networking',
    '--disable-component-update', '--no-first-run', '--window-position=-20000,-20000',
    '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'];
  const child = spawn(path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    [...flags, `--user-data-dir=${profile}`, '--remote-debugging-address=127.0.0.1',
      '--remote-debugging-port=0', '--no-startup-window'], {windowsHide:true, stdio:'ignore'});
  let browser;
  try {
    const portFile = path.join(profile, 'DevToolsActivePort');
    for (let i=0; !fs.existsSync(portFile) && i<100; i++) await new Promise(resolve=>setTimeout(resolve,100));
    const port = Number(fs.readFileSync(portFile,'utf8').split('\n')[0]);
    assert.ok(port > 0 && port <= 65535);
    // Playwright's default focus emulation hides real visibility changes; disable it.
    browser = await playwright.chromium.connectOverCDP(`http://127.0.0.1:${port}`, {noDefaults:true});
    const context = browser.contexts()[0];
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin !== 'http://localhost:12345') return route.abort();
      if (url.pathname === '/frame-encoder-worker.js') return route.fulfill({contentType:'text/javascript',
        body:fs.readFileSync(path.join(__dirname,'../ui/frame-encoder-worker.js'),'utf8')});
      return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Synthetic freshness</title><video muted autoplay></video>'});
    });
    const page=await context.newPage();
    await page.goto('http://localhost:12345');
    await page.addScriptTag({content:fs.readFileSync(path.join(__dirname,'../ui/frame.js'),'utf8')});
    await page.evaluate(async()=>{
      const video=document.querySelector('video');
      video.srcObject=await navigator.mediaDevices.getUserMedia({video:{width:640,height:480},audio:false});
      await video.play();
      // Deliberately remove presentation evidence, even while the page is visible.
      video.requestVideoFrameCallback=undefined;
      window.link=LKVM_FRAME.createLink({caps:['frames'],getVideo:()=>video,sendText:()=>true});
      link.videoState();
    });
    const other=await context.newPage();
    const results=[];
    for (const visibility of ['visible','hidden']) {
      await (visibility==='visible'?page:other).bringToFront();
      await page.waitForFunction(expected=>document.visibilityState===expected,visibility,{polling:50});
      results.push(await page.evaluate(async()=>{
        const frames=[];
        for(let i=0;i<12;i++) {
          const f=await LKVM_FRAME.grab(document.querySelector('video'),{maxWidth:320});
          frames.push({mode:f.source_mode,basis:f.source_age_basis,age:f.source_age_ms,
            freshness:f.freshness,seq:f.source_seq,width:f.imgW,height:f.imgH});
        }
        return {visibility:document.visibilityState,frames};
      }));
    }
    for(const result of results) for(const [i,f] of result.frames.entries()) {
      assert.equal(f.mode,'track_processor');
      assert.ok(['track_timeline','capture_time'].includes(f.basis));
      assert.equal(f.freshness,'fresh');
      assert.ok(Number.isFinite(f.age) && f.age>=0 && f.age<3000);
      assert.equal(f.width,320); assert.equal(f.height,240);
      if(i) assert.ok(f.seq>result.frames[i-1].seq);
    }
    // Stop the synthetic source: a frozen element must not produce an observation.
    const ended=await page.evaluate(async()=>{
      const video=document.querySelector('video');
      for(const track of video.srcObject.getTracks()) track.stop();
      try {await LKVM_FRAME.grab(video);return false;} catch {return true;} finally {link.stop();}
    });
    assert.equal(ended,true);
    console.log(JSON.stringify({browser:browser.version(),scope:'fake camera only; no presentation callbacks; real tab visibility',
      results:results.map(r=>({visibility:r.visibility,samples:r.frames.length,basis:r.frames[0].basis,
        max_age_ms:Math.max(...r.frames.map(f=>f.age)),all_fresh:true})),ended_source_rejected:ended}));
  } finally {
    if(browser) {
      const cdp=await browser.newBrowserCDPSession();
      await cdp.send('Browser.close').catch(()=>{}); await browser.close();
    }
    if(child.exitCode===null) {
      await Promise.race([new Promise(resolve=>child.once('exit',resolve)),new Promise(resolve=>setTimeout(resolve,5000))]);
      if(child.exitCode===null) child.kill();
    }
    const resolved=path.resolve(profile);
    assert.equal(path.dirname(resolved).toLowerCase(),path.resolve(os.tmpdir()).toLowerCase());
    assert.ok(path.basename(resolved).startsWith('localkvm-freshness-'));
    for(let attempt=0;;attempt++) {
      try {fs.rmSync(resolved,{recursive:true,force:true});break;}
      catch(err) {if(attempt>=50)throw err;await new Promise(resolve=>setTimeout(resolve,100));}
    }
  }
}
main().catch(err=>{console.error(err);process.exitCode=1;});
