if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){});}

(function(){
var currentCat='',currentPage=1,pageSize=60,totalPages=0,allItems=[],loadedIds=new Set(),loading=false,albumLoading=false,noMore=false,lightboxIdx=-1,currentView='grid',autoplay=false,autoplayTimer=null,activeFilterCount=0,favOnly=false,untaggedOnly=false,currentTags=[],currentSearch='',tagList=[];
var $=function(id){return document.getElementById(id)};
var grid=$('imageGrid'),tabs=$('categoryTabs'),gridFooter=$('gridFooter'),loadMoreBtn=$('loadMoreBtn'),gridProgress=$('gridProgress');var tagTabs=$('tagTabs'),tagBar=$('tagBar');var catScrollL=$('catScrollL'),catScrollR=$('catScrollR'),tagScrollL=$('tagScrollL'),tagScrollR=$('tagScrollR');
var lb=$('lightbox'),lbImg=$('lightboxImg'),lbInfo=$('lightboxInfo'),lbPrev=$('lightboxPrev'),lbNext=$('lightboxNext');
lbImg.onerror=function(){lb.classList.remove('lb-loading');if(!lb.hidden)notify('大图加载失败，请稍后重试','error');};
lbImg.onload=function(){lb.classList.remove('lb-loading');};
var bgCat=$('backgroundCategory'),bgMsg=$('bgMessage'),bgBtn=$('randomBackground'),bgRefresh=$('bgRefresh'),bgPauseBtn=$('bgPauseToggle'),bgAutoNote=$('bgAutoNote'),bgPaused=false;
var bgSettings=$('backgroundSettings'),settingsToggle=$('settingsToggle');
var pageBackdrop=$('pageBackdrop');
var filterToggle=$('filterToggle'),filterPanel=$('filterPanel'),filterBadge=$('filterBadge');
var filterChannel=$('filterChannel'),filterMinW=$('filterMinW'),filterMaxW=$('filterMaxW'),filterMinH=$('filterMinH'),filterMaxH=$('filterMaxH'),filterRatio=$('filterRatio'),filterDateFrom=$('filterDateFrom'),filterDateTo=$('filterDateTo');
var filterApply=$('filterApply'),filterReset=$('filterReset'),activeFilters=$('activeFilters');
var albumGrid=$('albumGrid'),viewGridBtn=$('viewGridBtn'),viewAlbumBtn=$('viewAlbumBtn');
var gallerySearch=$('gallerySearch'),gallerySearchButton=$('gallerySearchButton'),gallerySearchClear=$('gallerySearchClear'),searchTimer=null;
function applySearch(){clearTimeout(searchTimer);currentSearch=gallerySearch.value.trim();gallerySearchClear.hidden=!currentSearch;updateFilterCount();syncUrl();if(currentView==='album')loadAlbums();else loadImages(true);}
gallerySearchButton.onclick=applySearch;
gallerySearchClear.onclick=function(){gallerySearch.value='';applySearch();gallerySearch.focus();};
gallerySearch.addEventListener('keydown',function(event){if(event.key==='Enter'){event.preventDefault();applySearch();}});
gallerySearch.addEventListener('input',function(){clearTimeout(searchTimer);searchTimer=setTimeout(applySearch,350);});
function fmtBytes(b){if(!Number.isFinite(b)||b<0)return'\u2014';if(b===0)return'0 B';var u=['B','KB','MB','GB','TB'];var i=Math.min(Math.floor(Math.log(b)/Math.log(1024)),u.length-1);var v=b/Math.pow(1024,i);return(v>=100||i===0?v.toFixed(0):v>=10?v.toFixed(1):v.toFixed(2))+' '+u[i];}
// 轻提示（替代 alert）：success/error/info 三种，3 秒自动消失
function notify(msg,kind){var box=$('toastBox');if(!box){window.uiAlert(msg);return;}var t=document.createElement('div');t.className='ui-toast '+(kind||'info');t.textContent=msg;box.append(t);setTimeout(function(){t.classList.add('out');setTimeout(function(){t.remove();},300);},3000);}
function emptyState(msg){var w=document.createElement('div');w.className='grid-empty ui-empty';var ic=document.createElement('div');ic.className='ui-empty-icon';ic.textContent='🖼️';var p=document.createElement('p');p.textContent=msg;w.append(ic,p);if((currentSearch||(filterChannel&&filterChannel.value)||currentTags.length||favOnly||untaggedOnly||(filterRatio&&filterRatio.value)||(filterDateFrom&&filterDateFrom.value)||(filterDateTo&&filterDateTo.value)||(filterMinW&&filterMinW.value)||(filterMaxW&&filterMaxW.value)||(filterMinH&&filterMinH.value)||(filterMaxH&&filterMaxH.value))&&typeof filterReset!=='undefined'){var b=document.createElement('button');b.type='button';b.className='ui-btn ghost small';b.textContent='清除筛选';b.onclick=function(){filterReset.click();};w.append(b);}return w.outerHTML;}
function gridEmpty(msg){var p=document.createElement('p');p.className='grid-empty';p.textContent=msg;grid.replaceChildren(p);}
// 筛选状态同步到 URL：刷新/分享不丢状态
function syncUrl(){try{var f=currentFilters();var p=new URLSearchParams();if(f.category)p.set('category',f.category);if(f.tag)p.set('tag',f.tag);if(f.favorite)p.set('fav','1');if(f.untagged)p.set('untagged','1');if(f.q)p.set('q',f.q);if(f.channel)p.set('channel',f.channel);if(f.min_width)p.set('min_w',f.min_width);if(f.max_width)p.set('max_w',f.max_width);if(f.min_height)p.set('min_h',f.min_height);if(f.max_height)p.set('max_h',f.max_height);if(f.ratio)p.set('ratio',f.ratio);if(f.date_from)p.set('from',f.date_from);if(f.date_to)p.set('to',f.date_to);var s=p.toString();history.replaceState(null,'',location.pathname+(s?'?'+s:''));}catch(_){}}
function setAuthBadge(state){var el=document.getElementById('authBadge');if(!el)return;if(state==='ok'){el.textContent='会话已认证';el.className='auth-badge auth-ok';}else if(state==='no'){el.textContent='未登录 · 去登录';el.className='auth-badge auth-no';el.onclick=function(){location.href='/admin';};}else{el.textContent='…';el.className='auth-badge auth-unknown';}}
async function api(path,params,options){var u=path,q=[];for(var k in params||{}){q.push(encodeURIComponent(k)+'='+encodeURIComponent(params[k]));}if(q.length)u+='?'+q.join('&');var opt=options||{};var sk='';try{sk=sessionStorage.getItem('tg-api-key')||'';}catch(_){sk='';}if(sk)opt=Object.assign({},opt,{headers:Object.assign({'X-API-Key':sk},opt.headers||{})});var r=await fetch(u,opt);if(!r.ok){var d=await r.json().catch(function(){return{detail:r.statusText}});throw new Error(d.detail||d.msg||'请求失败');}return r.json();}
function buildTabs(cats){tabs.hidden=false;catScrollL.hidden=false;catScrollR.hidden=false;tabs.replaceChildren();var favBtn=document.createElement('button');favBtn.id='favTab';favBtn.className='category-tab fav-tab';favBtn.textContent='\u2605 收藏';favBtn.onclick=function(){favOnly=!favOnly;toggleFavTab();};tabs.append(favBtn);var untagBtn=document.createElement('button');untagBtn.className='category-tab';untagBtn.id='untaggedTab';untagBtn.textContent='未标注';untagBtn.onclick=function(){untaggedOnly=!untaggedOnly;toggleUntaggedTab();};tabs.append(untagBtn);
if(favOnly)favBtn.classList.add('active');
if(untaggedOnly)untagBtn.classList.add('active');
var allBtn=document.createElement('button');allBtn.className='category-tab';allBtn.textContent='全部';allBtn.dataset.cat='';allBtn.onclick=function(){switchCategory('');};tabs.append(allBtn);cats.forEach(function(c){var btn=document.createElement('button');btn.className='category-tab';btn.textContent=c.name+' ('+c.count+')';btn.dataset.cat=c.name;btn.onclick=function(){switchCategory(c.name);};tabs.append(btn);});}
function buildTagTabs(tags){
  if(!tagBar)return;
  tags=tags||[];
  var tg=document.getElementById('tagToggle');
  if(!tags.length){tagBar.hidden=true;if(tg)tg.hidden=true;return;}
  tagBar.hidden=true;
  if(tg){tg.hidden=false;tg.classList.remove('active');
    tg.replaceChildren(document.createTextNode('\u2728 AI 标签 ('+tags.length+') '),makeCaret());}
  tagTabs.replaceChildren();
  var head=document.createElement('span');head.className='tag-tabs-head';head.textContent='\u2728 AI 标签';tagTabs.append(head);
  tags.forEach(function(t){
    var btn=document.createElement('button');
    btn.className='tag-tab'+(currentTags.indexOf(t.tag)>=0?' active':'');
    btn.dataset.tag=t.tag;
    btn.textContent=t.tag;
    var cnt=document.createElement('span');cnt.className='tag-cnt';cnt.textContent=t.count;
    btn.append(cnt);
    btn.onclick=function(){switchTag(t.tag);};
    tagTabs.append(btn);
  });
}
function switchTag(tag){
  var i=currentTags.indexOf(tag);if(i>=0)currentTags.splice(i,1);else currentTags.push(tag);
  buildTagTabs(tagList);syncUrl();
  if(currentView==='album')loadAlbums();else loadImages(true);
}
async function loadTagTabs(){
  try{
    var d=await api('/api/tags',{limit:50});
    // 标签过滤由服务端 config.yaml gallery_tags.hide 控制，这里只取前 12 个
    tagList=(d.data||[]).slice(0,12);
    buildTagTabs(tagList);
  }catch(e){if(tagBar)tagBar.hidden=true;}
}
function toggleFavTab(){var el=document.getElementById('favTab');if(el)el.classList.toggle('active',favOnly);syncUrl();loadImages(true);}
function toggleUntaggedTab(){var el=document.getElementById('untaggedTab');if(el)el.classList.toggle('active',untaggedOnly);syncUrl();loadImages(true);}
function updateActiveTab(cat){Array.from(tabs.children).forEach(function(b){
  if(b.id==='favTab'){b.classList.toggle('active',favOnly);return;}
  if(b.id==='untaggedTab'){b.classList.toggle('active',untaggedOnly);return;}
  b.classList.toggle('active',b.dataset.cat===cat);
});}
function currentFilters(){var f={category:currentCat};var q=currentSearch.trim();if(q)f.q=q;if(filterChannel.value)f.channel=filterChannel.value;if(filterMinW.value)f.min_width=filterMinW.value;if(filterMaxW.value)f.max_width=filterMaxW.value;if(filterMinH.value)f.min_height=filterMinH.value;if(filterMaxH.value)f.max_height=filterMaxH.value;if(filterRatio.value)f.ratio=filterRatio.value;if(filterDateFrom.value)f.date_from=filterDateFrom.value;if(filterDateTo.value)f.date_to=filterDateTo.value;if(favOnly)f.favorite=1;if(untaggedOnly)f.untagged=1;if(currentTags.length)f.tag=currentTags.join(',');return f;}
function updateFilterCount(){var f=currentFilters();var n=0;['q','channel','min_width','max_width','min_height','max_height','ratio','date_from','date_to','favorite','untagged','tag'].forEach(function(k){if(f[k])n++;});activeFilterCount=n;if(n>0){filterBadge.hidden=false;filterBadge.textContent=n;filterToggle.classList.add('active');}else{filterBadge.hidden=true;filterToggle.classList.remove('active');}renderActiveChips();}
function renderActiveChips(){var f=currentFilters();var chips=[];if(f.q)chips.push({label:'搜索: '+f.q,key:'q'});if(f.channel)chips.push({label:'频道: '+f.channel,key:'channel'});var dims=[];if(f.min_width)dims.push('宽≥'+f.min_width);if(f.max_width)dims.push('宽≤'+f.max_width);if(f.min_height)dims.push('高≥'+f.min_height);if(f.max_height)dims.push('高≤'+f.max_height);if(dims.length)chips.push({label:dims.join(' '),key:'dims'});var ratios={landscape:'横图',portrait:'竖图',square:'方形'};if(f.ratio)chips.push({label:'比例: '+(ratios[f.ratio]||f.ratio),key:'ratio'});var dates=[];if(f.date_from)dates.push('从 '+f.date_from);if(f.date_to)dates.push('至 '+f.date_to);if(dates.length)chips.push({label:dates.join(' '),key:'dates'});if(f.tag)chips.push({label:'标签: '+f.tag,key:'tag'});activeFilters.replaceChildren();if(!chips.length){activeFilters.hidden=true;return;}activeFilters.hidden=false;chips.forEach(function(c){var chip=document.createElement('span');chip.className='filter-chip';chip.textContent=c.label;var btn=document.createElement('button');btn.type='button';btn.innerHTML='&times;';btn.title='移除该条件';btn.onclick=function(){removeChip(c.key);};chip.append(btn);activeFilters.append(chip);});if(chips.length){var clearAll=document.createElement('button');clearAll.type='button';clearAll.className='filter-chip ui-clear-all';clearAll.textContent='清除全部';clearAll.title='一键清除全部筛选条件';clearAll.onclick=function(){filterReset.click();};activeFilters.append(clearAll);}}
function removeChip(key){if(key==='q'){currentSearch='';gallerySearch.value='';gallerySearchClear.hidden=true;}else if(key==='channel'){filterChannel.value='';}else if(key==='dims'){filterMinW.value='';filterMaxW.value='';filterMinH.value='';filterMaxH.value='';}else if(key==='ratio'){filterRatio.value='';}else if(key==='dates'){filterDateFrom.value='';filterDateTo.value='';}else if(key==='tag'){currentTags=[];if(typeof buildTagTabs==='function')buildTagTabs(tagList);}updateFilterCount();syncUrl();loadImages(true);}
var MEDIA_RETRY_BASE_MS=2000,MEDIA_RETRY_LIMIT=2;
function mediaUrl(value){if(!value)return '';try{var u=new URL(value,location.href);return u.pathname+u.search+u.hash;}catch(_){return value;}}
function setImageSource(img,src){img._mediaToken=(img._mediaToken||0)+1;img.src=mediaUrl(src);}
function imageLoaded(card,img,item){card.classList.remove('loading','img-error');correctRatio(card,img,item);}
function imageFailed(card,img){card.classList.remove('loading');card.classList.add('img-error');queueMasonryLayout();}
function mediaDelay(attempt){return Math.round(MEDIA_RETRY_BASE_MS*Math.pow(2,attempt)*(.75+Math.random()*.5));}
function waitForImage(img,token){return new Promise(function(resolve){
  var previousLoad=img.onload,previousError=img.onerror,done=false;
  function finish(ok){if(done)return;done=true;img.onload=previousLoad;img.onerror=previousError;if(ok&&previousLoad)previousLoad();resolve(ok);}
  img.onload=function(){if(token===img._mediaToken)finish(true);};
  img.onerror=function(){if(token===img._mediaToken)finish(false);};
});}
async function refreshGalleryMedia(item){var d=await api('/api/gallery/media',{id:item.id});if(d.data){item.url=d.data.url;item.thumbnail_url=d.data.thumbnail_url;}}
async function recoverImage(card,img,item){
  if(img._mediaRecovering)return;
  img._mediaRecovering=true;card.classList.remove('img-error');card.classList.add('loading');
  try{
    for(var attempt=0;attempt<MEDIA_RETRY_LIMIT;attempt++){
      await new Promise(function(resolve){setTimeout(resolve,mediaDelay(attempt));});
      if(card.isConnected===false)return;
      if(attempt===1){try{await refreshGalleryMedia(item);}catch(_){}}
      setImageSource(img,item.thumbnail_url||item.url);
      var loaded=await waitForImage(img,img._mediaToken);
      if(loaded)return;
      if(card.isConnected===false)return;
    }
    try{await refreshGalleryMedia(item);}catch(_){}
    if(card.isConnected===false)return;
    setImageSource(img,item.url);
    if(await waitForImage(img,img._mediaToken))return;
  }catch(_){}
  finally{img._mediaRecovering=false;}
  imageFailed(card,img);
}
function retryImage(card,img,item){return recoverImage(card,img,item);}
function renderItems(items){if(!items.length)return;items.forEach(function(item){
  var card=document.createElement('div');card.className='image-card loading'+(item.favorite?' faved':'');
  // 瀑布流：按原始宽高比预留空间；DB 缺失时回退 4/5，图片加载后校正
  var ratio=(item.width&&item.height)?(item.width/item.height):(4/5);
  card.style.aspectRatio=String(ratio);
  var img=document.createElement('img');img.loading='lazy';img.alt=item.filename||'';
  var mediaToken=(img._mediaToken||0)+1;img._mediaToken=mediaToken;
  img.onload=function(){imageLoaded(card,img,item);};
  img.onerror=function(){if(img._mediaToken!==mediaToken)return;recoverImage(card,img,item);};
  img.src=mediaUrl(item.thumbnail_url||item.url);
  card.dataset.id=String(item.id);card._item=item;card.tabIndex=0;card.setAttribute('role','button');
  card.setAttribute('aria-label',(item.filename||'图片')+(item.favorite?'（已收藏）':''));
  card.onclick=function(){if(card.classList.contains('img-error')){retryImage(card,img,item);return;}if(selMode){toggleSel(item,card);}else{openLightbox(allItems.indexOf(item));}};
  card.onkeydown=function(ev){if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();card.click();}};
  var favBtn=document.createElement('button');favBtn.className='fav-btn'+(item.favorite?' on':'');favBtn.title=item.favorite?'取消收藏':'收藏';favBtn.setAttribute('aria-label',favBtn.title);favBtn.textContent=item.favorite?'\u2605':'\u2606';favBtn.onclick=function(ev){ev.stopPropagation();toggleFav(item,card,favBtn);};
  var tagBtn=document.createElement('button');tagBtn.className='tag-btn';tagBtn.title='编辑标签';tagBtn.setAttribute('aria-label','编辑标签');tagBtn.textContent='✎';tagBtn.onclick=function(ev){ev.stopPropagation();openTagModal(item,card);};
  // 悬浮信息层：尺寸/频道 + 标签 chips
  var overlay=document.createElement('div');overlay.className='m-overlay';
  var meta=document.createElement('div');meta.className='card-meta';
  var dims='';if(item.width&&item.height)dims=item.width+'×'+item.height+' · ';
  meta.textContent=dims+(item.channel||'')+(item.created_at?' · '+String(item.created_at).slice(0,16):'');
  var tagsBox=document.createElement('div');tagsBox.className='card-tags';
  overlay.append(meta,tagsBox);
  card.append(img,favBtn,tagBtn,overlay);
  refreshCardTags(card,item);
  grid.append(card);
});queueMasonryLayout(true);}
var _tagModalEl=null;
function closeTagModal(){if(!_tagModalEl||!_tagModalEl.classList.contains('open'))return;_tagModalEl.classList.remove('open');if(_tagModalEl._trap){_tagModalEl._trap();_tagModalEl._trap=null;}var rf=_tagModalEl._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}_tagModalEl._returnFocus=null;}
function openTagModal(item,card){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('input').value='';_tagModalEl.querySelector('.tm-title').textContent='编辑标签 #'+item.id;_tagModalEl._item=item;_tagModalEl._card=card;_tagModalEl._batch=false;_tagModalEl._mode='set';renderTmCurrent(item.tags);_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});setTimeout(function(){_tagModalEl.querySelector('input').focus();},30);}
function openSelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量添加标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
function renderTmCurrent(tags){var box=_tagModalEl.querySelector('.tm-current');if(!box)return;box.innerHTML='';var parts=String(tags||'').split(',').map(function(s){return s.trim();}).filter(Boolean);if(!parts.length){box.style.display='none';return;}box.style.display='';var label=document.createElement('span');label.className='tm-cur-label';label.textContent='当前标签：';box.append(label);parts.forEach(function(t){var c=document.createElement('span');c.className='tm-chip';c.textContent=t;var x=document.createElement('button');x.className='tm-chip-x';x.type='button';x.textContent='×';x.title='删除标签 '+t;x.onclick=function(ev){ev.stopPropagation();removeSingleTag(t);};c.append(x);box.append(c);});}
function removeSingleTag(tag){var item=_tagModalEl._item;if(!item)return;postTags({id:item.id,tags:tag,mode:'remove'}).then(function(d){item.tags=d.data.tags||'';renderTmCurrent(item.tags);if(_tagModalEl._card)refreshCardTags(_tagModalEl._card,item);}).catch(function(e){notify('删除标签失败：'+e.message,'error');});}
function openSelDelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量删除标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._mode='remove';var box=_tagModalEl.querySelector('.tm-current');if(box)box.style.display='none';_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
function galleryWrite(path,payload){return fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},body:JSON.stringify(payload)}).then(async function(r){var d=await r.json();if(!r.ok)throw new Error(d.detail||'操作失败');return d;});}
function postTags(payload){return galleryWrite('/api/gallery/tags',payload);}
function buildTagModal(){
  _tagModalEl=document.createElement('div');_tagModalEl.className='tag-modal';
  _tagModalEl.innerHTML='<div class="tag-modal-box" role="dialog" aria-modal="true" aria-labelledby="tmTitle"><h4 class="tm-title" id="tmTitle">编辑标签</h4><p class="tm-hint">逗号分隔多个标签，如：黑丝,美乳</p><div class="tm-current"></div><input type="text" placeholder="输入标签，逗号分隔"><div class="tm-actions"><button class="tm-cancel">取消</button><button class="tm-save">保存</button></div></div>';
  _tagModalEl.querySelector('.tm-cancel').onclick=closeTagModal;
  _tagModalEl.onclick=function(ev){if(ev.target===_tagModalEl)closeTagModal();};
  _tagModalEl.querySelector('.tm-save').onclick=function(){
    var saveBtn=_tagModalEl.querySelector('.tm-save');
    var mode=_tagModalEl._mode||'set';
    var val=_tagModalEl.querySelector('input').value.split(',').map(function(s){return s.trim();}).filter(Boolean).join(',');
    if(!val){closeTagModal();return;}
    if(_tagModalEl._batch){
      var ids=_tagModalEl._batchIds;
      if(!ids.length){closeTagModal();return;}
      saveBtn.disabled=true;saveBtn.textContent='处理中...';
      // allSettled：部分失败时如实汇报成功/失败数量，不整批报错
      Promise.allSettled(ids.map(function(id){return postTags({id:id,tags:val,mode:mode});})).then(function(rs){
        var ok=rs.filter(function(r){return r.status==='fulfilled';}).length,fail=rs.length-ok;
        saveBtn.disabled=false;saveBtn.textContent='保存';_tagModalEl._batch=false;_tagModalEl._mode='set';
        if(!ok){notify('操作失败'+(fail?'（'+fail+' 张）':''),'error');return;}
        if(fail)notify((mode==='remove'?'删除':'添加')+'标签：成功 '+ok+' 张，失败 '+fail+' 张','error');
        else notify(mode==='remove'?'已为 '+ok+' 张图片删除标签':'已为 '+ok+' 张图片添加标签','success');
        closeTagModal();setSelMode(false);loadImages(true);
      });
      return;
    }
    var item=_tagModalEl._item,card=_tagModalEl._card;
    postTags({id:item.id,tags:val,mode:mode}).then(function(d){item.tags=d.data.tags||'';refreshCardTags(card,item);closeTagModal();}).catch(function(e){notify('操作失败：'+e.message,'error');});
  };
  document.body.appendChild(_tagModalEl);
}
document.addEventListener('keydown',function(ev){if(ev.key==='Escape')closeTagModal();});
function refreshCardTags(card,item){var box=card.querySelector('.card-tags');if(!box)return;box.replaceChildren();if(!item.tags)return;item.tags.split(',').forEach(function(t){if(!t)return;var s=document.createElement('span');s.className='card-tag';s.textContent=t;s.onclick=function(ev){ev.stopPropagation();gallerySearch.value=t;applySearch();};box.append(s);});}
/* ---------- 瀑布流布局（保序 grid row-span 方案） ---------- */
/* M16：每帧最多排一次。以前每张图 onload 都会「同步排一遍 + rAF 一次 + 200ms 一次」，
   一页 60 张就是 180 次全量遍历，读到的是同一份容器尺寸，写的却是全部卡片。
   现在：容器尺寸每趟只读一次，跨度没变的卡片不再重写，`urgent` 才在渲染帧内先排一次。 */
