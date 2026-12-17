"use strict";
// Mobil paket HTTPS sunucusuna bearer token ile bağlanır.
const apiOrigin = document.body?.dataset.api || '';
const credentials = apiOrigin ? 'omit' : 'include';
/* ===== durum & yardımcılar ===== */
const S = { user:null, cats:[], diffs:[], game:null, timer:null, ws:null, room:null, setup:{cat:null,diff:'kolay'} };
function roomCode(raw){
  const code=(raw||'').trim().toUpperCase();
  return /^[A-Z]{4,8}[0-9]{0,2}$/.test(code) ? code : null;
}
S.joinCode=roomCode(new URLSearchParams(location.search).get('oda'));
const $ = (s,el=document)=>el.querySelector(s);
const el = (t,c,h)=>{const e=document.createElement(t); if(c)e.className=c; if(h!=null)e.innerHTML=h; return e;};
const esc = s=> (s==null?'':String(s)).replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const tok = ()=>localStorage.getItem('bilgi_token')||'';

async function api(path, body, method){
  const opt={method:method||(body?'POST':'GET'),credentials,headers:{}};
  const t=tok(); if(t) opt.headers['Authorization']='Bearer '+t;
  if(body){opt.headers['Content-Type']='application/json'; opt.body=JSON.stringify(body);}
  const r=await fetch(apiOrigin+path,opt);
  let d={}; try{d=await r.json();}catch(e){}
  if(r.status===401){ logout(); throw new Error('auth'); }
  d.__status=r.status; return d;
}
function toast(msg,ms=2200){ const t=$('#toast'); t.textContent=msg; t.classList.add('show'); clearTimeout(t._t); t._t=setTimeout(()=>t.classList.remove('show'),ms); }

/* ===== dokunsal geri bildirim ===== */
const hapticPatterns={select:12,success:[18,35,28],error:[35,35,20]};
function hapticsAvailable(){
  return !!(window.Capacitor?.Plugins?.Haptics || typeof navigator.vibrate==='function');
}
function gameHaptic(kind){
  if(localStorage.getItem('bilgi_haptics')==='off' || !hapticPatterns[kind])return;
  const native=window.Capacitor?.Plugins?.Haptics;
  if(native){
    try{
      const result=kind==='select'?native.impact({style:'LIGHT'}):
        native.notification({type:kind==='success'?'SUCCESS':'ERROR'});
      Promise.resolve(result).catch(()=>{});
      return;
    }catch{}
  }
  navigator.vibrate?.(hapticPatterns[kind]);
}

/* ===== giriş ===== */
function showLoginErr(m){ const e=$('#login-err'); e.textContent=m; e.classList.toggle('hidden',!m); }
$('#login-send').onclick=async()=>{
  const email=$('#login-email').value.trim(); if(!email) return showLoginErr('E-posta gir.');
  const b=$('#login-send'); b.disabled=true; b.innerHTML='<span class="loading"></span>';
  try{
    const d=await api('/api/auth/request',{email});
    if(d.ok){ showLoginErr(''); $('#login-step-email').classList.add('hidden'); $('#login-step-code').classList.remove('hidden');
      $('#login-email-echo').textContent=email; $('#login-code').focus();
      if(d.dev_code) toast('DEV kod: '+d.dev_code,6000);
    } else showLoginErr(d.error||'Hata');
  }catch(e){ showLoginErr('Sunucuya ulaşılamadı.'); }
  b.disabled=false; b.textContent='Giriş kodu gönder';
};
$('#login-back').onclick=()=>{ $('#login-step-code').classList.add('hidden'); $('#login-step-email').classList.remove('hidden'); showLoginErr(''); };
$('#login-verify').onclick=verifyCode;
$('#login-code').addEventListener('keyup',e=>{ if(e.key==='Enter'||$('#login-code').value.length>=6) if(e.key==='Enter')verifyCode(); });
$('#login-email').addEventListener('keyup',e=>{ if(e.key==='Enter') $('#login-send').click(); });
async function verifyCode(){
  const email=$('#login-email').value.trim(), code=$('#login-code').value.trim();
  const b=$('#login-verify'); if(b.disabled)return; b.disabled=true; b.innerHTML='<span class="loading"></span>';
  try{
    const d=await api('/api/auth/verify',{email,code});
    if(d.ok){ localStorage.setItem('bilgi_token',d.token); S.user=d.user; S.meUid=d.user.id; await enterApp(); }
    else showLoginErr(d.error||'Hata');
  }catch(e){ showLoginErr('Hata'); }
  b.disabled=false; b.textContent='Giriş yap';
}
async function logout(){
  try{
    const r=await fetch(apiOrigin+'/api/auth/logout',{method:'POST',credentials});
    if(!r.ok) throw new Error();
    localStorage.removeItem('bilgi_token');
    localStorage.removeItem('bilgi_room');
    location.reload();
  }catch{ toast('Çıkış yapılamadı. Bağlantını kontrol et.'); }
}

/* kullanıcı adı girişi */
function setupLoginUI(mode){
  const uns=$('#login-step-username'), eml=$('#login-step-email');
  if(mode==='email'){ eml.classList.remove('hidden'); uns.classList.add('hidden'); $('#login-sub').textContent='Kendi e-postanla giriş yap, ekiple yarış.'; $('#login-email').focus(); }
  else { uns.classList.remove('hidden'); eml.classList.add('hidden'); $('#login-sub').textContent='Kullanıcı adını seç ve yarışmaya katıl.'; if(matchMedia('(pointer:fine)').matches) $('#login-username').focus(); }
}
function togglePin(show){
  const pin=$('#login-pin');
  $('#login-pin-toggle').checked=show;
  pin.classList.toggle('hidden',!show);
  if(show) pin.focus(); else pin.value='';
}
$('#login-pin-toggle').onchange=e=>togglePin(e.target.checked);
async function doUsername(){
  const username=$('#login-username').value.trim(); const pin=$('#login-pin').value.trim();
  if($('#login-username-btn').disabled) return;
  if($('#login-pin-toggle').checked && !/^\d{4,8}$/.test(pin)) return showLoginErr('PIN 4–8 rakamdan oluşmalı.');
  if(!username) return showLoginErr('Kullanıcı adı gir.');
  const b=$('#login-username-btn'); b.disabled=true; b.innerHTML='<span class="loading"></span>';
  try{
    const d=await api('/api/auth/username',{username,pin});
    if(d.ok){ localStorage.setItem('bilgi_token',d.token); S.user=d.user; S.meUid=d.user.id; showLoginErr(''); await enterApp(); }
    else { showLoginErr(d.error||'Hata'); if(d.need_pin) togglePin(true); }
  }catch(e){ showLoginErr('Sunucuya ulaşılamadı.'); }
  b.disabled=false; b.textContent='Oyuna gir';
}
$('#login-username-btn').onclick=doUsername;
$('#login-username').addEventListener('keyup',e=>{ if(e.key==='Enter') doUsername(); });
$('#login-pin').addEventListener('keyup',e=>{ if(e.key==='Enter') doUsername(); });

