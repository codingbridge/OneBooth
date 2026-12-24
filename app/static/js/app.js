/**
 * Behringer XR12 Mixing Console Front-End Controller
 * Optimized for Mobile: Main Volume on Top, Channels in Rows.
 */

// Global State
const state = {
    connected: false,
    mockMode: false,
    ip: "", // ip / port come from the server (config.json)
    port: null,
    deviceName: "XR12",
    channels: {},
    main: {
        fader: 0.75,
        db: 0.0,
        db_display: "0.0 dB",
        mute: false
    }
};

const NUM_CHANNELS = 6;

// Each strip on the Sound page is named after its first channel (strip-3 and so
// on). The piano and computer are stereo: one strip moves both sides together.
const STRIPS = [[1], [2], [3, 4], [5, 6]];

function stripOf(chId) {
    return STRIPS.find((channels) => channels.includes(chId));
}
let ws = null;

// Send the browser to the PIN page when the session is missing or no longer valid.
function goToLogin() {
    location.href = "/login?next=" + encodeURIComponent(location.pathname);
}
const rawFetch = window.fetch.bind(window);
window.fetch = async (...args) => {
    const res = await rawFetch(...args);
    if (res.status === 401) goToLogin();
    return res;
};
let isDraggingFader = false;
let activeDragChannel = null; // null for main, or the first channel of a strip
let lastSendTime = 0;
const THROTTLE_MS = 30; // ~33 fps fader updates over network

// --- WebSocket Connection ---

function initWebSocket() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        renderMediaStatus();
    };

    ws.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            handleIncomingMessage(msg);
        } catch (e) {
            console.error("Error parsing WebSocket message:", e);
        }
    };

    ws.onclose = () => {
        console.warn("WebSocket closed. Reconnecting in 2 seconds...");
        renderMixerStatus();
        renderMediaStatus();
        renderGoStream();
        setTimeout(initWebSocket, 2000);
    };

    ws.onerror = (err) => {
        console.error("WebSocket error:", err);
    };
}

function sendWs(payload) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(payload));
    }
}

function handleIncomingMessage(msg) {
    if (msg.type === "auth_required") {
        goToLogin();
        return;
    }
    if (msg.type === "full_state") {
        const full = msg.data;
        state.ip = full.status.ip;
        state.port = full.status.port;
        state.mockMode = full.status.mock_mode;
        state.connected = full.status.connected;
        state.deviceName = full.status.device_name;

        renderMixerStatus();

        full.channels.forEach((ch) => {
            if (ch.id <= NUM_CHANNELS) {
                state.channels[ch.id] = ch;
                renderChannel(ch);
            }
        });

        state.main = full.main;
        renderMain(state.main);
    } else if (msg.type === "channel_update") {
        const ch = msg.data;
        if (ch.id <= NUM_CHANNELS) {
            state.channels[ch.id] = ch;
            if (!(isDraggingFader && activeDragChannel === stripOf(ch.id)[0])) {
                renderChannel(ch);
            } else {
                updateGainKnob(ch.id, ch.gain);
                updatePhantomState(ch.id, !!ch.phantom);
                updateMuteState(stripOf(ch.id));
            }
        }
    } else if (msg.type === "main_update") {
        state.main = msg.data;
        if (!(isDraggingFader && activeDragChannel === null)) {
            renderMain(state.main);
        } else {
            updateMainMuteState(state.main.mute);
        }
    } else if (msg.type === "connection") {
        const st = msg.data;
        state.connected = st.connected;
        state.mockMode = st.mock_mode;
        state.deviceName = st.device_name;
        state.ip = st.ip;
        state.port = st.port;
        renderMixerStatus();
    } else if (msg.type === "hymn_error") {
        pendingHymn = null;
        showToast(`Hymn ${msg.data.num} not sent 詩歌未送出: ${msg.data.message}`);
    } else if (msg.type === "hymn_scroll_error") {
        showToast("The hymn has just changed. Tap again. 詩歌剛剛已更換，請再點選一次。");
    } else if (msg.type === "hymn_position") {
        updateProjectorPosition(msg.data);
    } else if (msg.type === "hymn_update" || msg.type === "hymn_state") {
        const data = msg.data;
        if (data) {
            updateHymnDisplay(data.num);
            if (data.showing !== undefined) renderShowing(data.showing);
            if (data.position !== undefined) updateProjectorPosition(data.position);
            loadLyricsMap(data.num);
            if (msg.type === "hymn_update") reportHymnSent(data.num);
            if (data.history) {
                renderHymnHistory(data.history);
            }
        }
    } else if (msg.type === "ppt_status") {
        const data = msg.data;
        if (data) {
            if (data.showing !== undefined) renderShowing(data.showing);
            showToast(data.message || "Done 完成");
        }
    } else if (msg.type === "gostream_state") {
        if (msg.data) {
            updateGoStreamUI(msg.data);
        }
    } else if (msg.type === "gostream_event") {
        if (msg.data) {
            if (msg.event === "stream_started") showToast("Live stream started 直播已開始");
            else if (msg.event === "stream_stopped") showToast("Live stream stopped 直播已停止");
            else if (msg.event === "error") showToast(msg.data.message || GS_OFFLINE_TEXT);
        }
    }
}

// --- DOM Rendering & Updates ---

const SERVER_LOST_TEXT = "Lost connection to the booth computer. Reconnecting…\n與控制電腦的連線中斷，正在重新連線…";

function isServerUp() {
    return !!ws && ws.readyState === WebSocket.OPEN;
}

