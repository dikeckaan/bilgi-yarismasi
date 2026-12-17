"use strict";
const gameAudio = (() => {
  // Özgün kısa motifler. Zamanlar saniye, perdeler Hz.
  const timbres = {
    wood: [0,1,.12,.05,.19],
    bell: [0,1,.32,.06,.12,.025,.04],
    bass: [0,1,.44,.16,.07],
    brass: [0,1,.66,.42,.31,.16,.1,.06],
    reed: [0,1,.14,.48,.06,.21,.02,.08]
  };
  const waves = {};
  let noise;
  function instruments(){
    for(const [name,partials] of Object.entries(timbres)){
      waves[name] = context.createPeriodicWave(new Float32Array(partials.length),new Float32Array(partials));
    }
    noise = context.createBuffer(1,context.sampleRate,context.sampleRate);
    const samples = noise.getChannelData(0);
    for(let i=0;i<samples.length;i++) samples[i]=Math.random()*2-1;
  }
  let context, output, lastTap = -Infinity;
  let volume = 60, muted = false;
  try {
    const saved = JSON.parse(localStorage.getItem('bilgi_audio'));
    if(saved?.volume > 0 && saved.volume <= 100) volume = Number(saved.volume);
    muted = saved?.muted === true;
  } catch {}
  const voices = new Set();
  const toggle = document.getElementById('sound-toggle');
  const level = () => muted ? 0 : volume;
  function update(){
    toggle.setAttribute('aria-pressed', String(!muted));
    toggle.title = muted ? 'Sesi aç' : 'Sesi kapat';
    const slider = document.getElementById('sound-volume');
    if(slider) slider.value = level();
    if(output) output.gain.setTargetAtTime(level()/100,context.currentTime,.008);
  }
  function save(){
    update();
    try { localStorage.setItem('bilgi_audio',JSON.stringify({volume,muted})); } catch {}
  }
  function unlock(){
    if(muted || document.hidden) return;
    try {
      if(!context){
        const Audio = window.AudioContext || window.webkitAudioContext;
        if(!Audio) return;
        context = new Audio();
        instruments();
        output = context.createGain();
        output.gain.value = level()/100;
        output.connect(context.destination);
      }
      if(context.state !== 'running') context.resume().catch(()=>{});
    } catch {} // Ses desteği yoksa oyun devam eder.
  }
  function stop(){
    for(const voice of voices) voice.stop();
    voices.clear();
  }
  function play(name, step=0){
    if(!output || muted || document.hidden || context.state === 'closed') return;
    const now = context.currentTime;
    if(name === 'tap'){
      if(now - lastTap < .06) return;
      lastTap = now;
    }
    // Kısa vuruşlar hızlı söner. Nefesliler notayı tutup yumuşakça bırakır.
    function voice(source,at,length,volume,attack=.004,hold=0,filter=null){
      const start=now+at, end=start+length;
      const amp=context.createGain();
      amp.gain.setValueAtTime(0,start);
      amp.gain.linearRampToValueAtTime(volume,start+attack);
      if(hold) amp.gain.linearRampToValueAtTime(volume*.76,start+hold);
      amp.gain.exponentialRampToValueAtTime(.0001,end);
      if(filter) source.connect(filter).connect(amp);
      else source.connect(amp);
      amp.connect(output);
      voices.add(source);
      source.onended=()=>{ voices.delete(source); source.disconnect(); amp.disconnect(); filter?.disconnect(); };
      source.start(start);
      source.stop(end);
    }
    function note(kind,at,hz,length,volume,to=hz){
      const osc=context.createOscillator();
      osc.setPeriodicWave(waves[kind]);
      const wind=kind==='brass' || kind==='reed';
      const t=now+at;
      osc.frequency.setValueAtTime(wind ? hz*.93 : hz,t);
      if(wind) osc.frequency.exponentialRampToValueAtTime(hz,t+.025);
      osc.frequency.exponentialRampToValueAtTime(to,t+length*.72);
      voice(osc,at,length,volume,wind ? .018 : .003,wind ? length*.56 : 0);
    }
    function brush(at,hz,length,volume){
      const src=context.createBufferSource(), filter=context.createBiquadFilter();
      src.buffer=noise;
      filter.type='bandpass';
      filter.frequency.value=hz;
      filter.Q.value=.75;
      voice(src,at,length,volume,.003,0,filter);
    }
    function beat(at){
      note('bass',at,152,.24,.32,48);
      brush(at,2400,.055,.11);
    }
    function clap(at){
      for(const offset of [0,.012,.027]) brush(at+offset,1500+offset*20000,.13,.22);
    }
    function chime(at,hz,volume=.22){
      note('bell',at,hz,.55,volume);
      note('wood',at,hz*.5,.18,volume*.55);
      note('bell',at+.014,hz*2.008,.32,volume*.28);
      note('bell',at+.14,hz,.4,volume*.15);
    }
    switch(name){
      case 'tap':
        note('wood',0,470+Math.random()*55,.085,.13,255);
        brush(0,2100,.042,.11);
        break;
      case 'select':
        note('wood',0,340,.115,.18,780);
        note('bell',.032,936,.12,.08);
        break;
      case 'tick':
        note('wood',0,step%2 ? 920 : 680,.082,step<=2 ? .15 : .095);
        brush(0,3100,.05,.08);
        if(step<=2) note('bass',.015,140,.21,.16,72);
        break;
      case 'question':
        note('wood',0,294,.22,.17);
        note('wood',.068,440,.26,.18);
        chime(.14,587,.12);
        break;
      case 'correct':
      case 'streak':
        beat(0);
        chime(0,659);
        chime(.082,988);
        chime(.17,1319,.18);
        if(name==='streak'){
          clap(.28);
          chime(.32,1480,.16);
          chime(.42,1760,.15);
          note('bass',.42,220,.44,.23);
        }
        break;
      case 'timeout':
      case 'wrong':
        note('reed',0,330,.18,.15,294);
        note('bass',.13,147,.35,.24,98);
        note('reed',.13,247,.29,.16,196);
        if(name==='timeout') note('reed',.36,196,.42,.14,110);
        break;
      case 'bluff':
        note('wood',0,220,.15,.27,520);
        note('wood',.09,370,.16,.25,780);
        brush(.18,3800,.23,.16);
        chime(.19,1109,.15);
        break;
      case 'puff':
        // Hızla alçalan, titreşimli gaz sesi.
        for(let i=0;i<9;i++){
          const at=.14+i*.026+i*i*.002;
          note('reed',at,174-i*10,.072,.16-i*.008,83-i*5);
          brush(at,480-i*35,.075,.19-i*.012);
        }
        break;
      case 'fooled':
        // Kısa, kayarak pesleşen üç komik üflemeli vurgu.
        note('reed',0,587,.15,.2,440);
        note('reed',.135,494,.14,.2,349);
        note('brass',.28,392,.46,.2,116);
        note('bass',.29,196,.46,.2,58);
        break;
      case 'vote':
        [392,494,587,784].forEach((hz,i)=>note('wood',i*.088,hz,.25,.22));
        brush(.24,4100,.24,.19);
        break;
      case 'start':
      case 'finish':
      case 'victory': {
        const win=name==='victory';
        const melody=win ? [523,659,784,0,988,880,784,0,1047] :
          name==='start' ? [392,0,523,659,784] : [659,587,523];
        const last=(melody.length-1)*.135;
        beat(0);
        clap(.27);
        if(win){ beat(.54); clap(.81); }
        melody.forEach((hz,i)=>{
          if(hz && i<melody.length-1) note('brass',i*.135,hz,.18,.16);
        });
        beat(last);
        const root=melody.at(-1);
        note('bass',last,root/4,.64,.22);
        [1,.75,.625].forEach((ratio,i)=>note('brass',last+i*.012,root*ratio,.48,.125));
        chime(last,root,.145);
        if(win) [1319,1568,2093].forEach((hz,i)=>chime(last+.18+i*.09,hz,.105));
        break;
      }
    }
  }
  toggle.onclick = () => {
    muted = !muted;
    save();
    if(muted) stop();
    else { unlock(); play('question'); }
  };
  document.addEventListener('click',event=>{
    const button = event.target.closest('button');
    if(button === toggle) return;
    unlock();
    if(button && !button.disabled) play(button.matches('.opt,.cp,.diff,.z-mode') ? 'select' : 'tap');
  },true);
  document.addEventListener('keydown',unlock,true);
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden) stop();
    else if(context) unlock();
  });
  window.addEventListener('pagehide',stop);
  function bindVolume(slider){
    slider.value = level();
    slider.oninput = () => {
      const value = Number(slider.value);
      muted = value === 0;
      if(value) volume = value;
      else stop();
      save();
      unlock();
    };
    slider.onchange = () => play('question');
  }
  update();
  return {play,bindVolume};
})();
