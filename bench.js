/* Compact bench workspace; existing mission/editor/recovery behaviour stays in dashboard.html. */
let benchJob=null, telemetry={}, previewScene=null, previewRequest=0, telemetryBusy=false, waypointInitialized=null;
const host=document.querySelector('main'),old=document.querySelector('.grid');
const setup=node('div',undefined,'bench-setup'),view=node('div',undefined,'bench-view'),run=node('div',undefined,'bench-run');
const layout=node('div',undefined,'bench-layout');
const left=[...old.children[0].children],right=[...old.children[1].children];
setup.append(left[0],left[1]);run.append(left[2],left[3],right[1]);
const inspector=node('details',undefined,'card');inspector.append(node('summary','VLM answer inspector'));inspector.append(right[0]);run.append(inspector);
layout.append(setup,view,run);old.replaceWith(layout);
document.querySelector('h1').textContent='Physical AI test bench';
document.querySelector('header p').textContent='Configure a test. Follow the robots, maps and evidence.';
const headerTools=node('div',undefined,'header-tools'),quickStop=node('button','Stop test','stop hidden');quickStop.id='quick-stop';quickStop.type='button';quickStop.addEventListener('click',()=>$('stop').click());headerTools.append($('connection'),quickStop);document.querySelector('header').append(headerTools);
const worldDetails=node('details');worldDetails.append(node('summary','Entities, fleet & scene data'));
for(const table of [...$('world-view').querySelectorAll(':scope > table')])worldDetails.append(table);
worldDetails.prepend($('world-notes'));worldDetails.append($('scene-details')); $('world-view').append(worldDetails);
for(const [id,label] of [['backend','Test mode'],['perception','Perception'],['navigator','Navigation'],['map-mode','Map source']]){
 const select=$(id),field=node('div',undefined,'control-field'),caption=node('label',label);caption.htmlFor=id;
 select.before(field);field.append(caption,select);
}
const fleetToggle=node('label',undefined,'fleet-toggle');fleetToggle.htmlFor='include-drone';
fleetToggle.innerHTML='<input type="checkbox" id="include-drone"><span>Include drone<small>Shared scene. Missions can assign the drone inspect/search/move steps; it runs in parallel with PuppyPi.</small></span>';
$('mission-form').prepend(fleetToggle);$('include-drone').checked=store.get('include-drone')==='true';
const sampleDetails=node('details');sampleDetails.append(node('summary','Sample missions'));$('samples').before(sampleDetails);sampleDetails.append($('samples'));
const sceneButton=node('button','Open scene · no mission','ghost');sceneButton.id='open-scene';sceneButton.type='button';sceneButton.title='Open a scene without planning. Close it before starting a mission.';$('submit').after(sceneButton);
view.innerHTML=`<div class="bench-metric-strip"><span id="bench-status">No active scene</span><span id="bench-fleet">PuppyPi</span><span id="bench-map-status">Map awaiting sensors</span></div>
<section class="card"><div class="bench-tabs" role="tablist" aria-label="Visualization"><button role="tab" aria-selected="true" data-view="scene">Scene</button><button role="tab" aria-selected="false" data-view="map">Robot map</button><button role="tab" aria-selected="false" data-view="cameras">Cameras</button></div>
<div class="bench-panel" id="bench-scene"><div class="bench-legend"><span id="scene-context">Selected world · planned layout</span><span>● PuppyPi &nbsp; ◆ Drone &nbsp; ▪ Targets</span></div><canvas id="scene-canvas" class="bench-canvas" role="img" aria-label="World layout, obstacles, robot poses and travelled paths"></canvas><p class="hint">This view uses simulator truth for observation. The autonomous agent receives its own SLAM map.</p></div>
<div class="bench-panel hidden" id="bench-map"><div class="bench-legend"><span>Robot occupancy map</span><span id="map-age">Waiting</span></div><img id="robot-map" class="bench-map hidden" alt="Occupancy map published by the robot"><div id="map-empty" class="sensor-empty">Open a ROS scene or run a mission to receive the map.</div><p class="hint">SLAM starts unknown. World-map mode displays the oracle map. Grey = unknown, white = free, dark = occupied.</p></div>
<div class="bench-panel hidden" id="bench-cameras"><div class="bench-cameras">${['puppypi_1','drone_1'].map(id=>`<div class="sensor-view"><div class="sensor-head"><strong>${id==='drone_1'?'Drone':'PuppyPi'}</strong><span id="${id}-age">Waiting</span></div><img id="${id}-camera" class="hidden" alt="${id} front camera"><div id="${id}-empty" class="sensor-empty">Camera appears when this robot is in a running ROS scene.</div></div>`).join('')}</div><p class="hint">Raw sensor frames. Open the VLM inspector for questions and answers.</p></div></section>
<div class="bench-robots"><div class="robot-tile"><strong>● PuppyPi</strong><div id="puppy-pose" class="robot-value">Awaiting pose</div></div><div class="robot-tile"><strong>◆ Quadcopter</strong><div id="drone-pose" class="robot-value">Not included</div></div></div>
<section class="card hidden" id="flight-card"><div class="pad"><h3 style="margin:0;font-size:12px">Drone flight bench</h3><p class="hint">Include the drone, then open a scene. Simulation controller · no aerial obstacle planner.</p><div class="flight-row"><button class="primary" id="drone-takeoff" type="button" disabled>Take off · 1 m</button><button class="ghost" id="drone-land" type="button" disabled>Land here</button></div><div class="flight-fields">${['X','Y','Z'].map((v,i)=>`<label>${v} · metres<input id="flight-${v.toLowerCase()}" type="number" step="0.1" value="${i===2?'1':'0'}" aria-label="Drone waypoint ${v}"></label>`).join('')}</div><button class="ghost" id="drone-goto" type="button" disabled>Fly to waypoint</button><p id="flight-message" class="flight-message" role="status">Flight controls require a live drone scene.</p><p class="bench-warning">Choose clear space before flying or landing. Commands are acknowledged separately from arrival.</p></div></section>`;
for(const button of view.querySelectorAll('[data-view]'))button.addEventListener('click',()=>{
 for(const b of view.querySelectorAll('[data-view]')){const selected=b===button;b.setAttribute('aria-selected',selected);$('bench-'+b.dataset.view).classList.toggle('hidden',!selected)}
 drawScene();
});
async function updatePreview(){
 const request=++previewRequest;previewScene=current()?.sim_scene;drawScene();if(!selectedId)return;
 try{const response=await fetch('/api/scene-preview?world='+encodeURIComponent(selectedId)+'&drone='+$('include-drone').checked);const data=await response.json();if(request!==previewRequest)return;if(!response.ok)throw Error(data.error);previewScene=data.scene;$('error').textContent='';drawScene()}catch(error){$('error').textContent=error.message}
}
const originalWorld=renderWorld;renderWorld=function(){originalWorld();updatePreview()};
const originalBackend=backendChanged;backendChanged=function(){originalBackend();const ros=$('backend').value==='isaac_sim';$('include-drone').disabled=jobRunning||!ros;sceneButton.disabled=jobRunning||!ros;for(const id of ['perception','navigator','map-mode'])$(id).closest('.control-field').classList.toggle('hidden',!ros);};
$('include-drone').addEventListener('change',()=>{store.set('include-drone',$('include-drone').checked);if($('include-drone').checked&&$('navigator').value==='legacy')$('navigator').value='nav2';updatePreview()});
function benchPayload(){return {mission:$('mission').value,world:selectedId,backend:$('backend').value,perception:$('perception').value,navigator:$('navigator').value,map:$('map-mode').value,include_drone:$('include-drone').checked}}
sceneButton.addEventListener('click',async()=>{sceneButton.disabled=true;try{if($('navigator').value==='legacy')$('navigator').value='nav2';await post('/api/scene',benchPayload());await refresh()}catch(error){$('error').textContent=error.message}finally{sceneButton.disabled=jobRunning}});
const originalRender=render;render=function(job){originalRender(job);benchJob=job;const active=job?.status==='running';document.body.classList.toggle('bench-active',active);quickStop.classList.toggle('hidden',!active);if(active){$('include-drone').checked=!!job.include_drone;$('navigator').value=job.navigator||'legacy';$('map-mode').value=job.map||'world';$('perception').value=job.perception;$('backend').value=job.backend;}if(active&&worlds.some(w=>w.id===job.world?.id)&&selectedId!==job.world.id)selectWorld(job.world.id);$('include-drone').disabled=active||$('backend').value!=='isaac_sim';sceneButton.disabled=active||$('backend').value!=='isaac_sim';$('world-select').disabled=active||!!draft;$('world-new').disabled=active||!!draft;$('world-edit').disabled=active||!!draft;inspector.querySelector('summary').textContent=job?.scene_only?'VLM inspector · no inference in scene mode':'VLM answer inspector';$('stop').textContent=job?.scene_only?'Close scene':'Stop run';if(job?.scene_only){$('status-title').textContent=active?'Scene running':'Scene closed';$('active-mission').textContent='World: '+job.world.name+' · No mission dispatched';$('stages').replaceChildren(node('div',active?'Scene + ROS sensors':'Scene stopped','stage'));}drawScene()};
function drawScene(){
 const canvas=$('scene-canvas');if(!canvas)return;const rect=canvas.getBoundingClientRect();if(rect.width<1)return;
 const scale=devicePixelRatio||1;canvas.width=Math.round(rect.width*scale);canvas.height=Math.round(rect.height*scale);const ctx=canvas.getContext('2d');ctx.scale(scale,scale);
 const live=benchJob?.status==='running',scene=live?(telemetry.scene||benchJob?.world?.sim_scene):previewScene;
 if(!scene){ctx.fillStyle='#647780';ctx.fillText('Choose a world',20,30);return}
 const [sx,sy]=scene.room.size,pad=32,unit=Math.min((rect.width-2*pad)/sx,(rect.height-2*pad)/sy),ox=rect.width/2,oy=rect.height/2;
 const point=(x,y)=>[ox+x*unit,oy-y*unit];
 function box(x,y,w,h,color){const [a,b]=point(x-w/2,y+h/2);ctx.fillStyle=color;ctx.fillRect(a,b,w*unit,h*unit)}
 ctx.fillStyle='#fff';ctx.fillRect(...point(-sx/2,sy/2),sx*unit,sy*unit);ctx.strokeStyle='#e9eef1';ctx.lineWidth=1;
 for(let x=Math.ceil(-sx/2);x<=sx/2;x++){ctx.beginPath();ctx.moveTo(...point(x,-sy/2));ctx.lineTo(...point(x,sy/2));ctx.stroke()}
 for(let y=Math.ceil(-sy/2);y<=sy/2;y++){ctx.beginPath();ctx.moveTo(...point(-sx/2,y));ctx.lineTo(...point(sx/2,y));ctx.stroke()}
 box(0,sy/2,sx,.08,'#647780');box(0,-sy/2,sx,.08,'#647780');box(sx/2,0,.08,sy,'#647780');box(-sx/2,0,.08,sy,'#647780');
 for(const wall of scene.room.interior_walls||[])box(...wall.center,...wall.size,'#647780');
 ctx.font='10px system-ui';
 for(const [name,e] of Object.entries(scene.entities)){
  if(!e.position||e.present_in_sim===false)continue;const [x,y]=e.position,[a,b]=point(x,y),shape=e.shape||{};
  if(shape.type==='box'){box(x,y,...shape.size,'#b4c3ce')}else if(shape.footprint){box(x,y,...shape.footprint,'#b4c3ce')}else{ctx.beginPath();ctx.arc(a,b,Math.max(3,(shape.radius||.07)*unit),0,Math.PI*2);ctx.fillStyle='#d8843e';ctx.fill()}
  ctx.fillStyle='#465e6b';ctx.fillText(name.replaceAll('_',' '),a+5,b-6);
 }
 const robots=live?telemetry.robots:{};
 for(const id of ['puppypi_1','drone_1']){
  if(id==='drone_1'&&!scene.drone)continue;const r=robots?.[id],spawn=id==='drone_1'?scene.drone.start:scene.robot.start,pose=r?.pose||[spawn[0],spawn[1],id==='drone_1'?spawn[2]:0,(spawn[id==='drone_1'?3:2]||0)*Math.PI/180];
  const color=id==='drone_1'?'#417dd1':'#137c70';ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();for(const [i,p] of (r?.path||[]).entries()){const q=point(...p);i?ctx.lineTo(...q):ctx.moveTo(...q)}ctx.stroke();
  const [x,y]=point(...pose);ctx.save();ctx.translate(x,y);ctx.rotate(-pose[3]);ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(11,0);ctx.lineTo(-7,-6);ctx.lineTo(-4,0);ctx.lineTo(-7,6);ctx.closePath();ctx.fill();ctx.restore();ctx.fillStyle=color;ctx.fillText(id==='drone_1'?`Drone · ${pose[2].toFixed(1)} m`:'PuppyPi',x+10,y+16);
 }
 $('scene-context').textContent=live?'Running scene · simulator truth':'Selected world · planned layout';
}
new ResizeObserver(drawScene).observe($('scene-canvas'));
const age=stamp=>stamp?Math.max(0,Date.now()/1000-stamp):Infinity;
function frame(id,stamp,url){const image=$(id),empty=$(id.replace('-camera','-empty'));const available=!!stamp;image.classList.toggle('hidden',!available);empty?.classList.toggle('hidden',available);if(available){const src=url+'&v='+Math.floor(stamp*1000);if(image.getAttribute('src')!==src)image.src=src}}
async function pollBench(){if(telemetryBusy)return;telemetryBusy=true;try{
 const response=await fetch('/api/telemetry');if(!response.ok)throw Error('Telemetry unavailable');telemetry=await response.json();const live=telemetry.live;const included=benchJob?.status==='running'?benchJob.include_drone:$('include-drone').checked;$('flight-card').classList.toggle('hidden',!included);$('drone_1-camera').closest('.sensor-view').classList.toggle('hidden',!included);view.querySelector('.bench-cameras').style.gridTemplateColumns=included?'1fr 1fr':'1fr';
 $('bench-status').textContent=live?'● Live scene':telemetry.stamp?'Last recorded scene':'No active scene';$('bench-status').classList.toggle('bench-live',live);
 $('bench-fleet').textContent=(benchJob?.status==='running'?benchJob.include_drone:$('include-drone').checked)?'PuppyPi + drone':'PuppyPi';
 for(const id of ['puppypi_1','drone_1']){const r=telemetry.robots?.[id]||{},fresh=live&&age(r.stamp)<3;const pose=r.pose;$((id==='drone_1'?'drone':'puppy')+'-pose').textContent=pose?`${fresh?'Live':'Recorded'} · x ${pose[0].toFixed(2)}  y ${pose[1].toFixed(2)}${id==='drone_1'?`  z ${pose[2].toFixed(2)} · ${r.flight||''}`:''}${r.safety?' · '+r.safety:''}`:id==='drone_1'?'Not connected':'Awaiting pose';frame(id+'-camera',r.camera_stamp,'/api/camera?robot='+id);$(id+'-age').textContent=r.camera_stamp?(live&&age(r.camera_stamp)<3?'Live':`Last frame · ${Math.floor(age(r.camera_stamp))}s ago`):'Waiting';}
 const m=telemetry.map;$('robot-map').classList.toggle('hidden',!m);$('map-empty').classList.toggle('hidden',!!m);if(m){const src='/api/map?v='+Math.floor(m.stamp*1000);if($('robot-map').getAttribute('src')!==src)$('robot-map').src=src;$('map-age').textContent=`${m.width} × ${m.height} · ${m.resolution} m/cell · ${Math.floor(age(m.stamp))}s ago`}
 $('bench-map-status').textContent=m?`${benchJob?.map==='slam'?'SLAM':'World map'} · ${m.known_cells} known cells`:'Map awaiting sensors';
 const drone=telemetry.robots?.drone_1||{},ready=live&&age(drone.stamp)<3&&benchJob?.include_drone&&benchJob.status==='running';
 if(ready&&drone.pose&&waypointInitialized!==benchJob.id){waypointInitialized=benchJob.id;for(const [i,k] of ['x','y'].entries())$('flight-'+k).value=drone.pose[i].toFixed(1);$('flight-z').value=1;}
 $('drone-takeoff').disabled=!ready||drone.flight!=='LANDED';$('drone-land').disabled=!ready||drone.flight==='LANDED';$('drone-goto').disabled=!ready||drone.flight!=='FLYING';
 if(telemetry.command){$('flight-message').textContent=telemetry.command.message;$('flight-message').style.color=telemetry.command.ok?'var(--green)':'#ad493c'}
 drawScene();
}catch(error){$('bench-status').textContent='Telemetry unavailable';for(const id of ['drone-takeoff','drone-land','drone-goto'])$(id).disabled=true}finally{telemetryBusy=false}}
async function fly(action){try{const data={job_id:benchJob?.id,action};if(action==='goto')data.position=['x','y','z'].map(k=>Number($('flight-'+k).value));await post('/api/drone',data);$('flight-message').textContent='Queued · waiting for drone acknowledgment';}catch(error){$('flight-message').textContent=error.message}}
$('drone-takeoff').addEventListener('click',()=>fly('takeoff'));$('drone-land').addEventListener('click',()=>fly('land'));$('drone-goto').addEventListener('click',()=>fly('goto'));
backendChanged();updatePreview();pollBench();setInterval(pollBench,1000);

