LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark light"><title>TG 登录</title>
<script>
(function(){
  try{
    var s=localStorage.getItem("tg-theme");
    if(!s){s=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}
    document.documentElement.dataset.theme=s;
  }catch(_){}
})();
</script>
<style>
:root{--bg:#0b0d12;--panel:rgba(24,27,36,0.78);--line:rgba(255,255,255,0.09);--text:#f6f4ee;--muted:#9da3b2;--accent:#f1c453;--accent-strong:#ffd978;--danger:#ff8585;--success:#85ddb0;--radius:22px}
[data-theme="light"]{--bg:#f5f5f7;--panel:rgba(255,255,255,.88);--line:rgba(0,0,0,.08);--text:#1d1d1f;--muted:#6e6e73;--accent:#d4a017;--accent-strong:#c8920a}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:var(--text);background:radial-gradient(circle at 12% 10%,rgba(91,74,40,0.3),transparent 34rem),radial-gradient(circle at 88% 90%,rgba(45,78,148,0.24),transparent 34rem),var(--bg);font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
[data-theme="light"] body{background:linear-gradient(135deg,rgba(212,160,23,.06),transparent 28rem),linear-gradient(225deg,rgba(10,143,91,.05),transparent 28rem),var(--bg)}
button,input{font:inherit}
.shell{position:relative;z-index:1;display:flex;flex-direction:column;align-items:center;width:min(480px,calc(100% - 32px));min-height:100svh;margin:0 auto;padding:48px 0;justify-content:center}
.panel{width:100%;border:1px solid var(--line);border-radius:var(--radius);background:rgba(18,21,28,.62);box-shadow:0 24px 80px rgba(0,0,0,.35);backdrop-filter:blur(22px);-webkit-backdrop-filter:blur(22px);padding:32px}
.brand{display:flex;align-items:center;gap:14px;margin-bottom:28px}
.mark{display:grid;place-items:center;width:46px;height:46px;border-radius:15px;color:#fff;background:linear-gradient(145deg,var(--accent-strong),#ce952b);box-shadow:0 12px 35px rgba(77,130,242,0.22);font-weight:800;font-size:1.1rem}
h1{margin:0;font-size:1.4rem;letter-spacing:.03em}
.subtitle{margin:4px 0 0;color:var(--muted);font-size:.88rem}
.tabs{display:flex;gap:6px;margin-bottom:28px}
.tab{flex:1;padding:12px 16px;border:1px solid var(--line);border-radius:13px;color:var(--muted);background:transparent;cursor:pointer;text-align:center;font-weight:640;transition:background .12s,border-color .12s}
.tab.active{color:var(--text);border-color:var(--accent);background:rgba(241,196,83,.12)}
.tab:hover:not(.active){background:rgba(255,255,255,.05)}
.tab-content{display:none}
.tab-content.active{display:block}
.qr-wrap{text-align:center}
.qr-wrap img{max-width:240px;border-radius:14px;border:1px solid var(--line)}
.qr-status{margin-top:16px;font-size:.9rem}
.field{margin-bottom:18px}
label{display:block;margin-bottom:8px;color:var(--muted);font-size:.86rem}
input{width:100%;height:46px;border:1px solid var(--line);border-radius:13px;padding:0 14px;color:var(--text);background:rgba(255,255,255,.045);outline:none;transition:border-color .15s,background .15s}
input:focus{border-color:var(--accent);background:rgba(255,255,255,.09)}
button{display:inline-flex;align-items:center;justify-content:center;gap:7px;width:100%;padding:13px 18px;border:1px solid var(--line);border-radius:13px;color:var(--text);background:rgba(255,255,255,.07);font-weight:640;cursor:pointer;transition:background .12s,border-color .12s}
button:hover{background:rgba(255,255,255,.13)}
[data-theme="light"] .panel{background:rgba(255,255,255,.88);box-shadow:0 24px 80px rgba(24,35,66,.12)}
[data-theme="light"] input{background:rgba(255,255,255,.7)}
[data-theme="light"] input:focus{background:#fff}
[data-theme="light"] button{background:rgba(16,23,42,.04)}
[data-theme="light"] button:hover{background:rgba(16,23,42,.09)}
[data-theme="light"] .tab:hover:not(.active){background:rgba(16,23,42,.05)}
button:active{transform:scale(.98)}
button:disabled{opacity:.4;pointer-events:none}
.btn-primary{color:#fff;border-color:transparent;background:linear-gradient(145deg,var(--accent-strong),#ce952b)}
.hint{color:var(--muted);font-size:.86rem;text-align:center;margin-top:12px}
.hint.error{color:var(--danger)}
.hint.success{color:var(--success)}
.back-link{margin-top:20px;text-align:center}
.back-link a{color:var(--muted);text-decoration:none;font-size:.86rem}
.back-link a:hover{color:var(--text)}
.nav-links{display:flex;gap:6px;justify-content:center;margin-bottom:24px;align-items:center;flex-wrap:wrap}
.nav-links a{padding:8px 13px;border:1px solid var(--line);border-radius:10px;color:var(--muted);text-decoration:none;font-size:.84rem;transition:background .12s}
.nav-links a:hover{background:rgba(255,255,255,.09);color:var(--text)}
[data-theme="light"] .nav-links a:hover{background:rgba(0,0,0,.05)}
.theme-toggle-btn{padding:8px 13px;border:1px solid var(--line);border-radius:10px;color:var(--muted);background:transparent;cursor:pointer;font-size:.84rem;transition:background .12s}.theme-toggle-btn:hover{background:rgba(255,255,255,.09);color:var(--text)}[data-theme="light"] .theme-toggle-btn:hover{background:rgba(0,0,0,.05)}

[hidden]{display:none!important}

.wallpaper{position:fixed;inset:0;z-index:0;pointer-events:none}
.wallpaper img{width:100%;height:100%;object-fit:cover;filter:saturate(1.05)}
.wallpaper::after{content:"";position:absolute;inset:0;background:linear-gradient(135deg,rgba(8,10,15,.72),rgba(8,10,15,.38) 55%,rgba(8,10,15,.72))}
[data-theme="light"] .wallpaper::after{background:linear-gradient(135deg,rgba(255,255,255,.62),rgba(255,255,255,.28) 55%,rgba(255,255,255,.62))}
.shell{position:relative;z-index:1}
.nav-links,.panel{backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px)}
.nav-links{background:rgba(14,16,22,.45);padding:6px;border-radius:14px;border:1px solid var(--line)}
[data-theme="light"] .nav-links{background:rgba(255,255,255,.55)}
.version{position:fixed;bottom:16px;left:0;right:0;text-align:center;color:var(--muted);font-size:.74rem;z-index:1;opacity:.75}


</style></head>
<body><div class="wallpaper" aria-hidden="true"><img src="/api/wallpaper" alt="" onerror="this.closest('.wallpaper').style.display='none'"></div><main class="shell">
<div class="nav-links"><a href="/gallery">图库浏览</a><a href="/admin">管理</a><a href="/">首页</a><button class="theme-toggle-btn" id="themeToggle" type="button" title="切换主题">🌙</button></div>
<div class="panel">
<div class="brand"><div class="mark">TG</div><div><h1>Telegram 登录</h1><p class="subtitle" id="statusHint">扫码或使用手机号登录</p></div></div>
<div class="tabs"><button class="tab active" id="tabQr" onclick="switchTab('qr')">扫码登录</button><button class="tab" id="tabPhone" onclick="switchTab('phone')">手机号登录</button></div>
<div class="tab-content active" id="panelQr">
<div class="qr-wrap"><div id="qrImage"><p class="hint">点击下方按钮获取二维码</p></div><p class="qr-status" id="qrStatus"></p></div>
<button class="btn-primary" id="btnGetQr" onclick="getQR()">获取二维码</button>
<p class="hint">若二维码不可用，请切换手机号登录</p>
<button style="margin-top:8px" id="btnCancelQr" onclick="cancelQR()" hidden>取消登录</button>
</div>
<div class="tab-content" id="panelPhone">
<div class="field"><label for="phoneInput">手机号码</label><input type="tel" id="phoneInput" placeholder="+86 13800138000"></div>
<button class="btn-primary" id="btnSendCode" onclick="sendCode()">发送验证码</button>
<div class="field" id="codeField" hidden style="margin-top:18px"><label for="codeInput">验证码</label><input type="text" id="codeInput" placeholder="输入验证码" maxlength="8" inputmode="numeric"></div>
<div class="field" id="passwordField" hidden><label for="passwordInput">两步验证密码（如已设置）</label><input type="password" id="passwordInput" placeholder="输入两步验证密码"></div>
<button class="btn-primary" id="btnVerify" onclick="verifyCode()" hidden>验证登录</button>
<button style="margin-top:8px" id="btnCancelPhone" onclick="cancelPhone()" hidden>取消</button>
<p class="hint" id="phoneHint"></p>
</div>
<p class="hint" id="globalMsg"></p>
</div>
<div class="back-link"><a href="/gallery">← 返回图库</a></div>
<p class="version">TG 图库 · 2026</p>
</main>
<script>
(function(){var tb=document.getElementById("themeToggle");function ut(){var d=document.documentElement.dataset.theme==="dark";tb.textContent=d?"\u2600":"🌙";}ut();tb.addEventListener("click",function(){var n=document.documentElement.dataset.theme==="dark"?"light":"dark";document.documentElement.dataset.theme=n;try{localStorage.setItem("tg-theme",n);}catch(_){}ut();});})();
var loginId=null,qrTimer=null,loginType=null;
function switchTab(t){document.querySelectorAll('.tab').forEach(function(e){e.classList.remove('active')});document.querySelectorAll('.tab-content').forEach(function(e){e.classList.remove('active')});if(t==='qr'){document.getElementById('tabQr').classList.add('active');document.getElementById('panelQr').classList.add('active')}else{document.getElementById('tabPhone').classList.add('active');document.getElementById('panelPhone').classList.add('active')}setMsg('')}
function setMsg(t,k){var e=document.getElementById('globalMsg');e.textContent=t;e.className='hint '+(k||'')}
function setQrStatus(t,k){var e=document.getElementById('qrStatus');e.textContent=t;e.className='qr-status '+(k||'')}
function setPhoneHint(t,k){var e=document.getElementById('phoneHint');e.textContent=t;e.className='hint '+(k||'')}
async function api(p,params){var u=p;var m='GET';if(params){var s=new URLSearchParams();Object.keys(params).forEach(function(k){if(k==='_method')m=params[k];else s.append(k,params[k])});u+='?'+s.toString()}var r=await fetch(u,{method:m});var d;try{d=await r.json()}catch(e){throw new Error('服务器响应异常')}if(!r.ok)throw new Error(d.detail||'请求失败');return d}
async function getQR(){setMsg('正在生成二维码...');setQrStatus('');document.getElementById('btnGetQr').disabled=true;try{var d=await api('/api/tg/login/qr');loginId=d.data.login_id;loginType='qr';document.getElementById('qrImage').innerHTML='<img src="'+d.data.qr+'" alt="QR Code">';document.getElementById('btnGetQr').hidden=true;document.getElementById('btnCancelQr').hidden=false;setMsg('请使用 Telegram 客户端扫描二维码','success');setQrStatus('等待扫码...');startQrPolling()}catch(e){setMsg(e.message,'error');document.getElementById('btnGetQr').disabled=false}}
function startQrPolling(){clearInterval(qrTimer);qrTimer=setInterval(async function(){if(!loginId)return;try{var d=await api('/api/tg/login/qr/status',{login_id:loginId});if(d.data.status==='success'){clearInterval(qrTimer);setQrStatus('登录成功！','success');setMsg('登录成功，采集器将自动重启并应用新账号','success');document.getElementById('btnCancelQr').hidden=true;document.getElementById('btnGetQr').hidden=false;document.getElementById('btnGetQr').disabled=false;document.getElementById('qrImage').innerHTML='<p class="hint success">登录成功</p>';document.getElementById('statusHint').textContent=d.data.user||'已登录'}else if(d.data.status==='expired'){clearInterval(qrTimer);setQrStatus('二维码已过期','error');setMsg('二维码已过期，请重新获取','error');document.getElementById('btnCancelQr').hidden=true;document.getElementById('btnGetQr').hidden=false;document.getElementById('btnGetQr').disabled=false}else if(d.data.status==='error'){setQrStatus(d.data.msg||'错误','error')}}catch(e){}},2000)}
async function cancelQR(){clearInterval(qrTimer);if(loginId){try{await api('/api/tg/login/cancel',{login_id:loginId,_method:'POST'})}catch(e){}}loginId=null;loginType=null;document.getElementById('btnCancelQr').hidden=true;document.getElementById('btnGetQr').hidden=false;document.getElementById('btnGetQr').disabled=false;document.getElementById('qrImage').innerHTML='<p class="hint">点击下方按钮获取二维码</p>';setQrStatus('');setMsg('已取消')}
async function sendCode(){var p=document.getElementById('phoneInput').value.trim();if(!p){setPhoneHint('请输入手机号码','error');return}document.getElementById('btnSendCode').disabled=true;setPhoneHint('正在发送验证码...');try{var d=await api('/api/tg/login/phone',{phone:p,_method:'POST'});loginId=d.data.login_id;loginType='phone';document.getElementById('codeField').hidden=false;document.getElementById('btnVerify').hidden=false;document.getElementById('btnCancelPhone').hidden=false;document.getElementById('btnSendCode').hidden=true;setPhoneHint('验证码已发送到 '+d.data.phone+'，请查收','success');document.getElementById('codeInput').focus()}catch(e){setPhoneHint(e.message,'error');document.getElementById('btnSendCode').disabled=false}}
async function verifyCode(){var c=document.getElementById('codeInput').value.trim();var pwd=document.getElementById('passwordInput').value.trim();if(!c){setPhoneHint('请输入验证码','error');return}document.getElementById('btnVerify').disabled=true;setPhoneHint('正在验证...');try{var params={login_id:loginId,code:c,_method:'POST'};if(pwd)params.password=pwd;var d=await api('/api/tg/login/verify',params);setPhoneHint('登录成功！','success');setMsg('登录成功，session 已保存','success');document.getElementById('statusHint').textContent='已登录';resetPhoneForm()}catch(e){if(e.message.indexOf('两步验证密码')!==-1){document.getElementById('passwordField').hidden=false;document.getElementById('passwordInput').focus();setPhoneHint('需要两步验证密码，请输入后重试验证','error');document.getElementById('btnVerify').disabled=false}else{setPhoneHint(e.message,'error');document.getElementById('btnVerify').disabled=false}}}
async function cancelPhone(){if(loginId){try{await api('/api/tg/login/cancel',{login_id:loginId,_method:'POST'})}catch(e){}}resetPhoneForm();setPhoneHint('已取消')}
function resetPhoneForm(){loginId=null;loginType=null;document.getElementById('btnSendCode').hidden=false;document.getElementById('btnSendCode').disabled=false;document.getElementById('codeField').hidden=true;document.getElementById('passwordField').hidden=true;document.getElementById('btnVerify').hidden=true;document.getElementById('btnCancelPhone').hidden=true;document.getElementById('codeInput').value='';document.getElementById('passwordInput').value=''}
</script></body></html>"""