/* ===== başlangıç ===== */
async function boot(){
  try{
    const opt={credentials,headers:{}}; const t=tok(); if(t)opt.headers['Authorization']='Bearer '+t;
    const r=await fetch(apiOrigin+'/api/me',opt);
    if(r.ok){ const me=await r.json(); if(me && me.nickname!=null){ S.user=me; await enterApp(); return; } }
  }catch(e){}
  let mode='username'; try{ const c=await (await fetch(apiOrigin+'/api/config')).json(); mode=c.auth_mode||'username'; }catch(e){}
  S.authMode=mode;
  $('#login').classList.remove('hidden');
  setupLoginUI(mode);
}
async function enterApp(){
  const cd=await api('/api/categories');
  if(!Array.isArray(cd.categories)) throw new Error('Kategoriler yüklenemedi.');
  S.cats=cd.categories; S.diffs=cd.difficulties; S.roomNsfw=cd.room_nsfw!==false;
  await refreshMe();
  $('#login').classList.add('hidden'); $('#app').classList.remove('hidden');
  if(S.joinCode){ const code=S.joinCode; S.joinCode=null; history.replaceState({}, '', location.pathname); go('room',{code}); }
  else if(roomCode(localStorage.getItem('bilgi_room'))){ go('room',{code:localStorage.getItem('bilgi_room')}); }
  else go('home');
}
async function refreshMe(){ const me=await api('/api/me'); S.me=me; S.meUid=me.id; $('#pts-val').textContent=(me.points||0).toLocaleString('tr-TR'); $('#me-btn').textContent=me.avatar||'🙂'; }
$('#me-btn').onclick=()=>go('profile');

/* ===== router ===== */
function go(view,arg){
  S.route=(S.route||0)+1;
  stopTimer();
  if(S.ws){ S.ws.close(); S.ws=null; }
  if(view!=='room') localStorage.removeItem('bilgi_room');
  if(view!=='quiz' && view!=='result') S.game=null;
  window.scrollTo(0,0);
  const v=$('#view'); v.innerHTML=''; v.classList.remove('fade'); void v.offsetWidth; v.classList.add('fade');
  const navMap={home:'home',setup:'home',quiz:'home',result:'home',rooms:'home',room:'home',leaderboard:'leaderboard',profile:'profile'};
  document.querySelectorAll('[data-nav]').forEach(t=>t.classList.toggle('active', t.dataset.nav===navMap[view]));
  document.body.classList.toggle('playing', view==='quiz'||view==='room');
  ({home:renderHome,setup:renderSetup,quiz:renderQuiz,result:renderResult,leaderboard:renderLeaderboard,profile:renderProfile,rooms:renderRooms,room:renderRoom}[view]||renderHome)(arg); }

function icon(id){
  return `<svg class="symbol" aria-hidden="true"><use href="#${id}"/></svg>`;
}
const categoryIcons = {'genel-kultur': 'brain', 'atasozu': 'scroll-text', 'cografya': 'earth', 'baskentler': 'building-2', 'tarih': 'landmark', 'bilim': 'microscope', 'teknoloji': 'laptop', 'doga': 'paw-print', 'yemek': 'utensils', 'sinema-dizi': 'clapperboard', 'disney': 'castle', 'muzik': 'music', 'spor': 'trophy', 'sanat-edebiyat': 'palette', 'hukuk': 'scale', 'turkiye': 'flag', 'dunya': 'map', 'mitoloji': 'sparkles', 'matematik': 'calculator', 'argo': 'message-circle'};
/* ===== HOME ===== */
function renderHome(){
  const v=$('#view');
  const hero=el('div','card hero');
  hero.innerHTML=`<div class="home-welcome">
    <img src="/cup.svg" width="500" height="312" alt="">
    <h2>Merhaba, ${esc(S.me.nickname)}!</h2>
    <div class="sub">Bugün nasıl oynamak istersin?</div></div>
    <div class="modes">
      <button class="mode" data-m="solo"><div class="ic">${icon("zap")}</div><div class="t">Hızlı Oyun</div><div class="d">Kategorini ve zorluğu seç</div></button>
      <button class="mode" data-m="adaptif"><div class="ic">${icon("target")}</div><div class="t">Adaptif</div><div class="d">Zorluk sana uyum sağlar</div></button>
      <button class="mode" data-m="gunluk"><div class="ic">${icon("calendar-days")}</div><div class="t">Günlük Yarışma</div><div class="d">Herkes için aynı sorular</div></button>
      <button class="mode" data-m="rooms"><div class="ic">${icon("users-round")}</div><div class="t">Çok Oyunculu</div><div class="d">Oda kur, arkadaşlarını çağır</div></button>
    </div>`;
  v.appendChild(hero);
  hero.querySelectorAll('.mode').forEach(m=>m.onclick=()=>{
    const mode=m.dataset.m;
    if(mode==='solo'){ S.setup={cat:null,diff:'kolay',mode:'solo'}; go('setup'); }
    else if(mode==='adaptif'){ S.setup={cat:null,diff:'adaptif',mode}; go('setup'); }
    else if(mode==='gunluk'){ startGame({mode:'gunluk'}); }
    else if(mode==='rooms'){ go('rooms'); }
  });
}

function lbRow(r){
  const row=el('div','lb-row');
  const medal=r.rank<=3?['🥇','🥈','🥉'][r.rank-1]:r.rank;
  row.innerHTML=`<div class="lb-rank r${r.rank}">${medal}</div>
    <div class="lb-av">${esc(r.avatar)}</div><div class="lb-name">${esc(r.nickname)}</div>
    <div class="lb-pts">${(r.points||0).toLocaleString('tr-TR')}</div>`;
  return row;
}

/* ===== SETUP ===== */
/* soru/tur sayısı seçici (sunucu da yalnız bu değerleri kabul eder) */
const COUNTS=[1,5,7,14,21], COUNT_DEF=7;
function countPicker(id,sel,label){
  return `<div class="count-pick" id="${id}"><div class="cp-l">${label}</div><div class="cp-row">${
    COUNTS.map(n=>`<button type="button" class="cp${n===sel?' active':''}" data-n="${n}">${n}</button>`).join('')}</div></div>`;
}
function bindCount(id,onPick){
  const box=$('#'+id); box.querySelectorAll('.cp').forEach(b=>b.onclick=()=>{
    box.querySelectorAll('.cp').forEach(x=>x.classList.toggle('active',x===b)); onPick(+b.dataset.n); });
}

function renderSetup(){
  const v=$('#view');
  const card=el('div','card'); card.style.maxWidth='640px'; card.style.margin='26px auto';
  card.innerHTML=`<button class="btn ghost sm" onclick="go('home')">Geri</button>
    <h2 style="margin:12px 0">Oyun ayarları</h2>
    <label class="setup-label" for="s-cat">Kategori</label>
    <div class="setup-category">
      <span id="s-icon"></span>
      <select class="field" id="s-cat"></select>
    </div>
    <div class="setup-label">Zorluk</div>
    <div class="diffs" id="diffs">
      <button class="diff" data-d="kolay">🟢 Kolay<small>temel</small></button>
      <button class="diff" data-d="orta">🟡 Orta<small>dengeli</small></button>
      <button class="diff" data-d="zor">🔴 Zor<small>uzman</small></button>
      <button class="diff" data-d="adaptif">🎯 Adaptif<small>uyarlanır</small></button>
    </div>
    ${countPicker('s-count',S.setup.count||S.lastCount||COUNT_DEF,'Kaç soru?')}
    <button class="btn primary block" id="start-btn" style="margin-top:18px">Başla</button>`;
  v.appendChild(card);
  S.setup.count=S.setup.count||S.lastCount||COUNT_DEF; bindCount('s-count',n=>{S.setup.count=n;S.lastCount=n;});
  const picker=$('#s-cat');
  const adaptive=$('[data-d="adaptif"]',card);
  const adult=S.cats.find(c=>c.nsfw);
  picker.add(new Option('Karışık',''));
  for(const category of S.cats){
    picker.add(new Option(category.name,category.key));
  }
  picker.value=S.setup.cat||'';
  const set=()=>{
    const category=S.cats.find(c=>c.key===S.setup.cat);
    $('#s-icon').innerHTML=icon(categoryIcons[S.setup.cat]||'sparkles');
    adaptive.disabled=Boolean(category?.nsfw);
    for(const option of picker.options){
      option.disabled=Boolean(adult && option.value===adult.key && S.setup.diff==='adaptif');
    }
    card.querySelectorAll('.diff').forEach(d=>d.classList.toggle('active',d.dataset.d===S.setup.diff));
  };
  picker.onchange=()=>{ S.setup.cat=picker.value||null; set(); };
  card.querySelectorAll('.diff').forEach(d=>d.onclick=()=>{S.setup.diff=d.dataset.d;set();});
  set();
  $('#start-btn').onclick=()=>{
    const diff=S.setup.diff;
    startGame({mode: diff==='adaptif'?'adaptif':'solo', category:S.setup.cat, difficulty:diff, count:S.setup.count});
  };
}