// Show a plain-language message above the controls, or hide it when text is empty.
function setNotice(id, text) {
    const notice = document.getElementById(id);
    if (!notice) return;
    if (notice.textContent !== text) notice.textContent = text;
    notice.hidden = !text;
}

// Grey out and block controls that can't work right now.
function setUsable(selector, usable) {
    document.querySelectorAll(selector).forEach((el) => { el.inert = !usable; });
}

function renderMixerStatus() {
    const serverUp = isServerUp();
    const online = serverUp && state.connected;
    document.getElementById("statusDot").className = `status-dot ${online ? "connected" : "disconnected"}`;
    document.getElementById("statusLabel").textContent = online ? "Connected 已連線" : "Not connected 未連線";
    document.getElementById("mixerAddress").textContent = state.ip || "–";
    setUsable(".needs-mixer", online);
    setNotice("mixerNotice", !serverUp ? SERVER_LOST_TEXT
        : !online ? "Sound mixer not connected. Check that it is turned on.\n混音器未連線，請確認電源已開啟。"
        : "");
}

function renderMediaStatus() {
    const serverUp = isServerUp();
    setUsable(".needs-server", serverUp);
    setNotice("mediaNotice", serverUp ? "" : SERVER_LOST_TEXT);
}

function renderChannel(ch) {
    const strip = stripOf(ch.id);
    updateFaderPosition(strip[0], stripLevel(strip));
    updateGainKnob(ch.id, ch.gain !== undefined ? ch.gain : 0.5);
    updatePhantomState(ch.id, !!ch.phantom);
    updateMuteState(strip);
}

function updateGainKnob(chId, gainVal) {
    const dial = document.getElementById(`knob-dial-${chId}`);
    const readout = document.getElementById(`gain-val-${chId}`);
    const g = Math.max(0.0, Math.min(1.0, gainVal !== undefined ? gainVal : 0.5));
    const deg = -135 + g * 270;

    if (dial) {
        dial.style.transform = `rotate(${deg}deg)`;
    }
    if (readout) {
        const db = Math.round(-12.0 + 72.0 * g);
        readout.textContent = (db > 0 ? `+${db}` : `${db}`);
    }
}

function renderMain(main) {
    updateMainFaderPosition(main.fader);
    updateMainMuteState(main.mute);
}

function updateFaderPosition(chId, faderVal) {
    const container = document.getElementById(`fader-container-${chId}`);
    const cap = document.getElementById(`fader-cap-${chId}`);
    const fill = document.getElementById(`fader-fill-${chId}`);
    if (!container || !cap || !fill) return;

    const pct = Math.max(0, Math.min(1, faderVal));

    const trackWidth = container.clientWidth || 200;
    const leftPx = pct * trackWidth;
    cap.style.left = `${leftPx}px`;
    cap.style.top = "50%";
    fill.style.width = `${pct * 100}%`;
    fill.style.height = "100%";
    fill.style.top = "0";
    fill.style.bottom = "auto";
}

function updateMainFaderPosition(faderVal) {
    const container = document.getElementById("fader-container-main");
    const cap = document.getElementById("fader-cap-main");
    const fill = document.getElementById("fader-fill-main");
    if (!container || !cap || !fill) return;

    // Main Volume is always horizontal on top
    const pct = Math.max(0, Math.min(1, faderVal));
    const trackWidth = container.clientWidth || 200;
    const leftPx = pct * trackWidth;

    cap.style.left = `${leftPx}px`;
    cap.style.top = "50%";
    fill.style.width = `${pct * 100}%`;
}

function updatePhantomState(chId, isPhantom) {
    const btn = document.getElementById(`phantom-btn-${chId}`);
    if (!btn) return;
    btn.classList.toggle("active", !!isPhantom);
    btn.setAttribute("aria-pressed", isPhantom ? "true" : "false");
    btn.textContent = isPhantom ? "48V ON 開" : "48V OFF 關";
}

// The button shows the current state: ON with a plain mic/speaker while live,
// MUTED on red with the crossed-out icon while muted.
function setMuteButton(btn, isMuted, icon) {
    if (!btn) return;
    btn.classList.toggle("active", !!isMuted);
    btn.setAttribute("aria-pressed", isMuted ? "true" : "false");
    const use = btn.querySelector("use");
    if (use) use.setAttribute("href", `#icon-${icon}${isMuted ? "-off" : ""}`);
    btn.querySelector(".mute-en").textContent = isMuted ? "MUTED" : "ON";
    btn.querySelector(".mute-zh").textContent = isMuted ? "靜音" : "開啟";
}

function stripLevel(strip) {
    const first = state.channels[strip[0]];
    return first ? first.fader : 0;
}

// Only "muted" when every side is silent, so MUTED never shows while sound is heard.
function isStripMuted(strip) {
    return strip.every((ch) => state.channels[ch] && state.channels[ch].mute);
}

function updateMuteState(strip) {
    setMuteButton(document.getElementById(`mute-btn-${strip[0]}`), isStripMuted(strip), "mic");
}

function updateMainMuteState(isMuted) {
    setMuteButton(document.getElementById("mute-btn-main"), isMuted, "speaker");
}

// --- User Interaction: Touch / Mouse Fader Dragging ---

