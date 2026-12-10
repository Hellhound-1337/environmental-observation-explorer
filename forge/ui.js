"use strict";
const $=id=>document.getElementById(id);
const el=(tag,text)=>{const x=document.createElement(tag);if(text!==undefined)x.textContent=text;return x;};
let snapshot=null,last=null,busy=false,sourceState=null;
const palette=["#8df1d1","#ffc681","#b9a8ff","#ffa9ce"];
const statuses={reported:"Reported",measured_zero:"Measured zero",trace:"Trace (not zero)",missing:"Missing within snapshot",withheld:"Withheld by quality rule",outside_snapshot:"Outside snapshot"};
function announce(t,error=false){$("message").textContent=t;$("message").className=error?"error":"";}
function clear(){last=null;for(const i of ["calendar-coverage","map-context","holdout-rule","held","table","points","trend","location","legends","pairs","reference-data","reference-ranks"])$(i).replaceChildren();$("reference-section").hidden=true;$("summary").textContent="No current comparison.";$("json").disabled=$("csv").disabled=true;}
function locks(){
  for(const i of ["run","restore","import","file"])$(i).disabled=busy;
  $("refresh-btn").disabled=busy||!!sourceState?.offline||!!sourceState?.refresh_blocked;
  $("freeze").disabled=busy||!sourceState?.freeze_allowed;
  for(const slot of ["frozen","last"])$("replay-"+slot).disabled=busy||!sourceState?.slots[slot]?.available;
}
function request(path,body){
  return fetch(path,body===undefined?undefined:{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(body)})
    .then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||"Request refused");return x;});
}
function setData(data){
  snapshot=data;const p=data.provenance;
  $("source").replaceChildren(...[
    ["Source",p.provider],["Mode",p.transport],["Observed calendar",data.display_extent.start+" through "+data.display_extent.end],
    ["Fetched UTC",p.retrieved_utc||"Not supplied for local input"],["Publication",p.source_publication_date||"Not reported"],
    ["Coordinates","As supplied; no geographic datum inferred"],
    ["Original source flags",p.source_lineage?.map(x=>x.code+": "+x.label+" ("+x.count+" flags)").join("; ")||"No NOAA source flags"],
    ["Raw SHA-256",p.raw_sha256],["Quality",p.quality_note]
  ].flatMap(([k,v])=>[el("dt",k),el("dd",v)]));
  const ss=data.stations.slice().sort((a,b)=>a.id==="USW00094728"?-1:b.id==="USW00094728"?1:a.id.localeCompare(b.id));
  const opts=()=>ss.map(s=>{const a=el("option",s.name);a.value=s.id;return a;});
  const empty=()=>{const option=el("option","None");option.value="";return option;};
  $("one").replaceChildren(...opts());
  for(const key of ["two","three","four"])$(key).replaceChildren(empty(),...opts());
  $("two").value=ss[1]?.id||"";
  $("start").value=data.display_extent.start;
  const firstDate=new Date(data.display_extent.start+"T00:00:00Z");firstDate.setUTCDate(firstDate.getUTCDate()+89);
  $("end").value=[firstDate.toISOString().slice(0,10),data.display_extent.end].sort()[0];
  $("region").value="none";$("use-reference").checked=false;$("ref-start").value="";$("ref-end").value="";
  clear();
}
async function sourceSummary(){
  const state=await request("/sources");
  sourceState=state;
  const lines=[state.persistent?"Persistent NOAA cache enabled.":"No persistent cache; launch with an approved cache directory to freeze or replay."];
  if(state.startup_note)lines.push(state.startup_note);
  if(state.offline)lines.push("Offline mode: provider refresh disabled.");
  if(state.refresh.state==="failed_retained")lines.push("Refresh failed; last verified observations were not replaced.");
  if(state.refresh.state==="verified")lines.push("Latest attended refresh was verified.");
  if(state.refresh_blocked)lines.push("NOAA denied access. Refresh is suspended for this session.");
  $("cache-status").textContent=lines.join(" ");
  const labels={stale:"Stale retrieval (over 48 hours old)",timestamp_ahead:"Retrieval timestamp ahead; interpret cautiously",
                recent_retrieval:"Recently retrieved; observation dates may still be historical",not_applicable:"No provider retrieval time"};
  const descriptions=[["Active retrieval",labels[state.freshness.state]],["Last attempted refresh",state.refresh.attempt_utc||"None this session"]];
  for(const [slot,title] of [["frozen","Frozen copy"],["last","Last successful fetch"]]){
    const item=state.slots[slot];
    descriptions.push([title,item.available?item.extent.start+" through "+item.extent.end+" · "+labels[item.freshness.state]+" · "+item.raw_sha256:
       item.invalid?"Invalid local checkpoint; not replayed":"No saved checkpoint"]);
  }
  $("cache-details").replaceChildren(...descriptions.flatMap(([k,v])=>[el("dt",k),el("dd",v)]));
  locks();
}
function num(x,precision=1){return Number(x).toLocaleString("en-US",{maximumFractionDigits:precision});}
function row(t,labels){
  const tr=el("tr");labels.forEach((s,i)=>{const a=el(i?"td":"th",s);if(!i)a.scope="row";tr.append(a);});$(t).append(tr);
}
function svg(tag,attrs){const x=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))x.setAttribute(k,v);return x;}
function label(x,y,val){const n=svg("text",{x,y,fill:"#b4cfcd","font-size":13});n.textContent=val;return n;}
function axes(chart,x0,x1,y0,y1,xEnd=445){
  for(const y of [22,88,165])chart.append(svg("line",{x1:68,x2:598,y1:y,y2:y,stroke:"#4b6c6c","stroke-width":.85}));
  chart.append(label(8,24,y1),label(8,169,y0),label(68,190,x0),label(xEnd,190,x1));
}
function plot(comparison){
  const c=$("trend"), m=$("location");
  const dates=[...new Set(comparison.rows.map(x=>x.date))];
  const vals=comparison.rows.filter(x=>x.value!==null).map(x=>Number(x.value));
  let y0=Math.min(...vals),y1=Math.max(...vals);
  if(!vals.length){y0=0;y1=1;}else if(y0===y1){y0-=.5;y1+=.5;}
  const sx=i=>68+530*(dates.length===1?.5:i/(dates.length-1)),sy=v=>165-143*(v-y0)/(y1-y0);
  axes(c,comparison.start,comparison.end,num(y0)+" "+comparison.unit,num(y1)+" "+comparison.unit,505);
  comparison.station_points.forEach((s,i)=>{
    let earlier=null;const vals2=comparison.rows.filter(x=>x.station_id===s.id);
    vals2.forEach((v,j)=>{
      if(v.value===null){earlier=null;return;}
      const x=sx(j), y=sy(Number(v.value));const col=palette[i];
      if(earlier)c.append(svg("line",{x1:earlier[0],y1:earlier[1],x2:x,y2:y,stroke:col,"stroke-width":2}));
      c.append(svg("circle",{cx:x,cy:y,r:3.1,fill:col}));earlier=[x,y];
    });
  });
  const pts=comparison.station_points.filter(x=>x.latitude_deg!==null);
  const context=comparison.regional_context, bounds=context?.bounds;
  if(!pts.length&&!bounds){m.append(label(70,75,"No coordinates supplied."));return;}
  let lon0=Math.min(...pts.map(x=>Number(x.longitude_deg))),lon1=Math.max(...pts.map(x=>Number(x.longitude_deg)));
  if(bounds){lon0=Math.min(lon0,bounds.west);lon1=Math.max(lon1,bounds.east);}
  const observedLat=pts.map(x=>Number(x.latitude_deg));if(bounds)observedLat.push(bounds.south,bounds.north);
  const lat0=Math.max(-90,Math.min(...observedLat)-.35),lat1=Math.min(90,Math.max(...observedLat)+.35);
  if(lon1-lon0>180){lon0=-180;lon1=180;}else{lon0=Math.max(-180,lon0-.35);lon1=Math.min(180,lon1+.35);}
  axes(m,num(lon0,3)+"° lon",num(lon1,3)+"° lon",num(lat0,3)+"° lat",num(lat1,3)+"° lat",486);
  const mx=x=>68+530*(x-lon0)/(lon1-lon0||1),my=y=>165-143*(y-lat0)/(lat1-lat0||1);
  if(bounds)m.append(svg("rect",{x:mx(bounds.west),y:my(bounds.north),width:mx(bounds.east)-mx(bounds.west),height:my(bounds.south)-my(bounds.north),fill:"#38615d","fill-opacity":.45,stroke:"#8bc3af","stroke-dasharray":"6 4"}));
  comparison.station_points.forEach((s,i)=>{
    if(s.latitude_deg===null)return;
    const x=mx(Number(s.longitude_deg)),y=my(Number(s.latitude_deg));
    m.append(svg("circle",{cx:x,cy:y,r:7,fill:palette[i]}));
    m.append(label(Math.min(583,Math.max(70,x-3)),Math.min(163,Math.max(30,y-11)),String(i+1)));
  });
}
function renderReference(r){
  if(!r)return;
  $("reference-section").hidden=false;
  $("reference-scope").textContent=r.reference_start+" through "+r.reference_end+" versus "+r.target_start+" through "+r.target_end+
      " · "+r.source.provider+" · "+r.scope+" "+r.coverage_rule;
  $("holdout-rule").textContent=r.holdout_rule;
  for(const s of r.by_station){
    const v=s.distribution,h=s.held_window_span;
    const n=x=>num(x,3)+" "+r.unit;
    row("reference-data",[s.station_name,s.reference_numeric+"/"+s.reference_days,s.target_numeric+"/"+s.target_days,s.paired_numeric_days+"/"+s.scheduled_pairs,
       v?[v.reference_q25,v.reference_median,v.reference_q75].map(n).join(" / "):"Withheld: insufficient matched numeric pairs",
       v?n(v.target_median):"—",v?n(v.median_difference):"—",
       v?[v.reference_p10,v.reference_p90].map(n).join(" to "):"—",
       v?(v.below_p10+v.above_p90)+"/"+s.paired_numeric_days:"—"]);
    row("held",[s.station_name,h.fit_numeric+"/"+h.fit_days,h.score_numeric+"/"+h.score_days,
       h.thresholds?n(h.thresholds.p10)+" to "+n(h.thresholds.p90):"Withheld: insufficient support",
       h.thresholds?h.outside_p10_p90+"/"+h.score_numeric:"—",h.thresholds?h.outside_minmax+"/"+h.score_numeric:"—"]);
    for(const observation of s.target_daily_ranks){
      const count=q=>q===null?"—":q+"/"+s.paired_numeric_days;
      row("reference-ranks",[s.station_name,observation.date,
         (observation.value===null?statuses[observation.status]:n(observation.value)+" · "+statuses[observation.status])+
         (observation.paired_numeric?"":" · Excluded from matched comparison"),
         count(observation.below),count(observation.equal),
         ({below:"Below span",above:"Above span",within:"Within span",null:"Not scored"})[observation.span_position]]);
    }
  }
}
function render(r){
  last=r;const pair=r.paired;
  $("summary").textContent=pair.mean_second_minus_first===null?"No paired numeric difference for this selection.":
   "Mean second − first: "+num(pair.mean_second_minus_first,3)+" "+r.unit+" across "+pair.n+"/"+pair.compared_days+
      " paired numeric dates. Trace and unavailable days are excluded. This is not an area or climate anomaly.";
  for(const [i,s] of r.station_points.entries()){
    const tally=r.status_counts[s.id];
    const v=el("span",String(i+1)+". "+s.name+" · "+(tally.reported+tally.measured_zero)+" numeric / "+pair.compared_days+
          " dates; "+tally.trace+" trace, "+tally.withheld+" withheld, "+tally.missing+" missing in range, "+tally.outside_snapshot+" outside snapshot");
    v.className="legend";$("legends").append(v);
    const memberships={within:"Inside box",outside:"Outside box",unknown:"Unknown coordinates"};
    row("points",[s.name,s.latitude_deg??"Unknown",s.longitude_deg??"Unknown",memberships[r.regional_context?.station_membership[s.id]]??"No context selected"]);
  }
  for(const p of r.pairwise)row("pairs",[p.first,p.second,String(p.n)+"/"+pair.compared_days,
       p.mean_second_minus_first===null?"—":num(p.mean_second_minus_first,3)+" "+r.unit]);
  if(r.station_points.length>2)$("summary").textContent="Pairwise differences below use only each pair’s common numeric dates. No area average is inferred.";
  const coverage=r.calendar_coverage;
  const dates=coverage.snapshot_start+" through "+coverage.snapshot_end;
  $("calendar-coverage").textContent="Snapshot calendar bounds: "+dates+". "+
    coverage.outside_snapshot_days+" of "+coverage.selected_days+" selected dates are outside the snapshot. "+
    "Dates inside the bounds are not guaranteed to have usable observations.";
  if(coverage.in_snapshot_bounds_days===0)
    $("summary").textContent="No observations available; all selected dates are outside this snapshot. Choose dates within the snapshot calendar bounds.";

  for(const v of r.rows)row("table",[v.date,v.station_id,v.value===null?"—":v.value+" "+v.unit,statuses[v.status],v.source_attributes??"—"]);
  if(r.regional_context)$("map-context").textContent=r.regional_context.label+" · "+r.regional_context.scope;
  renderReference(r.historical_reference);
  plot(r);$("json").disabled=$("csv").disabled=false;
}
async function run(){
  if(busy||!snapshot)return;
  const ss=["one","two","three","four"].map(key=>$(key).value).filter(Boolean);
  clear();busy=true;locks();announce("Comparing selected station days…");
  try{
    const q={stations:ss,start:$("start").value,end:$("end").value,layer:$("layer").value};
    if($("region").value!=="none")q.context=$("region").value;
    if($("use-reference").checked)q.reference={start:$("ref-start").value,end:$("ref-end").value};
    const r=await request("/compare",q);
    render(r);announce("Comparison ready. "+r.rows.length+" station/date entries.");
  }catch(e){announce(e.message,true);}
  finally{busy=false;locks();}
}
async function replace(path,body){
  if(busy)return;
  busy=true;locks();announce(path==="/refresh"?"Requesting one bounded NOAA update…":"Validating input…");
  try{const x=await request(path,body);if(path!=="/freeze")setData(x);announce(path==="/freeze"?"Verified raw NOAA evidence frozen locally.":"Snapshot ready.");}
  catch(e){announce(e.message+" Existing observations were not replaced.",true);}
  finally{busy=false;try{await sourceSummary();}catch{}locks();}
}
$("compare").onsubmit=e=>{e.preventDefault();run();};
$("compare").oninput=()=>{clear();announce("Selection changed. Run comparison to refresh the display.");};
$("restore").onclick=()=>replace("/reload",{});
$("freeze").onclick=()=>replace("/freeze",{});
for(const slot of ["frozen","last"])$("replay-"+slot).onclick=()=>replace("/replay",{slot});
$("refresh").onsubmit=e=>{
  e.preventDefault();
  const atl=["USW00094728","USW00014739"], pac=["USW00024233","USW00023174"];
  const preset={both:atl,pacific:pac,all:[...atl,...pac],nyc:[atl[0]],bos:[atl[1]],sea:[pac[0]],lax:[pac[1]]};
  replace("/refresh",{stations:preset[$("refresh-stations").value],start:$("refresh-start").value,end:$("refresh-end").value});
};
$("import").onclick=async()=>{
  const f=$("file").files[0];if(!f||!f.size||f.size>262144){announce("Choose a nonempty authorized CSV up to 256 KiB.",true);return;}
  try{const base64=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(",")[1]);r.onerror=reject;r.readAsDataURL(f);});
      replace("/import",{csv:base64});}
  catch{announce("Unable to read the local file.",true);}
};
function download(name,type,s){
  const url=URL.createObjectURL(new Blob([s],{type})),a=el("a");a.href=url;a.download=name;
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$("template").onclick=()=>download("s03-import-header.csv","text/csv","station_id,name,latitude_deg,longitude_deg,date,layer,value,unit,status\r\n");
$("json").onclick=()=>{if(last)download("s03-station-audit.json","application/json",JSON.stringify(last,null,2)+"\n");};
function csvEscape(s,vigilance=false){if(s===null)return "";let a=String(s);if(vigilance&&/^[\s]*[=+\-@]/.test(a))a="'"+a;return '"'+a.replaceAll('"','""')+'"';}
$("csv").onclick=()=>{
  if(!last)return;
  const fields=["date","station_id","layer","value","unit","status","source_attributes"];
  const lines=[fields.concat(["snapshot_sha256","retrieved_utc"]).join(",")];
  for(const row of last.rows)lines.push(fields.map(x=>csvEscape(row[x],x==="source_attributes")).concat([csvEscape(last.source.raw_sha256),csvEscape(last.source.retrieved_utc)]).join(","));
  download("s03-observations.csv","text/csv",lines.join("\r\n")+"\r\n");
};
locks();
Promise.all([request("/dataset"),sourceSummary()]).then(([x])=>{setData(x);return run();}).catch(e=>announce(e.message,true));