/* ===== QUIZ ===== */
async function startGame(cfg){
  const daily=cfg.mode==='gunluk', route=S.route;
  $('#view').innerHTML='<div class="center" style="height:50vh"><span class="loading"></span></div>';
  try{
    const d=await api(daily?'/api/daily/start':'/api/quiz/start',daily?{}:cfg);
    if(route!==S.route) return;
    if(!d.ok){ toast(d.error||'Başlatılamadı'); go(daily?'leaderboard':'home','daily'); return; }
    S.game={...d, cfg, answered:false, score:d.score||0, streak:d.streak||0, results:Array(d.index||0).fill("")};
    go('quiz');
  }catch{
    if(route===S.route){ toast('Yarışma başlatılamadı.'); go('home'); }
  }
}
function renderQuiz(){
  const g=S.game; if(!g){go('home');return;}
  const v=$('#view'); const wrap=el('div'); wrap.id='quiz';
  const total=g.total||10;
  const dots=Array.from({length:total},(_,i)=>`<span class="dot ${g.results[i]||''}" data-i="${i}"></span>`).join('');
  wrap.innerHTML=`
    <div class="q-top">
      <div class="ring" id="ring"><svg width="62" height="62"><circle cx="31" cy="31" r="27" stroke="#273458" stroke-width="6" fill="none"/>
        <circle id="ring-p" cx="31" cy="31" r="27" stroke="url(#g1)" stroke-width="6" fill="none" stroke-linecap="round"/>
        <defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffcf4a"/><stop offset="1" stop-color="#ff9d2e"/></linearGradient></defs></svg>
        <div class="num" id="ring-num">${g.question.seconds}</div></div>
      <div style="flex:1"><div class="dots" id="dots">${dots}</div>
        <div class="row small muted" style="margin-top:8px"><span id="q-idx">Soru ${(g.index||0)+1}/${total}</span>
        <span class="spacer"></span><span class="scorefx" id="q-score">0</span></div></div>
    </div>
    <div class="card q-card" id="qcard"></div>`;
  v.appendChild(wrap);
  paintQuestion();
}
function paintQuestion(){
  const g=S.game, q=g.question, c=$('#qcard'); g.answered=false;
  $('#q-idx').textContent=`Soru ${(g.index||0)+1}/${g.total||10}`;
  $('#q-score').textContent=g.score.toLocaleString('tr-TR');
  const dots=$('#dots'); if(dots){ [...dots.children].forEach((d,i)=>{ d.classList.remove('on'); if(i===(g.index||0)) d.classList.add('on'); }); }
  c.innerHTML=`<div class="q-cat">${q.category_icon} ${esc(q.category_name)} · <b style="text-transform:capitalize">${q.difficulty}</b></div>
    <div class="q-text">${esc(q.question)}</div>
    <div class="opts" id="opts"></div>
    <div class="q-foot hidden" id="qfoot"></div>`;
  const opts=$('#opts');
  q.options.forEach((o,i)=>{
    const b=el('button','opt');
    b.innerHTML=`<span class="key">${String.fromCharCode(65+i)}</span><span>${esc(o)}</span>`;
    b.onclick=()=>submitAnswer(i,b);
    opts.appendChild(b);
  });
  gameAudio.play('question');
  startTimer(q.seconds,()=>submitAnswer(-1,null));
}
let _tstart=0,_tsec=20;
function startTimer(sec,onExpire,needsAction=()=>true){
  let lastSecond = Infinity;
  stopTimer(); _tsec=sec; _tstart=Date.now();
  const C=2*Math.PI*27; const p=$('#ring-p'); if(p){p.style.strokeDasharray=C; p.style.strokeDashoffset=0;}
  S.timer=setInterval(()=>{
    const elapsed=(Date.now()-_tstart)/1000, left=Math.max(0,_tsec-elapsed), frac=_tsec ? left/_tsec : 0;
    const second=Math.ceil(left);
    if(second!==lastSecond && second>0 && second<=5 && needsAction()) gameAudio.play('tick',second);
    lastSecond=second;
    const num=$('#ring-num'); if(num) num.textContent=Math.ceil(left);
    if(p) p.style.strokeDashoffset=C*(1-frac);
    if(left<=5){ const r=$('#ring'); if(r&&!r.classList.contains('timer-flash')) r.classList.add('timer-flash'); }
    if(left<=0){ stopTimer(); onExpire?.(); }
  },100);
}
function stopTimer(){ if(S.timer){clearInterval(S.timer);S.timer=null;} }
async function submitAnswer(choice,btn){
  const g=S.game; if(!g||g.answered) return; g.answered=true; stopTimer();
  const opts=$('#opts'); const buttons=opts?[...opts.children]:[];
  buttons.forEach(b=>b.disabled=true);
  if(btn){ btn.classList.add('chosen'); gameHaptic('select'); }
  let d;
  try{
    d=await api('/api/quiz/answer',{game_id:g.game_id,question_id:g.question.id,choice,defer_next:true});
  }catch{
    if(!opts?.isConnected) return;
    const foot=$('#qfoot');
    foot.classList.remove('hidden');
    foot.innerHTML='Cevap doğrulanamadı. <button class="btn primary">Tekrar dene</button>';
    foot.querySelector('button').onclick=()=>{
      foot.classList.add('hidden');
      g.answered=false;
      submitAnswer(choice,btn);
    };
    return;
  }
  if(!opts?.isConnected) return;
  if(!d.ok){ toast(d.error||'Oyun sürdürülemedi.'); go('home'); return; }
  gameAudio.play(choice<0 ? 'timeout' : !d.correct ? 'wrong' : d.streak>=3 ? 'streak' : 'correct');
  if(choice>=0) gameHaptic(d.correct?'success':'error');
  // işaretle
  buttons.forEach((b,i)=>{ if(i===d.correct_index)b.classList.add('correct'); else if(i===choice)b.classList.add('wrong'); else b.classList.add('dim'); });
  g.score=d.total_score; g.streak=d.streak; g.index=d.index;
  g.results.push(d.correct?'ok':'no');
  const dot=$('#dots').children[d.index-1];
  if(dot){ dot.classList.remove('on'); dot.classList.add(g.results.at(-1)); }
  $('#q-score').textContent=g.score.toLocaleString('tr-TR');
  // açıklama + ileri
  const foot=$('#qfoot'); foot.classList.remove('hidden');
  const streakHtml=d.correct&&d.streak>1?`<span class="streak">🔥 ${d.streak} seri</span>`:'';
  const spd=(d.breakdown&&d.breakdown.speed)||0;
  const spdHtml=d.correct&&spd>0?`<span class="spd">⚡ +${spd} hız</span>`:'';
  foot.innerHTML=`<div class="scorefx ${d.correct?'good':''}">${d.correct?'+'+d.score_delta:'+0'}</div>${spdHtml}${streakHtml}
    <span class="spacer"></span>
    <button class="btn ghost sm" id="flag-btn" title="Hatalı soru bildir">⚠︎</button>
    <button class="btn primary" id="next-btn">${d.finished?'Bitir':'Devam'}</button>`;
  const ex=el('div','expl'); ex.innerHTML=`<b>${d.correct?'Doğru! ':'Doğru cevap: '+String.fromCharCode(65+d.correct_index)+'. '}</b>${esc(d.explanation||'')}`;
  $('#qcard').appendChild(ex);
  $('#flag-btn').onclick=async(e)=>{ const button=e.currentTarget;
    button.disabled=true;
    try{
      const response=await api('/api/quiz/flag',{question_id:g.question.id});
      if(!response.ok) throw new Error();
      toast('Bildirildi, teşekkürler.');
    }catch{button.disabled=false; toast('Bildirim gönderilemedi.');} };
  $('#next-btn').onclick=async event=>{
    const next=event.currentTarget;
    next.disabled=true;
    if(d.finished){ g.summary=d.summary; refreshMe(); go('result'); }
    else {
      try{
        const result=d.question ? d : await api('/api/quiz/next',{game_id:g.game_id,index:d.index});
        if(S.game!==g) return;
        if(!result.question) throw new Error();
        g.question=result.question;
        go('quiz');
      }catch{
        next.disabled=false;
        if(next.isConnected) toast('Soru yüklenemedi. Tekrar dene.');
      }
    }
  };
  if(d.correct&&d.streak>=3) burst();
}

