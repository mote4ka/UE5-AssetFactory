import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {setTimeout as delay} from "node:timers/promises";
import assert from "node:assert/strict";
// Run from the repository root with Node 22. Screenshots stay in ignored runtime/.
const mode = process.argv[2] ? "portable" : "local";
fs.mkdirSync("runtime", {recursive:true});
const port=23550+Math.floor(Math.random()*500);
const binary=path.resolve(process.argv[2] || "app/src-tauri/target/release/assetfactory-app.exe");
const proc=spawn(binary,[],{env:{...process.env, ASSETFACTORY_ROOT:undefined, ASSETFACTORY_NO_INDEX:"1",
 WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:"--remote-debugging-port="+port,
 WEBVIEW2_USER_DATA_FOLDER:path.resolve("runtime/webview-"+mode)}});
let socket;
try{
 let page;
 for(let i=0;i<100 && !page;i++){
  await delay(250);
  if(proc.exitCode!==null) throw Error("app exited "+proc.exitCode);
  try{
   const pages=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
   page=pages.find(p=>p.type==="page" && p.url.includes("tauri.localhost"));
  }catch{}
 }
 if(!page) throw Error("WebView not found");
 socket=new WebSocket(page.webSocketDebuggerUrl);
 await new Promise((ok,no)=>{socket.onopen=ok;socket.onerror=no});
 let id=0; const pending=new Map(), errors=[];
 socket.onmessage=({data})=>{
   const msg=JSON.parse(data);
   if(msg.method==="Runtime.exceptionThrown")errors.push(msg.params.exceptionDetails.text);
   if(msg.id) pending.get(msg.id)?.(msg);
 };
 function call(method,params={}){return new Promise((ok,no)=>{
   let i=++id;
   const timer=setTimeout(()=>no(Error("timeout "+method)),15000);
   pending.set(i,msg=>{clearTimeout(timer);pending.delete(i);msg.error?no(Error(msg.error.message)):ok(msg.result)});
   socket.send(JSON.stringify({id:i,method,params}));
 })}
 const js=async expression=>{
   const r=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
   if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
   return r.result.value;
 };
 async function wait(expression){
   for(let i=0;i<100;i++){ if(await js('!!('+expression+')'))return; await delay(250);}
   throw Error("Timed out: "+expression+" "+(await js("document.body.innerText")).slice(0,1200));
 }
 async function snap(name){
   await delay(350);
   const img=await call("Page.captureScreenshot",{format:"png"});
   fs.writeFileSync("runtime/studio-"+mode+"-"+name+".png",Buffer.from(img.data,"base64"));
 }
 const click=s=>js('document.querySelector('+JSON.stringify(s)+').click()');
 await call("Runtime.enable");
 await wait('document.querySelectorAll(".library button").length>=5 && document.querySelector(".figures").innerText[0]!=="—"');
 console.log("loaded",await js("document.querySelector('.figures').innerText"));
 await wait('document.querySelector(".frame img")?.naturalWidth>0 || document.querySelector(".bounds")');
 await snap("assets");
 await js('(()=>{const s=document.querySelector(".options select");s.value="check";s.dispatchEvent(new Event("change",{bubbles:true}))})()');
 await wait("document.querySelector('.pair')");
 await click(".options button.primary");
 await wait("document.querySelector('.log pre')");
 const result=await js("document.querySelector('.log pre').innerText");
 console.log("recipe",result.slice(0,230)); assert.ok(result.includes("OK recipes"));
 await click("nav button:nth-child(2)");
 await click(".rail>button:nth-of-type(2)");
 await wait('document.querySelector(".searchPane h1")?.innerText.includes("Меши")');
 await click(".empty button");
 await wait('document.querySelector(".hits button")');
 const title=await js("document.querySelector('.candidate h2').innerText");
 console.log("mesh",title); assert.match(title,/rubble/i);
 assert.ok(!await js('document.querySelector(".sample img")'));
 await snap("mesh");
 await call("Emulation.setDeviceMetricsOverride",{width:980,height:640,deviceScaleFactor:1,mobile:false});
 await click(".rail>button:nth-of-type(3)");
 await wait('document.querySelector(".searchPane h1").innerText.includes("Декали")');
 await click(".empty button");
 await wait("document.querySelector('.hits button')");
 assert.ok(!await js('document.querySelector(".sample img")'));
 await snap("decal");
 assert.ok(await js("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth"));
 await click("nav button:first-child");
 await wait('document.querySelector(".options select").value==="check"');
 await snap("small");
 assert.ok(await js("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth"));
 assert.deepEqual(errors,[]);
 console.log("PASS");
}finally{
 socket?.close();proc.kill();
}
