// The demo's engine: data, scoring, filters, shortlist, map and aerial crops. app.js draws the page with it.
// COUNTY and LAYERS come from scripts/build_county_page.py. Everything runs in the visitor's browser.
const D=COUNTY,F=D.factors,P=D.parcels,$=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])),fmt=n=>n.toLocaleString("en-US");
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x)),calm=matchMedia("(prefers-reduced-motion:reduce)").matches;
const TILE={url:D.tiles,size:256,max:16};
const merc=([x,y])=>[(x+180)/360,(1-Math.asinh(Math.tan(y*Math.PI/180))/Math.PI)/2];
const SHORT=F.map(f=>({flat:"Flat",road:"Road",city:"City",growth:"Growth",shape:"Shape",wetlands:"Wetland",soils:"Soil",canopy:"Trees",value:"Value",owner:"Owner"})[f.key]),IX=Object.fromEntries(F.map((f,i)=>[f.key,i]));
const GROW=+(F[IX.growth]?.why[1].match(/\d+/)?.[0]??25),LOCAL=!!D.local,ACRES=D.acres||[10,200];
P.forEach((p,i)=>{p.k=i;p.n=i+1;p.f=Object.fromEntries(p.facts);
  p.ll=p.geo.map(g=>g.map(r=>{let x=0,y=0;const o=[];for(let i=0;i<r.length;i+=2){x+=r[i];y+=r[i+1];o.push([x/1e5,y/1e5]);}o.push(o[0]);return o;}));
  const a=p.ll.flat(2);p.bb=[Math.min(...a.map(c=>c[0])),Math.min(...a.map(c=>c[1])),Math.max(...a.map(c=>c[0])),Math.max(...a.map(c=>c[1]))];
  const v=p.f["Tax value"];p.vpa=v[0]==="$"?+v.slice(1).split(" ")[0].replace(/,/g,""):null;
  const at=k=>k in IX?p.pts[IX[k]]/F[IX[k]].max:0,has=t=>p.flags.some(s=>s.startsWith(t)),gr=at("growth"),so=at("soils"),sh=at("shape"),rat=v.match(/, (\d+)%/);
  // the measured value behind each factor, in the same order as F
  const m={flat:p.f["Average slope"]+" slope",road:p.f["Major road"],city:p.f.City.replace(/ from .*/,""),growth:has("Population")?"no data":gr>=1?GROW+"% or more":gr<=0?"not growing":"about "+(gr*GROW).toFixed(0)+"%",
    shape:sh>.95?"compact":sh>.6?"fairly compact":sh>.25?"irregular":"long or broken up",wetlands:p.f.Wetland.replace(" of the parcel",""),
    soils:has("No soil")?"no data":so>.9?"no limits found":so>.4?"some limits":"very limited",canopy:p.f["Tree cover"],value:has("Value scored")||!rat?"can't compare":rat[1]+"% of nearby",owner:p.f["Owner's state"]};
  p.m=F.map(f=>m[f.key]);p.tag=LOCAL?p.id:p.n;if(LOCAL)p.find=[p.id,p.city,...Object.values(p.own)].join(" ").toLowerCase();});
// say so when a factor hardly separates this county's parcels
const LOW=F.map((f,i)=>P.filter(p=>p.pts[i]<f.max*.1).length/P.length);
const why=i=>F[i].why.join(" ")+(LOW[i]>.5?` ${Math.round(LOW[i]*100)}% of the parcels here get almost none.`:"");
const COUNTY_BB=[Math.min(...P.map(p=>p.bb[0])),Math.min(...P.map(p=>p.bb[1])),Math.max(...P.map(p=>p.bb[2])),Math.max(...P.map(p=>p.bb[3]))];