/* ===== RESULT ===== */
function renderResult(){
  if(S.game?.cfg.mode!=='gunluk') S.boardCategory=S.game?.cfg.category||'karisik';
  const g=S.game, s=g.summary||{score:g.score,correct:0,total:10,best_streak:0};
  const acc=Math.round(100*(s.correct||0)/(s.total||1));
  gameAudio.play(acc>=80 ? 'victory' : 'finish');
  const emoji=acc>=80?'🏆':acc>=50?'🎉':'💪';
  const v=$('#view'); const c=el('div','card result');
  c.innerHTML=`<div class="emoji">${emoji}</div>
    <div class="muted">Puanın</div><div class="big">${(s.score||0).toLocaleString('tr-TR')}</div>
    <div class="stat-grid" style="margin-top:22px">
      <div class="stat"><div class="v">${s.correct}/${s.total}</div><div class="l">doğru</div></div>
      <div class="stat"><div class="v">%${acc}</div><div class="l">isabet</div></div>
      <div class="stat"><div class="v">🔥${s.best_streak}</div><div class="l">en iyi seri</div></div>
    </div>
    <div class="col" style="gap:10px;margin-top:22px">
      <button class="btn primary block" id="again">${g.cfg.mode==='gunluk'?'Günlük sıralama':'Tekrar oyna'}</button>
      <div class="row" style="gap:10px"><button class="btn block" onclick="go('leaderboard')">🏆 Tablo</button>
      <button class="btn block" onclick="go('home')">🏠 Ana sayfa</button></div>
    </div>`;
  v.appendChild(c);
  $('#again').onclick=()=>{ if(g.cfg.mode==='gunluk') go('leaderboard','daily'); else startGame(g.cfg); };
  if(acc>=50) burst(true);
}

/* ===== LEADERBOARD ===== */
function renderLeaderboard(which){
  const v=$('#view');
  const c=el('div','card'); c.style.maxWidth='640px'; c.style.margin='24px auto';
  c.innerHTML=`<button class="btn ghost sm" onclick="go('home')">Geri</button>
    <h2 style="margin:12px 0 14px">Lider Tablosu</h2>
    <div class="tabs" id="tabs"><button class="tab" data-t="all">Tüm zamanlar</button><button class="tab" data-t="week">Son 7 gün</button><button class="tab" data-t="daily">Günün</button></div>
    <div id="board"></div>`;
  v.appendChild(c);
  bindLeaderboard($('#board'),which||'all',20,c.querySelectorAll('.tab'));
}

function bindLeaderboard(container, initialScope, limit, tabs=[]){
  const picker=el('select','field board-picker');
  picker.setAttribute('aria-label','Lider tablosu kategorisi');
  picker.add(new Option('Karışık','karisik'));
  for(const category of S.cats) picker.add(new Option(category.name,category.key));
  picker.value=S.boardCategory||'karisik';
  const list=el('div','board-list');
  list.setAttribute('aria-live','polite');
  container.append(picker,list);
  let request=0, scope=initialScope;
  async function load(t){
    scope=t;
    const current=++request;
    tabs.forEach(x=>x.classList.toggle('active',x.dataset.t===t));
    const daily=t==='daily';
    picker.hidden=daily;
    list.textContent='Yükleniyor…';
    try{
      const d=await api(daily?'/api/daily/leaderboard':
        '/api/leaderboard?scope='+t+'&category='+encodeURIComponent(picker.value));
      if(current!==request)return;
      const rows=daily?d.results.map((r,i)=>({...r,rank:i+1,points:r.score})):d.leaderboard;
      list.replaceChildren(...rows.slice(0,limit).map(lbRow));
      if(!rows.length) list.textContent=daily?'Bugün henüz çözen yok.':'Bu kategoride henüz sonuç yok.';
    }catch{
      if(current===request) list.textContent='Sıralama yüklenemedi.';
    }
  }
  picker.onchange=()=>{S.boardCategory=picker.value; load(scope);};
  tabs.forEach(x=>x.onclick=()=>load(x.dataset.t));
  load(scope);
}

/* ===== PROFILE ===== */
/* ---------- Uygulama olarak kurma (PWA) ---------- */
const isStandalone=()=>matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
const isIOS=()=>/iphone|ipad|ipod/i.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
let deferredInstall=null;
window.addEventListener('beforeinstallprompt',e=>{ e.preventDefault(); deferredInstall=e; });
window.addEventListener('appinstalled',()=>{ deferredInstall=null; toast('Uygulama yüklendi ✓'); });
if(!apiOrigin && 'serviceWorker' in navigator) window.addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}));
function installBlock(){
  if(apiOrigin || isStandalone()) return '';
  if(deferredInstall) return `<div class="install-card"><div><b>📲 Uygulama olarak yükle</b><div class="muted">Ana ekrandan tek dokunuşla aç, tam ekran oyna.</div></div><button class="btn sm" id="install-btn">Yükle</button></div>`;
  if(isIOS()) return `<div class="install-card"><div><b>📲 Ana ekrana ekle</b><div class="muted">Safari'de alttaki <b>Paylaş</b> düğmesine dokun, sonra <b>Ana Ekrana Ekle</b>'yi seç.</div></div></div>`;
  return `<div class="install-card"><div><b>📲 Uygulama olarak yükle</b><div class="muted">Tarayıcı menüsünden <b>Uygulamayı yükle</b> ya da <b>Ana ekrana ekle</b>'yi seç.</div></div></div>`;
}
async function doInstall(){
  if(!deferredInstall) return;
  deferredInstall.prompt(); const {outcome}=await deferredInstall.userChoice; deferredInstall=null;
  if(outcome==='accepted') go('profile');
}

