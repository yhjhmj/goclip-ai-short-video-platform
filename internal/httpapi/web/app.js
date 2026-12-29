const state = {
  user: JSON.parse(localStorage.getItem("goclip:user") || "null"),
  token: localStorage.getItem("goclip:token") || "",
  selected: null,
};

const els = {
  status: document.querySelector("#serverStatus"),
  dot: document.querySelector(".dot"),
  userForm: document.querySelector("#userForm"),
  loginBtn: document.querySelector("#loginBtn"),
  videoForm: document.querySelector("#videoForm"),
  userName: document.querySelector("#userName"),
  userPassword: document.querySelector("#userPassword"),
  currentUser: document.querySelector("#currentUser"),
  videoTitle: document.querySelector("#videoTitle"),
  videoDescription: document.querySelector("#videoDescription"),
  videoFile: document.querySelector("#videoFile"),
  refreshFeedBtn: document.querySelector("#refreshFeedBtn"),
  feedList: document.querySelector("#feedList"),
  feedCount: document.querySelector("#feedCount"),

  selectedVideo: document.querySelector("#selectedVideo"),
  sourceVideoLink: document.querySelector("#sourceVideoLink"),
  riskLevel: document.querySelector("#riskLevel"),
  tagList: document.querySelector("#tagList"),
  summary: document.querySelector("#summary"),
  toast: document.querySelector("#toast"),
};

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (state.token && !headers.Authorization) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  const res = await fetch(path, {
    headers,
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(body.error || res.statusText);
  }
  return res.json();
}

function toast(message) {
  (document.querySelector('dialog[open]') || document.body).append(els.toast);
  els.toast.textContent = message;
  els.toast.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => {
    els.toast.hidden = true;
  }, 2600);
}

function renderUser() {
  els.currentUser.textContent = state.user ? state.user.name : "登录";
}

