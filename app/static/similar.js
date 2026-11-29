(() => {
const el=id=>document.getElementById(id);
let busy=false,hoverCard=null;
function text(tag,value){const n=document.createElement(tag);n.textContent=value;return n;}
function message(value){el('message').textContent=value;el('message').className=value?'notice':'';}
function picture(id,info,title){const f=document.createElement('figure');if(title==='建议保留')f.className='keep';const img=document.createElement('img');img.src='/admin/similar/image/'+id;img.alt=title+' #'+id;img.loading='lazy';img.onerror=()=>{f.classList.add('img-failed');};f.append(img,text('figcaption',`${title} #${id} · ${info.width||0}×${info.height||0} · ${((info.size_bytes||0)/1048576).toFixed(2)} MB${info.favorite?' · 已收藏':''}`));return f;}
function button(label,action,id,card){const b=text('button',label);b.onclick=()=>submit(action,[id],card);return b;}
// 仅禁用审核区按钮：导航/登出/主题按钮不受提交状态影响
const actionButtons=()=>document.querySelectorAll('#candidates button,#trash button,#bulk');
async function submit(action,ids,card){if(busy||!ids.length)return;busy=true;actionButtons().forEach(b=>b.disabled=true);try{const {csrf}=await tgFetch('/admin/csrf',{admin:true});const body=new URLSearchParams({csrf,action});ids.forEach(id=>body.append('ids',id));const result=await tgFetch('/admin/similar/decide',{method:'POST',body:body.toString(),admin:true});if(result.done){result.done.forEach(id=>{if(hoverCard?.dataset.id===String(id))hoverCard=null;document.querySelector(`[data-id="${id}"]`)?.remove();});}message(result.ok?'操作已保存':result.error||'操作失败');if(result.ok&&result.done)processed+=result.done.length;updateProgress();}catch(e){message(e.message);}finally{busy=false;actionButtons().forEach(b=>b.disabled=false);}}
// L6：与 submit() 同用 busy 互斥，重入时 replaceChildren 会掐掉上一批未完成的卡片事件与高亮
async function load(){if(busy)return;busy=true;const btn=el('reload');if(btn)btn.disabled=true;try{const d=await tgFetch('/admin/similar/list',{timeout:15000});hoverCard=null;for(const kind of ['candidates','trash']){el(kind).replaceChildren();for(const item of d[kind]){const card=document.createElement('article');card.className='sim-item';const id=item.drop_id||item.image_id;card.dataset.id=id;if(kind==='candidates'){const pair=document.createElement('div');pair.className='pair';pair.append(picture(item.keep_id,item.keep_id_info,'建议保留'),picture(id,item.drop_id_info,'候选'));card.append(pair,text('p',`pHash ${(100*(64-item.phash_distance)/64).toFixed(1)}% · dHash ${(100*(64-item.dhash_distance)/64).toFixed(1)}%`));const choices=document.createElement('div');choices.className='choices';const label=text('label',' 选择此候选');const check=document.createElement('input');check.type='checkbox';check.value=id;label.prepend(check);choices.append(label,button('移入回收站','recycle',id,card),button('保留两张','keep',id,card));card.append(choices);}else{card.append(picture(id,item.image_id_info,'回收图片'),text('p','移入时间：'+new Date(item.created*1000).toLocaleString()),button('恢复图片','restore',id,card));}card.addEventListener('mouseenter',()=>setHover(card));card.addEventListener('focusin',()=>setHover(card));card.addEventListener('click',()=>setHover(card));el(kind).append(card);}if(!d[kind].length)el(kind).append(text('p',kind==='trash'?'回收站为空':'暂无候选，请从图库检测发起相似图扫描。'));}updateProgress();}catch(e){message(e.message);}finally{dropSkeletons();busy=false;if(btn)btn.disabled=false;}}
// M35：骨架只是首屏占位，无论成功还是失败都不能活过这一次 fetch
function dropSkeletons(){document.querySelectorAll('.sim-skel').forEach(n=>n.remove());['candidates','trash'].forEach(k=>{const box=el(k);if(box)box.removeAttribute('aria-busy');});}
// 键盘快捷键（与 AI 校准页一致）：1=移入回收站 2=保留两张 s=批量回收勾选项
document.addEventListener('keydown',e=>{
  if(e.target.matches('input,textarea,select')||e.ctrlKey||e.metaKey||e.altKey)return;
  if(!hoverCard||!document.contains(hoverCard))return;
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
    const list=candidatesList();if(!list.length)return;
    let idx=hoverCard&&document.contains(hoverCard)?list.indexOf(hoverCard):-1;
    idx=e.key==='ArrowLeft'?Math.max(0,(idx<0?0:idx-1)):Math.min(list.length-1,(idx<0?0:idx+1));
    setHover(list[idx]);list[idx].scrollIntoView({behavior:'smooth',block:'center'});
  }
  else if(e.key==='1')submit('recycle',[hoverCard.dataset.id],hoverCard);
  else if(e.key==='2')submit('keep',[hoverCard.dataset.id],hoverCard);
  else if(e.key==='s'||e.key==='S')submit('recycle',[...el('candidates').querySelectorAll('input:checked')].map(n=>n.value));
});
// 底部固定操作栏：与卡片内按钮同动作同接口（submit），作用于当前 hoverCard
let processed=0;
const candidatesList=()=>[...document.querySelectorAll('#candidates article.sim-item')];
function setHover(card){hoverCard=card;candidatesList().forEach(c=>c.classList.toggle('is-active',c===card));updateProgress();}
function updateProgress(){
  const list=candidatesList();
  const idx=(hoverCard&&document.contains(hoverCard))?list.indexOf(hoverCard):-1;
  el('sim-progress').textContent=list.length?`第 ${idx>=0?idx+1:'–'} / ${list.length} 组 · 已处理 ${processed} 组`:'候选已清空';
  const active=idx>=0;
  el('sim-active').textContent=active?`第 ${idx+1} / ${list.length} 组`:'未选中候选组 · ←/→ 切换';
  el('bar-recycle').disabled=!active;el('bar-keep').disabled=!active;
  const dock=el('sim-actionbar');if(dock)dock.classList.toggle('idle',!active);
}
updateProgress();
el('bar-recycle').onclick=()=>{if(hoverCard&&document.contains(hoverCard))submit('recycle',[hoverCard.dataset.id],hoverCard);};
el('bar-keep').onclick=()=>{if(hoverCard&&document.contains(hoverCard))submit('keep',[hoverCard.dataset.id],hoverCard);};
el('reload').onclick=load;el('bulk').onclick=()=>{const ids=[...el('candidates').querySelectorAll('input:checked')].map(n=>n.value);if(!ids.length){message('请先勾选要批量回收的候选图片');return;}submit('recycle',ids);};
// 静态页拿不到服务端 token：为登出表单补 CSRF 字段
(async()=>{try{const {csrf}=await tgFetch('/admin/csrf');const f=document.querySelector('.logout-form');if(f&&!f.querySelector('input[name=csrf]')){const i=document.createElement('input');i.type='hidden';i.name='csrf';i.value=csrf;f.append(i);}}catch(_){}})();
load();
})();
