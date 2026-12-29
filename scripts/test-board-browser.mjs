/** Real local HTTP server, native localStorage, real generated data and artwork. */
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { launchSmokeBrowser } from './smoke-browser-launch.mjs';

const repository=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const root=path.resolve(process.env.BROWSER_SMOKE_ROOT || repository);
const python=process.env.PYTHON_BIN || (process.platform==='win32'?'py':'python3');
const pageBuild=spawnSync(python,[path.join(repository,'scripts/build-localized-pages.py'),'--root',root],{encoding:'utf8'});
assert.equal(pageBuild.status,0,pageBuild.stderr);
const port=Number(process.env.BROWSER_SMOKE_PORT || 4188), origin=`http://127.0.0.1:${port}`;
const artifacts=path.resolve(process.env.BOARD_SMOKE_ARTIFACT_DIR || path.join(repository,'.local/board-smoke'));
const read=async name=>JSON.parse(await fs.readFile(path.join(repository,'data/generated',name),'utf8'));
const [allCards,boards]=await Promise.all([read('cards.json'),read('boards.json')]);
const seen=new Set();
const cards=allCards.filter(c=>c.rarity===5 && boards.cards[c.id]?.connectEffectId && !seen.has(c.character_id) && seen.add(c.character_id)).slice(0,8);
const card=cards[0];
// Master data is published independently of portraits. Allow only the exact
// known card images absent from this checkout, never arbitrary asset failures.
const pendingPortraits=new Set((await Promise.all(allCards.filter(c=>[4,5].includes(c.rarity)).map(async c=>{
  const pathname=`/assets/cards/${encodeURIComponent(c.id)}.webp`;
  try{await fs.access(path.join(root,pathname.slice(1)));return null;}
  catch(error){if(error.code==='ENOENT')return pathname;throw error;}
}))).filter(Boolean));
// Exercise the pending-image path even when every portrait is already synced.
const forcedMissingPortrait=`/assets/cards/${encodeURIComponent(card.id)}.webp`;
pendingPortraits.add(forcedMissingPortrait);
const profile={ownedCardIds:cards.map(c=>c.id),ownedCardSettings:Object.fromEntries(cards.map(c=>[c.id,{level:60,potential:0}]))};
const boardKey='holodori-decksim:boards:v1',deckKey='holodori-decksim:v2',oldKey='holodori-decksim:board-ui-preview:v1';
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(check,label,timeout=20000){const end=Date.now()+timeout;while(Date.now()<end){if(await check())return;await sleep(80);}throw new Error(label);}
function executable(){
  if(process.env.CHROME_BIN)return process.env.CHROME_BIN;
  for(const name of ['google-chrome','google-chrome-stable','chromium','chromium-browser']){
    const found=spawnSync('which',[name],{encoding:'utf8'});if(found.status===0)return found.stdout.trim();
  }
  throw new Error('Set CHROME_BIN to a Chrome/Chromium executable');
}
const server=spawn(python,['-m','http.server',String(port),'--bind','127.0.0.1'],{cwd:root,stdio:'ignore',windowsHide:true});
let chrome,socket;
try{
  await until(async()=>{try{return(await fetch(origin)).ok;}catch{return false;}},'HTTP server unavailable',10000);
  chrome=await launchSmokeBrowser(executable());
  const debug=new URL(chrome.debuggerUrl);
  const target=await(await fetch(`http://${debug.hostname}:${debug.port}/json/new?about:blank`,{method:'PUT'})).json();
  socket=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
  let sequence=0,forcedPortraitRequests=0,holdManifest=false,failManifest=false,holdScoring=false;
  const pending=new Map(),errors=[],requests=[],failed=[],heldManifests=[],heldScores=[];
  const transportErrors=[];
  socket.addEventListener('message',event=>{
    const message=JSON.parse(event.data);
    if(message.method==='Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
    if(message.method==='Network.loadingFailed' && holdManifest) {
      const {type,errorText,blockedReason,canceled}=message.params;
      transportErrors.push({type,errorText,blockedReason,canceled});
    }
    if(message.method==='Network.requestWillBeSent')requests.push(message.params.request.url);
    if(message.method==='Fetch.requestPaused'){
      if(new URL(message.params.request.url).pathname==='/js/score.js'){
        if(holdScoring)heldScores.push(message.params);
        else command('Fetch.continueRequest',{requestId:message.params.requestId}).catch(error=>errors.push(error.message));
        return;
      }
      if(new URL(message.params.request.url).pathname==='/data/generated/manifest.json'){
        if(holdManifest) heldManifests.push(message.params.requestId);
        else command(failManifest?'Fetch.fulfillRequest':'Fetch.continueRequest',{
          requestId:message.params.requestId,...(failManifest?{responseCode:503,body:''}:{})
        }).catch(error=>errors.push(error.message));
        return;
      }
      forcedPortraitRequests++;
      command('Fetch.fulfillRequest',{requestId:message.params.requestId,responseCode:404,body:''})
        .catch(error=>errors.push(error.message));
    }
    if(message.method==='Network.responseReceived') {
      const response=message.params.response, url=new URL(response.url);
      // data.js intentionally accepts a missing optional music-search index.
      // Missing known portraits must fall back; existing assets and all 5xx remain fatal.
      const optionalMissing=response.status===404 &&
        (['/favicon.ico','/data/generated/music-search.json'].includes(url.pathname) || pendingPortraits.has(url.pathname));
      const intentionalFailure=failManifest && response.status===503 && url.pathname==='/data/generated/manifest.json';
      if(url.origin===origin && response.status>=400 && !optionalMissing && !intentionalFailure) failed.push(response.url);
    }
    if(message.method==='Page.javascriptDialogOpening') command('Page.handleJavaScriptDialog',{accept:true}).catch(()=>{});
    if(!message.id)return;const promise=pending.get(message.id);if(!promise)return;
    clearTimeout(promise.timer);pending.delete(message.id);message.error?promise.reject(new Error(message.error.message)):promise.resolve(message.result);
  });
  function command(method,params={}){const id=++sequence;return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{pending.delete(id);reject(new Error(`CDP timeout: ${method}`));},25000);
    pending.set(id,{resolve,reject,timer});socket.send(JSON.stringify({id,method,params}));
  });}
  async function evaluate(expression){const result=await command('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(result.exceptionDetails)throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);return result.result?.value;}
  const click=selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const boardState=()=>evaluate(`JSON.parse(localStorage.getItem(${JSON.stringify(boardKey)}))`);
  const loaded=()=>until(()=>evaluate(`Boolean(document.querySelector('#board-tab') && !document.querySelector('.view-tabs')?.hasAttribute('aria-busy') && document.querySelector('#music-select')?.options.length>2)`),'app failed to load').catch(async error=>{console.error({errors,failed,body:await evaluate('document.body?.innerText')});throw error;});
  const navigateBoard=async id=>{await evaluate(`location.hash=${JSON.stringify('board/'+id)}`);await until(()=>evaluate(`document.querySelector('#board-detail')?.dataset.characterId===${JSON.stringify(id)} && !document.querySelector('#board-detail')?.hidden && document.querySelectorAll('#board-canvas [data-board-node]').length>0`),'board detail unavailable');await sleep(100);};
  await command('Page.enable');await command('Runtime.enable');await command('Network.enable');
  await command('Fetch.enable',{patterns:[
    {urlPattern:origin+forcedMissingPortrait+'*',requestStage:'Request'},
    {urlPattern:origin+'/data/generated/manifest.json*',requestStage:'Request'},
    {urlPattern:origin+'/js/score.js*',requestStage:'Request'},
  ]});
  await command('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  // Hold the startup request so the test observes the first screen, not just
  // the completed app. Both reload types and every static language route must
  // expose the same three tabs without inserting or resizing navigation later.
  const tabGeometry=()=>evaluate(`Array.from(document.querySelectorAll('[data-view-tab]'),tab=>{
    const r=tab.getBoundingClientRect();return {id:tab.id,x:r.x,width:r.width,height:r.height};
  })`);
  for(const [pathname,label,width,reload] of [
    ['/','멤버별 보드',1440,null],['/ko/','멤버별 보드',390,null],
    ['/en/','Member Boards',320,null],['/ja/','ホロメンボード',390,null],
    ['/ko/','멤버별 보드',1440,null],['/ko/','멤버별 보드',1440,false],
    ['/ko/','멤버별 보드',1440,true],
  ]){
    await command('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:width<600});
    holdManifest=true;
    transportErrors.length=0;
    const start=requests.length;
    try {
      if(reload===null) {
        const {errorText}=await command('Page.navigate',{url:origin+pathname});
        if(errorText) throw new Error(errorText);
      } else await command('Page.reload',{ignoreCache:reload});
      await until(()=>heldManifests.length>0,'startup manifest was not held');
    } catch(error) {
      console.error({pathname,width,reload,transportErrors:transportErrors.slice(-8),
        errors:errors.slice(-5),failed:failed.slice(-5),requests:requests.slice(start).slice(-10)});
      throw error;
    }
    assert.deepEqual(await evaluate(`Array.from(document.querySelectorAll('[data-view-tab]'),t=>t.id)`),['deck-tab','owned-tab','board-tab']);
    assert.equal(await evaluate(`document.querySelector('#board-tab').textContent.trim()`),label);
    assert.equal(await evaluate(`document.querySelectorAll('[data-view-tab]:disabled').length`),3);
    assert.equal(await evaluate(`document.querySelector('#auto-compose').disabled`),true);
    assert.equal(await evaluate(`document.querySelector('#board-view').hidden`),true);
    assert.equal(await evaluate(`getComputedStyle(document.querySelector('.view-tabs')).gridTemplateColumns.split(' ').length`),3);
    assert.equal(await evaluate(`document.documentElement.scrollWidth>document.documentElement.clientWidth+1`),false,'startup overflow');
    const before=await tabGeometry();
    if(pathname==='/' && reload===null){
      await fs.mkdir(artifacts,{recursive:true});
      const screenshot=await command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
      await fs.writeFile(path.join(artifacts,'initial-navigation.png'),Buffer.from(screenshot.data,'base64'));
    }
    const theme=await evaluate(`document.documentElement.dataset.theme`);
    await click('#theme-toggle');
    assert.notEqual(await evaluate(`document.documentElement.dataset.theme`),theme,'theme must work while data is loading');
    await click('#theme-toggle');
    holdManifest=false;
    await command('Fetch.continueRequest',{requestId:heldManifests.shift()});
    await loaded();
    assert.equal(await evaluate(`document.querySelectorAll('[data-view-tab]:disabled').length`),0);
    const after=await tabGeometry();
    for(let i=0;i<3;i++)for(const key of ['x','width','height'])assert.ok(Math.abs(before[i][key]-after[i][key])<1,`tab ${i} ${key} shifted during startup`);
  }
  assert.ok(!requests.some(url=>/\/(?:optimizer-core|recommend|order|card-prepare|skill-support|score|chart-score|board-score)\.js/.test(url)),'calculation modules loaded before calculation or card details');
  assert.ok(!requests.some(url=>/\/(?:boards|memory-bonuses)\b|i18n-boards/.test(url)),'boards loaded eagerly');
  failManifest=true;
  await command('Page.reload',{ignoreCache:true});
  await until(()=>evaluate(`document.querySelector('#app-error')?.hidden===false`),'failed startup did not show an error');
  assert.equal(await evaluate(`document.querySelectorAll('[data-view-tab]').length`),3,'failed data request removed navigation');
  assert.equal(await evaluate(`document.querySelectorAll('[data-view-tab]:disabled').length`),3);
  failManifest=false;
  await command('Page.reload',{ignoreCache:true});await loaded();
  // Opening details should be responsive while its scoring module loads, and
  // closing the dialog must not let the late result reopen it.
  await click('#owned-tab');
  holdScoring=true;
  await click(`[data-card-detail="${card.id}"]`);
  await until(()=>heldScores.length>0,'card detail scoring was not deferred');
  assert.equal(await evaluate(`document.querySelector('#card-detail-modal').getAttribute('aria-hidden')`),'false');
  assert.equal(await evaluate(`document.querySelector('#card-detail-content').getAttribute('aria-busy')`),'true');
  await click('#card-detail-modal button[data-close-card-detail]');
  const held=heldScores.shift();holdScoring=false;
  await command('Fetch.continueRequest',{requestId:held.requestId});
  await evaluate(`import(${JSON.stringify(held.request.url)}).then(()=>true)`);
  assert.equal(await evaluate(`document.querySelector('#card-detail-modal').getAttribute('aria-hidden')`),'true','late card details reopened a closed dialog');
  await click(`[data-card-detail="${cards[1].id}"]`);
  await until(()=>evaluate(`Boolean(document.querySelector('.card-detail-stat'))`),'lazy card detail parameters missing');
  assert.equal(await evaluate(`document.querySelector('.card-detail-identity h3').textContent`),
    await evaluate(`document.querySelector('[data-owned-card-id="${cards[1].id}"] .card-copy-character').textContent`));
  await click('#card-detail-modal button[data-close-card-detail]');
  await click('#deck-tab');
  await evaluate(`localStorage.setItem(${JSON.stringify(deckKey)},${JSON.stringify(JSON.stringify(profile))})`);
  await command('Page.reload',{ignoreCache:true});await loaded();
  await click('#auto-compose');await until(()=>evaluate(`document.querySelectorAll('.recommendation-result-card').length===5 && document.querySelector('#auto-compose').getAttribute('aria-busy')!=='true'`),'unit result unavailable',30000);
  const scoreBefore=await evaluate(`document.querySelector('#recommendation-results').textContent`);
  await click('#board-tab');await until(()=>evaluate(`document.querySelectorAll('.board-member').length===${Object.keys(boards.resolved).length}`),'roster unavailable');
  if(process.env.BROWSER_SMOKE_ROOT){
    const stylesheet=requests.map(url=>new URL(url)).find(url=>/\/css\/boards\.[0-9a-f]{64}\.css$/.test(url.pathname));
    assert.ok(stylesheet,'public board CSS did not use its content hash');
    assert.equal(stylesheet.search,'','immutable board CSS must not be invalidated by an unrelated deployment revision');
  }
  assert.deepEqual(await evaluate(`Array.from(document.querySelectorAll('.board-member'),e=>e.dataset.boardCharacter).sort()`),Object.keys(boards.resolved).sort());
  assert.equal(await evaluate(`document.querySelectorAll('.board-member:disabled').length`),0);
  await evaluate(`document.querySelector('#board-memory-count').value='31';document.querySelector('#board-memory-count').dispatchEvent(new Event('change'))`);
  assert.match(await evaluate(`document.querySelector('#board-memory-bonus').textContent`),/6\.1%/);
  await navigateBoard('chr-00001');
  assert.equal(await evaluate(`document.querySelectorAll('[data-board-category]').length`),8);
  assert.equal(await evaluate(`document.querySelectorAll('[data-board-category="S"]').length`),0);
  await click('[data-board-category="R"][data-board-action="category-select"]');
  await click('#board-confirm-dialog [data-board-action="dismiss-confirm"]');
  assert.equal((await boardState()).boards['chr-00001'],undefined);
  await click('[data-board-category="R"][data-board-action="category-select"]');
  await click('#board-confirm-dialog [data-board-action="confirm"]');
  // Derive the fixture from the raw layout, not the UI's selection logic.
  const soraId = 'chr-00001';
  const redIds = boards.layouts[boards.characters[soraId].layoutId]
    .map(node => node.id).filter(id => id.startsWith('R-') && Object.hasOwn(boards.resolved[soraId], id)).sort();
  assert.ok(redIds.length > 0, 'Master board fixture has no red nodes');
  // This layout needs the S-002 connector cell to keep every red route connected.
  assert.deepEqual((await boardState()).boards[soraId].unlockedNodes.slice().sort(), [...redIds, 'S-002'].sort());
  assert.equal(await evaluate(`document.querySelector('[data-board-category="R"][data-board-action="category-select"]').disabled`),true);
  await click('[data-board-category="R"][data-board-action="category-remove"]');
  await click('#board-confirm-dialog [data-board-action="confirm"]');
  assert.deepEqual((await boardState()).boards['chr-00001'].unlockedNodes,[]);
  await click('#board-canvas [data-board-node="B-001"]');
  assert.equal(await evaluate(`document.querySelector('#board-confirm-dialog').open`),false);
  assert.equal(await evaluate(`document.querySelector('#board-node-detail')`),null);
  assert.doesNotMatch(await evaluate(`document.querySelector('[data-board-node="B-001"]').getAttribute('aria-label')`),/\[value|\[character\]/);
  assert.ok((await boardState()).boards['chr-00001'].unlockedNodes.includes('B-001'));
  await click('#board-canvas [data-board-node="R-055"]');
  assert.equal(await evaluate(`document.querySelector('#board-confirm-dialog').open`),true);
  await click('#board-confirm-dialog [data-board-action="dismiss-confirm"]');
  assert.equal((await boardState()).boards['chr-00001'].unlockedNodes.includes('R-055'),false);
  await click('#board-canvas [data-board-node="R-055"]'); await click('#board-confirm-dialog [data-board-action="confirm"]');
  assert.equal((await boardState()).boards['chr-00001'].unlockedNodes.includes('R-055'),true);
  await click('#board-canvas [data-board-node="R-008"]'); await click('#board-confirm-dialog [data-board-action="confirm"]');
  assert.equal((await boardState()).boards['chr-00001'].unlockedNodes.includes('R-055'),false);
  assert.equal((await boardState()).boards['chr-00001'].unlockedNodes.includes('B-001'),true);
  await click('#board-canvas [data-board-node="S-001"]');
  assert.equal(await evaluate(`document.querySelectorAll('[data-board-card]').length`),cards.length);
  await evaluate(`document.querySelector('[data-board-card="${card.id}"]').scrollIntoView()`);
  await until(()=>evaluate(`(()=>{const image=document.querySelector('[data-board-card="${card.id}"] img.is-fallback');return image?.src.includes('/assets/ui/card-placeholder.svg') && image.complete && image.naturalWidth>0;})()`),'pending portrait did not render the fallback');
  await click(`[data-board-card="${card.id}"]`);
  assert.equal((await boardState()).boards['chr-00001'].connectors['S-001'],card.id);
  await click('#board-canvas [data-board-node="S-001"]');
  assert.ok(await evaluate(`document.querySelectorAll('.board-range-preview .is-covered').length>0`));
  assert.equal(await evaluate(`document.querySelectorAll('.board-slot-status').length`),4);
  await click('[data-board-action="close"]');
  await fs.mkdir(artifacts,{recursive:true});
  async function screenshot(name){const result=await command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await fs.writeFile(path.join(artifacts,name+'.png'),Buffer.from(result.data,'base64'));}
  await screenshot('master-board-desktop');
  await navigateBoard('chr-00002');await click('#board-canvas [data-board-node="S-002"]');await click('#board-confirm-dialog [data-board-action="confirm"]');
  assert.match(await evaluate(`document.querySelector('[data-board-card="${card.id}"] .board-card-state').textContent`),/S-001/);
  await click(`[data-board-card="${card.id}"]`);
  assert.equal(await evaluate(`document.querySelector('#board-confirm-dialog').open`),true);
  await click('#board-confirm-dialog [data-board-action="dismiss-confirm"]');
  assert.equal((await boardState()).boards['chr-00001'].connectors['S-001'],card.id);
  await click(`[data-board-card="${card.id}"]`);await screenshot('master-connect-picker');await click('[data-board-action="confirm"]');
  const moved=await boardState();assert.equal(moved.boards['chr-00001'].connectors['S-001'],undefined);assert.equal(moved.boards['chr-00002'].connectors['S-002'],card.id);
  assert.equal(await evaluate(`document.querySelectorAll('.recommendation-result-card').length`),0,'board edits must invalidate old results');
  await click('#deck-tab');await click('#auto-compose');
  await until(()=>evaluate(`document.querySelectorAll('.recommendation-result-card').length===5 && document.querySelector('#auto-compose').getAttribute('aria-busy')!=='true'`),'board result unavailable',30000);
  const scoreWithBoard=await evaluate(`document.querySelector('#recommendation-results').textContent`);
  assert.notEqual(scoreWithBoard,scoreBefore,'board and memory must affect scores');
  // Recalculate on a fresh page without opening the board editor.
  await command('Page.reload',{ignoreCache:true});await loaded();await click('#auto-compose');
  await until(()=>evaluate(`document.querySelectorAll('.recommendation-result-card').length===5 && document.querySelector('#auto-compose').getAttribute('aria-busy')!=='true'`),'saved board result unavailable',30000);
  assert.equal(await evaluate(`document.querySelector('#recommendation-results').textContent`),scoreWithBoard,'saved board result changed after reload');
  const savedBoard=await boardState();
  async function replaceFromAnotherTab(next){
    await evaluate(`localStorage.setItem(${JSON.stringify(boardKey)},${JSON.stringify(JSON.stringify(next))});window.dispatchEvent(new StorageEvent('storage',{key:${JSON.stringify(boardKey)},storageArea:localStorage}))`);
  }
  const unknownCount=(await read('memory-bonuses.json')).rows.at(-1).count+1;
  await replaceFromAnotherTab({...savedBoard,memoryCount:unknownCount});
  assert.equal(await evaluate(`document.querySelectorAll('.recommendation-result-card').length`),0,'external board edit must invalidate results');
  await click('#auto-compose');
  await until(()=>evaluate(`document.body.textContent.includes('보드 설정을 계산에 적용하지 못했습니다')`),'unknown memory must block calculation');
  assert.equal((await boardState()).memoryCount,unknownCount,'failed calculation must preserve inputs');
  assert.equal(await evaluate(`document.querySelectorAll('.recommendation-result-card').length`),0);
  await replaceFromAnotherTab(savedBoard);
  await navigateBoard('chr-00002');
  await command('Page.reload',{ignoreCache:true});await loaded();await until(()=>evaluate(`document.querySelectorAll('#board-canvas [data-board-node]').length>0`),'board did not restore');
  assert.equal((await boardState()).boards['chr-00002'].connectors['S-002'],card.id);
  await click('#owned-tab');
  await evaluate(`const input=document.querySelector('[data-owned-potential="${card.id}"]');input.value='5';input.dispatchEvent(new Event('change',{bubbles:true}));`);
  await navigateBoard('chr-00002');await click('#board-canvas [data-board-node="S-002"]');
  assert.match(await evaluate(`document.querySelector('[data-board-card=\"${card.id}\"] .board-connect-effect').textContent`),/Lv\.2/);
  await click('[data-board-action="close"]');
  await command('Emulation.setDeviceMetricsOverride',{width:390,height:900,deviceScaleFactor:1,mobile:true});
  await click('#theme-toggle');await click('[data-board-action="fit"]');
  assert.equal(await evaluate(`document.documentElement.scrollWidth>document.documentElement.clientWidth+1`),false,'mobile page overflow');
  await screenshot('master-board-mobile-dark');
  for(const locale of ['en','ja']){
    await command('Page.navigate',{url:origin+'/'+locale+'/#board/chr-04016'});await loaded();
    await until(()=>evaluate(`document.querySelectorAll('#board-canvas [data-board-node]').length>0`),'localized board missing');
    await click('#board-canvas [data-board-node="Y-001"]');
    const description=await evaluate(`document.querySelector('[data-board-node="Y-001"]').getAttribute('aria-label')`);
    if(await evaluate(`document.querySelector('#board-confirm-dialog').open`)) await click('#board-confirm-dialog [data-board-action="dismiss-confirm"]');
    assert.doesNotMatch(description,/\[value|\[character\]/);
    assert.equal(await evaluate(`document.documentElement.scrollWidth>document.documentElement.clientWidth+1`),false,locale+' mobile overflow');
  }
  // Explicit preview conversion uses native confirmation; old bytes remain intact.
  const preview=JSON.stringify({format:'holodori-board-ui-preview',version:1,layoutId:'tree-model-001-ui-reference-v1',memoryCount:10,boards:{'chr-00001':{unlockedNodes:['B-001'],connectors:{}}}});
  await evaluate(`localStorage.setItem(${JSON.stringify(oldKey)},${JSON.stringify(preview)})`);
  await click('[data-board-action="back"]');await click('[data-board-action="migrate"]');
  assert.equal((await boardState()).memoryCount,10);
  assert.equal(await evaluate(`localStorage.getItem(${JSON.stringify(oldKey)})`),preview);
  assert.equal((await evaluate(`JSON.parse(localStorage.getItem(${JSON.stringify(deckKey)}))`)).ownedCardIds.length,cards.length);
  assert.ok(forcedPortraitRequests>0,'pending portrait scenario was not exercised');
  assert.deepEqual(errors,[],'uncaught browser errors');assert.deepEqual(failed,[],'failed local asset requests');
  console.log('board browser: stable initial navigation, delayed/failed startup, normal/hard reload, lazy calculation modules; real assets/storage, missing portrait fallback, boards, memory, Connect, persistence, KO/EN/JA, mobile dark and score recalculation OK');
} finally {
  try{socket?.close();}catch{}
  try{await chrome?.close();}finally{server.kill('SIGTERM');}
}
