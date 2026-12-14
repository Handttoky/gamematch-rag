'use strict';

const $=(selector,root=document)=>root.querySelector(selector);
const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
const state={mode:'sample',themes:new Set(),cards:[],index:0,bootstrap:null,
  library:[],saved:[],active:null,view:'discover',request:0,toastTimer:null,busy:false,ready:false,loadingTimer:null};
if(!['sample','ai','live'].includes(state.mode))state.mode='sample';
const symbols={cozy:'❀',adventure:'⌁',challenge:'ϟ',story:'♧',puzzle:'◈',together:'∞',space:'✧',survival:'△'};
const escapeHTML=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeURL=value=>{try{const u=new URL(value);return u.protocol==='https:'?u.href:'#'}catch{return '#'}};
function toast(text){const el=$('#toast');el.textContent=text;el.hidden=false;clearTimeout(state.toastTimer);state.toastTimer=setTimeout(()=>el.hidden=true,3800)}
async function api(path,options={}){
  let response;const controller=new AbortController();
  const timeout=(!options.method||options.method==='GET')?setTimeout(()=>controller.abort(),15000):null;
  try{response=await fetch(path,{credentials:'same-origin',signal:controller.signal,...options,headers:{'Content-Type':'application/json',...options.headers}})}
  catch{throw new Error('서버에 연결하지 못했어요. 실행 중인 터미널을 확인해 주세요.')}
  finally{if(timeout)clearTimeout(timeout)}
  let data;try{data=await response.json()}catch{throw new Error('서버 응답을 읽지 못했어요. 잠시 후 다시 시도해 주세요.')}
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:data.error||'요청을 처리하지 못했어요. 입력을 확인해 주세요.');
  return data;
}
const post=(path,body)=>api(path,{method:'POST',body:JSON.stringify(body)});
function refreshControls(){
  const allowed=state.mode==='sample'||(state.bootstrap?.ai_configured&&(state.mode!=='live'||state.bootstrap.live_ready));
  $('#match-button').disabled=state.busy||!state.ready||!allowed;
  $$('[data-featured]').forEach(b=>b.disabled=state.busy||!state.ready);
  $('#apply-mode').disabled=state.busy||!state.ready;
}
function busy(value){
  state.busy=value;refreshControls();$('#loading').hidden=!value;document.body.setAttribute('aria-busy',value?'true':'false');
  clearInterval(state.loadingTimer);
  if(value){let seconds=0;$('#loading-elapsed').textContent='처리 중 · 다른 메뉴도 둘러볼 수 있어요.';state.loadingTimer=setInterval(()=>{$('#loading-elapsed').textContent=`${++seconds}초 경과 · 처리 중에는 다시 요청하지 않아도 돼요.`},1000)}
}
function view(name){state.view=name;for(const id of ['discover','matches','library','saved'])$('#'+id+'-view').hidden=id!==name;
  $$('.nav-link').forEach(b=>b.classList.toggle('active',b.dataset.nav===(name==='matches'?'discover':name)));
  window.scrollTo({top:0,behavior:'smooth'});
}
function closeDialog(id){const dialog=$('#'+id);if(dialog.open)dialog.close();if(id==='game-dialog')state.active=null}
const themeSubtitles={cozy:'COZY & CHILL',adventure:'OPEN WORLD',challenge:'ONE MORE TRY',story:'STORY DRIVEN',puzzle:'BRAIN PLAY',together:'BETTER TOGETHER',space:'BEYOND EARTH',survival:'CRAFT & SURVIVE'};
function renderThemes(){
  $('#theme-list').innerHTML=state.bootstrap.themes.map(t=>`<button class="theme-button" type="button" data-theme="${escapeHTML(t.id)}" aria-pressed="${state.themes.has(t.id)}"><span class="theme-symbol" aria-hidden="true">${symbols[t.id]}</span><span class="theme-name"><strong>${escapeHTML(t.name)}</strong><small>${themeSubtitles[t.id]}</small></span><span class="check" aria-hidden="true">✓</span></button>`).join('');
  $$('#theme-list [data-theme]').forEach(button=>button.addEventListener('click',()=>{
    const id=button.dataset.theme;if(state.themes.has(id))state.themes.delete(id);else if(state.themes.size<3)state.themes.add(id);else return toast('분위기는 최대 3개까지 골라주세요.');
    renderThemes();
  }));$('#theme-count').textContent=`${state.themes.size} / 3`;
}
function applyMode(){
  $('#mode-text').textContent=state.mode==='sample'?'체험 · AI 미사용':state.mode==='ai'?'샘플 20개 + AI':'IGDB + AI';
  $('#sample-note').textContent=state.mode!=='live'?`공식 소개 기반 실제 게임 ${state.bootstrap.sample_count}개 · 분위기는 에디터 분류 · 체험 검색은 규칙 기반이에요.`:`IGDB 게임 ${state.bootstrap.live_count}개 · 연결된 자체 문서 ${state.bootstrap.live_linked_count}개 · 수집된 범위에서 AI로 검색해요.`;
  if(state.mode==='ai')$('#sample-note').textContent='실제 AI 호출 · 공식 소개 기반 20개 샘플 → 임베딩 검색 → AI 추천. 첫 검색은 색인 때문에 시간이 걸려요.';
  $('#engine-label').textContent=state.mode==='sample'?'체험 모드 · AI를 호출하지 않아요':state.mode==='ai'?'AI 모드 · 샘플 게임 20개에서 검색해요':'AI 모드 · 직접 수집한 IGDB 데이터에서 검색해요';
  if(state.mode==='live'&&!state.bootstrap.live_ready){
    $('#engine-label').textContent='게임 목록은 볼 수 있어요 · AI 검색은 설정 후 사용';
    $('#sample-note').textContent=state.bootstrap.data_issue||state.bootstrap.ai_issues.join(' / ')||'IGDB 게임 데이터 수집이 필요해요.';
  }
  refreshControls();
}
async function discover(event){
  if(event)event.preventDefault();if(state.busy||!state.ready)return;const seq=++state.request;busy(true);$('#match-error').textContent='';
  try{
    const data=await post('/api/matches',{mode:state.mode,themes:[...state.themes],platform:$('#platform').value,play_style:$('#play-style').value,query:$('#query').value.trim()});
    if(seq!==state.request)return;
    state.cards=data.cards;state.index=0;$('#result-engine').textContent=data.engine==='curated-rules'?'체험 결과 · AI 호출 없음':(data.cards.length?'실제 AI 추천 · 임베딩 검색 + 생성':'AI 검색 결과 · 추천 0개');$('#match-description').textContent=data.cards.length?'제목보다 먼저, 당신을 기다리는 경험을 만나보세요.':data.message;
    if(data.cached)$('#result-engine').textContent+=' · 저장된 결과 재사용';renderCard();view('matches');
  }catch(error){$('#match-error').textContent=error.message;toast(error.message)}finally{if(seq===state.request)busy(false)}
}
function renderCard(){
  const total=state.cards.length;$('#card-progress').textContent=total?`${String(state.index+1).padStart(2,'0')} / ${String(total).padStart(2,'0')}`:'';
  if(!total){$('#match-stage').innerHTML='<div class="empty-state"><span class="empty-symbol">⌁</span><h2>이번에는 조금 다른 취향으로.</h2><p>현재 수집된 자료에서 추천 조건을 뒷받침할 근거를 확보하지 못했어요. 조건을 바꾸거나 게임 목록에서 직접 살펴보세요.</p><div class="blind-actions"><button class="button button-primary" id="retry-taste">취향 바꿔보기 ↗</button><button class="button button-outline" id="browse-games">게임 목록 보기 →</button></div></div>';$('#retry-taste').addEventListener('click',()=>{view('discover');$('#taste').scrollIntoView()});$('#browse-games').addEventListener('click',()=>navigate('library'));return}
  const card=state.cards[state.index];
  $('#match-stage').innerHTML=`<article class="blind-card"><div class="blind-visual"><div class="mystery-grid" aria-hidden="true"><div class="mystery-orbit"></div><span class="mystery-question">?</span><span class="mystery-caption">YOUR NEXT GAME<br><b>정체는 아직, 비밀.</b></span></div><div class="seal">BLIND MATCH<b>${String(state.index+1).padStart(2,'0')}</b></div><span class="visual-label">GAMEMATCH / IDENTITY LOCKED</span></div><div class="blind-copy"><p class="eyebrow">${escapeHTML(card.eyebrow)}</p><h2>${escapeHTML(card.headline)}</h2><p class="intro">${escapeHTML(card.intro)}</p><div class="tags">${card.tags.map(t=>`<span class="tag">${escapeHTML(t)}</span>`).join('')}</div><div class="facts">${card.facts.map(f=>`<div class="fact"><small>${escapeHTML(f.label)}</small><span>${escapeHTML(f.value)}</span></div>`).join('')}</div><div class="blind-actions"><button class="button button-outline" id="next-card">${state.index===total-1?'처음 카드로':'다른 소개 보기'} →</button><button class="button button-primary" id="reveal-card">이 게임, 궁금해요 <span>✧</span></button></div></div></article>`;
  if(total===1)$('#next-card').textContent='취향 바꿔보기';
  $('#next-card').addEventListener('click',()=>{if(total===1){view('discover');$('#taste').scrollIntoView();return}state.index=(state.index+1)%total;renderCard()});
  $('#reveal-card').addEventListener('click',()=>reveal(card.ticket));
}
function sourceMarkup(sources){return !sources?.length?'<p class="chat-note">인용된 근거가 없어요.</p>':`<div class="source-list">${sources.map(s=>`<details><summary>[근거 ${escapeHTML(s.number)}] ${escapeHTML(s.title)} · ${escapeHTML(s.source_type)}</summary><div class="source-text">${escapeHTML(s.text)}</div>${safeURL(s.url)!=='#'?`<a href="${escapeHTML(safeURL(s.url))}" target="_blank" rel="noopener noreferrer">원문에서 확인 ↗</a>`:''}</details>`).join('')}</div>`}
function bindImages(root){$$('img[data-fallback]',root).forEach(img=>img.addEventListener('error',()=>{if(img.dataset.failed)return;img.dataset.failed='1';img.src=img.dataset.fallback;img.alt='원격 커버를 불러오지 못해 분위기 일러스트로 표시합니다.'},{once:true}))}
async function reveal(ticket){
  const button=$('#reveal-card');if(button)button.disabled=true;
  try{const game=await post('/api/reveal',{ticket});openGame(game,ticket)}catch(error){toast(error.message)}finally{if(button)button.disabled=false}
}
function coverFor(game){return safeURL(game.cover_url)}
function openGame(game,ticket,notice=''){
  state.active={game,ticket};const root=$('#game-dialog-content');
  root.innerHTML=`<p class="detail-source-note" role="status">${escapeHTML(notice || (game.mode==='live'?'수집한 IGDB 게임 정보 · 추가 질문 시 AI 사용':game.mode==='ai'?'샘플 게임 정보 · 추가 질문 시 AI 사용':'샘플 게임 정보 · AI 미사용'))}</p><div class="reveal-banner"><img src="${escapeHTML(coverFor(game)==='#'?'/assets/'+game.art+'.svg':coverFor(game))}" data-fallback="/assets/${escapeHTML(game.art)}.svg" alt="${escapeHTML(game.name)} 커버"><div class="reveal-label">IT'S A MATCH. 만나서 반가워요.</div></div><div class="reveal-content"><div class="reveal-title-row"><div><div class="tags">${game.tags.map(t=>`<span class="tag">${escapeHTML(t)}</span>`).join('')}</div><h2>${escapeHTML(game.korean_name)}</h2><p class="english-name">${escapeHTML(game.name)}</p></div><button class="button ${game.saved?'button-outline':'button-primary'}" id="save-game">${game.saved?'✓ 찜한 게임':'♡ 다음에 해볼래요'}</button></div><p class="reveal-summary">${escapeHTML(game.summary)}</p><div class="facts"><div class="fact"><small>플랫폼 [근거 1]</small><span>${escapeHTML(game.platforms.join(', ')||'미확인')}</span></div><div class="fact"><small>플레이 방식 [근거 1]</small><span>${escapeHTML(game.modes.join(', ')||'미확인')}</span></div><div class="fact"><small>개발사 [근거 1]</small><span>${escapeHTML(game.developers.join(', ')||'미확인')}</span></div></div><div class="reveal-detail-grid"><section><h3>당신에게 소개한 이유</h3><ul class="reasons-list">${(game.reasons.length?game.reasons:['게임의 소개와 출처를 살펴보세요.']).map(r=>`<li>${escapeHTML(r)}</li>`).join('')}</ul>${sourceMarkup(game.sources)}<a class="text-button" href="${escapeHTML(safeURL(game.url))}" target="_blank" rel="noopener noreferrer">게임 원문 페이지 ↗</a></section><section class="chat-panel"><h3>조금 더 알고 싶다면.</h3><p class="chat-note">${game.mode==='sample'?'체험 모드 · 저장된 공식 소개 요약에서 발췌해 답해요.':game.mode==='ai'?'실제 AI · 저장된 공식 소개 요약에서 근거를 검색해 답해요.':'AI 모드 · 외부 문서를 수집하고 근거를 검색해 답해요.'}</p><div id="chat-messages" class="chat-messages" aria-live="polite"></div>${game.mode==='live'?'<label class="refresh-label"><input type="checkbox" id="refresh-sources"> 외부 문서 새로 찾기 <span>추가 AI 호출</span></label>':''}<div class="chat-suggestions"><button class="suggestion" data-question="어떤 게임이야?">어떤 게임이야?</button><button class="suggestion" data-question="협동으로 할 수 있어?">함께 할 수 있어?</button><button class="suggestion" data-question="어느 플랫폼에서 해?">플랫폼이 궁금해</button></div><form class="chat-form" id="chat-form"><input id="chat-question" maxlength="1000" autocomplete="off" placeholder="이 게임에 대해 물어보세요" aria-label="게임에 대한 질문" required><button class="button button-primary" type="submit" aria-label="질문 보내기">↑</button></form><p id="chat-error" class="chat-error" role="alert"></p></section></div></div>`;
  bindImages(root);$('#save-game').addEventListener('click',toggleSave);$('#chat-form').addEventListener('submit',ask);
  $$('.suggestion',root).forEach(b=>b.addEventListener('click',()=>{$('#chat-question').value=b.dataset.question;ask()}));
  if(game.mode==='live')$('.chat-note',root).textContent='AI 질문은 크레딧 사용 · 기본은 저장된 문서 검색 · 새로 찾기는 선택';
  if(game.mode!=='sample'&&!state.bootstrap.ai_configured){
    $$('#chat-form input,#chat-form button,.suggestion,#refresh-sources',root).forEach(el=>el.disabled=true);
    $('.chat-note',root).textContent='게임 정보는 볼 수 있어요. 질문은 .env 설정과 AI 패키지 설치 후 사용할 수 있어요.';
  }
  renderMessages(game.history||[]);if(!$('#game-dialog').open)$('#game-dialog').showModal();root.parentElement.scrollTop=0;
}
function renderMessages(messages){const root=$('#chat-messages');if(!root)return;root.innerHTML=messages.map(m=>`<div class="bubble ${m.role==='user'?'user':'assistant'}">${escapeHTML(m.content)}${m.role==='assistant'?sourceMarkup(m.sources):''}</div>`).join('');root.scrollTop=root.scrollHeight}
async function ask(event){
  if(event)event.preventDefault();const active=state.active;if(!active)return;
  const question=$('#chat-question').value.trim();if(!question)return;
  const form=$('#chat-form');if(form.dataset.busy)return;form.dataset.busy='1';form.querySelector('button').disabled=true;
  $('#chat-error').textContent='';const history=active.game.history||(active.game.history=[]);
  const refresh=Boolean($('#refresh-sources')?.checked);
  renderMessages([...history,{role:'user',content:question},{role:'assistant',content:active.game.mode==='sample'?'소개 자료를 확인하고 있어요…':refresh?'외부 문서 수집 → 근거 검색 → 답변 생성 중이에요…':'저장된 자료 검색 → AI 답변 생성 중이에요…',sources:[]}]);
  $('#chat-question').value='';$$('.suggestion',form.parentElement).forEach(b=>b.disabled=true);
  try{const result=await post('/api/chat',{ticket:active.ticket,question,refresh_sources:refresh});history.push({role:'user',content:question},{role:'assistant',content:result.answer,sources:result.sources});if(state.active===active){renderMessages(history);if(result.source_warning)$('#chat-error').textContent=result.source_warning}}
  catch(error){if(state.active===active){renderMessages(history);$('#chat-error').textContent=error.message;$('#chat-question').value=question}}
  finally{form.dataset.busy='';form.querySelector('button').disabled=false;$$('.suggestion',form.parentElement).forEach(b=>b.disabled=false)}
}
async function toggleSave(){const active=state.active;if(!active)return;const button=$('#save-game');button.disabled=true;
  try{const result=active.game.saved?await api(`/api/saved/${active.game.mode}/${encodeURIComponent(active.game.id)}`,{method:'DELETE'}):await post('/api/saved',{ticket:active.ticket});active.game.saved=result.saved;$('#saved-count').textContent=result.count;button.textContent=result.saved?'✓ 찜한 게임':'♡ 다음에 해볼래요';button.classList.toggle('button-primary',!result.saved);button.classList.toggle('button-outline',result.saved);toast(result.saved?'다음에 만날 게임에 저장했어요.':'찜한 게임에서 삭제했어요.');if(state.view==='saved')await loadSaved()}
  catch(error){toast(error.message)}finally{button.disabled=false}
}
function tileMarkup(game){const url=coverFor(game);return `<button class="game-tile" data-game="${escapeHTML(game.id)}" data-mode="${escapeHTML(game.mode)}"><div class="tile-cover"><img src="${escapeHTML(url==='#'?'/assets/'+game.art+'.svg':url)}" alt="${escapeHTML(game.name)} 커버" loading="lazy" data-fallback="/assets/${escapeHTML(game.art)}.svg"></div><div class="tile-body"><h3>${escapeHTML(game.korean_name)}</h3><p>${escapeHTML(game.name)}</p><div class="tags">${game.tags.slice(0,2).map(t=>`<span class="tag">${escapeHTML(t)}</span>`).join('')}</div></div></button>`}
function bindTiles(root){bindImages(root);$$('[data-game]',root).forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;try{const result=await post(`/api/open/${b.dataset.mode}/${encodeURIComponent(b.dataset.game)}`,{});openGame(result.game,result.ticket)}catch(error){toast(error.message)}finally{b.disabled=false}}))}
function renderLibrary(){const query=$('#library-search').value.trim().toLowerCase();const games=state.library.filter(g=>[g.name,g.korean_name,...g.genres,...g.tags].join(' ').toLowerCase().includes(query));const root=$('#library-grid');root.innerHTML=games.length?games.map(tileMarkup).join(''):'<div class="empty-state"><span class="empty-symbol">⌕</span><h2>아직 찾지 못했어요.</h2><p>다른 제목이나 장르로 검색해 보세요.</p></div>';bindTiles(root)}
async function loadLibrary(){const mode=state.mode;const data=await api('/api/games?mode='+mode);if(mode!==state.mode)return;state.library=data.games;$('#library-note').textContent=state.mode!=='live'?`공식 소개 기반 실제 게임 ${data.games.length}개 · 제목을 공개한 목록이에요.`:`수집된 IGDB 게임 ${data.games.length}개 · 데이터에 따라 확인 가능한 정보가 달라요.`;renderLibrary()}
async function loadSaved(){const data=await api('/api/saved');state.saved=data.games;$('#saved-count').textContent=data.games.length;const root=$('#saved-grid');root.innerHTML=data.games.length?data.games.map(tileMarkup).join(''):'<div class="empty-state"><span class="empty-symbol">♡</span><h2>다음 모험을 담아둘 자리.</h2><p>게임을 공개한 뒤 「다음에 해볼래요」를 눌러보세요. 마음에 든 게임을 여기에 모아둘게요.</p><button class="button button-primary" id="empty-discover">내 게임 만나러 가기 ↗</button></div>';bindTiles(root);$('#empty-discover')?.addEventListener('click',()=>view('discover'))}
async function navigate(name){view(name);try{if(name==='library')await loadLibrary();if(name==='saved')await loadSaved()}catch(error){toast(error.message)}}
async function start(){
  state.ready=false;refreshControls();$('#startup-retry').hidden=true;
  try{state.bootstrap=await api('/api/bootstrap');
    if(state.bootstrap.build!==$('meta[name="gamematch-build"]').content)throw new Error('서버와 화면의 버전이 달라요. GameMatch를 종료하고 압축 전체를 새 폴더에 풀어 다시 실행해 주세요.');
    $('#saved-count').textContent=state.bootstrap.saved_count;$('#sample-count').textContent=`실제 게임 ${state.bootstrap.sample_count}개의 공식 소개 기반 체험`;
    $('#ai-status').textContent=state.bootstrap.ai_configured?'설정 준비됨 · 검색과 질문은 크레딧 사용':state.bootstrap.ai_issues.join(' / ');
    $('#live-status').textContent=state.bootstrap.live_ready?`준비됨 · ${state.bootstrap.live_count}개 게임 · 자체 문서 ${state.bootstrap.live_linked_count}개`:`설정 필요 · 게임 ${state.bootstrap.live_count}개 · 모델과 키는 로컬 .env에 설정`;
    $('input[name=mode][value=ai]').disabled=!state.bootstrap.ai_configured;
    $('#live-status').textContent=state.bootstrap.data_issue||`${state.bootstrap.live_count}개 게임 · 연결된 게임 ${state.bootstrap.live_linked_count}개 · ${state.bootstrap.live_ready?'AI 사용 준비됨':'목록 보기 가능 · AI 설정 필요'}`;
    renderThemes();state.ready=true;applyMode();busy(false);$('#runtime-info').textContent=`${state.bootstrap.build} · 체험 모드로 시작 · AI 설정: ${state.bootstrap.ai_configured?'준비됨':'필요'}`;
    if(state.bootstrap.data_issue)$('#runtime-info').textContent+=' · 수집 데이터 오류는 모드 선택에서 확인하세요.';
    clearTimeout(state.toastTimer);$('#toast').hidden=true;
  }catch(error){toast(error.message);$('#runtime-info').textContent=error.message;$('#sample-note').textContent=error.message;$('#theme-list').textContent='취향 목록을 불러오지 못했어요. 실행 터미널의 새 주소로 접속하거나 연결을 다시 확인해 주세요.';$('#startup-retry').hidden=false;refreshControls()}
}
$('#startup-retry').addEventListener('click',start);
$('#taste-form').addEventListener('submit',discover);
$$('[data-nav]').forEach(b=>b.addEventListener('click',event=>{event.preventDefault();navigate(b.dataset.nav)}));
async function openFeatured(button){
  if(!state.ready||state.busy||button.disabled)return;
  button.disabled=true;
  const mode=state.mode;
  try{
    let chosenMode=mode,gid=button.dataset.featured,notice='';
    if(mode==='live'){
      const data=await api('/api/games?mode=live');
      const normalize=value=>String(value||'').toLowerCase().replace(/[^a-z0-9]/g,'');
      const name=normalize(button.dataset.featuredName);
      const found=data.games.find(g=>normalize(g.name)===name||normalize(g.korean_name)===name);
      if(found)gid=found.id;
      else{chosenMode='sample';notice='현재 IGDB 목록에 없는 게임이라 샘플 기본 소개를 열었어요. 이 화면의 질문은 AI를 사용하지 않아요.';}
    }
    const result=await post(`/api/open/${chosenMode}/${encodeURIComponent(gid)}`,{});
    openGame(result.game,result.ticket,notice);
  }catch(error){toast(error.message)}finally{button.disabled=false}
}
$$('[data-featured]').forEach(button=>button.addEventListener('click',()=>openFeatured(button)));