async function renderProfile(){
  const route=S.route, me=await api('/api/me'); if(route!==S.route)return; S.me=me;
  const v=$('#view'); const c=el('div','card'); c.style.maxWidth='640px'; c.style.margin='24px auto';
  const cats=Object.values(me.categories||{}).sort((a,b)=>b.accuracy-a.accuracy);
  c.innerHTML=`<button class="btn ghost sm" onclick="go('home')">Geri</button>
    <div class="row" style="margin-top:14px;gap:14px">
      <div class="avatar-btn" id="pf-av" style="width:64px;height:64px;font-size:34px;border-radius:18px">${me.avatar}</div>
      <div style="flex:1"><input class="field" id="pf-nick" value="${esc(me.nickname)}" style="text-align:left;font-weight:700"></div>
      <button class="btn sm" id="pf-save">Kaydet</button>
    </div>
    <label class="sound-setting">Oyun sesleri<input id="sound-volume" type="range" min="0" max="100" step="5"></label>
    ${hapticsAvailable()?`<label class="sound-setting">Titreşim<input id="game-haptics" type="checkbox" ${localStorage.getItem('bilgi_haptics')==='off'?'':'checked'}></label>`:''}
    <div class="emoji-pick" id="pf-emoji"></div>
    <div class="stat-grid" style="margin-top:18px">
      <div class="stat"><div class="v">${me.points.toLocaleString('tr-TR')}</div><div class="l">puan</div></div>
      <div class="stat"><div class="v">#${me.rank||'-'}</div><div class="l">genel sıra</div></div>
      <div class="stat"><div class="v">${me.games}</div><div class="l">oyun</div></div>
      <div class="stat"><div class="v">%${me.accuracy}</div><div class="l">isabet</div></div>
      <div class="stat"><div class="v">🔥${me.best_streak}</div><div class="l">seri</div></div>
      <div class="stat"><div class="v">${(me.badges||[]).length}</div><div class="l">rozet</div></div>
    </div>
    ${me.badges&&me.badges.length?`<div class="sec-h"><h3>Rozetler</h3></div><div class="badges">${me.badges.map(b=>`<div class="badge-chip">${b.icon} ${esc(b.name)}</div>`).join('')}</div>`:''}
    ${cats.length?`<div class="sec-h"><h3>Kategori isabetin</h3></div><div id="catbars"></div>`:''}
    ${me.can_set_pin?`<div class="sec-h"><h3>Hesabını koru</h3></div>
      <p class="muted">PIN koymazsan adını bilen herkes hesabına girebilir.</p>
      <div class="row" style="gap:10px"><input class="field" id="pf-pin" type="password" inputmode="numeric" maxlength="8" autocomplete="new-password" placeholder="4–8 rakam" style="flex:1">
      <button class="btn sm" id="pf-pin-save">PIN koy</button></div>`:''}
    ${installBlock()}
    <button class="btn ghost block" id="logout-btn" style="margin-top:22px;color:var(--no)">Çıkış yap</button>`;
  v.appendChild(c);
  if(cats.length){ const cb=$('#catbars'); cats.forEach(ct=>{ const d=el('div','catbar');
    d.innerHTML=`<div class="lab"><span>${ct.icon} ${esc(ct.name)}</span><span class="muted">%${ct.accuracy} · ${ct.games} oyun</span></div><div class="track"><i style="width:${ct.accuracy}%"></i></div>`; cb.appendChild(d); }); }
  const emojis=[..."🙂😎🦊🐼🦉🐯🦁🐵🐸🐙🦄🐲🤖👾🎩🧙🦸🐺🦅🐬🐧🐨🐷🦖🐳🦋🌟🔥💎🚀"];  // [...] emojileri bütün böler; split('') yarım karakter üretir
  gameAudio.bindVolume($('#sound-volume'));
  const haptics=$('#game-haptics');
  if(haptics) haptics.onchange=()=>{
    localStorage.setItem('bilgi_haptics',haptics.checked?'on':'off');
    if(haptics.checked)gameHaptic('select');
  };
  const ep=$('#pf-emoji'); let sel=me.avatar;
  emojis.forEach(e=>{ const b=el('button',e===sel?'sel':'',e); b.onclick=()=>{sel=e;$('#pf-av').textContent=e;ep.querySelectorAll('button').forEach(x=>x.classList.toggle('sel',x.textContent===e));}; ep.appendChild(b); });
  $('#pf-save').onclick=async()=>{ await api('/api/me',{nickname:$('#pf-nick').value,avatar:sel}); await refreshMe(); toast('Kaydedildi ✓'); };
  const pinBtn=$('#pf-pin-save');
  if(pinBtn) pinBtn.onclick=async()=>{
    const pin=$('#pf-pin').value.trim();
    if(!/^\d{4,8}$/.test(pin)) return toast('PIN 4–8 rakamdan oluşmalı.');
    pinBtn.disabled=true;
    try{ const d=await api('/api/me/pin',{pin}); if(d.ok){ toast('PIN kondu ✓'); go('profile'); return; } toast(d.error||'PIN konamadı.'); }
    catch(e){ toast('Sunucuya ulaşılamadı.'); }
    pinBtn.disabled=false;
  };
  $('#logout-btn').onclick=logout;
  const ib=$('#install-btn'); if(ib) ib.onclick=doInstall;
}

/* ===== ROOMS (lobby / join) ===== */
function renderRooms(){
  const v=$('#view'); const c=el('div','card'); c.style.maxWidth='560px'; c.style.margin='26px auto';
  c.innerHTML=`<button class="btn ghost sm" onclick="go('home')">Geri</button>
    <h2 style="margin:12px 0 4px">👥 Çok Oyunculu</h2>
    <div class="muted">Bir oda kur ve kodu ekip arkadaşlarınla paylaş ya da koda katıl.</div>
    <div class="sec-h"><h3>Oda kur</h3></div>
    <div class="z-modes">
      <button class="z-mode active" data-mode="klasik"><b>🎯 Klasik</b><small>Çoktan seçmeli, hız yarışı</small></button>
      <button class="z-mode" data-mode="zarta"><b>🤡 Zortlama (Blöf)</b><small>Sahte cevap yaz, kandır, puan topla</small></button>
    </div>
    <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:12px">
      <select class="field" id="r-cat" style="flex:1;text-align:left"></select>
      <select class="field" id="r-diff" style="width:130px;text-align:left"></select>
    </div>
    ${countPicker('r-count',S._roomCount||COUNT_DEF,'Kaç soru?')}
    <button class="btn primary block" id="r-create" style="margin-top:12px">Oda kur</button>
    <div class="sec-h"><h3>Odaya katıl</h3></div>
    <div class="row" style="gap:10px"><input class="field" id="r-code" placeholder="ODA KODU" maxlength="10" autocapitalize="characters" style="text-transform:uppercase;letter-spacing:3px;font-weight:800">
      <button class="btn block" id="r-join" style="flex:0 0 120px">Katıl</button></div>`;
  v.appendChild(c);
  const sc=$('#r-cat'); sc.innerHTML='<option value="karisik">🎲 Karışık</option>'+S.cats.filter(c=>S.roomNsfw||!c.nsfw).map(c=>`<option value="${c.key}">${c.icon} ${c.name}</option>`).join('');
  $('#r-diff').innerHTML='<option value="kolay">Kolay</option><option value="orta">Orta</option><option value="zor">Zor</option><option value="karisik">Karışık</option>';
  let roomMode=S._roomMode||'klasik';
  const applyMode=()=>{ c.querySelectorAll('.z-mode').forEach(b=>b.classList.toggle('active',b.dataset.mode===roomMode));
    $('#r-diff').style.display=roomMode==='zarta'?'none':'';
    $('#r-count .cp-l').textContent=roomMode==='zarta'?'Kaç tur?':'Kaç soru?'; };
  S._roomCount=S._roomCount||COUNT_DEF; bindCount('r-count',n=>S._roomCount=n);
  c.querySelectorAll('.z-mode').forEach(b=>b.onclick=()=>{ roomMode=b.dataset.mode; applyMode(); }); applyMode();
  $('#r-create').onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try{
      const d=await api('/api/room/create',{category:sc.value,difficulty:$('#r-diff').value,count:S._roomCount,mode:roomMode});
      if(!c.isConnected)return;
      if(d.ok) go('room',{code:d.code}); else toast(d.error||'Oda kurulamadı');
    }catch{ toast('Oda kurulamadı'); }
    finally{ button.disabled=false; }
  };
  $('#r-join').onclick=()=>{
    const code=roomCode($('#r-code').value);
    if(code) go('room',{code}); else toast('Geçerli bir oda kodu gir.');
  };
  $('#r-code').onkeydown=e=>{ if(e.key==='Enter') $('#r-join').click(); };
}

