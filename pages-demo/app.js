"use strict";
const $=id=>document.getElementById(id);
const element=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
let manifest,active,receipt,selected,generation=0;
function viewLineage(id,rows){
 const box=$(id);box.replaceChildren();
 if(!rows.length)box.append(element("p","No corresponding source row."));
 for(const row of rows){const r=element("div",undefined,"row");r.append(element("strong","Source position "+row.position+" · "+row.amount_minor+" minor units"));if(row.source)r.append(element("pre",JSON.stringify(row.source,null,2)));box.append(r);}
}
function inspect(group){
 selected=group; $("detail-title").textContent=group.id+" / "+group.currency+" · "+group.status;
 $("totals").textContent="left_total_minor" in group?"Group totals in minor units: "+(group.left_total_minor??"absent")+" / "+(group.right_total_minor??"absent")+" · difference "+(group.difference_minor??"not comparable"):"Strict comparison; no aggregation inferred.";
 viewLineage("left",group.left);viewLineage("right",group.right);
 for(const b of $("groups").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.key===group.id+"|"+group.currency));
}
function render(){
 const status=$("filter").value, rows=receipt.report.filter(r=>status==="all"||r.status===status);
 $("count").textContent=rows.length+" of "+receipt.report.length+" native groups";
 const box=$("groups");box.replaceChildren();
 for(const group of rows){const b=element("button",undefined,"group");b.type="button";b.dataset.key=group.id+"|"+group.currency;b.setAttribute("aria-pressed","false");b.append(element("strong",group.id),element("span",group.currency),element("span",group.status,"status"),element("span",group.left.length+" / "+group.right.length+" rows"));b.onclick=()=>inspect(group);box.append(b);}
 if(!rows.length){selected=null;$("detail-title").textContent="No groups with that status.";$("totals").textContent="";viewLineage("left",[]);viewLineage("right",[]);}
 else inspect(rows.includes(selected)?selected:rows[0]);
}
async function choose(entry){
 const req=++generation;active=entry;$("error").hidden=true;$("filter").disabled=true;$("groups").replaceChildren();$("digest").textContent="";$("download").removeAttribute("href");$("detail-title").textContent="Loading verified groups...";$("totals").textContent="";viewLineage("left",[]);viewLineage("right",[]);$("profile").textContent="Loading native capture...";
 try{const res=await fetch("./"+entry.file);if(!res.ok)throw Error("Receipt unavailable");const bytes=await res.arrayBuffer();
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join("");
 if(digest!==entry.file_sha256)throw Error("Receipt digest mismatch");
 const record=JSON.parse(new TextDecoder().decode(bytes));if(record.receipt_sha256!==entry.receipt_sha256||record.report.length!==entry.group_count)throw Error("Receipt envelope mismatch");
 if(req!==generation)return;receipt=record;selected=null;
 for(const b of $("cases").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.key===entry.key));
 $("profile").textContent=record.runtime+" · "+entry.title+" · "+(entry.exit_code===3?"Review denied (native exit 3)":"Native replay verified");
 $("digest").textContent=record.receipt_sha256;$("download").href="./"+entry.file;
 $("filter").replaceChildren(element("option","All groups"));$("filter").firstElementChild.value="all";
 for(const status of [...new Set(record.report.map(r=>r.status))].sort()){const o=element("option",status);o.value=status;$("filter").append(o);}
 $("filter").disabled=false;render();
 }catch(e){if(req!==generation)return;$("error").hidden=false;$("error").textContent="Native capture is unavailable or failed its integrity check. No substitute data shown.";$("download").removeAttribute("href");$("digest").textContent="";$("detail-title").textContent="No verified group."; $("totals").textContent="";viewLineage("left",[]);viewLineage("right",[]);}
}
async function start(){
 try{const res=await fetch("./index.json");if(!res.ok)throw Error("Manifest unavailable");manifest=await res.json();$("source").textContent=manifest.source;
 for(const entry of manifest.cases){const b=element("button",entry.title);b.type="button";b.dataset.key=entry.key;b.setAttribute("aria-pressed","false");b.onclick=()=>choose(entry);$("cases").append(b);}
 $("filter").onchange=render;await choose(manifest.cases[0]);
 }catch(e){$("error").hidden=false;$("error").textContent="Native manifest unavailable.";}
}
start();