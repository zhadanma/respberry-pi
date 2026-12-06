const ALERT_LABELS = {
    fall: "跌倒",
    inactivity: "长时间静止",
    cry: "呼救声",
    abnormal_sound: "异常声响",
};

const $ = (id) => document.getElementById(id);

let clips = [];
let current = null;
let index = 0;
let timer = null;

function formatTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString("zh-CN", { hour12: false });
}

async function getJson(url) {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
}

function escapeHtml(text) {
    return String(text ?? "").replace(/[&<>"']/g, (ch) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
}

function renderList() {
    const body = $("clip-body");
    if (!clips.length) {
        body.innerHTML = '<tr><td colspan="6" class="empty">暂无片段</td></tr>';
        return;
    }
    body.innerHTML = clips.map((clip) => `
        <tr>
            <td>${clip.id}</td>
            <td>${escapeHtml(ALERT_LABELS[clip.alert_type] || clip.alert_type)}</td>
            <td>${formatTime(clip.started_at)}</td>
            <td>${clip.frame_count}</td>
            <td>${Number(clip.fps).toFixed(1)}</td>
            <td><button type="button" class="clip-button" data-clip="${clip.id}">回放</button></td>
        </tr>`).join("");
    body.querySelectorAll("button[data-clip]").forEach((button) => {
        button.addEventListener("click", () => selectClip(Number(button.dataset.clip)));
    });
}

function selectClip(id) {
    const clip = clips.find((item) => item.id === id);
    if (!clip) return;
    pause();
    current = clip;
    index = 0;
    $("clip-seek").max = String(Math.max(0, clip.frame_count - 1));
    $("clip-seek").value = "0";
    $("clip-seek").disabled = clip.frame_count < 2;
    $("clip-play").disabled = clip.frame_count < 2;
    $("clip-title").textContent = `${ALERT_LABELS[clip.alert_type] || clip.alert_type} · ${formatTime(clip.started_at)}`;
    showFrame();
}

function showFrame() {
    if (!current) return;
    $("clip-frame").src = `/ui/clips/${current.id}/frames/${index}`;
    $("clip-seek").value = String(index);
    $("clip-time").textContent = `${index + 1} / ${current.frame_count}`;
}

function play() {
    if (!current || timer || current.frame_count < 2) return;
    if (index >= current.frame_count - 1) index = 0;
    const interval = 1000 / Math.max(1, current.fps || 10);
    timer = setInterval(() => {
        index += 1;
        if (index >= current.frame_count) {
            index = current.frame_count - 1;
            showFrame();
            pause();
            return;
        }
        showFrame();
    }, interval);
    $("clip-play").textContent = "暂停";
}

function pause() {
    if (timer) {
        clearInterval(timer);
        timer = null;
    }
    $("clip-play").textContent = "播放";
}

$("clip-play").addEventListener("click", () => {
    if (timer) pause();
    else play();
});

$("clip-seek").addEventListener("input", (event) => {
    if (!current) return;
    pause();
    index = Number(event.target.value);
    showFrame();
});

async function refreshClips() {
    try {
        clips = await getJson("/ui/clips");
        renderList();
        if (current && !clips.some((clip) => clip.id === current.id)) {
            current = null;
            pause();
            $("clip-play").disabled = true;
            $("clip-seek").disabled = true;
        }
    } catch (error) {
        // 下一轮重试
    }
}

refreshClips();
setInterval(refreshClips, 5000);