/* Viewport workspace: every primary panel fits; long records use pages, not scroll areas. */
const inferenceField=node('div',undefined,'control-field'),inferenceLabel=node('label','VLM updates'),inferenceSelect=node('select');
inferenceSelect.id='inference-mode';inferenceSelect.setAttribute('aria-label','VLM inference scheduling');
inferenceLabel.htmlFor=inferenceSelect.id;inferenceSelect.append(option('fixed','Fixed · 2 Hz'),option('event','Hybrid · event-driven'));
inferenceSelect.value=store.get('inference-mode')||'fixed';inferenceSelect.addEventListener('change',()=>store.set('inference-mode',inferenceSelect.value));
inferenceField.append(inferenceLabel,inferenceSelect);$('submit').before(inferenceField);
const compactControls=$('mission-form').querySelector('.controls');compactControls.append($('submit'),sceneButton);
const compactTabs=view.querySelector('.bench-tabs');
function compactView(id){
 for(const button of compactTabs.querySelectorAll('[data-view]')){const active=button.dataset.view===id;button.setAttribute('aria-selected',active);$('bench-'+button.dataset.view).classList.toggle('hidden',!active)}
 drawScene();
}
const flightTab=node('button','Flight');flightTab.dataset.view='flight';flightTab.setAttribute('role','tab');flightTab.setAttribute('aria-selected','false');compactTabs.append(flightTab);
const flightPanel=node('div',undefined,'bench-panel hidden');flightPanel.id='bench-flight';flightPanel.append($('flight-card'));compactTabs.parentNode.append(flightPanel);flightTab.addEventListener('click',()=>compactView('flight'));
const vlmTab=node('button','VLM');vlmTab.dataset.view='answers';vlmTab.setAttribute('role','tab');vlmTab.setAttribute('aria-selected','false');compactTabs.append(vlmTab);
const vlmPanel=node('div',undefined,'bench-panel hidden');vlmPanel.id='bench-answers';vlmPanel.innerHTML='<h3>Latest visual decision</h3><div id="compact-answer"></div><a href="http://127.0.0.1:8765/view" target="_blank" rel="noopener">Open detailed VLM inspector ↗</a>';compactTabs.parentNode.append(vlmPanel);vlmTab.addEventListener('click',()=>compactView('answers'));inspector.classList.add('compact-source');
// Replace expanding result/log panels with a single paged evidence workspace.
const progress=left[2];progress.querySelector('.card-head h2').textContent='Run status';
progress.querySelector('details').classList.add('compact-source');
left[3].classList.add('compact-source');right[1].classList.add('compact-source');
const compactReview=node('div');compactReview.append($('recovery-panel'),$('report-panel'));compactReview.id='compact-review';compactReview.classList.add('hidden');
const evidence=node('section',undefined,'card compact-evidence');
evidence.innerHTML='<div class="compact-tabs" role="tablist" aria-label="Run evidence">'+['Plan','Metrics','Activity','Data','Review'].map(v=>`<button type="button" role="tab" data-evidence="${v.toLowerCase()}" aria-selected="${v==='Plan'}">${v}</button>`).join('')+'</div><div id="compact-evidence-body"></div><div class="compact-pager"><button type="button" class="ghost" id="evidence-prev">← Previous</button><span id="evidence-page"></span><button type="button" class="ghost" id="evidence-next">Next →</button></div>';
run.append(evidence);evidence.querySelector('#compact-evidence-body').append(compactReview);
let evidenceTab='plan',evidencePage=0,evidenceJob=null,dataKind='dispatch';
function setEvidence(kind){evidenceTab=kind;evidencePage=0;paintEvidence()}
for(const button of evidence.querySelectorAll('[data-evidence]'))button.addEventListener('click',()=>setEvidence(button.dataset.evidence));
$('evidence-prev').addEventListener('click',()=>{evidencePage=Math.max(0,evidencePage-1);paintEvidence()});
$('evidence-next').addEventListener('click',()=>{evidencePage++;paintEvidence()});
function paintEvidence(){
 const job=evidenceJob,result=job?.results||{},box=$('compact-evidence-body');
 for(const b of evidence.querySelectorAll('[data-evidence]'))b.setAttribute('aria-selected',b.dataset.evidence===evidenceTab);
 compactReview.remove();box.replaceChildren();evidence.append(compactReview);compactReview.classList.add('hidden');let pages=1;
 if(evidenceTab==='review'){box.append(compactReview);compactReview.classList.remove('hidden');if($('recovery-panel').classList.contains('hidden')&&$('report-panel').classList.contains('hidden'))box.append(node('p','No operator input requested.','hint'));}
 else if(evidenceTab==='plan'){
  const steps=result.dispatch?.steps||[];pages=Math.max(1,Math.ceil(steps.length/5));evidencePage=Math.min(evidencePage,pages-1);
  if(!steps.length)box.append(node('p','A validated plan will appear here.','hint'));
  for(const s of steps.slice(evidencePage*5,evidencePage*5+5)){const row=node('div',undefined,'compact-step'),out=result.execution?.steps?.find(r=>r.step_id===s.id);row.append(node('strong',`${s.id} · ${s.robot}`),node('p',s.instruction||s.action),node('small',out?.status||'Pending'));box.append(row)}
 }else if(evidenceTab==='metrics'){
  const m=result.metrics?.mission,feeds=(result.execution?.steps||[]).map(s=>s.live_feed).filter(Boolean);const values=[];
  if(m)values.push(['Path',`${m.path_length_m??'—'} m`],['Sim time',`${m.sim_s??'—'} s`],['Close calls',m.close_calls??'—'],['Map agreement',m.map_agreement==null?'—':`${(100*m.map_agreement).toFixed(1)}%`],['Map coverage',m.explored_free_fraction==null?'—':`${(100*m.explored_free_fraction).toFixed(1)}%`]);
  if(feeds.length){values.push(['Inference mode',job.inference_mode||'fixed'],['Requests',feeds.reduce((n,f)=>n+(f.submitted??f.analyses),0)],['Captured frames',feeds.reduce((n,f)=>n+f.frames,0)]);const ages=feeds.map(f=>f.median_frame_age_s).filter(v=>v!=null);if(ages.length)values.push(['Frame age · median',`${(ages.reduce((a,b)=>a+b,0)/ages.length).toFixed(3)} s`]);}
  if(!values.length)box.append(node('p','Metrics appear after execution. Use the Activity tab for live inference triggers.','hint'));
  const grid=node('div',undefined,'compact-metrics');for(const [key,value] of values){const tile=node('div');tile.append(node('small',key),node('strong',String(value)));grid.append(tile)}box.append(grid);
 }else if(evidenceTab==='activity'){
  const events=[...(job?.events||[])].reverse();pages=Math.max(1,Math.ceil(events.length/5));evidencePage=Math.min(evidencePage,pages-1);
  for(const event of events.slice(evidencePage*5,evidencePage*5+5)){const row=node('div',undefined,'compact-step');row.append(node('strong',`${event.sim_t??'—'} s · ${event.step_id||'scene'}`),node('p',`${event.event}${event.trigger?' · '+event.trigger:''}${event.action?' → '+event.action:''}`));if(event.age_s!=null)row.append(node('small',`Frame age ${event.age_s}s`));box.append(row)}
  if(!events.length)box.append(node('p','No mission events yet.','hint'));
 }else{
  const select=node('select');select.setAttribute('aria-label','Evidence record');for(const key of ['dispatch','execution','feedback','replan','log','world'])select.append(option(key,key,key===dataKind));select.addEventListener('change',()=>{dataKind=select.value;evidencePage=0;paintEvidence()});box.append(select);
  const text=dataKind==='log'?(job?.log||'No log yet.'):JSON.stringify(dataKind==='world'?current()?.world:result[dataKind]||{},null,2);
  const lines=text.split('\n').flatMap(line=>line.match(/.{1,52}/g)||['']);const count=Math.max(5,Math.floor((box.clientHeight-90)/13));pages=Math.max(1,Math.ceil(lines.length/count));evidencePage=Math.min(evidencePage,pages-1);box.append(node('pre',lines.slice(evidencePage*count,(evidencePage+1)*count).join('\n')));
 }
 $('evidence-prev').disabled=evidencePage===0;$('evidence-next').disabled=evidencePage>=pages-1;$('evidence-page').textContent=`${evidencePage+1} / ${pages}`;
}
// Details and editing open in a bounded dialog rather than extending the workspace.
const detailDialog=node('dialog',undefined,'compact-dialog'),detailTitle=node('h2'),detailBody=node('div'),detailClose=node('button','Close','ghost');
detailClose.type='button';detailClose.addEventListener('click',()=>detailDialog.close());detailDialog.append(detailTitle,detailBody,detailClose);document.body.append(detailDialog);
const detailsButton=node('button','World data','ghost');worldDetails.before(detailsButton);worldDetails.classList.add('compact-source');
let worldDataPage=0;
function paintWorldData(){const lines=JSON.stringify(current()?.world||{},null,2).split('\n').flatMap(l=>l.match(/.{1,95}/g)||['']);const count=Math.max(8,Math.floor((innerHeight*.75-120)/14)),pages=Math.max(1,Math.ceil(lines.length/count));worldDataPage=Math.min(worldDataPage,pages-1);detailBody.replaceChildren(node('pre',lines.slice(worldDataPage*count,(worldDataPage+1)*count).join('\n')));const pager=node('div',undefined,'compact-pager'),prev=node('button','← Previous','ghost'),next=node('button','Next →','ghost');prev.disabled=!worldDataPage;next.disabled=worldDataPage>=pages-1;prev.onclick=()=>{worldDataPage--;paintWorldData()};next.onclick=()=>{worldDataPage++;paintWorldData()};pager.append(prev,node('span',`${worldDataPage+1} / ${pages}`),next);detailBody.append(pager)}
detailsButton.addEventListener('click',()=>{detailTitle.textContent='World data';worldDataPage=0;paintWorldData();detailDialog.showModal()});
// Preserve the existing editor, but present one section and six entity rows at a time.
const editorDialog=node('dialog',undefined,'compact-dialog'),editorNav=node('nav',undefined,'compact-editor-nav'),editor=$('world-editor');
let editorSection='metadata',entityPage=0;const editorFields=[...editor.querySelectorAll(':scope>.field')];
const editorPager=node('div',undefined,'compact-pager');$('add-entity').after(editorPager);
editorDialog.append(node('h2','World editor'),editorNav,editor);document.body.append(editorDialog);
function paintEditor(){for(const f of editorFields)f.classList.toggle('hidden',editorSection!=='metadata');editor.querySelector('.tabs').classList.add('hidden');$('pane-form').classList.toggle('hidden',!['entities','robots'].includes(editorSection));$('pane-json').classList.toggle('hidden',editorSection!=='json');const entity=editorSection==='entities';const rows=[...$('e-rows').children],pages=Math.max(1,Math.ceil(rows.length/6));entityPage=Math.min(entityPage,pages-1);rows.forEach((r,i)=>r.classList.toggle('hidden',i<entityPage*6||i>=(entityPage+1)*6));const form=$('pane-form');for(const c of [...form.children])c.classList.toggle('hidden',entity?![form.children[0],$('e-rows').closest('table'),$('add-entity'),editorPager].includes(c):![form.querySelectorAll('.sub')[1],$('r-rows').closest('table'),$('add-robot')].includes(c));editorPager.replaceChildren();const prev=node('button','← Previous','ghost'),next=node('button','Next →','ghost');prev.type=next.type='button';prev.disabled=!entityPage;next.disabled=entityPage>=pages-1;prev.onclick=()=>{entityPage--;paintEditor()};next.onclick=()=>{entityPage++;paintEditor()};editorPager.append(prev,node('span',`${entityPage+1} / ${pages}`),next);for(const b of editorNav.children)b.setAttribute('aria-selected',b.dataset.section===editorSection)}
for(const section of ['metadata','entities','robots','json']){const b=node('button',section,'ghost');b.type='button';b.dataset.section=section;b.onclick=()=>{setMode(section==='json'?'json':'form');if(mode!==(section==='json'?'json':'form'))return;editorSection=section;paintEditor()};editorNav.append(b)}
const compactRenderForm=renderForm;renderForm=function(){compactRenderForm();paintEditor()};
const compactOpenEditor=openEditor;openEditor=function(kind){editorSection='metadata';entityPage=0;compactOpenEditor(kind);paintEditor();editorDialog.showModal()};
const compactCloseEditor=closeEditor;closeEditor=function(){compactCloseEditor();editorDialog.close()};
// Existing Cancel listener holds the original function reference.
$('world-cancel').addEventListener('click',()=>editorDialog.close());editorDialog.addEventListener('cancel',e=>{e.preventDefault();closeEditor()});
const compactWorkspaceTabs=node('nav',undefined,'compact-workspace-tabs');compactWorkspaceTabs.setAttribute('aria-label','Workspace');
for(const [label,pane] of [['Setup',setup],['Visuals',view],['Results',run]]){const b=node('button',label);b.type='button';b.addEventListener('click',()=>selectWorkspace(pane));compactWorkspaceTabs.append(b)}
host.querySelector('header').after(compactWorkspaceTabs);let compactPane=setup;
function selectWorkspace(pane){compactPane=pane;for(const p of [setup,view,run])p.classList.toggle('compact-mobile-hidden',innerWidth<1050&&p!==pane);for(const [i,b] of [...compactWorkspaceTabs.children].entries())b.setAttribute('aria-current',[setup,view,run][i]===pane?'page':'false');drawScene()}
addEventListener('resize',()=>{selectWorkspace(compactPane);paintEvidence()});
const viewportRender=render;render=function(job){viewportRender(job);evidenceJob=job;inferenceSelect.disabled=job?.status==='running';if(job?.status==='running')inferenceSelect.value=job.inference_mode||'fixed';if(job?.recovery_enabled&&['review','clarification'].includes(job.stage)&&evidenceTab!=='review')setEvidence('review');paintEvidence();const answer=[...(job?.events||[])].reverse().find(e=>e.question==='analyze');$('compact-answer').replaceChildren();if(answer){for(const [label,value] of [['Trigger',answer.trigger||'fixed'],['Frame age',`${answer.age_s}s`],['Action',answer.action],['Scene',answer.scene],['Target',answer.target],['Visible',String(answer.visible)]]){const row=node('p');row.append(node('strong',label+': '),document.createTextNode(value||'—'));$('compact-answer').append(row)}}else $('compact-answer').append(node('p','No analyzed frame in this run yet.'));};
const previousPayload=benchPayload;benchPayload=function(){return {...previousPayload(),inference_mode:inferenceSelect.value}};
selectWorkspace(setup);paintEvidence();refresh();