/* ===== ROOM (live) ===== */
function renderRoom(arg){
  const code=((arg&&arg.code)||'').toUpperCase(); S.room={code,state:'lobby',me:S.me,self:null};
  localStorage.setItem('bilgi_room',code);
  const v=$('#view'); v.innerHTML=`<div id="room" style="max-width:720px;margin:22px auto"><div class="card center" style="height:40vh;flex-direction:column;gap:12px"><span class="loading"></span><span class="muted small">Odaya bağlanılıyor…</span></div></div>`;
  connectRoom(code);
}
function connectRoom(code){
  const socketOrigin=(apiOrigin||location.origin).replace(/^http/,'ws');
  const ws=new WebSocket(`${socketOrigin}/ws/room/${code}`);
  S.ws=ws; S.room.code=code;
  let ping;
  ws.onopen=()=>{ ws.send(JSON.stringify({type:'auth',token:tok()||''})); ping=setInterval(()=>{ if(ws.readyState===1) ws.send(JSON.stringify({type:'ping'})); },15000); };
  ws.onclose=ev=>{
    clearInterval(ping);
    if(S.ws!==ws) return;
    S.ws=null;
    stopTimer();
    if(S.room.state==='ended') return;
    if(ev.code===4001){ logout(); return; }
    if(ev.code===4004){ toast('Oda bulunamadı ya da süresi doldu'); go('rooms'); return; }
    $('#room').innerHTML=`<div class="card col" style="gap:14px">
      Oda bağlantısı kesildi.
      <button class="btn primary" id="reconnect">Yeniden bağlan</button>
      <button class="btn" onclick="go('rooms')">Odalara dön</button></div>`;
    $('#reconnect').onclick=()=>go('room',{code});
  };
  ws.onmessage=e=>{ if(S.ws===ws) handleRoom(JSON.parse(e.data)); };
}
function roomSend(m){ try{S.ws.send(JSON.stringify(m));}catch(e){} }
function handleRoom(m){
  const r=$('#room'); if(!r) return;
  if(m.type==='lobby'){ S.room.state=m.state; S.room.data=m; if(m.state==='lobby') paintLobby(m); }
  else if(m.type==='starting'){ if(!m.resume) gameAudio.play('start'); r.innerHTML=`<div class="card center" style="height:40vh;flex-direction:column"><div style="font-size:60px">⏱️</div><h2>Başlıyor…</h2></div>`; }
  else if(m.type==='question'){ if(!m.resume) gameAudio.play('question'); paintRoomQuestion(m); }
  else if(m.type==='answered'){ const b=$('#ans-count'); if(b) b.textContent=`${m.count}/${m.total} cevapladı`; }
  else if(m.type==='reveal'){ paintRoomReveal(m); }
  else if(m.type==='z_write'){ if(!m.resume) gameAudio.play('question'); window.scrollTo(0,0); paintZartaWrite(m); }
  else if(m.type==='z_vote'){ if(!m.resume) gameAudio.play('vote'); paintZartaVote(m); }
  else if(m.type==='z_progress'){ const b=$('#ans-count'); if(b) b.textContent=`${m.count}/${m.total}`; }
  else if(m.type==='z_reject'){ if(!m.resume) gameAudio.play('wrong'); const inp=$('#z-fake'), send=$('#z-send');
    if(inp){ inp.disabled=false; inp.focus(); } if(send){ send.disabled=false; send.textContent='Blöfü gönder'; } toast(m.reason||'Bu cevap kabul edilmedi'); }
  else if(m.type==='z_fake_ok'){ if(!m.resume) gameAudio.play('bluff'); const inp=$('#z-fake'), send=$('#z-send');
    if(inp) inp.disabled=true; if(send){ send.disabled=true; send.textContent='Blöfün alındı ✓'; } toast('Blöfün alındı ✓',1200); }
  else if(m.type==='z_result'){ paintZartaResult(m); }
  else if(m.type==='end'){ paintRoomEnd(m.score,m.standings); }
  else if(m.type==='error'){ toast(m.message); }
}
function zRingTop(label,idx,total,seconds){
  return `<div class="q-top"><div class="ring" id="ring"><svg width="62" height="62"><circle cx="31" cy="31" r="27" stroke="#273458" stroke-width="6" fill="none"/>
      <circle id="ring-p" cx="31" cy="31" r="27" stroke="url(#g1)" stroke-width="6" fill="none" stroke-linecap="round"/>
      <defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffcf4a"/><stop offset="1" stop-color="#ff9d2e"/></linearGradient></defs></svg>
      <div class="num" id="ring-num">${seconds}</div></div>
      <div style="flex:1"><div class="row small muted"><span>${label} ${idx+1}/${total}</span><span class="spacer"></span><span id="ans-count" class="muted"></span></div>
      <div class="q-cat" style="margin-top:8px">🤡 Zortlama — Blöf Modu</div></div></div>`;
}
function paintZartaWrite(m){
  const r=$('#room'); S.room.zq=m.question; S.room.zcat={icon:m.category_icon,name:m.category_name};
  r.innerHTML=`${zRingTop('Tur',m.index,m.total,m.seconds)}
    <div class="card q-card">
      <div class="q-cat">${m.category_icon} ${esc(m.category_name)}</div>
      <div class="q-text">${esc(m.question)}</div>
      <div class="z-write" id="zwrap">
        <input class="field z-up" id="z-fake" maxlength="80" placeholder="İNANDIRICI BİR SAHTE CEVAP YAZ…" autocomplete="off" autocapitalize="characters" spellcheck="false">
        <button class="btn primary block" id="z-send" style="margin-top:10px">Blöfü gönder</button>
        <div class="muted small" style="margin-top:10px">Amaç: arkadaşların senin uydurmanı gerçek sanıp oy versin 😏 Gerçek cevabı ya da başkasının yazdığını yazamazsın — özgün ve kandırıcı olsun.</div>
      </div></div>`;
  const inp=$('#z-fake'), send=$('#z-send');
  const UP=s=>(s||'').toLocaleUpperCase('tr-TR');
  inp.addEventListener('input',()=>{ const p=inp.selectionStart; inp.value=UP(inp.value); try{inp.setSelectionRange(p,p);}catch(e){} });
  const submit=()=>{ const v=UP(inp.value.trim()); if(v.length<1){ toast('Önce bir cevap yaz'); return; }
    inp.value=v; inp.disabled=true; send.disabled=true; send.textContent='Gönderiliyor…'; roomSend({type:'z_fake',text:v}); };
  send.onclick=submit;
  inp.addEventListener('keydown',e=>{ if(e.key==='Enter') submit(); });
  startTimer(m.seconds,null,()=>!inp.disabled);
  if(m.resume && m.your_fake){ inp.value=UP(m.your_fake); inp.disabled=true; send.disabled=true; send.textContent='Blöfün alındı ✓'; }
  if(m.resume) toast('Oyuna geri döndün!',1600); else setTimeout(()=>inp.focus(),120);
}
function paintZartaVote(m){
  if(m.resume && m.question){
    S.room.zq=m.question;
    S.room.zcat={name:m.category_name,icon:m.category_icon};
  }
  const r=$('#room'); const zq=S.room.zq||''; const zc=S.room.zcat||{icon:'🤡',name:'Zortlama'};
  r.innerHTML=`${zRingTop('Tur',m.index,m.total,m.seconds)}
    <div class="card q-card">
      <div class="q-cat">${zc.icon} ${esc(zc.name)}</div>
      <div class="q-text">${esc(zq)}</div>
      <div style="text-align:center;margin:16px 0 4px;font-weight:700;color:var(--gold-2)">Hangisi GERÇEK cevap?</div>
      <div class="opts" id="opts"></div></div>`;
  const opts=$('#opts'); S.room.voted=false;
  m.options.forEach((o,i)=>{ const b=el('button','opt');
    const own=(o.id===m.own_oid);
    b.innerHTML=`<span class="key">${String.fromCharCode(65+i)}</span><span>${esc((o.text||'').toLocaleUpperCase('tr-TR'))}</span>${own?'<span class="z-mine">senin blöfün</span>':''}`;
    if(own){ b.classList.add('dim'); b.disabled=true; }
    else b.onclick=()=>{ if(S.room.voted)return; S.room.voted=true; [...opts.children].forEach(x=>x.disabled=true);
      b.classList.add('chosen'); gameHaptic('select'); roomSend({type:'z_vote',oid:o.id}); toast('Oyun alındı ✓',1200); };
    opts.appendChild(b); });
  startTimer(m.seconds,null,()=>!S.room.voted);
  if(m.resume && typeof m.your_vote==='number' && m.your_vote>=0){ S.room.voted=true;
    [...opts.children].forEach((x,i)=>{ x.disabled=true; if(m.options[i].id===m.your_vote)x.classList.add('chosen'); }); }
  if(m.resume) toast('Oylama sürüyor!',1600);
}
function zartaRecap(m, uid){
  const me = player => player.uid === uid;
  const vote = m.options.find(o=>o.voters.some(me));
  const bluff = m.options.find(o=>o.owners.some(me));
  const matched = m.matched.some(me);
  const hits = m.options.filter(o=>!o.is_real && o.voters.length);
  const points = m.gained[uid] || 0;
  const names = players => players.map(p=>esc(p.nickname)).join(', ');
  const verdict = !vote ? 'Oy vermedin' : vote.is_real ? 'Doğru bildin!' : 'Zortlandın!';
  const outcome = !vote ? 'skip' : vote.is_real ? 'hit' : 'miss';
  const tricked = bluff?.voters.length || 0;

  function side(players){
    return `<div class="z-side"><span aria-hidden="true">${players.slice(0,3).map(p=>esc(p.avatar)).join('')}</span>
      <b>${players.map(p=>me(p)?'Sen':esc(p.nickname)).join(', ')}</b></div>`;
  }
  function duel(option, title){
    return `<div class="z-duel">
      <strong>${title}</strong>
      <div class="z-versus">${side(option.owners)}
        <svg class="z-puff" viewBox="0 0 100 48" aria-hidden="true" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="3">
          <path d="M5 26h86m-10-9 10 9-10 9" fill="none"/>
          <g class="z-cloud" fill="#c1f660">
            <path d="M20 23Q18 12 31 13C34 2 54 2 58 12C78 7 81 32 66 33Q61 48 45 39Q30 44 28 34Q13 35 20 23Z"/>
            <path d="M36 18q4-8 13-5" stroke="white" fill="none" stroke-width="4"/>
            <circle cx="10" cy="16" r="4"/><circle cx="7" cy="36" r="2"/>
          </g>
        </svg>
        ${side(option.voters)}
      </div>
      <div class="z-quote">“${esc(option.text)}”</div>
    </div>`;
  }
  const truth = m.options.find(o=>o.is_real);
  const otherHits = hits.filter(o=>o!==vote && o!==bluff);
  const details = [
    truth?.voters.some(p=>!me(p)) ? `<p><b>Diğer doğru bilenler</b> · ${names(truth.voters.filter(p=>!me(p)))}</p>` : '',
    ...otherHits.map(o=>`<p><b>${names(o.owners)}</b> → ${names(o.voters)}<br>“${esc(o.text)}”</p>`)
  ].join('');
  const sound = vote?.is_real || matched ? 'correct' : !vote && !tricked ? 'timeout' : null;
  const puff = tricked > 0 || Boolean(vote && !vote.is_real);
  const html = `<section class="card z-break z-recap">
    <div class="z-score"><span>Tur ${m.index+1}/${m.total}</span><strong>+${points.toLocaleString('tr-TR')} puan</strong></div>
    <div role="status">
      <h2 class="z-verdict ${outcome}">${verdict}</h2>
      <div class="z-label">Doğru cevap</div>
      <div class="z-answer">${esc(m.real)}</div>
      ${vote && !vote.is_real ? duel(vote,'Seni zortlayan') : ''}
      ${tricked ? duel(bluff,`${tricked} kişiyi zortladın!`) :
        `<p class="z-quiet">${matched?'Gerçek cevabı sen de yazdın!':bluff?'Blöfüne kimse kanmadı.':'Blöf yazmadın.'}</p>`}
    </div>
    ${details ? `<details class="z-room-log"><summary>Odadaki diğer sonuçlar</summary>${details}</details>` : ''}
  </section>`;
  return {html, sound, puff};
}