var MASONRY_GAP_FALLBACK=12,masonryRaf=0,masonryTimer=0;
function layoutMasonry(){
  if(currentView!=='grid'||!grid)return;
  var cs=getComputedStyle(grid);
  var cols=cs.gridTemplateColumns.split(' ').filter(Boolean).length;
  if(!cols)return;
  // 列间距来自 CSS：桌面是 --space-3，移动端是 --space-2，JS 里再写死 12 就会错位
  var gap=parseFloat(cs.columnGap);
  if(!(gap>=0))gap=MASONRY_GAP_FALLBACK;
  var colW=(grid.clientWidth-(cols-1)*gap)/cols;
  if(colW<=0)return;
  Array.prototype.forEach.call(grid.querySelectorAll('.image-card'),function(c){
    var ratio=parseFloat(c.style.aspectRatio)||0.8;
    // grid-auto-rows:1px 且无行间距 → span 数即像素高度，外加一个列间距作留白
    var span='span '+Math.max(2,Math.ceil(colW/ratio+gap));
    if(c.style.gridRowEnd!==span)c.style.gridRowEnd=span;
  });
}
function queueMasonryLayout(urgent){
  if(urgent){
    // 刚追加的卡片默认只占 1px 行，必须在渲染帧内先排一次，否则会闪一下塌陷
    try{layoutMasonry();}catch(_){}
    // 200ms 兜底只在 urgent 时装：标签页被遮挡时 Chromium 暂停 rAF，
    // setTimeout 不受暂停影响，批量操作后 span 不会缺失。
    if(!masonryTimer)masonryTimer=setTimeout(function(){masonryTimer=0;try{layoutMasonry();}catch(_){}},200);
  }
  if(masonryRaf)return;
  masonryRaf=requestAnimationFrame(function(){masonryRaf=0;try{layoutMasonry();}catch(_){}});
}
window.addEventListener('resize',function(){queueMasonryLayout();});
function correctRatio(card,img,item){
  // DB 宽高缺失时用加载后的真实尺寸校正一次
  if(!(item.width&&item.height)&&img.naturalWidth&&img.naturalHeight){
    card.style.aspectRatio=String(img.naturalWidth/img.naturalHeight);
  }
  queueMasonryLayout();
}
function toggleFav(item,card,btn){var fav=item.favorite?0:1;galleryWrite('/api/gallery/favorite',{id:item.id,favorite:fav}).then(function(){item.favorite=fav;if(btn){btn.classList.toggle('on',!!fav);btn.textContent=fav?'\u2605':'\u2606';btn.title=fav?'取消收藏':'收藏';}if(card)card.classList.toggle('faved',!!fav);if(favOnly&&!fav){if(card)card.remove();}}).catch(function(e){notify('操作失败: '+e.message,'error');});}
var selMode=false,selSet=new Set(),selToggle=$('selToggle'),selBar=$('selBar'),selCount=$('selCount'),selDelete=$('selDelete'),selCancel=$('selCancel'),selTag=$('selTag'),selDelTag=$('selDelTag'),selFav=$('selFav'),selUnfav=$('selUnfav');
async function batchFavorite(fav){
  if(!selSet.size)return;
  var ids=Array.from(selSet);
  selFav.disabled=selUnfav.disabled=true;
  try{
    // allSettled：部分失败时如实汇报成功/失败数量
    var results=await Promise.allSettled(ids.map(function(id){return galleryWrite('/api/gallery/favorite',{id:id,favorite:fav});}));
    var okSet=new Set(ids.filter(function(id,i){return results[i].status==='fulfilled';}));
    var failed=ids.length-okSet.size;
    Array.from(grid.children).forEach(function(c){
      var it=c._item;
      if(it&&okSet.has(it.id)){it.favorite=fav;c.classList.toggle('faved',!!fav);var b=c.querySelector('.fav-btn');if(b){b.classList.toggle('on',!!fav);b.textContent=fav?'★':'☆';b.title=fav?'取消收藏':'收藏';}}
    });
    if(failed)notify('已'+(fav?'收藏':'取消收藏')+' '+okSet.size+' 张，失败 '+failed+' 张','error');
    else notify('已'+(fav?'收藏':'取消收藏')+' '+okSet.size+' 张','success');
    if(okSet.size){
      if(favOnly&&!fav){Array.from(grid.children).forEach(function(c){var it=c._item;if(it&&okSet.has(it.id))c.remove();});}
      setSelMode(false);
    }
  }finally{selFav.disabled=selUnfav.disabled=false;}
}
if(selFav)selFav.addEventListener('click',function(){batchFavorite(1);});
if(selUnfav)selUnfav.addEventListener('click',function(){batchFavorite(0);});
function setSelMode(on){selMode=on;if(!on)selSet.clear();document.body.classList.toggle('sel-mode',on);if(selBar)selBar.hidden=false;var sa=document.getElementById('selActions');if(sa)sa.hidden=!on;if(selToggle){selToggle.classList.toggle('active',on);selToggle.textContent=on?'完成':'☑ 批量管理';}updateSelCount();if(!on)Array.from(grid.children).forEach(function(c){c.classList.remove('sel');});}
function toggleSel(item,card){if(selSet.has(item.id)){selSet.delete(item.id);card.classList.remove('sel');}else{selSet.add(item.id);card.classList.add('sel');}updateSelCount();}
function updateSelCount(){if(selCount)selCount.textContent='已选 '+selSet.size+' 张';}
var selDrag=false,selDragTimer=null,selDragBox=null,selDragStart=null,justDragged=false;
function gridPDown(ev){if(ev.pointerType!=='mouse'||ev.button!==0)return;var t=ev.target;if(t.closest&&t.closest('a,button,input,textarea,.fav-btn,.tag-btn,.card-tags,.sel-bar,.category-tab,.tag-tab'))return;selDragStart={x:ev.clientX,y:ev.clientY};selDragTimer=setTimeout(function(){selDrag=true;justDragged=true;try{grid.setPointerCapture(ev.pointerId);}catch(_){}if(!selMode)setSelMode(true);document.body.classList.add('sel-dragging');if(!selDragBox){selDragBox=document.createElement('div');selDragBox.className='sel-drag-box';document.body.append(selDragBox);}moveSelDrag(ev.clientX,ev.clientY);},250);}
function moveSelDrag(x,y){var s=selDragStart;if(!selDragBox||!s)return;var l=Math.min(s.x,x),t=Math.min(s.y,y);selDragBox.style.left=l+'px';selDragBox.style.top=t+'px';selDragBox.style.width=Math.abs(x-s.x)+'px';selDragBox.style.height=Math.abs(y-s.y)+'px';}
function gridPMove(ev){if(selDrag)moveSelDrag(ev.clientX,ev.clientY);}
function gridPUp(ev){if(selDragTimer){clearTimeout(selDragTimer);selDragTimer=null;}if(selDrag&&selDragStart){var s=selDragStart;var l=Math.min(s.x,ev.clientX),t=Math.min(s.y,ev.clientY),r=Math.max(s.x,ev.clientX),b=Math.max(s.y,ev.clientY);if(selDragBox){selDragBox.remove();selDragBox=null;}Array.from(grid.children).forEach(function(card){if(!card._item)return;var cr=card.getBoundingClientRect();if(cr.right>l&&cr.left<r&&cr.bottom>t&&cr.top<b){selSet.add(card._item.id);card.classList.add('sel');}});updateSelCount();selDrag=false;selDragStart=null;document.body.classList.remove('sel-dragging');setTimeout(function(){justDragged=false;},0);}else{selDragStart=null;}}
grid.addEventListener('pointerdown',gridPDown);grid.addEventListener('pointermove',gridPMove);grid.addEventListener('pointerup',gridPUp);grid.addEventListener('pointercancel',gridPUp);
document.addEventListener('click',function(ev){if(justDragged){ev.stopPropagation();ev.preventDefault();justDragged=false;}},true);
if(selToggle)selToggle.addEventListener('click',function(){setSelMode(!selMode);});
if(selCancel)selCancel.addEventListener('click',function(){setSelMode(false);});
if(selTag)selTag.addEventListener('click',function(){if(!selSet.size){notify('请先选择图片','info');return;}openSelTagModal();});
if(selDelTag)selDelTag.addEventListener('click',function(){if(!selSet.size){notify('请先选择图片','info');return;}openSelDelTagModal();});
if(selDelete)selDelete.addEventListener('click',async function(){
  if(!selSet.size)return;
  var ids=Array.from(selSet);
  var _f=currentFilters?currentFilters():null;var _tag=_f?String(_f.tag||'').trim():'';var _warn=_tag?('将从整个图库删除（移入回收站），不仅是移出「'+_tag+'」标签。'):'删除后移入回收站，7 天内可在管理端恢复。';if(!await uiConfirm('确定删除选中的 '+ids.length+' 张图片？\\n'+_warn,{danger:true}))return;
  selDelete.disabled=true;selDelete.textContent='删除中...';
  (function(){return fetch('/api/gallery/delete',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},body:JSON.stringify({ids:ids})});})()
  .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})
  .then(function(d){selDelete.disabled=false;selDelete.textContent='删除选中';
    if(d.data&&d.data.ok&&d.data.ok.length){var okSet=new Set(d.data.ok.map(String));allItems=allItems.filter(function(it){return !okSet.has(String(it.id));});Array.from(grid.children).forEach(function(c){var id=c.dataset.id;if(id&&okSet.has(id))c.remove();});setSelMode(false);notify('已删除 '+d.data.ok.length+' 张'+(d.data.failed&&d.data.failed.length?('，失败 '+d.data.failed.length+' 张'):''),'success');}
    else{notify('删除失败','error');}
  }).catch(function(e){selDelete.disabled=false;selDelete.textContent='删除选中';notify('操作失败: '+e.message,'error');});
});
function renderAlbums(groups){albumGrid.replaceChildren();grid.hidden=true;albumGrid.hidden=false;if(!groups.length){albumGrid.innerHTML='<p class="grid-empty">没有匹配的相册</p>';return;}groups.forEach(function(g){var card=document.createElement('div');card.className='album-card';card.onclick=function(){enterAlbum(g);};var cover=document.createElement('div');cover.className='album-cover';var img=document.createElement('img');img.loading='lazy';img.src=mediaUrl(g.cover);img.alt=g.name;img.onerror=function(){cover.innerHTML='<div class="no-cover">无封面</div>';};cover.append(img);var badge=document.createElement('span');badge.className='count-badge';badge.textContent=g.count+' 张';cover.append(badge);var info=document.createElement('div');info.className='album-info';var name=document.createElement('strong');name.textContent=g.name;var sub=document.createElement('small');sub.textContent=g.group_by==='date'?'按日期':'来源频道';info.append(name,sub);card.append(cover,info);albumGrid.append(card);});}
function enterAlbum(g){if(g.group_by==='date'){filterDateFrom.value=g.key;filterDateTo.value=g.key;}else{filterChannel.value=g.key;}updateFilterCount();setView('grid');loadImages(true);}
function setView(v){currentView=v;if(v==='album'){viewGridBtn.classList.remove('active');viewAlbumBtn.classList.add('active');viewGridBtn.setAttribute('aria-pressed','false');viewAlbumBtn.setAttribute('aria-pressed','true');loadAlbums();}else{viewAlbumBtn.classList.remove('active');viewGridBtn.classList.add('active');viewAlbumBtn.setAttribute('aria-pressed','false');viewGridBtn.setAttribute('aria-pressed','true');albumGrid.hidden=true;grid.hidden=false;loadImages(true);}}
var albumRequestId=0,albumAbort=null;
async function loadAlbums(){
  if(albumAbort)albumAbort.abort();
  var requestId=++albumRequestId;albumAbort=new AbortController();albumLoading=true;
  albumGrid.textContent='正在加载相册...';
  try{var f=currentFilters();var d=await api('/api/gallery/groups',{category:f.category,q:f.q||'',group_by:'channel'},{signal:albumAbort.signal});
    if(requestId===albumRequestId&&currentView==='album')renderAlbums(d.groups);
  }catch(e){if(requestId===albumRequestId&&e.name!=='AbortError')albumGrid.textContent='加载失败: '+(e.message||'');}
  finally{if(requestId===albumRequestId)albumLoading=false;}
}
var imageRequestId=0,imageAbort=null;
async function loadImages(reset){
  if(!reset&&(loading||noMore))return;
  if(reset&&imageAbort)imageAbort.abort();
  var requestId=++imageRequestId;
  imageAbort=new AbortController();
  loading=true;
  if(reset){grid.replaceChildren();allItems=[];loadedIds.clear();noMore=false;currentPage=1;gridFooter.hidden=true;}
  loadMoreBtn.disabled=true;loadMoreBtn.textContent='加载中...';
  try{
    var f=currentFilters();f.page=currentPage;f.page_size=pageSize;
    var d=await api('/api/gallery',f,{signal:imageAbort.signal});
    if(requestId!==imageRequestId||currentView!=='grid')return;
    totalPages=d.pages||0;
    var newItems=[];
    (d.items||[]).forEach(function(it){var id=it.file_id||it.id;if(!loadedIds.has(id)){loadedIds.add(id);newItems.push(it);allItems.push(it);}});
    if(reset&&newItems.length===0){
  grid.innerHTML=emptyState(favOnly?'暂无收藏图片，点击卡片右上角 ★ 收藏':(untaggedOnly?'暂无未标注图片':(currentTags.length?'没有符合标签的图片':'没有符合条件的图片')));
  noMore=true;
}
    else{renderItems(newItems);setAuthBadge('ok');}
    if(currentPage>=totalPages||(d.items||[]).length===0){noMore=true;gridFooter.hidden=true;}
    else{loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载更多';gridFooter.hidden=false;gridProgress.textContent='第 '+currentPage+' / '+totalPages+' 页 · 已加载 '+allItems.length+' 张';currentPage++;}
  }catch(e){
    if(requestId!==imageRequestId||e.name==='AbortError')return;
    if(reset){gridEmpty('加载失败: '+(e.message||''));}
    loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载失败，重试';
  }finally{if(requestId===imageRequestId)loading=false;}
}
function loadNext(){if(!loading&&!noMore)loadImages(false);}
function switchCategory(cat){currentCat=cat;updateActiveTab(cat);updateFilterMeta();syncUrl();if(favOnly){loadImages(true);}else if(currentView==='album'){loadAlbums();}else{loadImages(true);}}
var metaRequestId=0;
async function updateFilterMeta(){var requestId=++metaRequestId;try{var d=await api('/api/gallery/meta',{category:currentCat});if(requestId!==metaRequestId)return;var prev=filterChannel.value;filterChannel.replaceChildren();var o0=document.createElement('option');o0.value='';o0.textContent='全部频道';filterChannel.append(o0);(d.channels||[]).forEach(function(c){var o=document.createElement('option');o.value=c.key;o.textContent=c.name+' ('+c.count+')';filterChannel.append(o);});if(prev)filterChannel.value=prev;if(d.date_min){filterDateFrom.min=d.date_min;filterDateFrom.max=d.date_max;filterDateTo.min=d.date_min;filterDateTo.max=d.date_max;}}catch(_){}}
function openLightbox(idx){lightboxIdx=idx;var item=allItems[idx];if(!item)return;lb.classList.add('lb-loading');lbImg.src=mediaUrl(item.url);if(lbImg.complete&&lbImg.naturalWidth>0)lb.classList.remove('lb-loading');lbImg.alt=(item.filename||item.file_path||'图片')+'，'+(item.width||'?')+'×'+(item.height||'?');lb.setAttribute('aria-label','图片查看：第 '+(idx+1)+' / '+allItems.length+' 张');lbInfo.replaceChildren();var lbT1=document.createElement('b');lbT1.textContent=item.filename||item.file_path||'';lbInfo.append(lbT1);var lbT2=document.createElement('span');lbT2.className='lb-meta';lbT2.textContent=[item.category,item.channel,item.created_at?String(item.created_at).slice(0,16):''].filter(Boolean).join(' · ');lbInfo.append(lbT2);var lbTagBox=document.createElement('span');lbTagBox.className='lb-tags';String(item.tags||'').split(',').forEach(function(tg){tg=tg.trim();if(!tg)return;var c=document.createElement('span');c.className='ui-chip lb-tag';c.textContent=tg;lbTagBox.append(c);});if(lbTagBox.childNodes.length)lbInfo.append(lbTagBox);lbInfo.title=item.filename||item.file_path||'';lbCounter.textContent=(idx+1)+' / '+allItems.length;var lbMetaEl=document.getElementById('lightboxMeta');if(lbMetaEl)lbMetaEl.textContent=[item.channel,(item.width||'?')+'×'+(item.height||'?'),(idx+1)+' / '+allItems.length].filter(Boolean).join(' · ');var lbOpen=document.getElementById('lightboxOpen');if(lbOpen){lbOpen.href=mediaUrl(item.url);lbOpen.hidden=!item.url;}updateLightboxFav();lb.hidden=false;lbPrev.style.visibility=idx>0?'visible':'hidden';lbNext.style.visibility=idx<allItems.length-1?'visible':'hidden';document.body.style.overflow='hidden';lb._returnFocus=document.activeElement;lb._trap=window.uiTrapFocus(lb,{restore:false});var c=lb.querySelector('.lightbox-close');if(c)c.focus();if(autoplay)startAutoplay();}
function closeLightbox(){lb.hidden=true;lbImg.src='';lbImg.alt='';lbInfo.textContent='';lbCounter.textContent='';lb.classList.remove('lb-loading');var lbMetaEl=document.getElementById('lightboxMeta');if(lbMetaEl)lbMetaEl.textContent='';var lbOpen=document.getElementById('lightboxOpen');if(lbOpen)lbOpen.hidden=true;lightboxIdx=-1;document.body.style.overflow='';stopAutoplay();lbPlay.textContent='\u25B6';if(lb._trap){lb._trap();lb._trap=null;}var rf=lb._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}lb._returnFocus=null;}
function navLightbox(dir){var n=lightboxIdx+dir;if(n>=0&&n<allItems.length)openLightbox(n);}
function startAutoplay(){stopAutoplay();if(autoplay&&allItems.length>1)autoplayTimer=setTimeout(function(){navLightbox(1);},4000);}
function stopAutoplay(){clearTimeout(autoplayTimer);autoplayTimer=null;}
function toggleAutoplay(){autoplay=!autoplay;lbPlay.textContent=autoplay?'\u275A\u275A':'\u25B6';lbPlay.title=autoplay?'暂停播放':'自动播放';if(autoplay)startAutoplay();else stopAutoplay();}
function toggleFullscreen(){if(document.fullscreenElement){document.exitFullscreen().catch(function(){});}else{document.documentElement.requestFullscreen().catch(function(){});}}
lb.onclick=function(e){if(e.target===lb)closeLightbox();};
/* 靛夜 2.0 R2：移动端左右滑动切图——横向位移 > 50px 且 > 纵向 1.5 倍，不干扰纵向滚动 */
var lbTouchStart=null;
lb.addEventListener('touchstart',function(e){if(lb.hidden)return;var t=e.changedTouches[0];lbTouchStart={x:t.clientX,y:t.clientY};},{passive:true});
lb.addEventListener('touchend',function(e){
  if(lb.hidden||!lbTouchStart)return;
  var t=e.changedTouches[0];
  var dx=t.clientX-lbTouchStart.x,dy=t.clientY-lbTouchStart.y;
  lbTouchStart=null;
  if(Math.abs(dx)>50&&Math.abs(dx)>Math.abs(dy)*1.5){navLightbox(dx<0?1:-1);}
},{passive:true});
document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!lb.hidden)closeLightbox();if(e.key==='ArrowLeft'&&!lb.hidden)navLightbox(-1);if(e.key==='ArrowRight'&&!lb.hidden)navLightbox(1);if((e.key==='f'||e.key==='F')&&!lb.hidden){e.preventDefault();toggleLightboxFav();}if(e.key===' '&&!lb.hidden){e.preventDefault();toggleAutoplay();}});
loadMoreBtn.addEventListener('click',function(){if(!loading&&!noMore)loadImages(false);});
if('IntersectionObserver' in window){
  var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting&&!loading&&!noMore)loadNext();});},{rootMargin:'700px 0px'});
  io.observe(loadMoreBtn);
}
var backTop=$('backTop');
window.addEventListener('scroll',function(){if(backTop)backTop.hidden=window.scrollY<800;},{passive:true});
if(backTop)backTop.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'});});
catScrollL.addEventListener('click',function(){tabs.scrollBy({left:-260,behavior:'smooth'});});
catScrollR.addEventListener('click',function(){tabs.scrollBy({left:260,behavior:'smooth'});});
tagScrollL.addEventListener('click',function(){tagTabs.scrollBy({left:-260,behavior:'smooth'});});
tagScrollR.addEventListener('click',function(){tagTabs.scrollBy({left:260,behavior:'smooth'});});