function setupFaderInteractions() {
    STRIPS.forEach((strip) => {
        setupFader(document.getElementById(`fader-container-${strip[0]}`), {
            channel: strip[0],
            getLevel: () => stripLevel(strip),
            setLevel: (level) => {
                strip.forEach((ch) => { if (state.channels[ch]) state.channels[ch].fader = level; });
                updateFaderPosition(strip[0], level);
            },
            send: (level) => strip.forEach((ch) => {
                sendWs({ action: "set_channel_fader", channel: ch, value: level });
            }),
        });
    });
    setupFader(document.getElementById("fader-container-main"), {
        channel: null,
        getLevel: () => state.main.fader,
        setLevel: (level) => {
            state.main.fader = level;
            updateMainFaderPosition(level);
        },
        send: (level) => sendWs({ action: "set_main_fader", value: level }),
    });
}

// A finger can swipe up or down over a fader to scroll the page (CSS
// touch-action: pan-y), so a touch only becomes a drag once it goes sideways.
const TOUCH_SLOP_PX = 8;

// Dragging moves the level by the distance dragged, from wherever it is now.
// Touching or clicking the track never makes the volume jump to that point.
function setupFader(container, { channel, getLevel, setLevel, send }) {
    if (!container) return;
    let pending = null; // touch that hasn't been read as a drag or a scroll yet
    let drag = null;    // { id, x, startLevel, level } while dragging

    const clamp = (v) => Math.max(0, Math.min(1, v));

    const startDrag = (e) => {
        if (isDraggingFader) return; // another finger is already on a fader
        isDraggingFader = true;
        activeDragChannel = channel;
        drag = { id: e.pointerId, x: e.clientX, startLevel: getLevel(), level: getLevel() };
        try { container.setPointerCapture(e.pointerId); } catch (_) { }
    };

    container.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        if (e.pointerType === "mouse") {
            if (e.button === 0) startDrag(e);
        } else {
            pending = { id: e.pointerId, x: e.clientX, y: e.clientY };
        }
    });

    container.addEventListener("pointermove", (e) => {
        if (pending && e.pointerId === pending.id) {
            const dx = Math.abs(e.clientX - pending.x);
            const dy = Math.abs(e.clientY - pending.y);
            if (dx >= TOUCH_SLOP_PX && dx > dy) {
                pending = null;
                startDrag(e);
            } else if (dy >= TOUCH_SLOP_PX) {
                pending = null; // scrolling the page
            }
            return;
        }
        if (!drag || e.pointerId !== drag.id) return;
        const width = container.getBoundingClientRect().width || 1;
        drag.level = clamp(drag.startLevel + (e.clientX - drag.x) / width);
        setLevel(drag.level);

        const now = Date.now();
        if (now - lastSendTime > THROTTLE_MS) {
            lastSendTime = now;
            send(drag.level);
        }
    });

    // Always finish at the last dragged-to level: a cancelled pointer (OS
    // gesture, notification) may report 0,0 as its position.
    const finish = (e) => {
        if (pending && e.pointerId === pending.id) pending = null;
        if (!drag || e.pointerId !== drag.id) return;
        const { level, startLevel } = drag;
        drag = null;
        isDraggingFader = false;
        activeDragChannel = null;
        if (level !== startLevel) {
            setLevel(level);
            send(level);
        }
    };
    container.addEventListener("pointerup", finish);
    container.addEventListener("pointercancel", finish);
    container.addEventListener("lostpointercapture", (e) => {
        // A touch is first captured by the part of the fader under the finger;
        // that part losing it to the container is the start of a drag, not the end.
        if (e.target === container) finish(e);
    });

    container.addEventListener("wheel", (e) => {
        e.preventDefault();
        const level = clamp(getLevel() + (e.deltaY < 0 ? 0.02 : -0.02));
        setLevel(level);
        send(level);
    }, { passive: false });
}

// --- Channel Control Actions ---

function togglePhantom(chId) {
    const turnOn = !(state.channels[chId] && state.channels[chId].phantom);
    const name = document.getElementById(`channel-name-${chId}`).textContent;
    askConfirm({
        title: turnOn ? `Turn on 48V? 開啟供電？\n${name}` : `Turn off 48V? 關閉供電？\n${name}`,
        message: turnOn
            ? "Only for microphones that need power. It can make a loud pop, so mute the channel first.\n僅供需要供電的麥克風使用。可能產生爆音，請先靜音。"
            : "A microphone that needs power will stop working. It can make a loud pop, so mute the channel first.\n需要供電的麥克風將無法使用。可能產生爆音，請先靜音。",
        ok: turnOn ? "Turn on 開啟" : "Turn off 關閉",
        danger: true,
        onOk: () => sendCommand("set_channel_phantom", { channel: chId, phantom: turnOn }),
    });
}

function toggleMute(chId) {
    const strip = stripOf(chId);
    const mute = !isStripMuted(strip);
    strip.forEach((ch) => {
        if (state.channels[ch]) state.channels[ch].mute = mute;
        sendWs({ action: "set_channel_mute", channel: ch, mute });
    });
    updateMuteState(strip);
}

function toggleMainMute() {
    const current = state.main ? state.main.mute : false;
    const newMute = !current;
    if (state.main) state.main.mute = newMute;
    updateMainMuteState(newMute);

    sendWs({
        action: "set_main_mute",
        mute: newMute
    });
}

async function triggerSync() {
    try {
        const resp = await fetch("/api/sync", { method: "POST" });
        if (resp.ok) {
            showToast("Reading levels from the mixer… 正在讀取混音器…");
        }
    } catch (e) {
        showToast("Could not reach the booth computer 無法連線到控制電腦");
    }
}

let toastTimer = null;