function escapeHTML(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const $ = id => document.getElementById(id);
const player = $('qaPlayer');
const openAccount = () => {
  els.userForm.hidden = !!state.user;
  $('logout').hidden = !state.user;
  $('account').showModal();
};
els.currentUser.onclick = openAccount;
$('logout').onclick = () => {
  localStorage.removeItem('goclip:user'); localStorage.removeItem('goclip:token'); location.reload();
};
document.querySelectorAll('.close').forEach(b => b.onclick = () => b.closest('dialog').close());
document.querySelectorAll('.upload').forEach(b => b.onclick = () => state.user ? $('publish').showModal() : openAccount());
function renderFeed(videos) {
  state.items = videos;
  els.feedCount.textContent = videos.length;
  $('feedTitle').textContent = $('searchText').value.trim() ? '搜索结果' : page==='feed' ? '为你推荐' : document.querySelector(`[data-page="${page}"]`).textContent;
  els.feedList.innerHTML = videos.map((v,i) => {
    const t = v.duration_sec || 0;
    return `<button class="video-row" data-index="${i}" aria-current="${state.selected?.id === v.id}"><div class="thumb">${v.cover_url ? `<img loading="lazy" alt="" src="${escapeHTML(v.cover_url)}">` : ''}<small>${Math.floor(t/60)}:${String(t%60).padStart(2,'0')}</small></div><span><b>${escapeHTML(v.title)}</b><small>${v.play_count||0} 次播放 · ${v.like_count||0} 赞</small></span></button>`;
  }).join('') || `<div class="empty"><svg viewBox="0 0 100 75" aria-hidden="true"><rect width="66" height="46" x="9" y="20" rx="7" fill="#b6dbf6" transform="rotate(-13 42 43)"/><rect width="68" height="48" x="23" y="14" rx="8" fill="#356bda"/><path d="M50 27v22l18-11z" fill="white"/></svg><strong>暂无推荐视频</strong>新发布的短片会出现在这里。</div>`;
}
function inspect(v) {
  const ready = v.status === 'PUBLISHED';
  const playable = ready && !!v.media_url;
  if (state.selected?.id !== v.id || state.selected?.status !== v.status || state.selected?.media_url !== v.media_url) {
    setMedia(v,playable);
    $('qaAnswer').textContent = ''; $('qaSources').replaceChildren(); $('qaForm').reset();
  }
  const changed = state.selected?.id !== v.id || state.selected?.status !== v.status;
  state.selected = v;
  $('discussion').hidden = !ready;
  if (changed && ready) loadThread(v);
  if (!ready) $('follow').hidden = true;
  $('details').hidden = false; $('art').hidden = playable;
  $('qaPanel').hidden = !playable; $('ask').hidden = !playable; $('actions').hidden = !ready;
  $('welcome').textContent = ({UPLOADED:'视频已上传',TRANSCODING:'视频转码中',AI_REVIEWING:'正在分析视频',FAILED:'处理失败',REVIEW_REJECTED:'未通过审核'})[v.status] || '暂无可播放的视频';
  els.selectedVideo.textContent = v.title || '未命名短片';
  els.sourceVideoLink.hidden = !playable; els.sourceVideoLink.href = playable ? v.media_url : '#';
  els.riskLevel.textContent = ready ? `${v.play_count || 0} 次播放` : v.review_reason || '';
  els.tagList.textContent = (v.tags || []).map(t=>'#'+t).join('  ');
  els.summary.textContent = v.summary || v.description || '';
  document.querySelectorAll('.video-row').forEach(b => b.setAttribute('aria-current',state.items[b.dataset.index].id === v.id));
}
$('searchText').onsearch = () => {if (!$('searchText').value) refreshFeed().catch(e=>toast(e.message));};
document.querySelector("#searchForm").addEventListener("submit", e => {
  e.preventDefault();
  refreshFeed().catch(err => toast(err.message));
});
let page='feed',cursor=null,requestId=0;
async function refreshFeed(append=false) {
  const id=++requestId; $('more').hidden=true;
  if(page!=='feed' && !$('searchText').value.trim()) {
    const data=await api(`/api/v1/library/${page}?cursor=${encodeURIComponent(append?cursor:'')}`);
    if(id!==requestId)return;
    cursor=data.cursor; $('more').hidden=!cursor;
    renderFeed(append?[...state.items,...data.items]:data.items);
    if(!append && data.items.length)inspect(data.items[0]);
    if(!data.items.length)els.feedList.textContent='这里还没有视频';
    return;
  }
  const query = document.querySelector("#searchText").value.trim();
  if (query) {
    const data = await api(`/api/v1/search?q=${encodeURIComponent(query)}`);
    if(id!==requestId)return;
    renderFeed(data.items);
    if (data.items.length) inspect(data.items[0]);
    else document.querySelector("#feedList").textContent = "没有找到相关视频";
    return;
  }
  const userID = state.user?.id || "";
  const data = await api(`/api/v1/feed?user_id=${encodeURIComponent(userID)}&limit=20`);
  if(id!==requestId)return;
  renderFeed(data.items || []);
  if ((data.items || []).length && (!state.selected || state.switching)) {
    inspect(data.items[0]);
  }
}

async function checkHealth() {
  try {
    await api("/healthz");
    els.status.textContent = "服务在线";
    els.dot.classList.add("ok");
  } catch (err) {
    els.status.textContent = "服务离线";
    els.dot.classList.remove("ok");
  }
}

function saveSession(auth) {
  state.user = auth.user;
  state.token = auth.token;
  localStorage.setItem("goclip:user", JSON.stringify(state.user));
  localStorage.setItem("goclip:token", state.token);
  $("account").close(); els.userForm.reset();
  renderUser(); overview().catch(()=>{});
}

$("registerBtn").addEventListener("click", async (event) => {
  event.preventDefault();
  try {
    const auth = await api("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({
        name: els.userName.value,
        password: els.userPassword.value,
      }),
    });
    saveSession(auth);
    toast("注册成功并已登录");
    await refreshFeed();
  } catch (err) {
    toast(err.message);
  }
});

els.userForm.addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const auth = await api("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({
        name: els.userName.value,
        password: els.userPassword.value,
      }),
    });
    saveSession(auth);
    toast("登录成功");
    await refreshFeed();
  } catch (err) {
    toast(err.message);
  }
});

