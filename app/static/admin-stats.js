// 图库统计页（/admin/stats）专用脚本：分类/频道/标签横向条形与入库趋势 SVG。
// 数据全部走 /api/stats/analytics，页内只留容器与 <select> —— M11 之前这段 83 行内联在
// render_stats_page 的字符串里，和 admin.css 的 .hbar-* / .spark-* 规则隔着一个文件对不上号。
(function(){
  var box = document.getElementById('chart-categories');
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];}); }
  function fmtSize(b){ b=Number(b||0); if(b>=1073741824)return (b/1073741824).toFixed(2)+' GB'; if(b>=1048576)return (b/1048576).toFixed(1)+' MB'; if(b>=1024)return (b/1024).toFixed(0)+' KB'; return b+' B'; }

  function barChart(el, items, opts){
    opts=opts||{};
    var max=Math.max.apply(null, items.map(function(x){return x.value||0;}))||1;
    var html='<div class="hbar-wrap">';
    items.forEach(function(it,i){
      var pct=Math.round((it.value/max)*100);
      var color='var(--chart-'+(i%6+1)+')';
      html+='<div class="hbar-row"><span class="hbar-label" title="'+esc(it.name)+'">'+esc(it.name)+'</span><span class="hbar-track"><span class="hbar-fill" style="--pct:'+pct+'%;--tint:'+color+'"></span></span><span class="hbar-val">'+it.value+(opts.suffix?opts.suffix:'')+'</span></div>';
    });
    html+='</div>';
    el.innerHTML=html; /* innerhtml:trusted-svg 值全部经 esc()/数字 */
  }

  function trendChart(el, items, opts){
    opts=opts||{};
    if(!items||!items.length){ el.innerHTML='<p class="chart-empty">暂无数据</p>'; return; }
    // API 返回按日期倒序（新→旧）：翻转为旧→新，保证横轴时间方向正确。
    // 不做日历补零——图库活跃可能远离今天，补零会让趋势图整段空白。
    items=items.slice().reverse();
    var max=Math.max.apply(null, items.map(function(x){return x.count;}))||1;
    var w=620, h=220, padL=34, padB=26, padT=14, padR=10;
    var iw=w-padL-padR, ih=h-padT-padB;
    var bw=iw/items.length;
    var pts=[];
    var defs='<defs><linearGradient id="trendBar" x1="0" y1="0" x2="0" y2="1">'
      +'<stop offset="0%" stop-color="var(--accent-strong)" stop-opacity=".95"/>'
      +'<stop offset="100%" stop-color="var(--accent)" stop-opacity=".25"/></linearGradient></defs>';
    var bars='';
    items.forEach(function(it,i){
      var x=padL+i*bw+bw*0.25, y=padT+ih-(it.count/max)*ih;
      var bw2=bw*0.5;
      bars+='<rect x="'+x+'" y="'+y+'" width="'+bw2+'" height="'+(padT+ih-y)+'" rx="3" fill="url(#trendBar)"><title>'+esc(it.day)+'：'+it.count+' 张</title></rect>';
      pts.push([x+bw2/2, y]);
    });
    var grid='';
    for(var g=0; g<=4; g++){
      var gy=padT+ih-(ih*g/4);
      grid+='<line x1="'+padL+'" y1="'+gy+'" x2="'+(w-padR)+'" y2="'+gy+'" stroke="var(--line)" stroke-width="1"/>';
      grid+='<text x="'+(padL-6)+'" y="'+(gy+4)+'" text-anchor="end" class="axis-label">'+Math.round(max*g/4)+'</text>';
    }
    // 趋势线用对比色（青），与靛蓝渐变柱分离；点上加圆点标记
    var line='<polyline points="'+pts.map(function(p){return p[0]+','+p[1];}).join(' ')+'" fill="none" class="spark-line" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity=".9"/>';
    var dots=pts.map(function(p){return '<circle cx="'+p[0]+'" cy="'+p[1]+'" r="2.5" class="spark-dot"/>';}).join('');
    var labels='';
    var step=Math.max(1, Math.round(items.length/8));
    items.forEach(function(it,i){
      if(i%step===0||i===items.length-1){
        var x=padL+i*bw+bw/2;
        labels+='<text x="'+x+'" y="'+(h-padB+14)+'" text-anchor="middle" class="axis-label">'+esc(it.day.slice(5))+'</text>';
      }
    });
    el.innerHTML='<svg viewBox="0 0 '+w+' '+h+'" class="spark-svg">'+defs+grid+line+dots+bars+labels+'</svg>'; /* innerhtml:trusted-svg 值全部经 esc()/数字 */
  }

  function load(){
    var days=document.getElementById('trend-days').value;
    fetch('/api/stats/analytics?days='+days,{headers:{'Accept':'application/json'}})
      .then(function(r){ if(!r.ok)throw new Error(r.status); return r.json(); })
      .then(function(d){
        var total=d.categories.reduce(function(a,b){return a+b.count;},0);
        document.getElementById('stats-meta').textContent='共 '+total+' 张 · 分类 '+d.categories.length+' 个 · 频道 '+d.channels.length+' 个';
        barChart(document.getElementById('chart-categories'), d.categories.map(function(c){return {name:c.name,value:c.count,suffix:''};}));
        trendChart(document.getElementById('chart-trend'), d.trend, {days:days});
        barChart(document.getElementById('chart-channels'), d.channels.map(function(c){return {name:c.name,value:c.count,suffix:''};}));
        barChart(document.getElementById('chart-tags'), (d.tags||[]).slice(0,20).map(function(t){return {name:t.name,value:t.count,suffix:''};}));
        var noTag = (d.tags||[]).length===0;
        if(noTag) document.getElementById('chart-tags').innerHTML='<p class="chart-empty">暂无标签数据（可先在 AI 分类或标签规则中打标）</p>';
      })
      .catch(function(e){
        document.getElementById('stats-meta').textContent='加载失败';
        var els=document.querySelectorAll('.chart-box');
        for(var i=0;i<els.length;i++)els[i].innerHTML='<p class="chart-empty">数据加载失败，请检查登录状态</p>';
      });
  }

  document.getElementById('trend-days').addEventListener('change', load);
  load();
})();