function showToast(message) {
    const toast = document.getElementById("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 4000);
}

// Send a command, or say so when there is no connection to send it on.
function sendCommand(action, payload = {}) {
    if (isServerUp()) {
        sendWs({ action, ...payload });
        return true;
    }
    showToast("Not sent, reconnecting… 未送出，正在重新連線…");
    return false;
}

// --- Yes / No Question ---

let confirmAction = null;

function askConfirm({ title, message, ok, danger, onOk }) {
    confirmAction = onOk;
    document.getElementById("confirmTitle").textContent = title;
    document.getElementById("confirmMessage").textContent = message;
    const okBtn = document.getElementById("confirmOk");
    okBtn.textContent = ok;
    okBtn.className = `btn ${danger ? "confirm-danger" : "confirm-ok"}`;
    document.getElementById("confirmModal").classList.add("open");
}

function closeConfirm(accepted) {
    document.getElementById("confirmModal").classList.remove("open");
    const action = confirmAction;
    confirmAction = null;
    if (accepted && action) action();
}

function setupGainKnobs() {
    for (let ch = 1; ch <= NUM_CHANNELS; ch++) {
        setupSingleGainKnob(ch);
    }
}

function setupSingleGainKnob(chId) {
    const container = document.getElementById(`gain-container-${chId}`);
    if (!container) return;

    let isDraggingGain = false;
    let startY = 0;
    let startGain = 0.5;
    let dragGain = null; // last value the user dragged to

    const handlePointerMove = (e) => {
        if (!isDraggingGain) return;
        const deltaY = startY - e.clientY;
        const newGain = Math.max(0.0, Math.min(1.0, startGain + deltaY / 120.0));

        if (state.channels[chId]) state.channels[chId].gain = newGain;
        updateGainKnob(chId, newGain);
        dragGain = newGain;

        const now = Date.now();
        if (now - lastSendTime > THROTTLE_MS) {
            lastSendTime = now;
            sendWs({
                action: "set_channel_gain",
                channel: chId,
                value: newGain
            });
        }
    };

    const handlePointerUp = (e) => {
        if (isDraggingGain) {
            isDraggingGain = false;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }
            const deltaY = startY - e.clientY;
            const newGain = Math.max(0.0, Math.min(1.0, startGain + deltaY / 120.0));
            sendWs({
                action: "set_channel_gain",
                channel: chId,
                value: newGain
            });
        }
    };

    container.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        isDraggingGain = true;
        startY = e.clientY;
        startGain = state.channels[chId] && state.channels[chId].gain !== undefined ? state.channels[chId].gain : 0.5;
        dragGain = null;
        try { container.setPointerCapture(e.pointerId); } catch (_) { }
    });

    // See setupSingleFader: a cancel's clientY is not a real position.
    const handlePointerCancel = (e) => {
        if (isDraggingGain) {
            isDraggingGain = false;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }
            if (dragGain !== null) {
                sendWs({ action: "set_channel_gain", channel: chId, value: dragGain });
            }
        }
    };

    container.addEventListener("pointermove", handlePointerMove);
    container.addEventListener("pointerup", handlePointerUp);
    container.addEventListener("pointercancel", handlePointerCancel);

    container.addEventListener("wheel", (e) => {
        e.preventDefault();
        const currentGain = state.channels[chId] && state.channels[chId].gain !== undefined ? state.channels[chId].gain : 0.5;
        const delta = e.deltaY < 0 ? 0.02 : -0.02;
        const newGain = Math.max(0.0, Math.min(1.0, currentGain + delta));

        if (state.channels[chId]) state.channels[chId].gain = newGain;
        updateGainKnob(chId, newGain);

        sendWs({
            action: "set_channel_gain",
            channel: chId,
            value: newGain
        });
    }, { passive: false });
}

// --- Reposition Faders on Resize / Orientation Change ---

function refreshAllFaderPositions() {
    STRIPS.forEach((strip) => updateFaderPosition(strip[0], stripLevel(strip)));
    if (state.main) {
        updateMainFaderPosition(state.main.fader);
    }
}

// --- Tab Navigation ---

let currentActiveTab = "mixer";

function switchMainTab(tab) {
    currentActiveTab = tab;
    const btnMixer = document.getElementById("navTabMixer");
    const btnSwitcher = document.getElementById("navTabSwitcher");
    const viewMixer = document.getElementById("tabViewMixer");
    const viewMedia = document.getElementById("tabViewMedia");
    const viewSwitcher = document.getElementById("tabViewSwitcher");

    if (btnMixer) btnMixer.classList.toggle("active", tab === "mixer");
    if (btnSwitcher) btnSwitcher.classList.toggle("active", tab === "switcher");
    document.getElementById("liveHymnBadge").classList.toggle("active", tab === "media");

    if (viewMixer) viewMixer.style.display = (tab === "mixer") ? "flex" : "none";
    if (viewMedia) viewMedia.style.display = (tab === "media") ? "flex" : "none";
    if (viewSwitcher) viewSwitcher.style.display = (tab === "switcher") ? "flex" : "none";

    if (tab === "mixer") {
        setTimeout(refreshAllFaderPositions, 50);
    }
}

// --- PPT Actions ---

function sendPptAction(cmd) {
    if (sendCommand("ppt_action", { command: cmd })) showToast("Working… 處理中…");
}

function confirmKillTasks() {
    askConfirm({
        title: "Close programs? 關閉程式？",
        message: "PowerPoint and Chrome will close on the booth computer, and the projector will stop showing them. Unsaved work is lost.\n控制電腦上的 PowerPoint 和 Chrome 將會關閉，投影畫面會中斷，未儲存的內容會遺失。",
        ok: "Close 關閉",
        danger: true,
        onOk: () => sendPptAction("kill_tasks"),
    });
}