els.videoForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.user) {
    toast("请先登录");
    return;
  }
  try {
    if (!els.videoFile.files.length) {
      toast("请选择一个视频文件");
      return;
    }
    const button = els.videoForm.querySelector('button.primary');
    button.disabled = true;
    let video;
    try { video = await submitFile(els.videoFile.files[0], button); }
    finally { button.disabled = false; button.textContent = '上传并发布'; }
    $("publish").close(); els.videoForm.reset();
    inspect(video);
    toast("视频已提交，AI 流程处理中");
    for (let n = 0; n < 300; n++) {
      await new Promise(resolve => setTimeout(resolve, 2000));
      const detail = await api(`/api/v1/videos/${video.id}`);
      if (state.selected?.id === video.id) inspect(detail);
      if (["PUBLISHED", "FAILED", "REVIEW_REJECTED"].includes(detail.status)) {
        toast(detail.status === "PUBLISHED" ? "视频已发布" : detail.review_reason || "处理失败");
        await refreshFeed();
        return;
      }
    }
    toast("视频仍在处理，请稍后刷新");
  } catch (err) {
    toast(err.message);
  }
});

els.refreshFeedBtn.addEventListener("click", () => {
  refreshFeed().catch((err) => toast(err.message));
});

els.feedList.onclick = event => {
  const row = event.target.closest('.video-row');
  if (!row) return;
  inspect(state.items[row.dataset.index]);
  if (player.hasAttribute('src')) player.play().catch(()=>{});
  document.querySelector('.screen').scrollIntoView({block:'nearest'});
};
async function interact(type) {
  if (!state.user) return openAccount();
  try {
    await api('/api/v1/interactions',{method:'POST',body:JSON.stringify({video_id:state.selected.id,type})});
    if (type==='like'||type==='favorite') toast(type==='like'?'已点赞':'已收藏');
  } catch(err) {toast(err.message);}
}
$('actions').onclick = e => {if(e.target.dataset.action) interact(e.target.dataset.action);};
let viewed;
player.onplaying = () => {if(state.user && viewed!==state.selected.id){viewed=state.selected.id;interact('view');}};
player.onended = () => {localStorage.removeItem(progressKey(state.selected));if(state.user) interact('finish_watch');};
renderUser();
checkHealth();
refreshFeed().catch(()=>{els.feedList.textContent='加载失败，请点击刷新重试。';});

document.querySelector("#qaForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (!state.user) return openAccount();
  const form = event.currentTarget;
  const id = state.selected.id;
  const answer = document.querySelector("#qaAnswer");
  const sources = document.querySelector("#qaSources");
  sources.replaceChildren();
  answer.textContent = "正在检索语音和画面…";
  form.querySelector("button").disabled = true;
  try {
    const result = await api(`/api/v1/videos/${encodeURIComponent(id)}/ask`, {
      method: "POST", body: JSON.stringify({question: form.elements.question.value})
    });
    if (state.selected?.id !== id) return;
    answer.textContent = verificationLabel(result.verification) + result.answer;
    for (const [index,part] of result.sources.entries()) {
      const jump = document.createElement("button");
      const seconds = Math.floor(part.start);
      jump.textContent = `[${index+1}] ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} · ${evidenceLabel(part)} · ${quotes(result,index)}`;
      jump.onclick = () => {
        const player = document.querySelector("#qaPlayer");
        player.currentTime = part.start;
        player.play().catch(err => toast(err.message));
      };
      sources.append(jump);
    }
  } catch (err) {
    if (state.selected?.id === id) answer.textContent = err.message;
  } finally {
    form.querySelector("button").disabled = false;
  }
});

