const state = {
  user: JSON.parse(localStorage.getItem("goclip:user") || "null"),
  selected: null,
};

const els = {
  status: document.querySelector("#serverStatus"),
  dot: document.querySelector(".dot"),
  userForm: document.querySelector("#userForm"),
  videoForm: document.querySelector("#videoForm"),
  userName: document.querySelector("#userName"),
  currentUser: document.querySelector("#currentUser"),
  videoTitle: document.querySelector("#videoTitle"),
  videoDescription: document.querySelector("#videoDescription"),
  objectKey: document.querySelector("#objectKey"),
  refreshFeedBtn: document.querySelector("#refreshFeedBtn"),
  feedList: document.querySelector("#feedList"),
  feedCount: document.querySelector("#feedCount"),
  selectedVideo: document.querySelector("#selectedVideo"),
  riskLevel: document.querySelector("#riskLevel"),
  tagList: document.querySelector("#tagList"),
  summary: document.querySelector("#summary"),
  toast: document.querySelector("#toast"),
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(body.error || res.statusText);
  }
  return res.json();
}

function toast(message) {
  els.toast.textContent = message;
  els.toast.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => {
    els.toast.hidden = true;
  }, 2600);
}

function renderUser() {
  els.currentUser.textContent = state.user ? `${state.user.name} / ${state.user.id}` : "未创建";
}

function escapeHTML(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function videoScore(video) {
  return video.like_count * 3 + video.favorite_count * 4 + video.comment_count * 2 + video.play_count + video.completion_rate * 10;
}

function renderFeed(videos) {
  els.feedCount.textContent = videos.length;
  if (!videos.length) {
    els.feedList.innerHTML = '<div class="empty">暂无推荐内容。发布视频或切换用户后刷新 Feed。</div>';
    return;
  }
  els.feedList.innerHTML = videos
    .map((video) => {
      const tags = (video.tags || []).map((tag) => `<span class="tag">${escapeHTML(tag)}</span>`).join("");
      return `
        <article class="video-row" data-video-id="${escapeHTML(video.id)}">
          <div class="thumb">GoClip</div>
          <div class="video-main">
            <h3 class="video-title">${escapeHTML(video.title)}</h3>
            <p class="video-summary">${escapeHTML(video.summary || video.description || "No summary")}</p>
            <div class="tags">${tags}</div>
            <p class="video-summary">
              <span class="status">${escapeHTML(video.status)}</span>
              · likes ${video.like_count}
              · plays ${video.play_count}
              · score ${videoScore(video).toFixed(1)}
            </p>
            <div class="actions">
              <button data-action="view" data-video-id="${escapeHTML(video.id)}">播放</button>
              <button data-action="like" data-video-id="${escapeHTML(video.id)}">点赞</button>
              <button data-action="favorite" data-video-id="${escapeHTML(video.id)}">收藏</button>
              <button data-action="finish_watch" data-video-id="${escapeHTML(video.id)}">完播</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

function inspect(video) {
  state.selected = video;
  els.selectedVideo.textContent = video ? `${video.title} / ${video.id}` : "暂无";
  els.riskLevel.textContent = video ? `${video.risk_level || "UNKNOWN"} - ${video.review_reason || "No reason"}` : "-";
  els.tagList.textContent = video ? (video.tags || []).join(", ") || "-" : "-";
  els.summary.textContent = video ? video.summary || "-" : "-";
}

async function refreshFeed() {
  const userID = state.user?.id || "";
  const data = await api(`/api/v1/feed?user_id=${encodeURIComponent(userID)}&limit=20`);
  renderFeed(data.items || []);
  if ((data.items || []).length && !state.selected) {
    inspect(data.items[0]);
  }
}

async function checkHealth() {
  try {
    await api("/healthz");
    els.status.textContent = "API Online";
    els.dot.classList.add("ok");
  } catch (err) {
    els.status.textContent = "API Offline";
    els.dot.classList.remove("ok");
  }
}

els.userForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    state.user = await api("/api/v1/users", {
      method: "POST",
      body: JSON.stringify({ name: els.userName.value }),
    });
    localStorage.setItem("goclip:user", JSON.stringify(state.user));
    renderUser();
    toast("用户已创建");
    await refreshFeed();
  } catch (err) {
    toast(err.message);
  }
});

els.videoForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.user) {
    toast("请先创建用户");
    return;
  }
  try {
    const video = await api("/api/v1/videos", {
      method: "POST",
      body: JSON.stringify({
        author_id: state.user.id,
        title: els.videoTitle.value,
        description: els.videoDescription.value,
        object_key: els.objectKey.value,
      }),
    });
    inspect(video);
    toast("视频已提交，AI 流程处理中");
    setTimeout(async () => {
      const detail = await api(`/api/v1/videos/${video.id}`);
      inspect(detail);
      await refreshFeed();
    }, 900);
  } catch (err) {
    toast(err.message);
  }
});

els.refreshFeedBtn.addEventListener("click", () => {
  refreshFeed().catch((err) => toast(err.message));
});

els.feedList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  const row = event.target.closest(".video-row");
  if (button) {
    if (!state.user) {
      toast("请先创建用户");
      return;
    }
    await api("/api/v1/interactions", {
      method: "POST",
      body: JSON.stringify({
        user_id: state.user.id,
        video_id: button.dataset.videoId,
        type: button.dataset.action,
      }),
    });
    toast("互动已记录");
    await refreshFeed();
    return;
  }
  if (row) {
    const video = await api(`/api/v1/videos/${row.dataset.videoId}`);
    inspect(video);
  }
});

renderUser();
checkHealth();
refreshFeed().catch(() => {});
