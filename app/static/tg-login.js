/* TG 登录页脚本（Phase 2 资产外移 + IIFE 化：loginId/qrPoll/switchTab/getQR 等不再泄漏为全局）。
   tab 切换与按钮操作由 data-auth-tab / data-auth-action 事件委托接管（CSP script-src 'self'）。 */
(function(){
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

/* ── 事件委托：tab 键盘导航 + 八个原 inline onclick/onkeydown 接管点 ── */
var _tabs=document.querySelector('.tabs');
if(_tabs)_tabs.addEventListener('keydown',function(e){tabKeys(e);});
document.addEventListener('click',function(ev){
  var tab=ev.target.closest('[data-auth-tab]');
  if(tab){switchTab(tab.getAttribute('data-auth-tab'));return;}
  var el=ev.target.closest('[data-auth-action]');
  if(!el)return;
  var a=el.getAttribute('data-auth-action');
  if(a==='get-qr')getQR();else if(a==='cancel-qr')cancelQR();else if(a==='send-code')sendCode();else if(a==='verify')verifyCode();else if(a==='cancel-phone')cancelPhone();
});
})();