let following = new Set();
function followState() {
  const author=state.selected?.author_id;
  $('follow').hidden=!author || author===state.user?.id || state.selected.status!=='PUBLISHED';
  $('follow').textContent=following.has(author)?'取消关注':'关注作者';
}
async function overview(){
  if (!state.user) { $('totals').textContent='登录后查看创作数据';return; }
  const {stats:s,following:ids}=await api('/api/v1/me');following=new Set(ids);followState();
  $('totals').textContent=`发布 ${s.Videos} · 播放 ${s.Views} · 粉丝 ${s.Followers} · 点赞 ${s.Likes} · 收藏 ${s.Favorites} · 评论 ${s.Comments}`;
}
$('studio').ontoggle=()=>{if($('studio').open) overview().catch(e=>toast(e.message));};
$('follow').onclick=async()=>{
  if(!state.user)return openAccount();const creator=state.selected.author_id;
  $('follow').disabled=true;
  try{const res=await api('/api/v1/follow',{method:'POST',body:JSON.stringify({creator,on:!following.has(creator)})});if(res.following)following.add(creator);else following.delete(creator);followState();}catch(e){toast(e.message);}finally{$('follow').disabled=false;}
};
let threadRequest=0;
async function loadThread(v,text){
  const version=++threadRequest;
  if(!text){$('comments').replaceChildren();$('reply').reset();followState();}
  try{const list=await api('/api/v1/comments/'+encodeURIComponent(v.id),text?{method:'POST',body:JSON.stringify({text})}:{});
    if(version!==threadRequest||v.id!==state.selected.id)return;
    $('comments').replaceChildren(...list.map(c=>{const p=document.createElement('p');p.textContent=`${c.author}：${c.body}`;return p;}));if(text)$('reply').reset();
  }catch(e){toast(e.message);}
}
$('reply').onsubmit=async e=>{e.preventDefault();if(!state.user)return openAccount();const b=e.target.querySelector('button');b.disabled=true;try{await loadThread(state.selected,e.target.elements.text.value);}finally{b.disabled=false;}};
$('assistant').onsubmit=async e=>{e.preventDefault();if(!state.user)return openAccount();const b=e.target.querySelector('button');b.disabled=true;try{const res=await api('/api/v1/assistant',{method:'POST',body:JSON.stringify({text:e.target.elements.text.value})});$('advice').textContent=res.answer;$('searchText').value='';renderFeed(res.items);if(res.items.length)inspect(res.items[0]);}catch(err){toast(err.message);}finally{b.disabled=false;}};
if(state.user)overview().catch(()=>{});

async function submitFile(file, button) {
  const title = els.videoTitle.value, description = els.videoDescription.value;
  if (file.size > 512 * 1024 * 1024) throw new Error('请选择不超过 512 MiB 的视频');
  if (file.size <= 8 * 1024 * 1024) {
    const data = new FormData();
    data.append('title', title); data.append('description', description); data.append('video', file);
    return api('/api/v1/videos', {method:'POST', body:data});
  }
  if (!window.crypto.subtle) throw new Error('大文件续传需要 HTTPS 或 localhost');
  const base = '/api/v1/uploads';
  const key = `goclip:upload:${state.user.id}:${file.name}:${file.size}:${file.lastModified}`;
  let session;
  const saved = localStorage.getItem(key);
  if (saved) {
    const r = await fetch(`${base}/${saved}`, {headers:{Authorization:`Bearer ${state.token}`}});
    if (r.ok) session = await r.json();
    else if (![404,410].includes(r.status)) throw new Error('暂时无法查询上传进度');
  }
  if (!session) {
    session = await api(base,{method:'POST',body:JSON.stringify({size:file.size})});
    localStorage.setItem(key,session.id);
  }
  const size = session.chunk_size, hashes = [];
  for (let offset=0; offset<file.size && !session.video_id; offset+=size) {
    const i=offset/size, blob=file.slice(offset,offset+size);
    const raw=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer());
    const hash=Array.from(new Uint8Array(raw),x=>x.toString(16).padStart(2,'0')).join('');
    hashes.push(hash);
    if (session.parts[i] && session.parts[i] !== hash) {
      localStorage.removeItem(key); throw new Error('文件内容已变化，请重新提交');
    }
    if (!session.parts[i]) {
      for (let retry=0; ; retry++) {
        try {
          const r=await fetch(`${base}/${session.id}/${i}`,{method:'PUT',headers:{Authorization:`Bearer ${state.token}`,'X-Part-SHA256':hash},body:blob});
          if (r.ok) break;
          if (r.status===401) throw new Error('请重新登录');
          throw new Error('分片上传失败，请重新选择同一文件续传');
        } catch (err) {
          if (retry===3) throw err;
          await new Promise(done=>setTimeout(done,500*2**retry));
        }
      }
    }
    button.textContent=`已上传 ${Math.floor(100*(offset+blob.size)/file.size)}%`;
  }
  const v=await api(`${base}/${session.id}/complete`,{method:'POST',body:JSON.stringify({hashes,title,description})});
  localStorage.removeItem(key);
  return v;
}