const LIST="saved-"+D.name+"-"+D.scanned;
const store=(k,d)=>{try{return JSON.parse(localStorage.getItem("uls-"+k))??d}catch{return d}},keep=(k,v)=>{try{localStorage.setItem("uls-"+k,JSON.stringify(v))}catch{}};
const DEF=F.map(f=>f.max);
const S={w:[...DEF],sel:0,g:{A:1,B:1,C:1},city:"",q:"",min:ACRES[0],max:ACRES[1],built:false,range:null,saved:new Set(store(LIST,[]).filter(k=>P[k]))};
// starting points for the sliders, not recommendations
const mix=o=>F.map(f=>o[f.key]??0);
const PRESETS=[["The tool's weights",DEF],["Easy to build on",mix({flat:24,road:10,city:10,growth:6,shape:10,wetlands:18,soils:18,canopy:10,value:4})],["Close to town",mix({flat:8,road:22,city:28,growth:22,shape:4,wetlands:6,soils:4,canopy:2,value:4})],["Low tax value",mix({flat:8,road:10,city:10,growth:6,shape:4,wetlands:8,soils:4,canopy:2,value:30})]];
const total=()=>S.w.reduce((a,b)=>a+b,0)||1,isDefault=()=>S.w.every((v,i)=>v===DEF[i]);
let order=[];
function rank(){const t=total();for(const p of P){p.s=p.pts.reduce((a,v,i)=>a+v/F[i].max*S.w[i],0)*100/t;p.s=Math.round(p.s*1e9)/1e9;p.g=p.cap?"C":p.s>=D.a_min-1e-9?"A":p.s>=D.b_min-1e-9?"B":"C";}
  // with the tool's own weights, ties keep the tool's order (k)
  const own=isDefault();order=[...P].sort((a,b)=>b.s-a.s||(own?0:b.acres-a.acres)||a.k-b.k);order.forEach((p,i)=>{p.r=i+1;});}
const match=p=>S.g[p.g]&&(!S.q||p.find.includes(S.q))&&(!S.city||p.city===S.city)&&p.acres>=S.min&&p.acres<=S.max&&!(S.built&&p.built)&&(!S.range||(p.s>=S.range[0]&&p.s<S.range[1]));
rank();const base20=new Set(order.slice(0,20).map(p=>p.k));
const list=()=>order.filter(match);
const pts=(p,i)=>{const m=S.w[i]*100/total();return{share:p.pts[i]/F[i].max,got:p.pts[i]/F[i].max*m,max:m}};
const warnings=p=>[...(p.built?["A later check found signs of a building or bare ground. Look at a recent photo first."]:[]),...p.flags];

const subs=[];const on=f=>subs.push(f);
// redraw at most once a frame, remembering everything that changed since the last one
let queued=0,what={};
function update(w={}){if(w.rank)rank();Object.assign(what,w);if(!queued)queued=requestAnimationFrame(()=>{const w=what;queued=0;what={};subs.forEach(f=>f(w));});}
const select=(k,fly=true)=>{S.sel=k;update({sel:1,fly});};
const setW=(i,v)=>{S.w[i]=v;update({rank:1,w:1});},preset=a=>{S.w=[...a];update({rank:1,w:1});};
const save=k=>{S.saved.has(k)?S.saved.delete(k):S.saved.add(k);keep(LIST,[...S.saved]);update({saved:1});};

