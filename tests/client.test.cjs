// node --test tests/client.test.cjs
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const app=fs.readFileSync(__dirname+'/../bilgi/static/app.js','utf8');

function client(search){
  const input={addEventListener(){}};
  const context=vm.createContext({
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
