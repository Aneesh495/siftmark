import { chromium } from "playwright";
import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
const [dir,url]=process.argv.slice(2);
const manifest=JSON.parse(await readFile(dir+"/index.json","utf8"));
const browser=await chromium.launch({headless:true});
try{for(const width of [1280,375]){
 const page=await browser.newPage({viewport:{width,height:850}});const errors=[];page.on("pageerror",e=>errors.push(String(e)));await page.goto(url);
 for(const entry of manifest.cases){
  await page.locator('#cases button[data-key="'+entry.key+'"]').click();
  await page.waitForFunction(x=>document.querySelector("#digest").textContent===x,entry.receipt_sha256);
  const raw=await readFile(dir+"/"+entry.file,"utf8"),receipt=JSON.parse(raw);
  const groups=await page.locator("#groups .group").allTextContents();assert.equal(groups.length,receipt.report.length);
  for(const group of receipt.report){
   const button=page.locator("#groups .group").filter({hasText:group.id}).filter({hasText:group.currency}); const matching=await button.count();assert.equal(matching,1);
   await button.click();assert.ok((await page.locator("#detail-title").innerText()).includes(group.status));
   for(const [side,rows] of [["left",group.left],["right",group.right]])for(const r of rows){assert.ok((await page.locator("#"+side).innerText()).includes("Source position "+r.position+" · "+r.amount_minor));}
  }
  const s=receipt.report[0].status;await page.locator("#filter").selectOption(s);assert.equal(await page.locator("#groups .group").count(),receipt.report.filter(r=>r.status===s).length);
  if(entry.exit_code===3)assert.ok((await page.locator("#profile").innerText()).includes("Review denied"));
  assert.equal(await page.locator("#source").textContent(),manifest.source);
  const received=await page.request.get(new URL(entry.file,url).href);assert.equal(await received.text(),raw);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 }
 assert.deepEqual(errors,[]);await page.close();
}console.log("Native strict, grouped, mapped, denied policy, all row lineage and digest exports verified on desktop and mobile.");}finally{await browser.close();}