// without a connection the outline still shows, with no broken-picture marks
addEventListener("error",e=>{if(e.target.closest?.(".aer"))e.target.style.visibility="hidden";},true);
// A cropped aerial photo of any parcel from map tiles, with its outline. No per-parcel image needed.
function aerial(p,w,h,{pad=1.7,stroke="#fff",sw=2,lazy=true}={}){
  const [x0,y1]=merc([p.bb[0],p.bb[1]]),[x1,y0]=merc([p.bb[2],p.bb[3]]),W=Math.min(w/((x1-x0)*pad),h/((y1-y0)*pad));
  const cx=(x0+x1)/2,cy=(y0+y1)/2,ox=cx*W-w/2,oy=cy*W-h/2;
  let z=Math.ceil(Math.log2(W*Math.min(devicePixelRatio,2)/TILE.size)-(w<150?.9:.3));
  const tiles=z=>{const s=W/2**z,o=[];for(let x=Math.floor(ox/s);x*s<ox+w;x++)for(let y=Math.floor(oy/s);y*s<oy+h;y++)o.push([x,y,s]);return o;};
  z=clamp(z,6,TILE.max);
  const im=tiles(z).map(([x,y,s])=>`<img alt="" decoding="async" loading="${lazy?"lazy":"eager"}" src="${TILE.url.replace("{z}",z).replace("{x}",x).replace("{y}",y)}" style="position:absolute;max-width:none;left:${((x*s-ox)/w*100).toFixed(2)}%;top:${((y*s-oy)/h*100).toFixed(2)}%;width:${(s/w*100+.3).toFixed(2)}%;height:${(s/h*100+.3).toFixed(2)}%">`).join("");
  const d=p.ll.flat().map(r=>"M"+r.map(c=>{const[a,b]=merc(c);return(a*W-ox).toFixed(1)+" "+(b*W-oy).toFixed(1)}).join("L")+"Z").join("");
  return `<span class="aer" role="img" aria-label="Aerial photo of Parcel ${p.n}, outlined" style="position:relative;display:block;overflow:hidden;aspect-ratio:${w}/${h};background:#39402f">${im}<svg viewBox="0 0 ${w} ${h}" style="position:absolute;inset:0;width:100%;height:100%"><path d="${d}" fill="none" stroke="#000" stroke-opacity=".45" stroke-width="${sw+2}"/><path d="${d}" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-linejoin="round"/></svg></span>`;}