filterToggle.addEventListener('click',function(){filterPanel.classList.toggle('open');filterToggle.setAttribute('aria-expanded',filterPanel.classList.contains('open')?'true':'false');});
filterApply.addEventListener('click',function(){updateFilterCount();syncUrl();filterPanel.classList.remove('open');filterToggle.setAttribute('aria-expanded','false');loadImages(true);});
filterReset.addEventListener('click',function(){filterChannel.value='';filterMinW.value='';filterMaxW.value='';filterMinH.value='';filterMaxH.value='';filterRatio.value='';filterDateFrom.value='';filterDateTo.value='';updateFilterCount();syncUrl();filterPanel.classList.remove('open');loadImages(true);});
viewGridBtn.addEventListener('click',function(){if(currentView!=='grid')setView('grid');});
viewAlbumBtn.addEventListener('click',function(){if(currentView!=='album')setView('album');});
function setBgMsg(t,k){bgMsg.textContent=t;bgMsg.className='hint '+(k||'');}
async function randomBg(show){if(!bgCat.value){if(show)setBgMsg('请先选择背景分类','error');return;}bgBtn.disabled=true;if(show)setBgMsg('正在更换...');try{var d=await api('/api/image',{type:bgCat.value});var bgUrl=mediaUrl(d.data.url);var pre=new Image();await new Promise(function(ok,fail){pre.onload=ok;pre.onerror=function(){fail(new Error('加载失败'));};pre.src=bgUrl;});pageBackdrop.style.backgroundImage='url("'+bgUrl.replaceAll('"','%22')+'")';pageBackdrop.classList.add('visible');sessionStorage.setItem('gallery-bg-cat',bgCat.value);if(show)setBgMsg('已更换','success');}catch(e){if(show)setBgMsg(e.message,'error');}finally{bgBtn.disabled=false;scheduleBg();}}
var bgTimer=null;
function scheduleBg(){clearTimeout(bgTimer);if(!bgCat.value||bgPaused)return;bgTimer=setTimeout(function(){if(document.hidden){scheduleBg();return;}randomBg(false);},15000+Math.random()*15000);}
function updateBgPause(){bgPauseBtn.textContent=bgPaused?'\u25B6':'\u275A\u275A';bgPauseBtn.title=bgPaused?'继续自动切换':'暂停自动切换';bgAutoNote.textContent=bgPaused?'已暂停自动切换（点击 ▶ 继续）':'背景每 15-30 秒自动切换';if(!bgPaused)scheduleBg();}
bgRefresh.onclick=loadCategories;bgBtn.onclick=function(){randomBg(true);};
bgPauseBtn.onclick=function(){bgPaused=!bgPaused;if(!bgPaused)randomBg(false);else clearTimeout(bgTimer);updateBgPause();};
bgCat.onchange=function(){sessionStorage.setItem('gallery-bg-cat',bgCat.value);randomBg(true);};
function setSettingsOpen(o){bgSettings.hidden=!o;settingsToggle.setAttribute('aria-expanded',String(o));}
settingsToggle.onclick=function(e){e.stopPropagation();setSettingsOpen(bgSettings.hidden);};
bgSettings.onclick=function(e){e.stopPropagation();};
document.addEventListener('click',function(){setSettingsOpen(false);});
var lbPlay=$('lightboxPlay'),lbCounter=$('lightboxCounter'),lbFav=$('lightboxFav');
function updateLightboxFav(){var item=allItems[lightboxIdx];if(lbFav&&item){lbFav.textContent=item.favorite?'★':'☆';lbFav.classList.toggle('on',!!item.favorite);lbFav.title=item.favorite?'取消收藏 (F)':'收藏 (F)';}}
function toggleLightboxFav(){var item=allItems[lightboxIdx];if(!item)return;var fav=item.favorite?0:1;galleryWrite('/api/gallery/favorite',{id:item.id,favorite:fav}).then(function(){item.favorite=fav;updateLightboxFav();var card=Array.from(grid.children).find(function(c){return c._item===item;});if(card){card.classList.toggle('faved',!!fav);var b=card.querySelector('.fav-btn');if(b){b.classList.toggle('on',!!fav);b.textContent=fav?'★':'☆';}}notify(fav?'已收藏':'已取消收藏','success');}).catch(function(e){notify('操作失败: '+e.message,'error');});}
async function loadCategories(){try{var d=await api('/api/stats/analytics',{days:14});var cats=d.categories;bgCat.replaceChildren();bgCat.add(new Option('全部分类',''));cats.forEach(function(c){bgCat.add(new Option(c.name+' \u00b7 '+c.count.toLocaleString()+'张 \u00b7 '+fmtBytes(c.size_bytes),c.name));});bgCat.disabled=false;buildTabs(cats);updateFilterMeta();if(cats.length>0){if(!currentCat){switchCategory('');}else{updateActiveTab(currentCat);if(currentView==='album')loadAlbums();else loadImages(true);}}else{grid.innerHTML=emptyState('图库中还没有分类');gridFooter.hidden=true;}setBgMsg(cats.length+' 个分类已加载','success');var saved=sessionStorage.getItem('gallery-bg-cat');if(saved&&cats.some(function(c){return c.name===saved;})){bgCat.value=saved;randomBg(false);}}catch(e){setBgMsg(e.message,'error');var m=e.message||'';if(/登录|API Key/.test(m)){setAuthBadge('no');grid.innerHTML='<p class="grid-empty">需要登录：<a href="/admin">前往管理控制台登录</a> 后即可浏览图库</p>';}else{gridEmpty('加载失败: '+m);}gridFooter.hidden=true;}}
// 支持 URL 参数直达分类：/gallery?category=coser
var urlCat=(new URLSearchParams(location.search)).get("category")||"";
var urlTag=(new URLSearchParams(location.search)).get("tag")||"";if(urlTag){currentTags=String(urlTag).split(",").filter(Boolean);}
if(urlCat){currentCat=urlCat;}
var urlFav=(new URLSearchParams(location.search)).get("fav")==="1";
var urlUntag=(new URLSearchParams(location.search)).get("untagged")==="1";
if(urlFav)favOnly=true;
if(urlUntag)untaggedOnly=true;
// 恢复完整筛选状态（搜索/频道/尺寸/比例/日期）
(function(){var q=new URLSearchParams(location.search);var v;
if(v=q.get("q")){currentSearch=v;gallerySearch.value=v;gallerySearchClear.hidden=false;}
if(v=q.get("channel"))filterChannel.value=v;
if(v=q.get("min_w"))filterMinW.value=v;
if(v=q.get("max_w"))filterMaxW.value=v;
if(v=q.get("min_h"))filterMinH.value=v;
if(v=q.get("max_h"))filterMaxH.value=v;
if(v=q.get("ratio"))filterRatio.value=v;
if(v=q.get("from"))filterDateFrom.value=v;
if(v=q.get("to"))filterDateTo.value=v;})();
window.openLightbox=openLightbox;window.closeLightbox=closeLightbox;window.navLightbox=navLightbox;window.toggleAutoplay=toggleAutoplay;window.toggleFullscreen=toggleFullscreen;window.toggleLightboxFav=toggleLightboxFav;
/* Phase 2：灯箱六钮统一事件委托（inline onclick → data-gallery-action，
   CSP script-src 'self' 下内联事件处理器不可执行）。 */
document.addEventListener('click',function(ev){var el=ev.target.closest('[data-gallery-action]');if(!el)return;var a=el.getAttribute('data-gallery-action');if(a==='close')closeLightbox();else if(a==='prev')navLightbox(-1);else if(a==='next')navLightbox(1);else if(a==='autoplay')toggleAutoplay();else if(a==='fullscreen')toggleFullscreen();else if(a==='fav')toggleLightboxFav();});
loadTagTabs();
loadCategories();
})();
function makeCaret(){var s=document.createElement('span');s.className='tag-caret';s.textContent='\u25be';return s;}
(function(){var tg=document.getElementById('tagToggle');if(!tg)return;tg.addEventListener('click',function(){
  var b=document.getElementById('tagBar');if(!b)return;
  b.hidden=!b.hidden;tg.classList.toggle('active',!b.hidden);
  tg.setAttribute('aria-expanded',b.hidden?'false':'true');
});})();