function paintZartaResult(m){
  stopTimer();
  window.scrollTo(0,0);
  const {html, sound, puff} = zartaRecap(m, S.meUid);
  $('#room').innerHTML = html;
  if(sound) gameAudio.play(sound);
  if(!m.resume && (sound==='correct'||sound==='wrong'))gameHaptic(sound==='correct'?'success':'error');
  if(puff) gameAudio.play('puff');
}

function paintLobby(m){
  const r=$('#room'); const amHost=(m.host===S.meUid);
  r.innerHTML=`<div class="card" style="text-align:center">
    <button class="btn ghost sm" style="float:left" onclick="go('rooms')">Çık</button>
    <div class="z-modebadge">${m.mode==='zarta'?'🤡 Zortlama — Blöf Modu':'🎯 Klasik Yarışma'} · ${m.count} ${m.mode==='zarta'?'tur':'soru'}</div>
    <div class="muted" style="margin-top:4px">Oda kodu</div>
    <div class="room-code">${m.code}</div>
    <div class="muted small">${m.mode==='zarta'?'Blöf için en az 2-3 kişi daha eğlenceli':'Linki paylaş; tıklayan direkt bu odaya katılır'}</div>
    <div class="row" style="gap:8px;justify-content:center;margin-top:10px;flex-wrap:wrap">
      <button class="btn sm primary" id="share-link">📨 Davet linkini paylaş</button>
      <button class="btn sm" id="copy-code">🔗 Kodu kopyala</button>
    </div>
    <div class="players" id="players"></div>
    <div style="margin-top:18px" id="host-ctrl"></div>
  </div>`;
  const pl=$('#players'); m.players.forEach(p=>{ const d=el('div','player'); if(p.is_bot) d.classList.add('is-bot');
    const tag=!p.connected&&!p.is_bot?'<div class="ps small">çevrimdışı</div>':p.is_bot?'<div class="ps bot">🤖 bot</div>':(p.uid===m.host?'<div class="ps">👑 kurucu</div>':'<div class="ps small">hazır</div>');
    d.innerHTML=`<div class="pa">${p.avatar}</div><div class="pn">${esc(p.nickname)}</div>${tag}`; pl.appendChild(d); });
  const inviteUrl=`${apiOrigin||location.origin}/?oda=${m.code}`;
  $('#copy-code').onclick=async()=>{
    try{ await navigator.clipboard.writeText(m.code); toast('Kod kopyalandı ✓'); }
    catch{ prompt('Oda kodu',m.code); }
  };
  $('#share-link').onclick=async()=>{
    const text=`EVREN Bilgi Yarışması odama katıl! Kod: ${m.code}\n${inviteUrl}`;
    try{ if(navigator.share){ await navigator.share({title:'Bilgi Yarışması', text:'Odama katıl!', url:inviteUrl}); return; } }catch(e){}
    try{ await navigator.clipboard.writeText(inviteUrl); toast('Davet linki kopyalandı ✓'); }
    catch(e){ prompt('Davet linki:', inviteUrl); }
  };
  const hc=$('#host-ctrl'); const botCount=m.players.filter(p=>p.is_bot).length;
  if(amHost){ hc.innerHTML=`
    <div class="bot-ctrl">
      <span class="muted small">🤖 Botlar (${botCount})</span>
      <div class="row" style="gap:8px">
        <button class="btn sm ghost" id="bot-minus" ${botCount<1?'disabled':''}>− Bot</button>
        <button class="btn sm ghost" id="bot-plus" ${botCount>=8?'disabled':''}>+ Bot</button>
      </div>
    </div>
    <button class="btn primary block" id="start-room" style="margin-top:12px">${m.players.length<2?'Tek başına başlat':'Oyunu başlat ('+m.players.length+' yarışmacı)'}</button>`;
    $('#start-room').onclick=()=>roomSend({type:'start'});
    $('#bot-plus').onclick=()=>roomSend({type:'add_bot'});
    $('#bot-minus').onclick=()=>roomSend({type:'remove_bot'});
  }
  else hc.innerHTML=`<div class="muted small">Kurucunun başlatması bekleniyor…${botCount?` · 🤖 ${botCount} bot`:''}</div>`;
}
function paintRoomQuestion(m){
  const r=$('#room'); const q=m.question;
  const dbl=m.double?`<div class="dbl-banner">🔥 SON SORU — ÇİFT PUAN!</div>`:'';
  const myScore=m.score;
  r.innerHTML=`${dbl}
    <div class="q-top"><div class="ring" id="ring"><svg width="62" height="62"><circle cx="31" cy="31" r="27" stroke="#273458" stroke-width="6" fill="none"/>
      <circle id="ring-p" cx="31" cy="31" r="27" stroke="url(#g1)" stroke-width="6" fill="none" stroke-linecap="round"/>
      <defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffcf4a"/><stop offset="1" stop-color="#ff9d2e"/></linearGradient></defs></svg>
      <div class="num" id="ring-num">${m.seconds}</div></div>
      <div style="flex:1"><div class="row small muted"><span>Soru ${m.index+1}/${m.total}</span>${myScore!=null?`<span class="spacer"></span><span class="scorefx">${myScore.toLocaleString('tr-TR')}</span>`:'<span class="spacer"></span>'}<span id="ans-count" class="muted" style="margin-left:10px"></span></div>
      <div class="q-cat" style="margin-top:8px">${q.category_icon} ${esc(q.category_name)} · ${q.difficulty}</div></div></div>
    <div class="card q-card"><div class="q-text">${esc(q.question)}</div><div class="opts" id="opts"></div>
      <div class="q-foot hidden" id="rfoot"></div></div>`;
  const opts=$('#opts'); S.room.answered=false; S.room.choice=-1;
  q.options.forEach((o,i)=>{ const b=el('button','opt'); b.innerHTML=`<span class="key">${String.fromCharCode(65+i)}</span><span>${esc(o)}</span>`;
    b.onclick=()=>{ if(S.room.answered)return; S.room.answered=true; S.room.choice=i; [...opts.children].forEach(x=>x.disabled=true); b.classList.add('chosen'); gameHaptic('select'); roomSend({type:'answer',choice:i}); toast('Cevabın alındı ✓',1200); };
    opts.appendChild(b); });
  startTimer(m.seconds,null,()=>!S.room.answered);
  // yeniden bağlanıldıysa ve zaten cevaplamışsa kilitle
  if(m.resume && typeof m.your_choice==='number' && m.your_choice>=0){
    S.room.answered=true; S.room.choice=m.your_choice;
    [...opts.children].forEach((x,i)=>{ x.disabled=true; if(i===m.your_choice)x.classList.add('chosen'); });
  }
  if(m.resume) toast('Oyuna geri döndün!',1800);
}
function paintRoomReveal(m){
  gameAudio.play(S.room.choice < 0 ? 'timeout' : S.room.choice === m.correct_index ? 'correct' : 'wrong');
  if(S.room.choice>=0)gameHaptic(S.room.choice===m.correct_index?'success':'error');
  stopTimer();
  const opts=$('#opts'); if(opts){ [...opts.children].forEach((b,i)=>{ b.disabled=true; b.classList.remove('chosen'); if(i===m.correct_index)b.classList.add('correct'); else if(i===S.room.choice)b.classList.add('wrong'); else b.classList.add('dim'); }); }
  const gained=(m.gained&&m.gained[String(S.meUid)])||0;
  const foot=$('#rfoot'); if(foot){ foot.classList.remove('hidden');
    const fast=m.fastest?`<div class="fast-chip">⚡ En hızlı: ${m.fastest.avatar} ${esc(m.fastest.nickname)} <span class="muted">(${m.fastest.secs}sn)</span></div>`:'';
    const got=gained>0?`<div class="gain-chip">+${gained.toLocaleString('tr-TR')}</div>`:(S.room.choice>=0?`<div class="gain-chip zero">+0</div>`:'');
    foot.innerHTML=`<div style="flex:1"><div class="expl" style="margin:0"><b>Doğru: ${String.fromCharCode(65+m.correct_index)}.</b> ${esc(m.explanation||'')}</div>${fast}</div>${got}`; }
  if(S.room.choice===m.correct_index) burst();
}
function paintRoomEnd(score,standings=[]){
  window.scrollTo(0,0);
  gameAudio.play('finish');
  stopTimer();
  S.room.state='ended';
  localStorage.removeItem('bilgi_room');
  $('#room').innerHTML=`<section class="card z-break" role="status">
    <h2>Oyun bitti!</h2>
    <p>Bu oyundaki puanın</p>
    <strong class="z-answer">${score.toLocaleString('tr-TR')}</strong>
    ${standings.length?'<h3 style="margin-top:18px">Oda sıralaması</h3><div id="room-standings" class="board-list"></div>':''}
    <div class="row" style="gap:10px;margin-top:18px">
      <button class="btn primary block" onclick="go('rooms')">Yeni oda</button>
      <button class="btn block" onclick="go('home')">Ana sayfa</button>
    </div>
  </section>`;
  if(standings.length){
    const list=$('#room-standings');
    for(const entry of standings){
      const row=lbRow(entry);
      if(entry.uid===S.meUid){
        row.setAttribute('aria-current','true');
        row.querySelector('.lb-name').append(' (sen)');
      }
      list.appendChild(row);
    }
  }
  burst(true);
}