function confirmDownload() {
    askConfirm({
        title: "Download this week's slides? 下載本週投影片？",
        message: "Chrome will close, including the hymn on the projector. Do this before the service.\nChrome 將會關閉，包括投影中的詩歌。請在聚會前操作。",
        ok: "Download 下載",
        onOk: () => sendPptAction("download_ppt"),
    });
}

// --- What Is on the Projector ---

let projectorShowing = null; // "slides", "hymn" or null when the server can't tell

function renderShowing(showing) {
    projectorShowing = showing;
    document.querySelectorAll(".show-btn").forEach((btn) => {
        const active = btn.dataset.show === showing;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    renderLyricsFrame();
}

// --- Hymn Remote Controls ---

let pendingHymn = null; // number this console just sent, until the server confirms it

function sendHymn(num) {
    if (sendCommand("set_hymn", { num })) pendingHymn = num;
}

// Choosing a hymn doesn't bring it to the front, so say when it isn't showing.
function reportHymnSent(num) {
    if (pendingHymn === null || num !== pendingHymn) return;
    pendingHymn = null;
    showToast(projectorShowing === "hymn"
        ? `Hymn ${num} sent 詩歌已送出`
        : `Hymn ${num} is ready. To show it, tap Hymn at the top. 詩歌已準備好，請點選上方「詩歌」顯示。`);
}

function updateHymnDisplay(num) {
    const text = `Hymn ${num || "901"}`;
    document.getElementById("liveHymnText").textContent = text;
    document.getElementById("showHymnText").textContent = text;
}

function renderHymnHistory(historyList) {
    const container = document.getElementById("hymnHistoryList");
    if (!container || !Array.isArray(historyList)) return;
    container.innerHTML = "";
    historyList.slice(0, 6).forEach((item) => {
        if (!item.num) return;
        const tag = document.createElement("button");
        tag.className = "history-tag-item";
        tag.textContent = item.num;
        tag.title = `${item.num} (${item.time || ''})`;
        tag.onclick = () => {
            sendHymn(item.num);
        };
        container.appendChild(tag);
    });
}

function sendHymnFromInput() {
    const input = document.getElementById("hymnInput");
    if (!input) return;
    const num = input.value.trim().toUpperCase();
    if (!num) return;

    sendHymn(num);
    clearHymnInput();
}

function clearHymnInput() {
    document.getElementById("hymnInput").value = "";
    updateHymnSendButton();
}

function sendScrollCommand(direction) {
    sendWs({
        action: "scroll_hymn",
        direction: direction
    });
}

function updateHymnSendButton() {
    const input = document.getElementById("hymnInput");
    const btn = document.getElementById("hymnSendBtn");
    if (input && btn) {
        btn.disabled = !input.value.trim();
    }
    updateHymnPreview();
}

// --- Hymn Preview ---
// Shows the hymn being typed before it goes to the projector.

const PREVIEW_HINT = "Type a number to check the hymn before sending. 輸入號碼，可先預覽再送出。";
let previewNum = ""; // the number the preview is for, "" when nothing is typed
let previewTimer = null;

function updateHymnPreview() {
    const num = document.getElementById("hymnInput").value.trim().toUpperCase().replace(/^0+/, "");
    if (num === previewNum) return;
    previewNum = num;
    clearTimeout(previewTimer);
    // Never leave the previous number's words next to a new number.
    showHymnPreview(num ? `${num} …` : PREVIEW_HINT);
    if (num) previewTimer = setTimeout(() => loadHymnPreview(num), 200); // wait for the next digit
}

async function loadHymnPreview(num) {
    let html = null;
    try {
        html = /^\d{1,3}B?$/.test(num) ? await fetchLyrics(num) : null;
    } catch (e) {
        // Sending is still allowed: the server checks the number too.
        if (num === previewNum) showHymnPreview(`${num}: preview not available 無法預覽`);
        return;
    }
    if (num !== previewNum) return; // more was typed meanwhile
    if (html === null) {
        document.getElementById("hymnSendBtn").disabled = true;
        showHymnPreview(`No hymn ${num}. 沒有 ${num} 這首詩歌。`, { missing: true });
        return;
    }
    const { title, lines } = readLyrics(num, html);
    const firstLine = lines.length ? lines[0].text.trim().split("\n")[0] : "No lyrics to preview 沒有可預覽的歌詞";
    showHymnPreview(`${title}\n${firstLine}`, { title, lines });
}

function showHymnPreview(text, { missing = false, title = "", lines = [] } = {}) {
    const line = document.getElementById("hymnPreviewLine");
    line.textContent = text;
    line.classList.toggle("missing", missing);
    line.classList.toggle("found", !!title);

    const rows = document.getElementById("previewRows");
    document.getElementById("previewTitle").textContent = title;
    rows.replaceChildren(...lines.map((item, i) => makeLyricsRow("div", item, i)));
    rows.scrollTop = 0;
    document.getElementById("lyricsPreview").hidden = !lines.length;
}

function setupHymnInteractions() {
    const input = document.getElementById("hymnInput");
    const keypad = document.getElementById("hymnKeypadGrid");

    if (keypad && input) {
        keypad.querySelectorAll(".key-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const val = btn.dataset.key;
                if (val === "Del") {
                    input.value = input.value.slice(0, -1);
                } else if (val === "B") {
                    if (input.value.length > 0 && !input.value.includes("B")) {
                        input.value += "B";
                    }
                } else {
                    if (val === "0" && input.value.length === 0) return;
                    if (input.value.length < 5) {
                        input.value += val;
                    }
                }
                updateHymnSendButton();
            });
        });

        input.addEventListener("input", () => {
            if (input.value.startsWith("0")) {
                input.value = input.value.replace(/^0+/, "");
            }
            updateHymnSendButton();
        });

        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                sendHymnFromInput();
            } else if (e.key === "ArrowUp") {
                e.preventDefault();
                sendScrollCommand("up");
            } else if (e.key === "ArrowDown") {
                e.preventDefault();
                sendScrollCommand("down");
            }
        });
    }

    // Hold-to-scroll interaction for up/down scroll buttons
    document.querySelectorAll("[data-scroll-direction]").forEach((btn) => {
        const direction = btn.dataset.scrollDirection;
        let holdTimer = null;
        let didHold = false;
        let pressed = false;

        const startHold = (e) => {
            if (e.button !== undefined && e.button !== 0) return;
            e.preventDefault();
            clearTimeout(holdTimer);
            didHold = false;
            pressed = true;
            // Capture so the release is seen even if the pointer leaves the
            // button; otherwise a continuous scroll would never be stopped.
            try { btn.setPointerCapture(e.pointerId); } catch (_) { }
            holdTimer = setTimeout(() => {
                didHold = true;
                sendScrollCommand("hold-" + direction);
            }, 350);
        };

        const stopHold = () => {
            if (!pressed) return; // pointerup and lostpointercapture both arrive
            pressed = false;
            clearTimeout(holdTimer);
            if (didHold) {
                sendScrollCommand("stop");
            }
        };

        btn.addEventListener("pointerdown", startHold);
        btn.addEventListener("pointerup", stopHold);
        btn.addEventListener("pointercancel", stopHold);
        btn.addEventListener("lostpointercapture", stopHold);
        // A short press scrolls one step; click only fires for a release on the button.
        btn.addEventListener("click", () => {
            if (didHold) {
                didHold = false;
                return;
            }
            sendScrollCommand(direction);
        });
        btn.addEventListener("contextmenu", (e) => e.preventDefault());
    });
}

