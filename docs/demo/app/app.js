// Draws the page: map view, table view and about view, all from the state kept in engine.js.
{
if(LOCAL)document.body.classList.add("local");
const phone=()=>innerWidth<=1000,body=document.body,cityList=[...new Set(P.map(p=>p.city))].sort(),sw=g=>`<i class="dot" style="background:var(--${g})"></i>`;
const COL={A:"#f7e65a",B:"#35b8b0",C:"#9a90ea"};

// ---- views, tabs and links such as #table, #video or #parcel-12
const tab=t=>{body.dataset.t=t;$$("#tabs button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.t===t));};
function show(v){body.dataset.v=v;$$("#views button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.v===v));
  v==="table"?$("#charts").append($("#dock")):body.insertBefore($("#dock"),$("#tabs"));if(v!=="about")$("video")?.pause();if(v==="map")M.map?.resize();update({view:1});}
function route(){const h=location.hash.slice(1),n=+h.match(/^parcel-(\d+)$/)?.[1],el=h&&document.getElementById(h);
  if(P[n-1]){show("map");open();select(n-1);if(phone())tab("parcel");}
  else if(h==="table"||h==="about")show(h);
  else if(el&&$("#about").contains(el)){show("about");el.scrollIntoView();}
  else show("map");}
// inside the dashboard the page has no address of its own, so there is none to change
const link=h=>{try{history.replaceState(null,"",h||location.pathname);}catch{}};
const go=v=>{link(v==="map"?"":"#"+v);show(v);if(v==="about")$("#about").scrollTop=0;};
$("#views").onclick=e=>{if(e.target.dataset.v)go(e.target.dataset.v);};$("#tabs").onclick=e=>{if(e.target.dataset.t)tab(e.target.dataset.t);};tab("leads");
const open=()=>body.classList.remove("wide");
$("#close").onclick=()=>{body.classList.add("wide");S.sel=null;update({sel:1});};

// ---- map
const pad=()=>phone()?{top:66,bottom:innerHeight*.54+62,left:20,right:20}:{top:64,bottom:246,left:parseInt(getComputedStyle(document.documentElement).getPropertyValue("--l"))+44,right:body.classList.contains("wide")?50:$("#right").offsetWidth+44};
let M={hov(){},fly(){}};
try{M=makeMap("map",{padding:pad(),flyPad:pad,flood:$("#map").dataset.flood,onpick:p=>{open();select(p.k,false);if(phone())tab("parcel");}});}
catch{$("#map").innerHTML='<p class="nomap">The map needs WebGL, which this browser has turned off. The list, table and scores still work.</p>';$(".ctl").hidden=true;}
$("#home").onclick=()=>M.home(pad());$("#zi").onclick=()=>M.map.zoomIn();$("#zo").onclick=()=>M.map.zoomOut();
$("#fl").hidden=!LAYERS.flood;$("#fl").onclick=e=>{const v=e.target.getAttribute("aria-pressed")!=="true";e.target.setAttribute("aria-pressed",v);M.layer("flood",v);};

// ---- filters, the same in both views
const cityOpts=`<option value="">Any city</option>${cityList.map(c=>`<option>${esc(c)}</option>`).join("")}`;
$$(".chips").forEach(c=>{c.innerHTML=["A","B","C"].map(g=>`<button class="chip" data-g="${g}"><i style="background:var(--${g})"></i><span></span></button>`).join("")+`<select class="chip" aria-label="Nearest city">${cityOpts}</select>`
  +(c.id==="chips2"?`<label class="chip">Acres <input type="number" data-a="min" min="${ACRES[0]}" max="${ACRES[1]}" aria-label="Smallest size in acres"> to <input type="number" data-a="max" min="${ACRES[0]}" max="${ACRES[1]}" aria-label="Largest size in acres"></label>`:"")+(D.checked?`<button class="chip" data-built>Hide likely built on</button>`:"");
  c.onclick=e=>{const b=e.target.closest("button");if(!b)return;if(b.dataset.g)S.g[b.dataset.g]^=1;else S.built=!S.built;update({filter:1});};
  c.onchange=e=>{const t=e.target;if(t.tagName==="SELECT")S.city=t.value;else S[t.dataset.a]=t.value===""?(t.dataset.a==="min"?0:1e9):+t.value;update({filter:1});};});

if(LOCAL)$$(".find").forEach(e=>{e.hidden=false;e.placeholder=D.owners?"Search owner, address, ID or city":"Search ID or city";e.oninput=()=>{S.q=e.value.trim().toLowerCase();$$(".find").forEach(o=>{if(o!==e)o.value=e.value;});update({filter:1});};});

// ---- weights
$("#mix").style.gridTemplateColumns=`repeat(${F.length},1fr)`;
$("#pre").innerHTML=PRESETS.map((p,i)=>`<option value="${i}">${p[0]}</option>`).join("")+`<option value="x" hidden>Your own mix</option>`;$("#pre").onchange=e=>preset(PRESETS[e.target.value][1]);
$("#mix").innerHTML=F.map((f,i)=>`<label title="${esc(f.label)}"><output></output><span class="vs"><input type="range" min="0" max="30" data-i="${i}" aria-label="${esc(f.label)}"></span>${SHORT[i]}</label>`).join("");$("#mix").oninput=e=>setW(+e.target.dataset.i,+e.target.value);
function controls(){const n={A:0,B:0,C:0};for(const p of P)n[p.g]++;
  $$(".chips [data-g]").forEach(b=>{const g=b.dataset.g;b.setAttribute("aria-pressed",!!S.g[g]);b.querySelector("span").textContent=g+" "+fmt(n[g]);b.title=`Grade ${g}: ${g==="A"?D.a_min.toFixed(1)+" or more":g==="B"?D.b_min.toFixed(1)+" to under "+D.a_min.toFixed(1):"below "+D.b_min.toFixed(1)}`;});
  $$("[data-built]").forEach(b=>b.setAttribute("aria-pressed",S.built));$$(".chips select").forEach(e=>{e.value=S.city;});$$(".chips input").forEach(e=>{if(document.activeElement!==e)e.value=S[e.dataset.a]===1e9?"":S[e.dataset.a];});
  $$("#mix input").forEach((e,i)=>{e.value=S.w[i];e.closest("label").querySelector("output").textContent=Math.round(S.w[i]);});const k=PRESETS.findIndex(p=>p[1].every((v,i)=>v===S.w[i]));$("#pre").value=k<0?"x":k;
  const same=order.slice(0,20).filter(p=>base20.has(p.k)).length;$("#moved").textContent=isDefault()?"Weights are judgment calls. Slide one and the map recolors.":`${same} of the tool's top 20 are still in your top 20.`;
  $$(".shl").forEach(b=>{b.textContent=S.saved.size?`Compare saved (${S.saved.size})`:"";});}

// ---- ranked list
let n=40;const thumbs=new Map(),th=p=>{if(!thumbs.has(p.k))thumbs.set(p.k,aerial(p,74,56,{sw:1.6}));return thumbs.get(p.k);};
const more=(el,size,add)=>{el.onscroll=()=>{if(el.scrollTop+el.clientHeight>el.scrollHeight-500)add();};};
more($("#list"),40,()=>{if(n<list().length){n+=40;rows();}});
const pickRow=(el,q)=>{el.onclick=e=>{const b=e.target.closest(q);if(!b)return;open();select(+b.dataset.k);if(phone()){if(body.dataset.v==="table")go("map");tab("parcel");}};el.onmouseover=e=>{const b=e.target.closest(q);M.hov(b?+b.dataset.k:null);};};
pickRow($("#list"),".row");pickRow($("#tb"),"tr");
function rows(){const l=list(),had=document.activeElement?.closest?.(".row")?.dataset.k;$("#count").textContent=l.length?`${fmt(l.length)} match, best first`:"Nothing matches. Turn a filter off.";
  $("#list").innerHTML=l.slice(0,n).map(p=>`<button class="row ${p.k===S.sel?"on":""}" data-k="${p.k}">${th(p)}<span><b>${p.acres} acres, ${esc(p.city)}</b><span class="s">${sw(p.g)}${p.g}, rank ${fmt(p.r)}${p.built?", may be built on":""}</span></span><span class="num">${p.s.toFixed(1)}</span></button>`).join("");
  if(had)$(`.row[data-k="${had}"]`)?.focus({preventScroll:true});}

// ---- one parcel
function parcel(){const p=P[S.sel];if(!p){$("#body").innerHTML='<p style="padding:20px">Pick a parcel on the map or in the list.</p>';return;}const was=new Set($$("#body details[open]").map(d=>d.dataset.i));
  $("#body").innerHTML=`<div id="photo">${p.photo?`<img src="${esc(p.photo[0])}" width="960" height="720" alt="Aerial photo of Parcel ${p.n}, outlined in orange">`:aerial(p,376,282,{lazy:false,sw:3,stroke:"#ff6a2b"})}<div class="cap">${p.photo?"Photo taken "+esc(p.photo[1])+". It may have changed.":"Photo date varies by place."} USGS</div></div>
  <div class="score"><span class="num">${p.s.toFixed(1)}</span><p><b>${sw(p.g)}Grade ${p.g}, rank ${fmt(p.r)}</b>${p.acres} acres, ${esc(p.f.City)}</p></div>
  ${LOCAL?`<dl class="own">${Object.entries(p.own).map(([k,v])=>`<dt>${esc(k)}</dt><dd>${k==="Parcel ID"&&p.cad?`<a href="${esc(p.cad)}" target="_blank" rel="noopener">${esc(v)}</a>`:esc(v)}</dd>`).join("")}</dl>`:""}<div class="acts"><button class="btn hot" id="sv">${S.saved.has(p.k)?"Saved":"Save to shortlist"}</button><button class="btn" id="zm">Zoom to it</button></div>
  <h2>Why it scored this way</h2>${F.map((f,i)=>{const x=pts(p,i);return`<details class="f" data-i="${i}" ${was.has(""+i)?"open":""}><summary><span>${esc(f.label)} <em>${esc(p.m[i])}</em></span><span class="v">${x.got.toFixed(1)} of ${x.max.toFixed(1)}</span><span class="bar ${x.share<.35?"low":""}"><i style="width:${x.max?x.share*100:0}%"></i></span></summary><p>${esc(why(i))}</p></details>`}).join("")}
  ${LOCAL?"":`<details class="f"><summary><span>Owner in another state <em>left out here</em></span><span class="v">not shown</span></summary><p>The full tool has this tenth factor. It says something about a person, so this public page leaves it out.</p></details>`}
  <h2>Also measured</h2><p class="small" style="margin:0 16px 6px">Flood zone: ${esc(p.f["Flood zone"])}. Tax value: ${esc(p.f["Tax value"])}.</p>
  <div class="warn"><b>Check first</b>${warnings(p).map(w=>`<p>${esc(w)}</p>`).join("")}<p>This is a lead to research, not an appraisal, and not for sale as far as we know. Zoning, utilities and title aren't checked. Outlines are approximate.</p></div>`;
  $("#sv").onclick=()=>save(p.k);$("#zm").onclick=()=>{if(body.dataset.v!=="map")go("map");M.fly(p,{maxZoom:16.5});};}

// ---- table
const RAMP=["#2b3222","#3c4531","#525c45","#6c775c","#899476","#a3ad8d","#b8c1a1","#cdd5b6"],heat=x=>RAMP[Math.min(7,Math.floor(x*8))];
const COLS=[["Rank",p=>p.r,"n"],["Parcel",p=>p.n,""],["Grade",p=>p.r,""],["Score",p=>-p.s,"n"],["Acres",p=>-p.acres,"n"],["City",p=>p.city,""],["Tax value an acre",p=>p.vpa??1e9,"n hm"],...SHORT.map((s,i)=>[s,p=>-p.pts[i],"h9 hm"])];let so=0,up=1,m=60;
const sorted=()=>{const l=list(),f=COLS[so][1];return so||up<0?l.sort((a,b)=>{const x=f(a),y=f(b);return(x<y?-1:x>y?1:a.r-b.r)*up;}):l;};
$("#th").onclick=e=>{const b=e.target.closest("button");if(b){const i=+b.dataset.i;if(so===i)up=-up;else so=i,up=1;m=60;table();$(`#th [data-i="${i}"]`).focus();}};
const grow=()=>{if(m<list().length){m+=80;table();}};more($("#tw"),80,grow);more($("#table"),80,grow);
function table(){const l=sorted();$("#th").innerHTML="<tr>"+COLS.map((c,i)=>{const rise=[0,1,2,5,6].includes(i)===up>0;return`<th class="${c[2]} ${i===so?"s"+(rise?" up":""):""}" ${i===so?`aria-sort="${rise?"ascending":"descending"}"`:""}><button data-i="${i}">${c[0]}</button></th>`;}).join("")+"</tr>";
  $("#count2").textContent=l.length?`${fmt(l.length)} of ${fmt(P.length)} parcels`:"Nothing matches. Widen a filter.";$("#csv").disabled=!l.length;
  $("#tb").innerHTML=l.slice(0,m).map(p=>`<tr data-k="${p.k}" class="${p.k===S.sel?"on":""}"><td class="n">${fmt(p.r)}</td><td><button class="pick" aria-label="Parcel ${esc(p.tag)}">${esc(p.tag)}</button>${p.built?' <span class="small" title="A later check found signs of a building or bare ground">built?</span>':""}</td><td>${sw(p.g)}${p.g}</td><td class="n"><b>${p.s.toFixed(1)}</b></td><td class="n">${p.acres.toFixed(1)}</td><td>${esc(p.city)}</td><td class="n hm">${p.vpa?"$"+fmt(p.vpa):"no data"}</td>${F.map((x,i)=>`<td class="h9 hm" title="${esc(x.label)}: ${esc(p.m[i])}"><i style="background:${heat(p.pts[i]/x.max)}"></i></td>`).join("")}</tr>`).join("");}
$("#csv").onclick=()=>{const q=v=>`"${String(v).replace(/"/g,'""')}"`,head=["rank","parcel","grade","score","acres","nearest_city","tax_value_per_acre",...F.map(f=>"points: "+f.label.toLowerCase()),"may_be_built_on","note"];
  const r=[head,...sorted().map(p=>[p.r,LOCAL?p.id:"Parcel "+p.n,p.g,p.s.toFixed(2),p.acres,p.city,p.vpa??"",...F.map((f,i)=>pts(p,i).got.toFixed(2)),p.built?"yes":D.checked?"no sign found":"not checked","Screening lead, not an appraisal"])];
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([r.map(x=>x.map(q).join(",")).join("\n")+"\n"],{type:"text/csv"}));a.download="land-screener-list.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};

// ---- charts: how scores spread (drag to filter), and score against tax value
const H=$("#hist"),C=$("#sca"),LO=20,HI=95,h=128;
function hist(){const W=H.clientWidth;if(!W)return;const st=2.5,nb=(HI-LO)/st,X=v=>(v-LO)/(HI-LO)*W,b=[...Array(nb)].map(()=>({A:0,B:0,C:0}));for(const p of P)b[clamp(Math.floor((p.s-LO)/st),0,nb-1)][p.g]++;
  const mx=Math.max(...b.map(x=>x.A+x.B+x.C));H.setAttribute("viewBox",`0 0 ${W} 150`);let s="";
  b.forEach((x,i)=>{let y=h;const a=LO+i*st,out=S.range&&(a+st<=S.range[0]||a>=S.range[1]);for(const g of["C","B","A"]){const k=x[g]/mx*(h-8);if(k){y-=k;s+=`<rect x="${X(a)+1}" y="${y}" width="${W/nb-2}" height="${Math.max(k-1,.8)}" fill="${COL[g]}" opacity="${out?.22:1}"><title>${x.A+x.B+x.C} parcels score ${a} to ${a+st}</title></rect>`;}}});
  const p=P[S.sel];if(p)s+=`<path d="M${X(p.s)} 0V${h}" stroke="#fff" stroke-width="2"/>`;
  H.innerHTML=s+`<path d="M0 ${h}.5H${W}" stroke="#5b6547"/>`+[30,50,70,90].map(v=>`<text x="${X(v)}" y="145" text-anchor="middle">${v}</text>`).join("");$("#rng").innerHTML=S.range?`${S.range.map(v=>v.toFixed(0)).join(" to ")} <button class="link" id="clr">Clear</button>`:"Drag to filter";}
{let from=null;const at=e=>{const r=H.getBoundingClientRect();return clamp((e.clientX-r.left)/r.width,0,1)*(HI-LO)+LO;};H.style.cssText="cursor:ew-resize;touch-action:pan-y";
 H.onpointerdown=e=>{from=at(e);H.setPointerCapture(e.pointerId);};H.onpointermove=e=>{if(from===null)return;const v=at(e);if(Math.abs(v-from)>1){S.range=[Math.min(v,from),Math.max(v,from)];update({filter:1});}};H.onpointerup=H.onpointercancel=()=>{from=null;};
 $("#rng").onclick=e=>{if(e.target.id==="clr"){S.range=null;update({filter:1});}};}
// the value axis: the smallest round top that fits nearly every parcel
const TOPV=(v=>[1e4,2.5e4,5e4,1e5,2.5e5,5e5,1e6].find(t=>v.filter(x=>x>t).length<=v.length*.025)||2.5e6)(P.flatMap(p=>p.vpa?[p.vpa]:[])),KV=TOPV/1000;function sca(){const W=C.clientWidth;if(!W)return;const X=v=>30+(clamp(v,LO,HI)-LO)/(HI-LO)*(W-36),Y=v=>h-v/TOPV*(h-8),l=order.filter(p=>p.vpa&&match(p)),q=P[S.sel];C.setAttribute("viewBox",`0 0 ${W} 150`);
  C.innerHTML=[0,KV/2,KV].map(v=>`<path d="M30 ${Y(v*1e3)}H${W}" stroke="#333a29"/><text x="25" y="${Y(v*1e3)+4}" text-anchor="end">${v?v+"k":0}</text>`).join("")+l.filter(p=>p.vpa<=TOPV).reverse().map(p=>`<circle cx="${X(p.s).toFixed(1)}" cy="${Y(p.vpa).toFixed(1)}" r="2" fill="${COL[p.g]}"/>`).join("")+(q?.vpa&&q.vpa<=TOPV?`<circle cx="${X(q.s)}" cy="${Y(q.vpa)}" r="6" fill="#fff" stroke="#171b13" stroke-width="2"/>`:"")+[30,50,70,90].map(v=>`<text x="${X(v)}" y="145" text-anchor="middle">${v}</text>`).join("");
  const over=l.filter(p=>p.vpa>TOPV).length;$("#over").textContent=over?`${over} over $${KV}k`:"";
  C.onclick=e=>{const r=C.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;let b,bd=16;for(const p of l){const d=Math.hypot(X(p.s)-x,Y(p.vpa)-y);if(d<bd)bd=d,b=p;}if(b){open();select(b.k);}};C.style.cursor="pointer";}
new ResizeObserver(()=>{hist();sca();}).observe(H);

// ---- shortlist, side by side
const dlg=$("#dlg");dlg.onclick=e=>{if(e.target===dlg||e.target.dataset.close!==undefined)dlg.close();const k=e.target.dataset.rm;if(k!==undefined){save(+k);S.saved.size?compare():dlg.close();}};
function compare(){const s=[...S.saved].map(k=>P[k]).sort((a,b)=>a.r-b.r);
  dlg.innerHTML=`<h2>Your shortlist</h2><p class="small" style="margin:0">${s.length>1?"Yellow marks the best of these on each factor. ":""}Saved in this browser only.</p><div class="cmp scr">${s.map(p=>`<div>${aerial(p,230,155,{lazy:false})}<div class="num">${p.s.toFixed(1)}</div><b>${p.acres} acres, ${esc(p.city)}</b><p class="small" style="margin:2px 0 8px">Grade ${p.g}, rank ${fmt(p.r)}${p.built?", may be built on":""}</p>${F.map((f,i)=>{const hi=Math.max(...s.map(q=>q.pts[i])),best=p.pts[i]===hi&&s.some(q=>q.pts[i]<hi);return`<div class="l ${best?"best":""}"><span>${SHORT[i]}</span><span>${esc(p.m[i])}</span><u><i style="width:${p.pts[i]/f.max*100}%"></i></u></div>`}).join("")}<p><button class="link" data-rm="${p.k}">Remove</button></p></div>`).join("")}</div><button class="btn" data-close>Close</button>`;if(!dlg.open)dlg.showModal();}
$$(".shl").forEach(b=>{b.onclick=compare;});

// ---- facts from the scan, on the about page and in the header
const all=D.funnel[0][1],kept=P.length;$("#sum").textContent=`${fmt(all)} parcels checked, ${fmt(kept)} kept. Leads to research, not appraisals.`;$(".fun i").style.width=kept/all*100+"%";$("#how").onclick=()=>{go("about");link("#narrowed");$("#narrowed").scrollIntoView();};
$("#fromto").textContent=`From ${fmt(all)} parcels to ${fmt(kept)}`;$("#steps").innerHTML=D.funnel.map(([l,v])=>`<div><span>${esc(l)}</span><i style="width:${v/all*100}%"></i><b class="num">${fmt(v)}</b></div>`).join("");$("#notes").innerHTML=D.notes.map(t=>`<li>${esc(t)}</li>`).join("");if($("#scan"))$("#scan").textContent=D.scanned;

on(w=>{if(w.filter||w.rank){n=40;m=60;$("#list").scrollTop=0;}controls();const t=body.dataset.v==="table";if(t){table();hist();sca();}else rows();if(w.sel||w.rank||w.saved||w.view)parcel();if(w.sel)$("#body").scrollTop=0;});
addEventListener("hashchange",route);route();if(P[S.sel]&&!/^#parcel-/.test(location.hash))update({sel:1});
}