/* ===== konfeti ===== */
function burst(big){
  if(matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const cv=$('#confetti'); cv.classList.remove('hidden'); const ctx=cv.getContext('2d');
  cv.width=innerWidth; cv.height=innerHeight;
  const N=big?160:70, cols=['#6366f1','#a855f7','#ec4899','#22d3ee','#fbbf24','#22c55e'];
  let P=Array.from({length:N},()=>({x:Math.random()*cv.width,y:-20-Math.random()*cv.height*0.3,
    vx:(Math.random()-.5)*6,vy:Math.random()*4+3,r:Math.random()*7+4,c:cols[Math.random()*cols.length|0],a:Math.random()*Math.PI}));
  let t=0; const anim=()=>{ ctx.clearRect(0,0,cv.width,cv.height); t++;
    P.forEach(p=>{ p.x+=p.vx; p.y+=p.vy; p.vy+=.12; p.a+=.1; ctx.save(); ctx.translate(p.x,p.y); ctx.rotate(p.a);
      ctx.fillStyle=p.c; ctx.fillRect(-p.r/2,-p.r/2,p.r,p.r*.6); ctx.restore(); });
    if(t<120) requestAnimationFrame(anim); else cv.classList.add('hidden'); };
  requestAnimationFrame(anim);
}

boot();