// --- Lyrics Map ---
// The whole hymn in small text, with a frame around the lines on the projector.
// Tapping a line scrolls the projector to it; scrolling the map moves only the map.

const BROWSE_PAUSE_MS = 15000; // after scrolling the map by hand, leave it alone this long

const lyricsMap = { num: null, html: null, rows: [], request: 0 };
let projectorPosition = null; // { num, top, bottom } in lines, or null when no projector page is open
let browsingUntil = 0;
let browseTimer = null;

// The lyrics file of a hymn, or null when there is none. Throws if the server can't be reached.
async function fetchLyrics(num) {
    // Always check for a newer file: 902 and 905 change every week.
    const res = await fetch(`/lyrics/hymn${num}.html`, { cache: "no-cache" });
    if (res.ok) return res.text();
    if (res.status === 404) return null;
    throw new Error(`HTTP ${res.status}`);
}

// Copy only the text out of a lyrics file, so nothing in it can run on this page.
function readLyrics(num, html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const chineseTitle = (doc.title.match(/[\u4e00-\u9fa5]+/g) || []).join("");
    doc.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
    return {
        title: `${num} ${chineseTitle}`.trim(),
        lines: getLyricLines(doc).map(({ el, label, block }) =>
            ({ text: block ? el.textContent : el.textContent.trim(), label, block })),
    };
}

function makeLyricsRow(tag, { text, label, block }, i) {
    const row = document.createElement(tag);
    row.className = "lyrics-row";
    row.classList.toggle("verse-start", !!label && i > 0);
    row.classList.toggle("lyrics-block", block);
    if (label) row.dataset.label = label;
    row.textContent = text;
    return row;
}

async function loadLyricsMap(rawNum) {
    const num = (rawNum || "").replace(/^0+/, "");
    if (!num) return;
    const request = ++lyricsMap.request;
    let html = "";
    try {
        html = await fetchLyrics(num) || "";
    } catch (e) {
        console.error("Could not load the lyrics:", e);
    }
    if (request !== lyricsMap.request) return; // another hymn was chosen meanwhile
    if (num === lyricsMap.num && html === lyricsMap.html) return;
    lyricsMap.num = num;
    lyricsMap.html = html;
    buildLyricsMap(num, html);
}

function buildLyricsMap(num, html) {
    const { title, lines } = readLyrics(num, html);
    document.getElementById("lyricsTitle").textContent = title;
    const rows = lines.map((line, i) => {
        const row = makeLyricsRow("button", line, i);
        row.addEventListener("click", (e) => {
            // A notice is one big block: go to the part that was tapped.
            const rect = row.getBoundingClientRect();
            const frac = line.block && e.detail > 0 ? (e.clientY - rect.top) / rect.height : 0;
            sendLyricsLine(i, Math.min(1, Math.max(0, frac)));
        });
        return row;
    });
    lyricsMap.rows = rows;
    document.getElementById("lyricsRows").replaceChildren(...rows);
    document.getElementById("lyricsMap").scrollTop = 0;
    browsingUntil = 0;
    renderLyricsFrame();
}

function sendLyricsLine(line, frac) {
    if (!projectorPosition) {
        showToast(PROJECTOR_CLOSED_TEXT);
        return;
    }
    browsingUntil = 0; // follow the projector again
    sendCommand("scroll_hymn_to", { num: lyricsMap.num, line, frac });
}