function makeMap(el,o={}){
  const C={A:"#f7e65a",B:"#35b8b0",C:"#8a7fe0",sel:"#fff",...o.colors};
  const geo=(f)=>({type:"FeatureCollection",features:f}),feat=p=>({type:"Feature",id:p.k,properties:{},geometry:{type:"MultiPolygon",coordinates:p.ll}});
  const grade=["match",["feature-state","g"],"A",C.A,"B",C.B,C.C],vis=(a,b)=>["case",["boolean",["feature-state","v"],false],["case",["boolean",["feature-state","h"],false],b,a],0];
  const map=new maplibregl.Map({container:el,bounds:COUNTY_BB,fitBoundsOptions:{padding:o.padding||30},maxZoom:17.5,minZoom:7,attributionControl:false,dragRotate:false,pitchWithRotate:false,fadeDuration:150,cooperativeGestures:false,
    style:{version:8,sources:{usgs:{type:"raster",tiles:[TILE.url],tileSize:devicePixelRatio>1?128:256,maxzoom:TILE.max},
      parcels:{type:"geojson",data:geo(P.map(feat))},sel:{type:"geojson",data:geo([])},flood:{type:"geojson",data:LAYERS.flood===true?o.flood:LAYERS.flood||geo([])},roads:{type:"geojson",data:{type:"Feature",properties:{},geometry:LAYERS.roads}}},
     layers:[{id:"bg",type:"background",paint:{"background-color":"#2b3324"}},
      {id:"usgs",type:"raster",source:"usgs",paint:{"raster-saturation":o.sat??-.12,"raster-brightness-max":o.bright??.92,"raster-contrast":.04}},
      {id:"flood",type:"fill",source:"flood",layout:{visibility:"none"},paint:{"fill-color":"#3d9bff","fill-opacity":.42}},
      {id:"roads",type:"line",source:"roads",paint:{"line-color":"#fff","line-opacity":["interpolate",["linear"],["zoom"],9,.55,13,.25],"line-width":["interpolate",["linear"],["zoom"],8,.6,12,2]}},
      {id:"fill",type:"fill",source:"parcels",paint:{"fill-color":grade,"fill-opacity":["interpolate",["linear"],["zoom"],9,vis(.62,.95),12.5,vis(.34,.55),15,vis(.06,.2)]}},
      {id:"line",type:"line",source:"parcels",paint:{"line-color":grade,"line-opacity":vis(.95,1),"line-width":["interpolate",["linear"],["zoom"],9,.5,12,1.3,15,2.4]}},
      {id:"sel0",type:"line",source:"sel",layout:{"line-join":"round"},paint:{"line-color":"#000","line-opacity":.55,"line-width":["interpolate",["linear"],["zoom"],9,5,15,8]}},
      {id:"sel1",type:"line",source:"sel",layout:{"line-join":"round"},paint:{"line-color":C.sel,"line-width":["interpolate",["linear"],["zoom"],9,2.5,15,4]}}]}});
  map.touchZoomRotate.disableRotation();
  const T=LAYERS.cities.map((c,i)=>{const e=document.createElement("div");e.className="town";e.textContent=c.n;new maplibregl.Marker({element:e}).setLngLat(c.c).addTo(map);return e;});
  // biggest cities first; a name that would touch one already placed stays hidden
  const labels=()=>{const used=[];T.forEach((e,i)=>{const q=map.project(LAYERS.cities[i].c),w=e.textContent.length*3.9+6,b=[q.x-w,q.y-11,q.x+w,q.y+11],hit=used.some(u=>b[0]<u[2]&&b[2]>u[0]&&b[1]<u[3]&&b[3]>u[1]);if(!hit)used.push(b);e.style.visibility=hit?'hidden':'';});};map.on("zoom",labels);labels();
  const st=[];let ready=false;
  const paint=()=>{if(!ready)return;for(const p of P){const v=match(p),k=p.g+v;if(st[p.k]!==k){st[p.k]=k;map.setFeatureState({source:"parcels",id:p.k},{g:p.g,v});}}
    map.getSource("sel").setData(geo(S.sel==null?[]:[feat(P[S.sel])]));};
  const fly=(p=P[S.sel],x={})=>map.fitBounds(p.bb,{padding:x.padding||o.flyPad?.()||80,maxZoom:x.maxZoom||15,duration:calm||x.now?0:1400,...x.opts});
  let h=null;const hov=k=>{if(h===k)return;if(h!=null)map.setFeatureState({source:"parcels",id:h},{h:false});h=k;if(k!=null)map.setFeatureState({source:"parcels",id:k},{h:true});};
  const tip=document.createElement("div");tip.className="tip";tip.hidden=true;map.getContainer().append(tip);
  const at=e=>{const r=7,b=[[e.point.x-r,e.point.y-r],[e.point.x+r,e.point.y+r]];let f=map.queryRenderedFeatures(e.point,{layers:["fill"]}).find(f=>match(P[f.id]))||map.queryRenderedFeatures(b,{layers:["fill"]}).find(f=>match(P[f.id]));return f?P[f.id]:null;};
  map.on("style.load",()=>{ready=true;paint();o.onload?.(map);});
  map.on("mousemove",e=>{if(!ready)return;const p=at(e);map.getCanvas().style.cursor=p?"pointer":"";hov(p?p.k:null);tip.hidden=!p;
    if(p){tip.innerHTML=`<b>${p.s.toFixed(1)}</b> Grade ${p.g}, rank ${fmt(p.r)}<br>${p.acres} acres near ${esc(p.city)}`;tip.style.transform=`translate(${Math.min(e.point.x+14,map.getContainer().clientWidth-190)}px,${e.point.y+14}px)`;}});
  map.on("mouseout",()=>{hov(null);tip.hidden=true;});
  map.on("click",e=>{const p=at(e);if(p){tip.hidden=true;o.onpick?o.onpick(p):select(p.k,false);}});
  on(w=>{paint();if(w.fly&&!o.noFly)fly();});
  return {map,fly,hov,home:x=>map.fitBounds(COUNTY_BB,{padding:x||o.padding||30,duration:calm?0:1200}),layer:(id,v)=>map.setLayoutProperty(id,"visibility",v?"visible":"none")};}
