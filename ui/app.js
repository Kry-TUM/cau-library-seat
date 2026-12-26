"use strict";
const $ = id => document.getElementById(id);
const symbols = {
 book:"menu_book",history:"history",person:"person",pin:"location_on",week:"calendar_month",
 event:"event",empty:"event_available",seat:"weekend",edit:"edit",copy:"content_copy",
 plus:"add",close:"close",check:"check",play:"play_arrow",arrow:"arrow_drop_down",
 trash:"delete",schedule:"schedule",star:"star"
};
function icon(key){
 const glyph=element("span","symbol",symbols[key]);
 glyph.setAttribute("aria-hidden","true");
 return glyph;
}
document.addEventListener("pointerdown",event=>{
 const button=event.target.closest("button:not(:disabled)");
 if(!button||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
 const rect=button.getBoundingClientRect();
 const x=event.clientX-rect.left,y=event.clientY-rect.top;
 const radius=Math.hypot(Math.max(x,rect.width-x),Math.max(y,rect.height-y));
 const ripple=element("span","ripple");
 button.append(ripple);
 const transform="translate("+x+"px,"+y+"px) scale(";
 ripple.animate([
   {transform:transform+"0)",opacity:0.12},
   {transform:transform+radius+")",opacity:0.12,offset:0.75},
   {transform:transform+radius+")",opacity:0}
 ],{duration:200,easing:"cubic-bezier(0.2,0,0,1)"}).finished.then(()=>ripple.remove());
});
document.querySelectorAll("[data-icon]").forEach(el=>{
 if(el.matches("button") && !el.getAttribute("aria-label"))el.setAttribute("aria-label",el.textContent);
 el.prepend(icon(el.dataset.icon));
});
function element(tag,cls="",text=""){
 const el=document.createElement(tag);el.className=cls;el.textContent=text;return el;
}
function button(text,cls,action){
 const b=element("button",cls,text);b.type="button";b.onclick=action;return b;
}
const bridge=window.chrome.webview;
let serial=0;
const pending=new Map();
bridge.addEventListener("message", e=>{
 const reply=e.data, call=pending.get(reply.id);
 if(!call)return;
 pending.delete(reply.id);
 if(reply.error)call.reject(new Error(reply.error));else call.resolve(reply.result);
});
function request(action,args){
 return new Promise((resolve,reject)=>{
   const id=++serial;
   pending.set(id,{resolve,reject});bridge.postMessage({action,args,id});
 });
}
const sheet=$("sheet"), content=$("content"), actions=$("dialogActions");
let timer,busy=false;
function notify(message,error=false){
 if(sheet.open){
   $("msg").textContent=message;$("msg").className=error?"error":"";
 }else{
   clearTimeout(timer);$("snack").textContent=message;$("snack").hidden=false;
   timer=setTimeout(()=>$("snack").hidden=true,5200);
 }
}
async function run(fn){
 if(busy)return;
 busy=true;
 const lockMain=!sheet.open;
 if(lockMain)document.querySelectorAll("main,footer").forEach(el=>el.inert=true);
 document.body.setAttribute("aria-busy","true");
 try{await fn()}catch(error){notify(error.message,true)}
 finally{
   busy=false;document.body.removeAttribute("aria-busy");
   if(lockMain)document.querySelectorAll("main,footer").forEach(el=>el.inert=false);
 }
}
function modal(title,wide=false){
 $("snack").hidden=true;$("dialogTitle").textContent=title;
 content.replaceChildren();actions.replaceChildren();$("msg").textContent="";
 sheet.className=wide?"wide":"";
 if(!sheet.open)sheet.showModal();
 sheet.scrollTop=0;
}
const close=()=>sheet.close();
$("close").onclick=close;
sheet.onclose=()=>{content.replaceChildren();actions.replaceChildren()};
function confirmAction(title,description,label,action){
 modal(title);content.append(element("p","",description));
 actions.append(button("取消","text",close),button(label,"primary",()=>run(action)));
}
function field(label,control){
 const el=element("label","field",label);el.append(control);return el;
}
const names=Array.from("一二三四五六日",day=>"周"+day);
const times=Array.from({length:34},(_,i)=>String(7+Math.floor(i/2)).padStart(2,"0")+(i%2?":30":":00"));
const defaultTime=["12:30","23:00"];
let state,today,savedLogin,dirty=false,enabled=false,weekTimes,trial;
const parse=key=>new Date(key+"T12:00:00Z");
const weekday=key=>(parse(key).getUTCDay()+6)%7;
function addDays(key,n){
 const d=parse(key);d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);
}
function shortDate(key){
 const d=parse(key);return (d.getUTCMonth()+1)+"月"+d.getUTCDate()+"日 "+names[weekday(key)];
}
function spanFor(key){
 return Object.hasOwn(state.dates,key)?state.dates[key]:state.week[weekday(key)];
}
function beijingToday(){
 return new Date(Date.now()+8*3600000).toISOString().slice(0,10);
}
function nextRun(){
 const start=addDays(beijingToday(),new Date().toLocaleTimeString("en-GB",{timeZone:"Asia/Shanghai"})>="07:01:00"?1:0);
 const special=Object.keys(state.dates).filter(k=>k>=start&&state.dates[k]).sort()[0];
 if(!state.week.some(Boolean))return special;
 for(let i=0;i<7*(Object.keys(state.dates).length+1);i++){
   const key=addDays(start,i);if(spanFor(key))return key;
 }
 return special;
}
function nextDescription(){
 const day=nextRun();
 if(!day)return "暂无预约日";
 const tomorrow=addDays(beijingToday(),1);
 const prefix=day===tomorrow?"明天":day>tomorrow?"明天无计划，下次":"今天";
 return prefix+" "+shortDate(day)+" "+spanFor(day).join("–");
}
function summary(){
 $("schedule").checked=enabled;
 $("nextText").textContent=dirty?"有未保存的更改":!enabled?"已关闭":nextDescription();
}
function mark(value=true){
 dirty=value;bridge.postMessage(dirty);summary();
}
function timePair(label,span,change){
 const root=element("div","times");
 const selects=span.map((value,index)=>{
   const wrap=element("div","time"), select=element("select");
   select.setAttribute("aria-label",label+(index?"结束时间":"开始时间"));
   for(const t of index?times.slice(1):times.slice(0,-1))select.add(new Option(t,t));
   select.value=value;
   select.onchange=()=>{
     const [a,b]=selects;
     if(a.value>=b.value){
       if(index)a.value=times[times.indexOf(b.value)-1];
       else b.value=times[times.indexOf(a.value)+1];
     }
     change(selects.map(s=>s.value));
   };
   wrap.append(select,icon("arrow"));
   if(index)root.append(element("span","stretch","—"));
   root.append(wrap);return select;
 });
 return root;
}
function renderWeek(){
 const list=$("weekdays");list.replaceChildren();
 state.week.forEach((span,i)=>{
   const row=element("div","row"+(span?" active":""));
   const box=element("input");box.type="checkbox";box.checked=!!span;
   const label=element("label");const target=element("span","box-target");target.append(box);label.append(target,names[i]);
   function commit(){
     state.week[i]=box.checked?[...weekTimes[i]]:null;
     row.classList.toggle("active",box.checked);mark();
   }
   box.onchange=commit;
   const pair=timePair(names[i],weekTimes[i],value=>{
     weekTimes[i]=value;
     if(box.checked)commit();
     else notify("勾选"+names[i]+"后，该时段才会加入预约计划。");
   });
   row.append(label,...pair.children);list.append(row);
 });
}
$("copy").onclick=()=>{
 for(let i=1;i<7;i++){
   weekTimes[i]=[...weekTimes[0]];
   if(state.week[i])state.week[i]=[...weekTimes[i]];
 }
 renderWeek();mark();
 notify("已复制周一时段，预约日按原选择执行。");
};
function renderDates(){
 const list=$("dates");list.replaceChildren();
 const keys=Object.keys(state.dates).filter(k=>k>=today).sort();
 if(!keys.length){
   const empty=element("div","empty"), details=element("div");
   details.append(element("b","","暂无指定日期"),element("p","","可单独调整某天的时间或跳过预约"));
   empty.append(icon("empty"),details);list.append(empty);
 }
 for(const key of keys){
   const row=element("div","date-row"), value=state.dates[key];
   const edit=button((key.slice(0,4)===today.slice(0,4)?"":key.slice(0,4)+"年")+shortDate(key),"edit-day",()=>dateDialog(key));
   edit.append(element("span","",value?value.join(" – "):"跳过预约"));
   const remove=button("","icon",()=>{delete state.dates[key];renderDates();mark()});
   remove.append(icon("trash"));remove.setAttribute("aria-label","移除 "+key);
   row.append(edit,remove);list.append(row);
 }
}
function dateDialog(original){
 today=beijingToday();
 modal(original?"调整指定日期":"添加指定日期");
 const date=element("input");date.type="date";date.min=today;date.value=original||addDays(today,1);
 if(original)date.disabled=true;
 const mode=element("div","segment"), pair=element("div");
 let active,span;
 function setMode(value){
   active=value;pair.hidden=!active;
   book.setAttribute("aria-pressed",String(active));skip.setAttribute("aria-pressed",String(!active));
 }
 const book=button("指定时段","",()=>setMode(true)),skip=button("跳过预约","",()=>setMode(false));
 mode.append(book,skip);
 date.onchange=()=>{
   if(!date.value||!date.validity.valid)return;
   const key=date.value;
   span=[...(spanFor(key)||weekTimes[weekday(key)])];
   setMode(state.dates[key]!==null);
   pair.replaceChildren(timePair("指定日期",span,v=>span=v));
 };
 date.onchange();
 content.append(field("日期",date),mode,pair,element("p","hint","指定日期的安排优先于每周计划。"));
 actions.append(button("取消","text",close),button("确定","primary",()=>{
   if(!date.value||!date.validity.valid)return notify("请选择今天或之后的日期。",true);
   state.dates[date.value]=active?span:null;renderDates();mark();close();
 }));
}
$("newDate").onclick=()=>dateDialog();
function renderSeats(){
 $("chips").replaceChildren(...state.seats.map((n,i)=>{
   const chip=element("span","chip",n);
   if(i===0){chip.prepend(icon("star"));chip.title="第一优先座位"}
   return chip;
 }));
 if(!state.seats.length)$("chips").textContent="任意空位";
 $("fallback").checked=state.fallback;
}
$("fallback").onchange=e=>{state.fallback=e.target.checked;mark()};
$("editSeats").onclick=()=>{
 modal("编辑座位偏好");
 const input=element("textarea");input.value=state.seats.join(", ");input.spellcheck=false;
 content.append(field("座号（001–170）",input),element("p","hint","用逗号或空格分隔，排在前面的座位优先。"));
 actions.append(button("取消","text",close),button("确定","primary",()=>run(async()=>{
   state.seats=await request("seats",input.value);renderSeats();mark();close();
 })));
 input.focus();
};
function payload(){return {week:state.week,dates:state.dates,numbers:state.seats.join(","),fallback:state.fallback}}
$("save").onclick=()=>run(async()=>{
 state=await request("save",payload());mark(false);
 notify("设置已保存。"+(enabled?nextDescription():"定时预约已关闭。"));
});
$("schedule").onchange=()=>{
 $("schedule").checked=enabled;
 if(enabled)confirmAction("关闭定时预约？","关闭后，系统将停止每天的预约任务。已提交的预约仍可在学校网页查看。","关闭定时",async()=>{
   await request("disable");enabled=false;summary();close();notify("已关闭定时预约。");
 });
 else confirmAction("保存并启用定时预约？","每天北京时间 07:01 启动，按计划登录、选座并提交。请插好电源并保持 Windows 登录。","保存并启用",async()=>{
   state=await request("enable",payload());enabled=true;mark(false);close();notify("已保存并启用定时预约。");
 });
};
function testButton(title,action,pendingText,args){
 return button(title,"tonal",()=>run(async()=>{
   notify(pendingText);
   const result=await request(action,args?.());notify(result);
 }));
}
$("preview").onclick=()=>{
 modal("今天试运行");
 content.append(element("p","hint","仅试选今天的时段，不提交。要预约明天，请在「添加日期」里选择明天并保存。"),
  timePair("试运行",trial,value=>trial=value));
 actions.append(button("取消","text",close),testButton("开始试选","preview","正在查询今天的空位…",()=>({...payload(),span:trial})));
};
$("logs").onclick=()=>run(async()=>{
 modal("运行日志",true);
 const list=element("div","logs");
 const lines=await request("logs");
 for(const line of lines.reverse()){
   const item=element("div","entry");item.append(element("time","",line.slice(0,19)),line.slice(20));list.append(item);
 }
 if(!lines.length)list.textContent="暂无运行记录";
 content.append(list);actions.append(button("打开日志文件","text",()=>run(()=>request("openLog"))),button("完成","primary",close));
});
$("account").onclick=()=>{
 modal("登录设置");
 const account=element("input"),password=element("input");
 account.autocomplete="off";password.type="password";password.autocomplete="off";
 const status=element("p","hint");
 function refresh(){
   status.textContent=savedLogin?"本机已保存登录信息。点击「测试自动登录」可检查登录过期后能否自动恢复。":"保存后，登录过期时会自动登录。定时任务遇到临时故障会每分钟重试。";
   clear.hidden=!savedLogin;test.hidden=!savedLogin;
 }
 const clear=button("关闭自动登录","text danger",()=>confirmAction("关闭自动登录？","这会移除本机保存的学校账号和密码。","关闭并移除",async()=>{
   savedLogin=await request("clear");close();notify("已关闭自动登录。");
 }));
 const test=testButton("测试自动登录","testLogin","正在用独立会话测试登录…");
 const manual=testButton("登录 / 续期","login","请在打开的 Edge 窗口完成学校登录。");
 const save=button("加密保存","primary",()=>run(async()=>{
   savedLogin=await request("credentials",{account:account.value,password:password.value});
   account.value="";password.value="";refresh();notify("已加密保存，尚未验证。请点击「测试自动登录」。");
 }));
 refresh();
 const tools=element("div","tools");tools.append(manual,test);
 content.append(tools,status,field("学号 / 工号",account),field("学校密码",password),
  element("p","hint","由当前 Windows 用户加密保存。遇到验证码时请选择「登录 / 续期」。"));
 actions.append(clear,save);
};
async function init(){
 const data=await request("init");
 state=data.plan;today=data.today;savedLogin=data.saved;
 weekTimes=state.week.map(row=>[...(row||defaultTime)]);
 trial=[...(spanFor(today)||defaultTime)];
 renderWeek();renderDates();renderSeats();$("save").disabled=false;
 document.querySelector("main").inert=false;
 document.querySelector("header").inert=false;
 $("preview").disabled=false;
 try{
   const status=await request("status");
   enabled=["Ready","Running"].includes(status);
   $("schedule").disabled=false;summary();
   setInterval(()=>{
     if(today!==beijingToday()){today=beijingToday();renderDates()}
     summary();
   },30000);
   requestAnimationFrame(()=>requestAnimationFrame(()=>document.body.classList.remove("loading")));
 }catch(error){$("nextText").textContent="定时状态未知";notify(error.message,true)}
}
init().catch(error=>notify(error.message,true));