const PROJECTOR_CLOSED_TEXT = "Projector not connected. Tap Hymn to open it. 投影未連接，請點選「詩歌」開啟。";

function updateProjectorPosition(position) {
    const opened = position && !projectorPosition;
    projectorPosition = position;
    renderLyricsFrame();
    // The projector page read the lyrics file again when it opened, so do the same.
    if (opened && lyricsMap.num) loadLyricsMap(lyricsMap.num);
}

function renderLyricsFrame() {
    const { rows, num } = lyricsMap;
    const map = document.getElementById("lyricsMap");
    const frame = document.getElementById("lyricsFrame");
    const pos = projectorPosition;

    document.getElementById("lyricsStatus").textContent =
        num && !rows.length ? "This page has no lyrics to show here. 此頁沒有可顯示的歌詞。"
        : !pos ? PROJECTOR_CLOSED_TEXT
        : projectorShowing === "slides" ? "The projector is showing slides, not this hymn. 目前投影的是投影片，不是詩歌。"
        : "Tap a line to move the projector there. 點選一行，投影會移到該行。";

    frame.hidden = !(pos && pos.num === num && rows.length && pos.bottom > pos.top);
    if (frame.hidden || !map.clientHeight) return;
    frame.classList.toggle("behind", projectorShowing === "slides");

    const lineY = (line, part) => {
        const row = rows[Math.min(line, rows.length - 1)];
        return row.offsetTop + row.offsetHeight * part;
    };
    const first = Math.floor(pos.top);
    const last = Math.max(0, Math.ceil(pos.bottom) - 1); // 4.0 is the end of the fourth line
    const top = lineY(first, pos.top - first);
    const bottom = lineY(last, pos.bottom - last);
    frame.style.top = `${top}px`;
    frame.style.height = `${bottom - top}px`;

    // Keep the frame in view with the coming lines below it.
    if (Date.now() < browsingUntil) return;
    const height = map.clientHeight;
    const above = top < map.scrollTop;
    const tooLow = bottom > map.scrollTop + height * 0.8 && top > map.scrollTop + height * 0.3;
    if (above || tooLow) map.scrollTo({ top: top - height * 0.15, behavior: "smooth" });
}

function toggleLyricsMap() {
    const panel = document.getElementById("lyricsPanel");
    const open = panel.classList.toggle("open");
    const button = document.getElementById("lyricsToggle");
    button.textContent = open ? "Hide lyrics 隱藏歌詞" : "Show lyrics 顯示歌詞";
    button.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) panel.scrollIntoView({ behavior: "smooth", block: "end" });
}

function setupLyricsMap() {
    const map = document.getElementById("lyricsMap");
    const browse = () => {
        browsingUntil = Date.now() + BROWSE_PAUSE_MS;
        clearTimeout(browseTimer);
        browseTimer = setTimeout(renderLyricsFrame, BROWSE_PAUSE_MS + 50);
    };
    map.addEventListener("wheel", browse, { passive: true });
    map.addEventListener("touchmove", browse, { passive: true });
    map.addEventListener("pointerdown", (e) => { if (e.target === map) browse(); }); // scroll bar
    // Rows change height when the map appears or the screen turns.
    new ResizeObserver(renderLyricsFrame).observe(map);
}

// --- Osee GoStream Deck Switcher Controls ---

let gostreamState = {
    connected: false,
    ip: "", // ip / port come from the server (config.json)
    port: null,
    mock_mode: false,
    pgm: 1,
    pvw: 2,
    streaming: false,
    stream_duration_sec: 0,
    pip_enabled: false,
    pip_source: 2,
    pip_position: "bottom_right",
    pip_size: "small",
    ftb_active: false
};
let gsStreamTimerInterval = null;
let gsStreamSeconds = 0;

const GS_OFFLINE_TEXT = "Video switcher not connected 影像切換器未連線";

function updateGoStreamUI(data) {
    if (!data) return;
    Object.assign(gostreamState, data);
    renderGoStream();
}

function renderGoStream() {
    const serverUp = isServerUp();
    const online = serverUp && (gostreamState.connected || gostreamState.mock_mode);

    const dot = document.getElementById("gsConnDot");
    const label = document.getElementById("gsConnLabel");
    if (dot) dot.className = `status-dot ${online ? "connected" : "disconnected"}`;
    if (label) label.textContent = online ? "Connected 已連線" : "Not connected 未連線";

    const address = document.getElementById("gsAddress");
    if (address) address.textContent = gostreamState.ip || "–";

    renderGsNotice(serverUp, online);
    renderGsScenes(online);
    renderGsStream(online);
    renderGsPipSettings(online);
}

// Plain-language message when the buttons can't work, or none of them is on air.
function renderGsNotice(serverUp, online) {
    let text = "";
    if (!serverUp) {
        text = SERVER_LOST_TEXT;
    } else if (!online) {
        text = "Video switcher not connected. Check that it is turned on.\n影像切換器未連線，請確認電源已開啟。";
    } else if (![1, 2].includes(Number(gostreamState.pgm))) {
        text = "Another video input is on air. Tap a picture below to change it.\n目前播出其他影像來源，請點選下方畫面切換。";
    }
    setNotice("gsNotice", text);
}