let hls, libraryLoad, prefetch;
const progressKey=v=>`goclip:position:${state.user?.id||'guest'}:${v.id}`;
function loadLibrary(){
  if(!libraryLoad)libraryLoad=new Promise((resolve,reject)=>{
    const script=document.createElement('script');script.src='https://cdn.jsdelivr.net/npm/hls.js@1.6.13/dist/hls.min.js';
    script.onload=()=>resolve(window.Hls);script.onerror=reject;document.head.append(script);
  });
  return libraryLoad;
}
let mediaVersion=0;
function setMedia(v,playable){
  const version=++mediaVersion;
  hls?.destroy(); hls=null;player.onerror=null;player.onloadedmetadata=null;
  player.pause(); player.removeAttribute('src');player.poster=v.cover_url||'';player.load();
  prefetch?.abort();
  if(!playable)return;
  let resume=Number(localStorage.getItem(progressKey(v))||0);
  player.onloadedmetadata=()=>{if(resume>1&&resume<player.duration-1)player.currentTime=resume;resume=0;};
  function mp4(){
    if(mediaVersion!==version)return;
    const running=!player.paused;resume=player.currentTime||resume;
    player.onerror=null; hls?.destroy();hls=null;player.src=v.media_url;
    if(running)player.play().catch(()=>{});
  }
  if(!v.hls_url)return mp4();
  if(player.canPlayType('application/vnd.apple.mpegurl')){player.onerror=mp4;player.src=v.hls_url;return;}
  loadLibrary().then(Hls=>{
    if(mediaVersion!==version)return;
    if(!Hls.isSupported())return mp4();
    hls=new Hls({maxBufferLength:16,capLevelToPlayerSize:true});
    hls.on(Hls.Events.ERROR,(_,data)=>{if(data.fatal)mp4();});hls.loadSource(v.hls_url);hls.attachMedia(player);
  }).catch(mp4);
}
function nextItem(){const i=state.items?.findIndex(x=>x.id===state.selected?.id);return i>=0?state.items[i+1]:null;}
player.addEventListener('playing',()=>{
  const next=nextItem();if(!next?.media_url||navigator.connection?.saveData)return;
  prefetch?.abort();prefetch=new AbortController();
  fetch(next.hls_url||next.media_url,{signal:prefetch.signal,headers:next.hls_url?{}:{Range:'bytes=0-65535'}}).catch(()=>{});
});
let savedAt=0;
player.ontimeupdate=()=>{
  if(!state.selected||!player.currentTime||player.ended||Date.now()-savedAt<1500)return;
  savedAt=Date.now();localStorage.setItem(progressKey(state.selected),String(player.currentTime));
};
$('focusMode').onclick=()=>{const on=document.body.classList.toggle('focus');$('focusMode').textContent=on?'退出专注':'专注观看';};
$('nextVideo').onclick=()=>{const next=nextItem();if(!next)return toast('已经是最后一条');inspect(next);player.addEventListener('canplay',()=>player.play().catch(()=>{}),{once:true});};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('focus'))$('focusMode').click();});
$('shelves').onclick=async e=>{
  const target=e.target.dataset.page;if(!target)return;
  if(target!=='feed'&&!state.user)return openAccount();
  page=target;$('searchText').value='';state.switching=true;
  for(const b of document.querySelectorAll('[data-page]'))b.setAttribute('aria-pressed',b.dataset.page===page);
  try{await refreshFeed();}catch(err){toast(err.message);}finally{state.switching=false;}
};
$('more').onclick=()=>refreshFeed(true).catch(err=>toast(err.message));
let chatId='',busy=false;
function resetGuide(){
  chatId='';$('chats').value='';$('removeChat').hidden=true;
  $('guideAnswer').textContent='';$('evidence').replaceChildren();$('turns').replaceChildren();
}
async function loadDashboard(){
  const data=await api('/api/v1/knowledge');
  const scope=$('guideScope'),last=scope.value;
  while(scope.length>5)scope.remove(5);
  for(const item of data.sets)scope.add(new Option('集合 · '+item.title,item.id));
  scope.value=last;
  $('chats').replaceChildren(new Option('新对话',''));
  for(const item of data.sessions)$('chats').add(new Option(item.title,item.id));
  $('chats').value=chatId;
}
async function members(){
  const id=$('guideScope').value;
  $('setTools').hidden=!id.startsWith('set_');$('setMembers').replaceChildren();
  if($('setTools').hidden)return;
  const data=await api('/api/v1/knowledge/'+id);
  if($('guideScope').value!==id)return;
  for(const v of data.items){
    const b=document.createElement('button');b.textContent='移除 · '+v.title;
    b.onclick=()=>updateSet(v.id,true).catch(e=>toast(e.message));$('setMembers').append(b);
  }
}
async function updateSet(vid,remove){
  if(!vid)return toast('请先选择视频');
  await api(`/api/v1/knowledge/${$('guideScope').value}/${encodeURIComponent(vid)}`,{method:'PUT',body:JSON.stringify({remove})});
  resetGuide();await members();
}
$('addCurrent').onclick=()=>updateSet(state.selected?.id,false).catch(e=>toast(e.message));
$('createSet').onclick=async()=>{
  const title=prompt('集合名称')?.trim();if(!title)return;
  try{const data=await api('/api/v1/knowledge',{method:'POST',body:JSON.stringify({title})});
    await loadDashboard();$('guideScope').value=data.id;resetGuide();await members();
  }catch(e){toast(e.message);}
};
$('openGuide').onclick=async()=>{
  if(!state.user)return openAccount();$('guide').showModal();
  try{await loadDashboard();await members();}catch(e){toast(e.message);}
};
$('newChat').onclick=resetGuide;
$('removeChat').onclick=async()=>{
  if(!chatId||!confirm('删除这段对话记录？'))return;
  try{await api('/api/v1/conversations/'+chatId,{method:'DELETE'});resetGuide();await loadDashboard();}catch(e){toast(e.message);}
};
function addTurn(question,answer,refs=[]){
  const entry=document.createElement('p');entry.textContent=question+'\n'+answer;
  $('turns').append(entry);
  refs.forEach((s,i)=>appendSource($('turns'),s,`[${i+1}] ${s.title} · ${Math.floor(s.start)} 秒`));
  $('turns').scrollTop=$('turns').scrollHeight;
}
$('chats').onchange=async()=>{
  const id=$('chats').value;resetGuide();if(!id)return;
  chatId=id;$('chats').value=id;
  try{const data=await api('/api/v1/conversations/'+id);if(chatId!==id)return;
    $('guideScope').value=data.scope;$('removeChat').hidden=false;
    for(const t of data.turns)addTurn(t.question,t.answer,t.refs);
    await members();
  }catch(e){resetGuide();toast(e.message);}
};
function appendSource(container,s,label){
  const jump=document.createElement('button');jump.textContent=label;
  jump.onclick=async()=>{try{const v=await api('/api/v1/videos/'+encodeURIComponent(s.video_id));$('guide').close();inspect(v);
    const seek=()=>{if(state.selected?.id===v.id){player.currentTime=s.start;player.play().catch(()=>{});}};
    if(player.readyState)seek();else player.addEventListener('loadedmetadata',seek,{once:true});
  }catch(err){toast(err.message);}};container.append(jump);
}
function verificationLabel(status) {
  return ({verified:'已核对原文 · ',partial:'部分有据 · '})[status] || '';
}
function quotes(result,index) {
  const excerpts=(result.claims||[]).filter(c=>c.citation===index+1).map(c=>c.quote);
  return excerpts.length ? [...new Set(excerpts)].join(' … ') : result.sources[index].text;
}
function evidenceLabel(part) {
  if(part.approximate)return '语音 · 约略时间';
  return part.source?.includes('+') ? '语音与画面' : part.source==='ocr' ? '画面文字' : '语音';
}
$('guideScope').onchange=()=>{resetGuide();members().catch(e=>toast(e.message));};
$('guideForm').onsubmit=async e=>{
  e.preventDefault();const form=e.target,button=form.querySelector('button'),answer=$('guideAnswer');
  if(busy)return;busy=true;
  const controls=$('guide').querySelectorAll('select,button:not(.close)');controls.forEach(b=>b.disabled=true);
  const text=form.elements.question.value;button.disabled=true;answer.textContent='正在查找视频片段…';$('evidence').replaceChildren();
  try{
    const response=await fetch('/api/v1/assistant/stream',{method:'POST',headers:{'Content-Type':'application/json',Authorization:`Bearer ${state.token}`},body:JSON.stringify({text,session_id:chatId||undefined,mode:$('guideMode').value,scope:$('guideScope').value})});
    if(!response.ok)throw new Error((await response.json()).error||'暂时无法提问');
    const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();let buffer='';answer.textContent='';
    while(true){
      const {done,value}=await reader.read();if(done)break;
      buffer+=value;const events=buffer.split('\n\n');buffer=events.pop();
      for(const raw of events){
        const result=JSON.parse(raw.slice(6));
        const {sources,delta,stage,round}=result;
        if(stage==='plan')answer.textContent='正在规划检索…';
        if(stage==='execute')answer.textContent=round===1?'正在查找相关片段…':'正在补充缺失证据…';
        if(stage==='critic')answer.textContent='正在核对结论与原文…';
        if(sources){chatId=result.session_id;$('removeChat').hidden=false;answer.textContent=verificationLabel(result.verification);}
        if(delta)answer.textContent+=delta;
        for(const [index,s] of (sources||[]).entries()){
          appendSource($('evidence'),s,`[${index+1}] ${s.title} · ${evidenceLabel(s)} · ${Math.floor(s.start/60)}:${String(Math.floor(s.start%60)).padStart(2,'0')}　${quotes(result,index)}`);
        }
      }
    }
    form.reset();await loadDashboard();
    const previous=await api('/api/v1/conversations/'+chatId);$('turns').replaceChildren();
    for(const t of previous.turns.slice(0,-1))addTurn(t.question,t.answer,t.refs);
  }catch(err){answer.textContent=err.message;}finally{busy=false;controls.forEach(b=>b.disabled=false);}
};