$('#edit-taste').addEventListener('click',()=>{view('discover');$('#taste').scrollIntoView({behavior:'smooth'})});
$('#library-search').addEventListener('input',renderLibrary);
$('#mode-button').addEventListener('click',()=>{$(`input[name=mode][value=${state.mode}]`).checked=true;$('#settings-dialog').showModal()});
$('#about-button').addEventListener('click',()=>$('#about-dialog').showModal());
$$('[data-close]').forEach(b=>b.addEventListener('click',()=>closeDialog(b.dataset.close)));
$$('dialog').forEach(d=>{d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)closeDialog(d.id)}});d.addEventListener('close',()=>{if(d.id==='game-dialog')state.active=null})});
$('#apply-mode').addEventListener('click',()=>{if(state.busy||!state.ready)return;const mode=$('input[name=mode]:checked').value;if(mode==='ai'&&!state.bootstrap.ai_configured)return toast('먼저 AI 설정을 확인해 주세요.');state.mode=mode;state.cards=[];state.index=0;closeDialog('settings-dialog');applyMode();navigate('discover')});
$('#export-saved').addEventListener('click',async()=>{try{await loadSaved();if(!state.saved.length)return toast('먼저 마음에 드는 게임을 찜해보세요.');const data=state.saved.map(g=>({name:g.name,korean_name:g.korean_name,url:g.url,platforms:g.platforms,mode:g.mode}));const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download='my-gamematch-collection.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}catch(error){toast(error.message)}});
start();

$('#switch-ai').addEventListener('click',()=>{$('#mode-button').click()});
