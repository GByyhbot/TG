(function(){
/* Web API 健康（L9：门户 fetch 统一走 tgFetch，超时/异常都收敛为可见状态） */
var webEl=document.getElementById('status-web');
tgFetch('/api/health',{timeout:6000}).then(function(){
  webEl.textContent='Web API 服务正常';webEl.className='status-line ok';
},function(){webEl.textContent='Web API 服务异常';webEl.className='status-line err';});
/* 采集器会话信息（未登录或接口不可用时静默，不污染状态条） */
var sessionEl=document.getElementById('status-session');
tgFetch('/api/tg/session/info',{timeout:6000}).then(function(data){
  if(data&&data.code===200&&data.data){
    var d=data.data,parts=['会话目录: '+d.session_dir];
    if(d.api_id)parts.unshift('API ID 已配置');
    if(d.api_hash_configured)parts.unshift('API Hash 已配置');
    sessionEl.textContent='采集器会话: '+parts.join(' | ');
    sessionEl.className='status-line ok';sessionEl.hidden=false;
  }
}).catch(function(){});
/* 卡片状态 + 概览统计 + Hero chips + 推理设备（需登录） */
function setCardStatus(id,tone,text){var el=document.getElementById(id);if(!el)return;el.hidden=false;el.className='card-status '+(tone||'');el.querySelector('em').textContent=text||'';}
function setOv(id,tone,label,val){var el=document.getElementById(id);if(!el)return;el.className='ov-item '+(tone||'');var m=el.querySelector('.ov-meta');if(!m)return;m.querySelector('span').textContent=label;m.querySelector('strong').textContent=val||'–';}
var backendText={ 'ov-gpu':'核显 GPU（OpenVINO）','ort-cpu':'CPU（onnxruntime）' };
tgFetch('/api/status',{timeout:8000}).then(function(j){
      var s=(j&&j.data)?j.data:(j||{});
      setCardStatus('st-admin','ok','已登录');
      setCardStatus('st-gallery','ok','已登录可浏览');
      document.getElementById('overview').hidden=false;
      document.getElementById('overview-guest').hidden=true;
      var tgConnected = !!s.telegram_connected;
      setOv('ov-total','ok','图库总量',(s.total_images!=null? s.total_images+' 张':'–'));
      setOv('ov-today',(s.today_saved>0?'ok':''),'今日新增',(s.today_saved!=null? s.today_saved+' 张':'–'));
      setOv('ov-ch','','监控频道',(s.monitored_channels!=null? s.monitored_channels+' 个':'–'));
      setOv('ov-tg',(tgConnected?'ok':'err'),'采集器连接',(tgConnected?'已连接':'重连中'));
      setCardStatus('st-tg',(tgConnected?'ok':'warn'),(tgConnected?'已连接':'重连中'));
      /* Hero 实时统计 chips（复用 /api/status 既有字段） */
      var hs=document.getElementById('heroStats');
      if(hs){
        document.getElementById('hero-total').textContent='图库 '+(s.total_images!=null?s.total_images.toLocaleString()+' 张':'–');
        document.getElementById('hero-channels').textContent='频道 '+(s.monitored_channels!=null?s.monitored_channels+' 个':'–');
        var last=(s.last_image&&s.last_image.time)?s.last_image.time:'–';
        document.getElementById('hero-last').textContent='最近入库 '+last;
        hs.hidden=false;
      }
      /* 推理设备状态条（/api/status.inference_backend，D3 口径） */
      var inf=document.getElementById('status-inference');
      if(inf){
        var b=s.inference_backend;
        var inferText;
        if (b) inferText = (backendText[b] || '未知');
        else if (s.inference_gpu_available) inferText = '核显 GPU 就绪（空闲待机）';
        else inferText = '尚未加载模型';
        inf.textContent='服务状态：运行中 · 推理设备：'+inferText;
        inf.className='status-line ok';inf.hidden=false;
      }
      /* 页脚：图片总数（仅已有数据源；版本号无数据源，省略） */
      var foot=document.getElementById('portalFooter');
      if(foot&&s.total_images!=null){foot.textContent='TG 图库 · '+s.total_images.toLocaleString()+' 张';foot.hidden=false;}
    },function(e){
      if(e&&e.status===401){
        setCardStatus('st-admin','','未登录');
        setCardStatus('st-gallery','','需登录后浏览');
        setCardStatus('st-tg','','扫码 / 手机号登录');
        return;
      }
      setCardStatus('st-admin','err','服务异常');setCardStatus('st-gallery','err','服务异常');
    });

})();