// Job actions are scoped to the signed-in creator by the API.
let jobRequest = 0;
async function loadJobs() {
  const request = ++jobRequest, list = $('jobList');
  const states = {running:'处理中', queued:'排队中', failed:'失败', done:'处理完成', ready:'已就绪', pending:'待处理'};
  const stages = {transcode:'视频转码', timeline:'语音与画面识别', review:'内容审核', publish:'发布'};
  list.textContent = '正在加载…';
  try {
    const filter = $('jobFilter').value;
    const result = await api('/api/v1/jobs' + (filter ? '?state=' + filter : ''));
    if (request !== jobRequest) return;
    list.replaceChildren();
    if (!result.items.length) list.textContent = '暂无对应的处理任务';
    for (const job of result.items) {
      const card = document.createElement('article');
      const line = (tag, text) => {
        const node = document.createElement(tag);
        node.textContent = text;
        card.append(node);
        return node;
      };
      line('strong', job.title || '未命名视频');
      const label = job.video_status === 'REVIEW_REJECTED' ? '审核未通过' : states[job.state];
      const seconds = job.finished_at && job.started_at ? ` · 最近耗时 ${Math.max(0,job.finished_at-job.started_at)} 秒` : '';
      line('p', `${label} · 尝试 ${job.attempts} 次${seconds}`);
      if (job.stage && job.state !== 'done') line('small', [stages[job.stage],job.error_code].filter(Boolean).join(' · '));
      if (job.index_state && result.index_enabled) line('p', `检索索引：${states[job.index_state] || job.index_state} · ${job.indexed}/${job.expected} ${job.index_error || ''}`);
      const index = job.index_state === 'failed' && result.index_enabled;
      if (job.state === 'failed' || index) {
        const retry = line('button',index ? '重试索引' : '重试视频处理');
        retry.onclick = async () => {
          retry.disabled = true;
          try {
            await api(`/api/v1/jobs/${encodeURIComponent(job.video_id)}/retry?kind=${index?'index':'video'}`,{method:'POST'});
            await loadJobs();
          } catch (e) { retry.disabled = false; toast(e.message); }
        };
      }
      list.append(card);
    }
  } catch (e) { if (request === jobRequest) list.textContent = e.message; }
}
$('openJobs').onclick = () => {
  if (!state.user) return openAccount();
  $('jobs').showModal();
  loadJobs();
};
$('jobFilter').onchange = $('refreshJobs').onclick = loadJobs;
