"use strict";
// Özgün Web Audio efektleri. Her nota başlangıç (ms), Hz, süre (ms) ve isteğe bağlı bitiş Hz.
const gameAudio = (() => {
  const cues = {
    tap: [[0,560,65,330]],
    select: [[0,380,90,710]],
    question: [[0,440,110],[83,659,170]],
    start: [[0,330,170],[160,440,170],[320,554,170],[480,659,360]],
    tick: [[0,880,55,740]],
    timeout: [[0,440,170,300],[170,300,260,165]],
    correct: [[0,523,155],[90,659,165],[180,784,280]],
    streak: [[0,523,140],[75,659,155],[150,784,185],[235,1047,340]],
    wrong: [[0,330,160,294],[135,247,250,196]],
    bluff: [[0,294,135,523],[135,392,180,784]],
    fooled: [[0,494,145,330],[150,392,250,147]],
    vote: [[0,659,145],[105,523,140],[210,784,230]],
    finish: [[0,392,170],[115,523,175],[230,659,300],[230,392,300]],
    victory: [[0,523,160],[115,659,170],[230,784,215],[430,1047,500],[430,659,460],[430,523,450]]
  };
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
  function play(name){
    if(!output || muted || document.hidden || context.state === 'closed') return;
    const now = context.currentTime;
    if(name === 'tap'){
      if(now - lastTap < .06) return;
      lastTap = now;
    }
    const gain = name === 'tap' || name === 'tick' ? .09 : .21;
    for(const [delay,hz,duration,endHz] of cues[name]){
      const tone = context.createOscillator(), envelope = context.createGain();
      const start = now + delay/1000, end = start + duration/1000;
      tone.type = endHz ? 'triangle' : 'sine';
      tone.frequency.setValueAtTime(hz,start);
      if(endHz) tone.frequency.exponentialRampToValueAtTime(endHz,end);
      envelope.gain.setValueAtTime(0,start);
      envelope.gain.linearRampToValueAtTime(gain,start+.006);
      envelope.gain.exponentialRampToValueAtTime(.0001,end);
      tone.connect(envelope).connect(output);
      voices.add(tone);
      tone.onended = () => { voices.delete(tone); tone.disconnect(); envelope.disconnect(); };
      tone.start(start);
      tone.stop(end);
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