function renderGsScenes(online) {
    const grid = document.getElementById("gsSceneGrid");
    if (!grid) return;
    // The small picture on the buttons sits where viewers will see it.
    grid.dataset.pipPos = gostreamState.pip_position || "bottom_right";
    grid.dataset.pipSize = gostreamState.pip_size || "small";
    grid.querySelectorAll(".scene-btn").forEach((btn) => {
        const onAir = online
            && Number(btn.dataset.camera) === Number(gostreamState.pgm)
            && (btn.dataset.pip === "1") === !!gostreamState.pip_enabled;
        btn.disabled = !online;
        btn.classList.toggle("on-air", onAir);
        btn.setAttribute("aria-pressed", onAir ? "true" : "false");
    });
}

function renderGsStream(online) {
    const btn = document.getElementById("gsStreamBtn");
    const sub = document.getElementById("gsStreamBtnSub");
    const isLive = !!gostreamState.streaming;
    if (btn) {
        btn.disabled = !online;
        btn.classList.toggle("live", isLive);
    }
    if (sub) sub.textContent = isLive ? "Stop 停止直播" : "開始直播";

    if (isLive) {
        gsStreamSeconds = gostreamState.stream_duration_sec || gsStreamSeconds;
        if (!gsStreamTimerInterval) {
            gsStreamTimerInterval = setInterval(() => {
                gsStreamSeconds++;
                renderGsStreamTime();
            }, 1000);
        }
    } else {
        gsStreamSeconds = 0;
        clearInterval(gsStreamTimerInterval);
        gsStreamTimerInterval = null;
    }
    renderGsStreamTime();
}

function renderGsStreamTime() {
    const main = document.getElementById("gsStreamBtnMain");
    if (!main) return;
    main.textContent = gostreamState.streaming ? `● LIVE ${formatGsTime(gsStreamSeconds)}` : "Start live stream";
}

function renderGsPipSettings(online) {
    const mark = (selector, key, value) => {
        document.querySelectorAll(selector).forEach((btn) => {
            const selected = btn.dataset[key] === value;
            btn.disabled = !online;
            btn.classList.toggle("active", selected);
            btn.setAttribute("aria-pressed", selected ? "true" : "false");
        });
    };
    mark("#gsCornerPicker .corner-btn", "pos", gostreamState.pip_position);
    mark(".gs-settings .size-btn", "size", gostreamState.pip_size);
}

function formatGsTime(totalSeconds) {
    const hrs = Math.floor(totalSeconds / 3600);
    const mins = Math.floor((totalSeconds % 3600) / 60);
    const secs = totalSeconds % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(hrs)}:${pad(mins)}:${pad(secs)}`;
}

// User Actions for GoStream
// camera: 1 = speaker, 2 = slides. pip: show the other one small in a corner.
function gsSetScene(camera, pip) {
    sendCommand("gostream_set_scene", { camera, pip });
}

function openGsStreamModal() {
    // Decided when the dialog opens, so that a change made on another console
    // meanwhile can't turn "start" into "stop".
    const stopping = !!gostreamState.streaming;
    askConfirm({
        title: stopping ? "Stop the live stream? 停止直播？" : "Start the live stream? 開始直播？",
        message: stopping
            ? "People watching online will be disconnected.\n線上觀眾將無法繼續觀看。"
            : "People online will be able to watch.\n線上觀眾將可以看到畫面。",
        ok: stopping ? "Stop 停止" : "Start 開始",
        danger: stopping,
        onOk: () => sendCommand(stopping ? "gostream_stop_stream" : "gostream_start_stream"),
    });
}

function gsSetPipPos(pos) {
    sendCommand("gostream_set_pip_pos", { pos });
}

function gsSetPipSize(size) {
    sendCommand("gostream_set_pip_size", { size });
}

let activeSettingsTarget = "xr12";

// target: "xr12" or "gostream". Shows the address the server is using for it.
function openSettingsModal(target) {
    activeSettingsTarget = target;
    const ipInput = document.getElementById("ipInput");
    const portInput = document.getElementById("portInput");

    const device = target === "gostream" ? gostreamState : state;
    if (ipInput) ipInput.value = device.ip || "";
    if (portInput) portInput.value = device.port || "";

    const modal = document.getElementById("settingsModal");
    if (modal) modal.style.display = "flex";
}

function closeSettingsModal() {
    const modal = document.getElementById("settingsModal");
    if (modal) modal.style.display = "none";
}

function applySettings() {
    const ipInput = document.getElementById("ipInput");
    const portInput = document.getElementById("portInput");

    // A field left empty keeps the current setting.
    const device = activeSettingsTarget === "gostream" ? gostreamState : state;
    const ip = (ipInput ? ipInput.value.trim() : "") || device.ip;
    const port = (portInput ? parseInt(portInput.value, 10) : 0) || device.port;
    if (!ip || !port) {
        showToast("Enter an IP address and port 請輸入位址和連接埠");
        return;
    }

    closeSettingsModal();
    showToast(`Connecting 連線中 ${ip}:${port}…`);

    if (activeSettingsTarget === "gostream") {
        sendWs({
            action: "gostream_settings",
            ip: ip,
            port: port,
            mock_mode: false
        });
    } else {
        sendWs({
            action: "reconnect",
            ip: ip,
            port: port,
            mock_mode: false
        });
    }
    setTimeout(() => location.reload(), 600);
}

// --- Initialization ---

window.addEventListener("DOMContentLoaded", () => {
    setupFaderInteractions();
    setupGainKnobs();
    setupHymnInteractions();
    setupLyricsMap();
    showHymnPreview(PREVIEW_HINT);
    updateHymnDisplay("901");
    initWebSocket();

    window.addEventListener("resize", refreshAllFaderPositions);

    // Keep WebSocket alive
    setInterval(() => {
        sendWs({ action: "ping" });
    }, 15000);
});
