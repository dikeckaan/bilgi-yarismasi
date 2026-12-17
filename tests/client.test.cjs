// node --test tests/client.test.cjs
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const app=fs.readFileSync(__dirname+'/../bilgi/static/app.js','utf8');

function client(search){
  const input={addEventListener(){}};
  const context=vm.createContext({
    sounds:[], gameAudio:{play:name=>context.sounds.push(name)},
    location:{search}, URLSearchParams, navigator:{},
    document:{querySelector:s=>s.startsWith('#ring')?null:input}, window:{addEventListener(){}},
    fetch:()=>new Promise(()=>{}), localStorage:{getItem:()=>null},
    setInterval:fn=>{context.tick=fn;return 1;}, clearInterval(){}, Date:{now:()=>context.now}
  });
  context.now=0;
  vm.runInContext(app,context);
  return expression=>vm.runInContext(expression,context);
}

test('Invites preserve long words and optional numeric suffixes',()=>{
  for(const code of ['KEDI','KELEBEK','KARINCA99','KAPLUMBA2']){
    assert.equal(client('?oda='+code.toLowerCase())('S.joinCode'),code);
  }
  assert.equal(client('?oda=ASLAN%2Fabc')('S.joinCode'),null);
});

test('Room timer does not submit a solo answer on expiry',()=>{
  const run=client('');
  run('now=0; startTimer(5); now=5100; tick()');
  assert.equal(run('S.timer'),null);
  run('let expired=false; startTimer(5,()=>expired=true); now=10500; tick()');
  assert.equal(run('expired'),true);
});

test('Eski sunucu sıralama göndermediğinde kişisel skor gösterilir',()=>{
  const run=client('');
  run('window.scrollTo=()=>{}; localStorage.removeItem=()=>{}; burst=()=>{}; S.room={}; handleRoom({type:"end",score:1250})');
  const html=run("$('#room').innerHTML");
  assert.match(html,/1\.250/);
  assert.doesNotMatch(html,/podium|lb-row|Sıralama/);
});

test('Countdown plays once per second in the final five seconds, only while waiting for input',()=>{
  const run=client('');
  run('let waiting=true; startTimer(6,null,()=>waiting); now=100; tick()');
  assert.equal(run('sounds.length'),0);
  run('now=1010; tick(); now=1100; tick(); now=2050; tick()');
  assert.equal(run('sounds.join(",")'),'tick,tick');
  run('waiting=false; now=3100; tick(); now=6100; tick()');
  assert.equal(run('sounds.length'),2);
});

test('Zortlama shows both directions of a bluff and escapes player names',()=>{
  const run=client('');
  run(`const me={uid:1}, owner={uid:2,nickname:'<Ece>'}, target={uid:3,nickname:'Efe'};
    const result={index:0,total:5,real:'Ankara',matched:[],gained:{1:500},options:[
      {is_real:true,owners:[],voters:[]},
      {text:'İzmir',owners:[owner],voters:[me]},
      {text:'Bursa',owners:[me],voters:[target]}
    ]}`);
  const recap=run('zartaRecap(result,1)');
  assert.match(recap.html,/Zortlandın!.*&lt;Ece&gt;.*İzmir.*1 kişiyi zortladın!.*Efe.*Bursa/s);
  assert.equal(recap.puff,true);
  run('result.options[0].voters=result.options[1].voters;result.options[1].voters=[]');
  const win=run('zartaRecap(result,1)');
  assert.match(win.html,/Doğru bildin!.*1 kişiyi zortladın!/s);
  assert.equal(win.sound,'correct');
  assert.equal(win.puff,true);
  run('result.options[0].voters=[]; result.options[2].voters=[]');
  const skip=run('zartaRecap(result,1)');
  assert.match(skip.html,/Oy vermedin.*Blöfüne kimse kanmadı/s);
  assert.equal(skip.puff,false);
});

test('Oda bitişi kişisel puanla birlikte sıralamayı gösterir',()=>{
  const run=client('');
  run(`window.scrollTo=()=>{}; localStorage.removeItem=()=>{}; burst=()=>{};
    S.room={}; S.meUid=1; const rendered=[];
    lbRow=(entry)=>({entry, setAttribute(){}, querySelector(){return {append(){}}}});
    $('#room').appendChild=(row)=>rendered.push(row.entry.nickname);
    handleRoom({type:'end',score:10,standings:[
      {uid:2,nickname:'Konuk',rank:1,points:40},{uid:1,nickname:'Deneme',rank:2,points:10}
    ]})`);
  assert.match(run("$('#room').innerHTML"),/Oda sıralaması/);
  assert.equal(run('rendered.join(",")'),'Konuk,Deneme');
});

test('Dokunsal geri bildirim web ve native yollarını kullanır, ayara uyar',()=>{
  const run=client('');
  run(`const pulses=[]; navigator.vibrate=p=>pulses.push(p);
    gameHaptic('select'); gameHaptic('success');
    window.Capacitor={Plugins:{Haptics:{notification:o=>pulses.push(o.type)}}};
    gameHaptic('error'); localStorage.getItem=()=> 'off'; gameHaptic('select');`);
  assert.equal(run('JSON.stringify(pulses)'), '[12,[18,35,28],"ERROR"]');
});
