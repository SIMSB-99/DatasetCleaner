// Run with node tests/test_explorer_loading.js. Simulates scrolling without dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.style = {}; this.classList = {add() {}}; }
  append(...items) { this.children.push(...items); }
  appendChild(item) { this.children.push(item); return item; }
  replaceChildren(...items) { this.children = items; }
  addEventListener() {}
  setAttribute() {}
  removeAttribute(name) { delete this[name]; }
}
const elements = Object.fromEntries(['shell','pane','tree','grid','address','status'].map(id => [id,new Element('div')]));
function images(node) { return node.children.flatMap(child => child instanceof Element ? (child.tagName === 'IMG' ? [child] : images(child)) : []); }
const sent = [], listeners = {};
let observer, sequence = 0;
const parent = {innerHeight:900,postMessage:value=>sent.push(value)};
const sandbox = {parent, crypto:{randomUUID:()=>String(++sequence)}, queueMicrotask,
  window:{parent,frameElement:{getBoundingClientRect:()=>({top:0})},addEventListener:(type,fn)=>listeners[type]=fn},
  document:{getElementById:id=>elements[id],createElement:tag=>new Element(tag),
    createTextNode:text=>text,querySelectorAll:()=>images(elements.grid)},
  IntersectionObserver:class {constructor(fn){this.fn=fn;this.targets=[];observer=this;}
    observe(node){this.targets.push(node);} disconnect(){this.targets=[];}}
};
const html=fs.readFileSync(path.join(__dirname,'../explorer_component/index.html'),'utf8');
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],sandbox);
const entries=Array.from({length:33},(_,i)=>({id:'IMG-'+i,privacy:'private',archetype:'home',thumbnail:''}));
const render=(extra={})=>listeners.message({source:parent,data:{type:'streamlit:render',args:{entries,categories:{home:'Home'},inventory:'inventory1',...extra}}});
const requests=()=>sent.filter(x=>x.type==='streamlit:setComponentValue');
async function main(){
 render();await Promise.resolve();
 assert.equal(requests().length,0,'Folders must appear before any thumbnail request');
 sandbox.select('home');
 assert.equal(observer.targets.length,33);
 observer.fn(observer.targets.map(target=>({target,isIntersecting:true})));
 await Promise.resolve();
 assert.equal(requests().length,1);
 const first=requests()[0].value;
 assert.equal(first.ids.length,32);
 assert.equal(first.inventory,'inventory1');
 const pixels=Object.fromEntries(first.ids.map(id=>[id,'pixels']));
 render({request_id:first.request_id,thumbnails:pixels});
 await Promise.resolve();
 assert.equal(requests().length,2,'The 33rd visible image must get a later batch');
 const second=requests()[1].value;
 assert.equal(second.ids.length,1);
 render({request_id:second.request_id,thumbnails:{[second.ids[0]]:''}});
 await Promise.resolve();
 assert.equal(requests().length,2,'An unreadable image must not trigger an endless retry');
 assert.equal(images(elements.grid).filter(img=>img.src).length,32);
 sandbox.select('root');sandbox.select('home');
 observer.fn(observer.targets.map(target=>({target,isIntersecting:true})));
 await Promise.resolve();
 assert.equal(requests().length,2,'Reopening a folder must reuse browser thumbnails');
 render({inventory:'inventory2'});await Promise.resolve();
 assert.equal(observer.targets.length,0,'A changed inventory resets to folders');
 console.log('Explorer scroll checks passed: folders first, 32-image batches, later images, error handling and folder cache.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
