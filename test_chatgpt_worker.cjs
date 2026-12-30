const assert = require('node:assert/strict');
const test = require('node:test');
const {inventory,selected} = require('./chatgpt_chrome/worker');
const item = id=>({id,update_time:'2026-12-29T00:01:02Z'});

test('active, archived, paginated projects and duplicates',async()=>{
  const list=await inventory(async path=>{
    if (path.includes('archived=true')) return {items:[item('archived')]};
    if (path.includes('archived=false')) return {items:[item('a')],total:1};
    if (path.includes('sidebar')) return {items:[{gizmo:{gizmo:{id:'g-p-id'}}}]};
    return path.endsWith('cursor=0') ? {items:[item('a')],cursor:'2'} : {items:[item('b')]};
  });
  assert.deepEqual(list.map(c=>[c.id,c.project]),[['a','g-p-id'],['archived',null],['b','g-p-id']]);
});
test('broken pagination cannot acknowledge a partial inventory',async()=>{
  await assert.rejects(inventory(async()=>({items:[item('a')],total:2})),/RepeatedPage/);
  await assert.rejects(inventory(async()=>({items:[],total:2})),/IncompleteIndex/);
});
test('export selected visible text without tool calls or rejected branches',()=>{
  const node=(id,parent,role)=>({parent,message:{id,author:{role},create_time:3,content:{parts:[id,{data:'ignored'}]}}});
  const chat={id:'a',current_node:'reply',mapping:{q:node('q',null,'user'),old:node('old','q','assistant'),
    tool:node('tool','q','tool'),reply:node('reply','tool','assistant')}};
  assert.deepEqual(selected(chat,'a').messages.map(m=>m.text),['q','reply']);
  chat.mapping.q.parent='reply';
  assert.throws(()=>selected(chat,'a'),/InvalidBranch/);
});
test('an old pinned chat cannot hide new visits, stop beyond collection window',async()=>{
  const old={...item('old'),update_time:'2026-10-01T00:00:00Z'};
  let pages=0;
  const result=await inventory(async path=>{
    if (!path.includes('archived=false')) return {items:[]};
    pages++;
    if (pages===1) return {items:[old,item('recent')],total:5000};
    return {items:[{...old,id:'older'}],total:5000};
  },async()=>{},Date.parse('2026-12-15T00:00:00+13:00'));
  assert.equal(pages,2);
  assert.ok(result.some(x=>x.id==='recent'));
});
