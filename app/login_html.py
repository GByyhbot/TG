LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="color-scheme" content="dark light"><title>TG 登录</title>
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
<script src="/ui-theme.js"></script>
<script src="/ui-http.js"></script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<style>
/* 页面专属样式（TG 登录）：纯 CSS 品牌光晕背景（提示词 §4 第 5 步），颜色全部来自令牌 */
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:var(--text-main);position:relative;background:radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 16%,transparent),transparent 60%),radial-gradient(ellipse 50% 40% at 85% 92%,color-mix(in srgb,var(--info) 10%,transparent),transparent 60%),radial-gradient(ellipse 60% 50% at 50% 115%,color-mix(in srgb,var(--chart-6) 12%,transparent),transparent 60%),var(--bg-base);font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
body::before{content:"";position:fixed;inset:0;z-index:var(--z-backdrop);pointer-events:none;background:radial-gradient(circle at 50% 42%,color-mix(in srgb,var(--accent) 10%,transparent),transparent 30rem)}
[data-theme="light"] body{background:radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 8%,transparent),transparent 60%),radial-gradient(ellipse 50% 40% at 85% 92%,color-mix(in srgb,var(--info) 5%,transparent),transparent 60%),var(--bg-base)}
button,input{font:inherit}
.shell{position:relative;z-index:var(--z-content);display:flex;flex-direction:column;align-items:center;width:min(480px,calc(100% - var(--space-8)));min-height:100svh;margin:0 auto;padding:var(--space-10) 0;justify-content:center}
.panel{width:100%;border:1px solid var(--border);border-radius:var(--radius-lg);background:var(--bg-panel);box-shadow:var(--shadow-3);backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);padding:var(--space-8)}
.brand{display:flex;align-items:center;gap:14px;margin-bottom:var(--space-6)}
.mark{display:grid;place-items:center;width:46px;height:46px;border-radius:var(--radius-lg);color:var(--btn-primary-text);background:var(--grad);box-shadow:var(--shadow-2);font-weight:800;font-size:var(--fs-18)}
h1{margin:0;font-size:var(--fs-24);letter-spacing:.03em;color:var(--text-main)}
.subtitle{margin:4px 0 0;color:var(--text-sub);font-size:var(--fs-13)}
.tabs{display:flex;gap:6px;margin-bottom:var(--space-6)}
.tab{flex:1;padding:12px 16px;border:1px solid var(--border);border-radius:var(--radius-md);color:var(--text-sub);background:transparent;cursor:pointer;text-align:center;font-weight:640;transition:background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.tab.active{color:var(--text-main);border-color:color-mix(in srgb,var(--accent) 55%,var(--border));background:var(--accent-soft)}
.tab:hover:not(.active){background:var(--soft)}
.tab-content{display:none}
.tab-content.active{display:block}
.qr-wrap{text-align:center}
.qr-wrap img{max-width:240px;border-radius:var(--radius-md);border:1px solid var(--border)}
/* M35：二维码请求在途时的占位，避免容器在提示文字与 240px 图片之间来回跳 */
.qr-skeleton{width:200px;height:200px;margin:0 auto;border-radius:var(--radius-md)}
.qr-status{margin-top:var(--space-4);font-size:var(--fs-13)}
.field{margin-bottom:var(--space-4)}
label{display:block;margin-bottom:var(--space-2);color:var(--text-sub);font-size:var(--fs-13)}
input{width:100%;height:44px;border:1px solid var(--border);border-radius:var(--radius-md);padding:0 14px;color:var(--text-main);background:var(--soft);outline:none;transition:border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
input:focus{border-color:color-mix(in srgb,var(--accent) 60%,var(--border));box-shadow:0 0 0 3px var(--accent-soft),0 0 18px color-mix(in srgb,var(--accent) 22%,transparent)}
button{display:inline-flex;align-items:center;justify-content:center;gap:7px;width:100%;padding:12px 18px;border:1px solid var(--border);border-radius:var(--radius-md);color:var(--text-main);background:var(--soft);font-weight:600;cursor:pointer;transition:background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
button:hover{background:var(--fill-track)}
button:active{transform:scale(.98)}
button:disabled{opacity:.4;pointer-events:none}
.btn-primary{color:var(--btn-primary-text);border-color:transparent;background:var(--grad);font-weight:700}
.hint{color:var(--text-sub);font-size:var(--fs-13);text-align:center;margin-top:var(--space-3)}
.hint.error{color:var(--danger);animation:ui-shake 250ms var(--ease-out)}
.hint.success{color:var(--success)}
@keyframes ui-shake{0%,100%{transform:translateX(0)}25%{transform:translateX(-5px)}75%{transform:translateX(5px)}}
.back-link{margin-top:var(--space-5);text-align:center}
.back-link a{color:var(--text-sub);text-decoration:none;font-size:var(--fs-13)}
.back-link a:hover{color:var(--text-main)}
.nav-links{display:flex;gap:6px;justify-content:center;margin-bottom:var(--space-5);align-items:center;flex-wrap:wrap;padding:6px;border-radius:var(--radius-lg);border:1px solid var(--border);background:color-mix(in srgb,var(--bg-base) 45%,transparent);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px)}
[data-theme="light"] .nav-links{background:color-mix(in srgb,var(--bg-raised) 55%,transparent)}
.nav-links a{padding:8px 13px;border:1px solid var(--border);border-radius:var(--radius-md);color:var(--text-sub);text-decoration:none;font-size:var(--fs-13);transition:background var(--dur-fast) var(--ease-out)}
.nav-links a:hover{background:var(--accent-soft);color:var(--text-main)}
.theme-toggle-btn{width:auto;padding:8px 13px;border:1px solid var(--border);border-radius:var(--radius-md);color:var(--text-sub);background:transparent;cursor:pointer;font-size:var(--fs-13);transition:background var(--dur-fast) var(--ease-out)}
.theme-toggle-btn:hover{background:var(--accent-soft);color:var(--text-main)}
/* M22：`[hidden]` 只在 ui.css 定义一份，页内不再复制 */
.version{position:fixed;bottom:16px;left:0;right:0;text-align:center;color:var(--text-weak);font-size:var(--fs-12);z-index:var(--z-content);opacity:.75}
</style></head>
<body><main class="shell ui-auth-shell">
<div class="nav-links"><a href="/gallery">图库浏览</a><a href="/admin">管理</a><a href="/">首页</a><button class="theme-toggle-btn" id="themeToggle" type="button" title="切换主题">🌙</button></div>
<div class="panel">
<div class="brand"><div class="mark">TG</div><div><h1>Telegram 登录</h1><p class="subtitle" id="statusHint">扫码或使用手机号登录</p></div></div>
<div class="tabs" role="tablist" aria-label="登录方式" onkeydown="tabKeys(event)"><button class="tab active" type="button" role="tab" id="tabQr" aria-selected="true" aria-controls="panelQr" onclick="switchTab('qr')">扫码登录</button><button class="tab" type="button" role="tab" id="tabPhone" aria-selected="false" aria-controls="panelPhone" tabindex="-1" onclick="switchTab('phone')">手机号登录</button></div>
<div class="tab-content active" role="tabpanel" id="panelQr" aria-labelledby="tabQr">
<div class="qr-wrap"><div id="qrImage"><p class="hint">点击下方按钮获取二维码</p></div><p class="qr-status" id="qrStatus" role="status" aria-live="polite"></p></div>
<button class="btn-primary" id="btnGetQr" onclick="getQR()">获取二维码</button>
<p class="hint">若二维码不可用，请切换手机号登录</p>
<button class="mt-2" id="btnCancelQr" onclick="cancelQR()" hidden>取消登录</button>
</div>
<div class="tab-content" role="tabpanel" id="panelPhone" aria-labelledby="tabPhone" hidden>
<div class="field"><label for="phoneInput">手机号码</label><input type="tel" id="phoneInput" placeholder="+86 13800138000" autofocus></div>
<button class="btn-primary" id="btnSendCode" onclick="sendCode()">发送验证码</button>
<div class="field mt-5" id="codeField" hidden><label for="codeInput">验证码</label><input type="text" id="codeInput" placeholder="输入验证码" maxlength="8" inputmode="numeric"></div>
<div class="field" id="passwordField" hidden><label for="passwordInput">两步验证密码（如已设置）</label><input type="password" id="passwordInput" placeholder="输入两步验证密码"></div>
<button class="btn-primary" id="btnVerify" onclick="verifyCode()" hidden>验证登录</button>
<button class="mt-2" id="btnCancelPhone" onclick="cancelPhone()" hidden>取消</button>
<p class="hint" id="phoneHint" role="status" aria-live="polite"></p>
</div>
<p class="hint" id="globalMsg" role="status" aria-live="polite"></p>
</div>
<div class="back-link"><a href="/gallery">← 返回图库</a></div>
<p class="version">TG 图库 · 2026</p>
</main>
<script>
var loginId=null,qrPoll=null,qrTries=0,loginType=null;
function switchTab(t,keepTabFocus){var qr=t!=='phone';if(!qr&&loginType==='qr')cancelQR();[['tabQr','panelQr'],['tabPhone','panelPhone']].forEach(function(p){var tab=document.getElementById(p[0]),pane=document.getElementById(p[1]),on=(p[0]==='tabQr')===qr;tab.classList.toggle('active',on);tab.setAttribute('aria-selected',String(on));tab.tabIndex=on?0:-1;pane.classList.toggle('active',on);pane.hidden=!on});if(!qr&&!keepTabFocus)document.getElementById('phoneInput').focus();setMsg('')}
function tabKeys(e){var k=e.key;if(k!=='ArrowLeft'&&k!=='ArrowRight'&&k!=='Home'&&k!=='End')return;e.preventDefault();var to=(k==='ArrowRight'||k==='End')?'phone':'qr';switchTab(to,true);document.getElementById(to==='qr'?'tabQr':'tabPhone').focus()}
function live(id,t,k){var e=document.getElementById(id);e.textContent=t;var urgent=k==='error';e.setAttribute('role',urgent?'alert':'status');e.setAttribute('aria-live',urgent?'assertive':'polite');return e}
function setMsg(t,k){live('globalMsg',t,k).className='hint '+(k||'')}
function setQrStatus(t,k){live('qrStatus',t,k).className='qr-status '+(k||'')}
function setPhoneHint(t,k){live('phoneHint',t,k).className='hint '+(k||'')}
async function api(p,params){var u=p;var m='GET';if(params){var s=new URLSearchParams();Object.keys(params).forEach(function(k){if(k==='_method')m=params[k];else s.append(k,params[k])});u+='?'+s.toString()}return tgFetch(u,{method:m})}
function showQr(url){var im=document.createElement('img');im.src=url;im.alt='登录二维码';document.getElementById('qrImage').replaceChildren(im)}
// M35：二维码容器的三种占位态（等待点击 / 请求在途 / 结果文案），全部走 DOM 构造，不拼 HTML
function showQrHint(t,kind){var p=document.createElement('p');p.className='hint'+(kind?' '+kind:'');p.textContent=t;document.getElementById('qrImage').replaceChildren(p)}
function showQrBusy(){var s=document.createElement('div');s.className='ui-skeleton qr-skeleton';s.setAttribute('aria-hidden','true');document.getElementById('qrImage').replaceChildren(s)}
async function getQR(){setMsg('正在生成二维码...');setQrStatus('');document.getElementById('btnGetQr').disabled=true;showQrBusy();try{var d=await api('/api/tg/login/qr');loginId=d.data.login_id;loginType='qr';showQr(d.data.qr);document.getElementById('btnGetQr').hidden=true;document.getElementById('btnCancelQr').hidden=false;setMsg('请使用 Telegram 客户端扫描二维码','success');setQrStatus('等待扫码...');startQrPolling()}catch(e){setMsg(e.message,'error');showQrHint('点击下方按钮获取二维码');document.getElementById('btnGetQr').disabled=false}}
function stopQrPolling(){if(qrPoll){qrPoll.stop();qrPoll=null}}
function resetQrButtons(){document.getElementById('btnCancelQr').hidden=true;document.getElementById('btnGetQr').hidden=false;document.getElementById('btnGetQr').disabled=false}
async function pollQr(){if(!loginId)return;qrTries+=1;if(qrTries>150){stopQrPolling();resetQrButtons();setQrStatus('二维码已过期','error');setMsg('二维码已过期，请重新获取','error');return}var d=await api('/api/tg/login/qr/status',{login_id:loginId});var st=(d&&d.data)?d.data.status:'';if(st==='success'){stopQrPolling();resetQrButtons();setQrStatus('登录成功！','success');setMsg('登录成功，采集器将自动重启并应用新账号','success');showQrHint('登录成功','success');document.getElementById('statusHint').textContent=d.data.user||'已登录'}else if(st==='expired'){stopQrPolling();resetQrButtons();setQrStatus('二维码已过期','error');setMsg('二维码已过期，请重新获取','error')}else if(st==='error'){setQrStatus(d.data.msg||'错误','error')}}
function qrPollFailed(e,f){if(f>=3)setQrStatus('登录状态读取失败：'+e.message,'error')}
function startQrPolling(){stopQrPolling();qrTries=0;qrPoll=tgPolling(pollQr,2000,{onError:qrPollFailed})}
async function cancelQR(){stopQrPolling();if(loginId){try{await api('/api/tg/login/cancel',{login_id:loginId,_method:'POST'})}catch(e){}}loginId=null;loginType=null;resetQrButtons();showQrHint('点击下方按钮获取二维码');setQrStatus('');setMsg('已取消')}
async function sendCode(){var p=document.getElementById('phoneInput').value.trim();if(!p){setPhoneHint('请输入手机号码','error');return}document.getElementById('btnSendCode').disabled=true;setPhoneHint('正在发送验证码...');try{var d=await api('/api/tg/login/phone',{phone:p,_method:'POST'});loginId=d.data.login_id;loginType='phone';document.getElementById('codeField').hidden=false;document.getElementById('btnVerify').hidden=false;document.getElementById('btnCancelPhone').hidden=false;document.getElementById('btnSendCode').hidden=true;setPhoneHint('验证码已发送到 '+d.data.phone+'，请查收','success');document.getElementById('codeInput').focus()}catch(e){setPhoneHint(e.message,'error');document.getElementById('btnSendCode').disabled=false}}
async function verifyCode(){var c=document.getElementById('codeInput').value.trim();var pwd=document.getElementById('passwordInput').value.trim();if(!c){setPhoneHint('请输入验证码','error');return}document.getElementById('btnVerify').disabled=true;setPhoneHint('正在验证...');try{var params={login_id:loginId,code:c,_method:'POST'};if(pwd)params.password=pwd;var d=await api('/api/tg/login/verify',params);setPhoneHint('登录成功！','success');setMsg('登录成功，session 已保存','success');document.getElementById('statusHint').textContent='已登录';resetPhoneForm()}catch(e){if(e.message.indexOf('两步验证密码')!==-1){document.getElementById('passwordField').hidden=false;document.getElementById('passwordInput').focus();setPhoneHint('需要两步验证密码，请输入后重试验证','error');document.getElementById('btnVerify').disabled=false}else{setPhoneHint(e.message,'error');document.getElementById('btnVerify').disabled=false}}}
async function cancelPhone(){if(loginId){try{await api('/api/tg/login/cancel',{login_id:loginId,_method:'POST'})}catch(e){}}resetPhoneForm();setPhoneHint('已取消')}
function resetPhoneForm(){loginId=null;loginType=null;document.getElementById('btnSendCode').hidden=false;document.getElementById('btnSendCode').disabled=false;document.getElementById('codeField').hidden=true;document.getElementById('passwordField').hidden=true;document.getElementById('btnVerify').hidden=true;document.getElementById('btnCancelPhone').hidden=true;document.getElementById('codeInput').value='';document.getElementById('passwordInput').value=''}
</script></body></html>"""

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply

LOGIN_HTML = _static_apply(LOGIN_HTML)