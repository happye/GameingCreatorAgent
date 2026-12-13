const key="studio-v31-retrieval-review-20261213", port=document.querySelector("#port"), notice=document.querySelector("#saved");
const items=[...document.querySelectorAll("article")];
let draft={};
try{draft=JSON.parse(localStorage.getItem(key)||"{}")||{};}catch{}
const offline=location.protocol==="file:";
const address=document.querySelector("#address");
document.querySelector("#endpoint").hidden=!offline;
document.querySelector("#docs").hidden=!offline;
function links(){
  address.hidden=true;
  document.querySelectorAll("[data-path]").forEach(a=>{
    if(!offline){
      a.href=a.dataset.path;
      a.target="_blank";
      a.rel="noopener";
      return;
    }
    a.textContent=a.textContent.replace(/^打开/,"复制").replace(/^正式验收流程$/,"复制正式验收流程");
    a.href="#address";
    a.onclick=async e=>{
      e.preventDefault();
      if(!port.value || !port.reportValidity()){port.focus();return;}
      address.value="http://127.0.0.1:"+port.value+a.dataset.path;
      address.hidden=false;
      address.select();
      try{
        await navigator.clipboard.writeText(address.value);
        notice.textContent="已复制地址，请在浏览器新标签粘贴并打开";
      }catch{
        notice.textContent="请手动复制上方地址，在浏览器新标签打开";
      }
    };
  });
}
port.oninput=links; links();
function read(){
  return Object.fromEntries(items.map(a=>[a.id,{state:a.querySelector("select").value,note:a.querySelector("textarea").value}]));
}
function update(save){
  const state=read(), rows=Object.values(state);
  document.querySelector("#count").textContent=["通过","失败","缺少条件","未检查"].map(s=>s+" "+rows.filter(r=>r.state===s).length).join("　");
  if(!save)return;
  try{localStorage.setItem(key,JSON.stringify(state));notice.textContent="笔记已保存到当前浏览器，建议下载留存";}
  catch{notice.textContent="浏览器未保存笔记，离开前请下载";}
}
items.forEach(a=>{
  const label=document.createElement("label"), select=document.createElement("select"), area=document.createElement("textarea");
  for(const s of ["未检查","通过","失败","缺少条件"])select.add(new Option(s,s,false,draft[a.id]?.state===s));
  label.textContent=a.id+" 试用结果　";label.append(select);
  area.placeholder="项目、录像、时间点、操作、预期和实际结果";area.setAttribute("aria-label",a.id+" 笔记");area.value=draft[a.id]?.note||"";
  select.onchange=area.oninput=()=>update(true);a.append(label,area);
});
update(false);
document.querySelector("#download").onclick=()=>{
  const state=read(), body=items.map(a=>a.querySelector("h2").textContent+"　"+state[a.id].state+"\n"+state[a.id].note).join("\n\n");
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\uFEFF工作板 B 组试用反馈　"+new Date().toLocaleString()+"\n\n"+body],{type:"text/plain;charset=utf-8"}));
  a.download="Studio-视频理解与检索-试用反馈.txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
