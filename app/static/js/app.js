/**
 * Behringer XR12 Mixing Console Front-End Controller
 * Optimized for Mobile: Main Volume on Top, Channels Stacked Horizontally / in Rows.
 */

// Global State
const state = {
    connected: false,
    mockMode: false,
    ip: "192.168.1.44",
    port: 10024,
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
let activeDragChannel = null; // null for main, or 1..6
let lastSendTime = 0;
const THROTTLE_MS = 30; // ~33 fps fader updates over network
let currentLayout = "rows"; // "rows" (default) or "cols"

// --- WebSocket Connection ---

function initWebSocket() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        console.log("WebSocket connected to XR12 controller service.");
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
        updateStatusBadge(false, false);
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

        updateStatusBadge(state.connected, state.mockMode, state.deviceName, state.ip);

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
            if (!(isDraggingFader && activeDragChannel === ch.id)) {
                renderChannel(ch);
            } else {
                updateGainKnob(ch.id, ch.gain);
                updatePhantomState(ch.id, !!ch.phantom);
                updateMuteState(ch.id, ch.mute);
                updateChannelName(ch.id, ch.name);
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
        updateStatusBadge(st.connected, st.mock_mode, st.device_name, st.ip);
    } else if (msg.type === "hymn_error") {
        showToast(`诗歌 ${msg.data.num} 未发送 / not sent: ${msg.data.message}`);
    } else if (msg.type === "hymn_update" || msg.type === "hymn_state") {
        const data = msg.data;
        if (data) {
            updateHymnDisplay(data.num);
            if (data.history) {
                renderHymnHistory(data.history);
            }
        }
    } else if (msg.type === "ppt_status") {
        const data = msg.data;
        if (data) {
            const statusEl = document.getElementById("pptStatusBadge");
            if (statusEl) {
                statusEl.textContent = data.code === 200 ? "READY" : "STATUS";
            }
            showToast(data.message || "PPT Action executed");
        }
    } else if (msg.type === "gostream_state") {
        if (msg.data) {
            updateGoStreamUI(msg.data);
        }
    } else if (msg.type === "gostream_event") {
        if (msg.data) {
            if (msg.event === "stream_started") showToast("GoStream: Live Stream STARTED");
            else if (msg.event === "stream_stopped") showToast("GoStream: Live Stream STOPPED");
            else if (msg.event === "cut") showToast(`GoStream CUT: PGM is now ${msg.data.pgm || ''}`);
            else if (msg.event === "error") showToast(msg.data.message || "GoStream offline — command not sent");
        }
    }
}

// --- DOM Rendering & Updates ---

function updateStatusBadge(connected, mockMode, deviceName, ip) {
    const dot = document.getElementById("statusDot");
    const label = document.getElementById("statusLabel");

    mockMode = false;

    dot.className = "status-dot";
    if (connected && !mockMode) {
        dot.classList.add("connected");
        label.textContent = "ONLINE";
    } else if (connected && mockMode) {
        dot.classList.add("mock");
        label.textContent = "VIRTUAL";
    } else {
        dot.classList.add("disconnected");
        label.textContent = "OFFLINE";
    }
}

function renderChannel(ch) {
    updateFaderPosition(ch.id, ch.fader);
    updateGainKnob(ch.id, ch.gain !== undefined ? ch.gain : 0.5);
    updatePhantomState(ch.id, !!ch.phantom);
    updateMuteState(ch.id, ch.mute);
    updateChannelName(ch.id, ch.name);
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

    if (currentLayout === "cols") {
        // Vertical track
        const trackHeight = container.clientHeight || 200;
        const topPx = (1 - pct) * trackHeight;
        cap.style.top = `${topPx}px`;
        cap.style.left = "50%";
        fill.style.height = `${pct * 100}%`;
        fill.style.width = "100%";
        fill.style.top = "auto";
        fill.style.bottom = "0";
    } else {
        // Horizontal track (rows mode)
        const trackWidth = container.clientWidth || 200;
        const leftPx = pct * trackWidth;
        cap.style.left = `${leftPx}px`;
        cap.style.top = "50%";
        fill.style.width = `${pct * 100}%`;
        fill.style.height = "100%";
        fill.style.top = "0";
        fill.style.bottom = "auto";
    }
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
}

function updateMuteState(chId, isMuted) {
    const btn = document.getElementById(`mute-btn-${chId}`);
    if (!btn) return;

    if (isMuted) {
        btn.classList.add("active");
        btn.textContent = "MUTED";
    } else {
        btn.classList.remove("active");
        btn.textContent = "MUTE";
    }
}

function updateMainMuteState(isMuted) {
    const btn = document.getElementById("mute-btn-main");
    if (!btn) return;

    if (isMuted) {
        btn.classList.add("active");
        btn.textContent = "MUTED";
    } else {
        btn.classList.remove("active");
        btn.textContent = "MUTE";
    }
}

function updateChannelName(chId, name) {
    const label = document.getElementById(`name-label-${chId}`);
    if (label) {
        label.textContent = name;
    }
}

// --- Layout Mode Toggle (Cols vs Rows) ---

function toggleLayoutMode() {
    const surface = document.getElementById("mixerSurface");
    const toggleText = document.getElementById("layoutToggleText");

    if (currentLayout === "cols") {
        currentLayout = "rows";
        surface.classList.remove("cols-layout");
        surface.classList.add("rows-layout");
        toggleText.textContent = "COLS";
    } else {
        currentLayout = "cols";
        surface.classList.remove("rows-layout");
        surface.classList.add("cols-layout");
        toggleText.textContent = "ROWS";
    }

    localStorage.setItem("xr12_layout_mode", currentLayout);
    refreshAllFaderPositions();
}

// --- User Interaction: Touch / Mouse Fader Dragging ---

function setupFaderInteractions() {
    for (let ch = 1; ch <= NUM_CHANNELS; ch++) {
        setupSingleFader(ch);
    }
    setupMainFader();
}

function setupSingleFader(chId) {
    const container = document.getElementById(`fader-container-${chId}`);
    const cap = document.getElementById(`fader-cap-${chId}`);
    if (!container || !cap) return;

    let dragValue = null; // last value the user dragged to

    const handlePointerMove = (e) => {
        if (!isDraggingFader || activeDragChannel !== chId) return;

        const rect = container.getBoundingClientRect();
        let normalized = 0.0;

        if (currentLayout === "cols") {
            const offsetY = e.clientY - rect.top;
            normalized = Math.max(0.0, Math.min(1.0, 1.0 - offsetY / rect.height));
        } else {
            const offsetX = e.clientX - rect.left;
            normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));
        }

        updateFaderPosition(chId, normalized);
        dragValue = normalized;

        const now = Date.now();
        if (now - lastSendTime > THROTTLE_MS) {
            lastSendTime = now;
            sendWs({
                action: "set_channel_fader",
                channel: chId,
                value: normalized
            });
        }
    };

    const handlePointerUp = (e) => {
        if (isDraggingFader && activeDragChannel === chId) {
            isDraggingFader = false;
            activeDragChannel = null;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }

            const rect = container.getBoundingClientRect();
            let normalized = 0.0;
            if (currentLayout === "cols") {
                const offsetY = e.clientY - rect.top;
                normalized = Math.max(0.0, Math.min(1.0, 1.0 - offsetY / rect.height));
            } else {
                const offsetX = e.clientX - rect.left;
                normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));
            }

            sendWs({
                action: "set_channel_fader",
                channel: chId,
                value: normalized
            });
        }
    };

    container.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        isDraggingFader = true;
        activeDragChannel = chId;
        try { container.setPointerCapture(e.pointerId); } catch (_) { }

        const rect = container.getBoundingClientRect();
        let normalized = 0.0;
        if (currentLayout === "cols") {
            const offsetY = e.clientY - rect.top;
            normalized = Math.max(0.0, Math.min(1.0, 1.0 - offsetY / rect.height));
        } else {
            const offsetX = e.clientX - rect.left;
            normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));
        }

        updateFaderPosition(chId, normalized);
        dragValue = normalized;

        sendWs({
            action: "set_channel_fader",
            channel: chId,
            value: normalized
        });
    });

    // A cancelled pointer (OS gesture, notification) has no real drop point and
    // may report 0,0: end the drag and keep the last dragged-to value.
    const handlePointerCancel = (e) => {
        if (isDraggingFader && activeDragChannel === chId) {
            isDraggingFader = false;
            activeDragChannel = null;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }
            if (dragValue !== null) {
                sendWs({ action: "set_channel_fader", channel: chId, value: dragValue });
            }
        }
    };

    container.addEventListener("pointermove", handlePointerMove);
    container.addEventListener("pointerup", handlePointerUp);
    container.addEventListener("pointercancel", handlePointerCancel);

    // Mouse wheel micro adjustments
    container.addEventListener("wheel", (e) => {
        e.preventDefault();
        const currentFader = state.channels[chId] ? state.channels[chId].fader : 0.0;
        const delta = e.deltaY < 0 ? 0.02 : -0.02;
        const newFader = Math.max(0.0, Math.min(1.0, currentFader + delta));

        updateFaderPosition(chId, newFader);

        sendWs({
            action: "set_channel_fader",
            channel: chId,
            value: newFader
        });
    }, { passive: false });
}

function setupMainFader() {
    const container = document.getElementById("fader-container-main");
    const cap = document.getElementById("fader-cap-main");
    if (!container || !cap) return;

    let dragValue = null; // last value the user dragged to

    const handlePointerMove = (e) => {
        if (!isDraggingFader || activeDragChannel !== null) return;

        const rect = container.getBoundingClientRect();
        const offsetX = e.clientX - rect.left;
        const normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));

        updateMainFaderPosition(normalized);
        dragValue = normalized;

        const now = Date.now();
        if (now - lastSendTime > THROTTLE_MS) {
            lastSendTime = now;
            sendWs({
                action: "set_main_fader",
                value: normalized
            });
        }
    };

    const handlePointerUp = (e) => {
        if (isDraggingFader && activeDragChannel === null) {
            isDraggingFader = false;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }

            const rect = container.getBoundingClientRect();
            const offsetX = e.clientX - rect.left;
            const normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));
            sendWs({
                action: "set_main_fader",
                value: normalized
            });
        }
    };

    container.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        isDraggingFader = true;
        activeDragChannel = null;
        try { container.setPointerCapture(e.pointerId); } catch (_) { }

        const rect = container.getBoundingClientRect();
        const offsetX = e.clientX - rect.left;
        const normalized = Math.max(0.0, Math.min(1.0, offsetX / rect.width));

        updateMainFaderPosition(normalized);
        dragValue = normalized;

        sendWs({
            action: "set_main_fader",
            value: normalized
        });
    });

    // See setupSingleFader: never derive a level from a cancel's coordinates.
    const handlePointerCancel = (e) => {
        if (isDraggingFader && activeDragChannel === null) {
            isDraggingFader = false;
            try { container.releasePointerCapture(e.pointerId); } catch (_) { }
            if (dragValue !== null) {
                sendWs({ action: "set_main_fader", value: dragValue });
            }
        }
    };

    container.addEventListener("pointermove", handlePointerMove);
    container.addEventListener("pointerup", handlePointerUp);
    container.addEventListener("pointercancel", handlePointerCancel);

    container.addEventListener("wheel", (e) => {
        e.preventDefault();
        const currentFader = state.main ? state.main.fader : 0.75;
        const delta = e.deltaY < 0 ? 0.02 : -0.02;
        const newFader = Math.max(0.0, Math.min(1.0, currentFader + delta));

        updateMainFaderPosition(newFader);

        sendWs({
            action: "set_main_fader",
            value: newFader
        });
    }, { passive: false });
}

// --- Channel Control Actions ---

function togglePhantom(chId) {
    const current = state.channels[chId] ? !!state.channels[chId].phantom : false;
    const newPhantom = !current;
    if (state.channels[chId]) state.channels[chId].phantom = newPhantom;
    updatePhantomState(chId, newPhantom);

    if (ws && ws.readyState === WebSocket.OPEN) {
        sendWs({
            action: "set_channel_phantom",
            channel: chId,
            phantom: newPhantom
        });
    } else {
        fetch(`/api/channel/${chId}/phantom?phantom=${newPhantom}`, { method: "POST" }).catch(() => {});
    }
}

function toggleMute(chId) {
    const current = state.channels[chId] ? state.channels[chId].mute : false;
    const newMute = !current;
    if (state.channels[chId]) state.channels[chId].mute = newMute;
    updateMuteState(chId, newMute);

    sendWs({
        action: "set_channel_mute",
        channel: chId,
        mute: newMute
    });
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

function promptRename(chId) {
    const currentName = state.channels[chId] ? state.channels[chId].name : `Mic ${chId}`;
    const newName = prompt(`Rename Channel ${chId}:`, currentName);
    if (newName !== null && newName.trim() !== "") {
        handleNameChange(chId, newName.trim());
    }
}

function handleNameChange(chId, newName) {
    const clean = newName.trim().substring(0, 16);
    if (state.channels[chId]) state.channels[chId].name = clean;
    updateChannelName(chId, clean);

    sendWs({
        action: "set_channel_name",
        channel: chId,
        name: clean
    });
    showToast(`Channel ${chId} renamed to "${clean}"`);
}

async function triggerSync() {
    try {
        const resp = await fetch("/api/sync", { method: "POST" });
        if (resp.ok) {
            showToast("Syncing with XR12...");
        }
    } catch (e) {
        showToast("Sync error: Network unavailable");
    }
}

function showToast(message) {
    const toast = document.getElementById("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    setTimeout(() => {
        toast.classList.remove("show");
    }, 2400);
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
    for (let ch = 1; ch <= NUM_CHANNELS; ch++) {
        if (state.channels[ch]) {
            updateFaderPosition(ch, state.channels[ch].fader);
        }
    }
    if (state.main) {
        updateMainFaderPosition(state.main.fader);
    }
}

// --- Tab Navigation ---

let currentActiveTab = "mixer";

function switchMainTab(tab) {
    currentActiveTab = tab;
    const btnMixer = document.getElementById("navTabMixer");
    const btnMedia = document.getElementById("navTabMedia");
    const btnSwitcher = document.getElementById("navTabSwitcher");
    const viewMixer = document.getElementById("tabViewMixer");
    const viewMedia = document.getElementById("tabViewMedia");
    const viewSwitcher = document.getElementById("tabViewSwitcher");
    const layoutToggleBtn = document.getElementById("layoutToggleBtn");

    if (btnMixer) btnMixer.classList.toggle("active", tab === "mixer");
    if (btnMedia) btnMedia.classList.toggle("active", tab === "media");
    if (btnSwitcher) btnSwitcher.classList.toggle("active", tab === "switcher");

    if (viewMixer) viewMixer.style.display = (tab === "mixer") ? "flex" : "none";
    if (viewMedia) viewMedia.style.display = (tab === "media") ? "flex" : "none";
    if (viewSwitcher) viewSwitcher.style.display = (tab === "switcher") ? "flex" : "none";

    if (layoutToggleBtn) layoutToggleBtn.style.display = "none";

    if (tab === "mixer") {
        setTimeout(refreshAllFaderPositions, 50);
    }
}

// --- PPT Actions ---

function sendPptAction(cmd) {
    showToast("正在执行: " + cmd + "...");
    sendWs({
        action: "ppt_action",
        command: cmd
    });
}

function confirmKillTasks() {
    const modal = document.getElementById("confirmKillModal");
    if (modal) {
        modal.classList.add("open");
    } else if (confirm("确定要强制关闭 PowerPoint 和 Chrome 诗歌投影进程吗？")) {
        sendPptAction("kill_tasks");
    }
}

function closeKillModal() {
    const modal = document.getElementById("confirmKillModal");
    if (modal) modal.classList.remove("open");
}

function doKillTasks() {
    closeKillModal();
    sendPptAction("kill_tasks");
}

// --- Hymn Remote Controls ---

function updateHymnDisplay(num) {
    const liveBadge = document.getElementById("liveHymnBadge");
    const label = document.getElementById("currentHymnLabel");
    const displayNum = num || "901";
    const text = `HYMN: ${displayNum}`;
    const labelText = `当前: ${displayNum}`;
    if (liveBadge) liveBadge.textContent = text;
    if (label) label.textContent = labelText;
}

function renderHymnHistory(historyList) {
    const container = document.getElementById("hymnHistoryList");
    if (!container || !Array.isArray(historyList)) return;
    container.innerHTML = "";
    historyList.slice(0, 6).forEach((item) => {
        if (!item.num) return;
        const tag = document.createElement("span");
        tag.className = "history-tag-item";
        tag.textContent = item.num;
        tag.title = `${item.num} (${item.time || ''})`;
        tag.onclick = () => {
            sendPresetHymn(item.num);
        };
        container.appendChild(tag);
    });
}

function sendHymnFromInput() {
    const input = document.getElementById("hymnInput");
    if (!input) return;
    const num = input.value.trim().toUpperCase();
    if (!num) return;

    sendWs({
        action: "set_hymn",
        num: num
    });
    input.value = "";
    updateHymnSendButton();
}

function sendPresetHymn(num) {
    sendWs({
        action: "set_hymn",
        num: num
    });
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
}

function setupHymnInteractions() {
    const input = document.getElementById("hymnInput");
    const keypad = document.getElementById("hymnKeypadGrid");

    if (keypad && input) {
        keypad.querySelectorAll(".key-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const val = btn.textContent.trim();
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

// --- Osee GoStream Deck Switcher Controls ---

let gostreamState = {
    connected: false,
    ip: "192.168.1.72",
    port: 19010,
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

function updateGoStreamUI(data) {
    if (!data) return;
    Object.assign(gostreamState, data);

    // Connection badge
    const dot = document.getElementById("gsConnDot");
    const label = document.getElementById("gsConnLabel");
    if (dot && label) {
        dot.className = "status-dot";
        if (gostreamState.mock_mode) {
            dot.classList.add("mock");
            label.textContent = "VIRTUAL";
        } else if (gostreamState.connected) {
            dot.classList.add("connected");
            label.textContent = `ONLINE (${gostreamState.ip})`;
        } else {
            dot.classList.add("disconnected");
            label.textContent = `OFFLINE (${gostreamState.ip})`;
        }
    }

    // PGM / PVW buttons
    updateGsBusButtons("gsPgmBank", gostreamState.pgm, gostreamState.pvw);
    updateGsBusButtons("gsPvwBank", gostreamState.pvw);

    // FTB
    const btnFtb = document.getElementById("gsBtnFtb");
    const ftbLabel = document.getElementById("gsFtbLabel");
    if (btnFtb) btnFtb.classList.toggle("active", !!gostreamState.ftb_active);
    if (ftbLabel) ftbLabel.textContent = gostreamState.ftb_active ? "BLACK" : "OFF";

    // Streaming UI
    updateGsStreamingUI(gostreamState.streaming, gostreamState.stream_duration_sec);

    // PiP UI
    updateGsPipUI(
        gostreamState.pip_enabled,
        gostreamState.pip_source,
        gostreamState.pip_position,
        gostreamState.pip_size,
        gostreamState.pgm
    );
}

function updateGsBusButtons(bankId, activeSource, pvwSource = null) {
    const bank = document.getElementById(bankId);
    if (!bank) return;
    const btns = bank.querySelectorAll(".bus-btn");
    btns.forEach((btn) => {
        const src = parseInt(btn.getAttribute("data-src"), 10);
        const isPgm = src === activeSource;
        const isPvw = pvwSource !== null && src === pvwSource;
        btn.classList.toggle("active", isPgm);
        btn.classList.toggle("is-pvw", !isPgm && isPvw);

        const modeTag = btn.querySelector(".btn-mode-tag");
        if (modeTag) {
            modeTag.textContent = isPgm ? "PGM" : (isPvw ? "PVW" : "");
        }
    });
}

function updateGsStreamingUI(isStreaming, durationSec) {
    const beacon = document.getElementById("gsStreamBeacon");
    const beaconStatus = document.getElementById("gsBeaconStatus");
    const beaconTimer = document.getElementById("gsBeaconTimer");

    if (isStreaming) {
        if (beacon) beacon.className = "stream-beacon live";
        if (beaconStatus) beaconStatus.textContent = "STREAM: LIVE";

        gsStreamSeconds = durationSec || gsStreamSeconds;
        if (beaconTimer) beaconTimer.textContent = formatGsTime(gsStreamSeconds);

        if (!gsStreamTimerInterval) {
            gsStreamTimerInterval = setInterval(() => {
                gsStreamSeconds++;
                if (beaconTimer) beaconTimer.textContent = formatGsTime(gsStreamSeconds);
            }, 1000);
        }
    } else {
        if (beacon) beacon.className = "stream-beacon offline";
        if (beaconStatus) beaconStatus.textContent = "STREAM: OFFLINE";
        if (beaconTimer) beaconTimer.textContent = "00:00:00";

        gsStreamSeconds = 0;
        if (gsStreamTimerInterval) {
            clearInterval(gsStreamTimerInterval);
            gsStreamTimerInterval = null;
        }
    }
}

function updateGsPipUI(enabled, source, position, size, pgmSource) {
    const btnPipPower = document.getElementById("gsBtnPipPower");
    const pipPowerText = document.getElementById("gsPipPowerText");
    if (btnPipPower) btnPipPower.classList.toggle("active", !!enabled);
    if (pipPowerText) pipPowerText.textContent = enabled ? "PIP ACTIVE" : "PIP OFF";

    // Position buttons
    const posButtons = document.querySelectorAll(".pip-position-layout .pip-corner-btn");
    posButtons.forEach((btn) => {
        btn.classList.toggle("active", btn.getAttribute("data-pos") === position);
    });

    // Size buttons (single-select radio options)
    const sizeButtons = document.querySelectorAll(".size-btn-group .size-btn");
    const activeSize = size || "small";
    sizeButtons.forEach((btn) => {
        const isSelected = btn.getAttribute("data-size") === activeSize;
        btn.classList.toggle("active", isSelected);
        btn.setAttribute("aria-checked", isSelected ? "true" : "false");
    });

    // Mini Monitor Screen Preview
    const monitorScreen = document.getElementById("gsPipScreen");
    const pipWindow = document.getElementById("gsPipWindow");
    const monitorBgTag = document.getElementById("gsMonitorBgTag");
    const pipWindowTag = document.getElementById("gsPipWindowTag");

    const effectivePipSource = (pgmSource === 1 || pgmSource === 2)
        ? (pgmSource === 1 ? 2 : 1)
        : (source || 2);

    const formatSourceTag = (src) => (src === 5 ? "AUX" : `CAM ${src}`);

    if (monitorScreen) monitorScreen.classList.toggle("pip-off", !enabled);
    if (monitorBgTag) monitorBgTag.textContent = formatSourceTag(pgmSource || 1);
    if (pipWindowTag) pipWindowTag.textContent = formatSourceTag(effectivePipSource);

    if (pipWindow) {
        pipWindow.className = "pip-window";
        pipWindow.classList.add(`pos-${position || "bottom_right"}`);
        pipWindow.classList.add(`size-${size || "small"}`);
    }
}

function formatGsTime(totalSeconds) {
    const hrs = Math.floor(totalSeconds / 3600);
    const mins = Math.floor((totalSeconds % 3600) / 60);
    const secs = totalSeconds % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(hrs)}:${pad(mins)}:${pad(secs)}`;
}

// User Actions for GoStream
function sendGsAction(wsAction, wsPayload, restUrl) {
    if (ws && ws.readyState === WebSocket.OPEN) {
        sendWs({ action: wsAction, ...wsPayload });
    } else if (restUrl) {
        fetch(restUrl, { method: "POST" })
            .then((res) => res.json())
            .then((resData) => {
                if (resData && resData.status === "error") {
                    showToast("GoStream is offline — command not sent");
                }
            })
            .catch(() => showToast("Server connection error"));
    }
}

function gsToggleCam(source) {
    const src = parseInt(source, 10);
    const other = src === 1 ? 2 : 1;
    const pgm = Number(gostreamState.pgm);
    const pvw = Number(gostreamState.pvw);

    // When CAM 1 & CAM 2 are in PGM/PVW pair, direct CUT swaps them
    if ((pgm === 1 && pvw === 2) || (pgm === 2 && pvw === 1)) {
        gsCut();
        return;
    }

    // Fallback if hardware is not currently cued to the CAM 1 / CAM 2 pair
    if (pgm === src) {
        if (pvw !== other) {
            gsSetPVW(other);
            setTimeout(() => gsCut(), 60);
        } else {
            gsCut();
        }
    } else {
        const needsPvw = pvw !== src;
        if (needsPvw) {
            gsSetPVW(src);
        }
        setTimeout(() => {
            gsCut();
            if (pgm !== other) {
                setTimeout(() => gsSetPVW(other), 60);
            }
        }, needsPvw ? 60 : 0);
    }
}

function gsSetPGM(source) {
    const src = parseInt(source, 10);
    sendGsAction("gostream_set_pgm", { source: src }, `/api/gostream/pgm/${src}`);
}

function gsSetPVW(source) {
    const src = parseInt(source, 10);
    sendGsAction("gostream_set_pvw", { source: src }, `/api/gostream/pvw/${src}`);
}

function gsCut() {
    sendGsAction("gostream_cut", {}, "/api/gostream/cut");
}

function gsAuto() {
    const btnAuto = document.getElementById("gsBtnAuto");
    if (btnAuto) {
        btnAuto.classList.add("trans-anim");
        setTimeout(() => btnAuto.classList.remove("trans-anim"), 400);
    }
    sendWs({ action: "gostream_auto" });
}

function gsFtb() {
    sendWs({ action: "gostream_ftb" });
}

function openGsStreamModal() {
    const isLive = gostreamState.streaming;

    // If starting stream and no confirmation needed, go direct
    if (!isLive) {
        confirmGsStreamActionDirect();
        return;
    }

    // Always show confirmation modal when stopping a live stream
    const modal = document.getElementById("gsStreamModal");
    const title = document.getElementById("gsStreamModalTitle");
    const msg = document.getElementById("gsStreamModalMessage");
    const confirmBtn = document.getElementById("gsBtnConfirmStreamAction");

    if (isLive) {
        if (title) title.textContent = "Stop Live Stream?";
        if (msg) msg.textContent = "Are you sure you want to stop the live stream broadcast? Viewers will be disconnected.";
        if (confirmBtn) {
            confirmBtn.className = "btn btn-danger";
            confirmBtn.textContent = "Stop Stream";
        }
    } else {
        if (title) title.textContent = "Start Live Stream?";
        if (msg) msg.textContent = "Are you ready to go LIVE on Osee GoStream Deck broadcast outputs?";
        if (confirmBtn) {
            confirmBtn.className = "btn btn-success";
            confirmBtn.textContent = "Start Stream";
        }
    }

    if (modal) modal.style.display = "flex";
}

function closeGsStreamModal() {
    const modal = document.getElementById("gsStreamModal");
    if (modal) modal.style.display = "none";
}

function confirmGsStreamAction() {
    closeGsStreamModal();
    confirmGsStreamActionDirect();
}

function confirmGsStreamActionDirect() {
    sendWs({ action: "gostream_toggle_stream" });
}

function gsTogglePip() {
    sendGsAction("gostream_toggle_pip", {}, "/api/gostream/pip/toggle");
}

function gsSetPipSource(source) {
    sendWs({ action: "gostream_set_pip_source", source: parseInt(source, 10) });
}

function gsSetPipPos(pos) {
    sendWs({ action: "gostream_set_pip_pos", pos: pos });
}

function gsSetPipSize(size) {
    updateGsPipUI(
        gostreamState.pip_enabled,
        gostreamState.pip_source,
        gostreamState.pip_position,
        size,
        gostreamState.pgm
    );
    sendGsAction("gostream_set_pip_size", { size: size }, `/api/gostream/pip/size/${size}`);
}

let activeSettingsTarget = "xr12";

function openSettingsModal(ip = "192.168.1.44", port = 10024) {
    activeSettingsTarget = (currentActiveTab === "switcher" || port === 19010) ? "gostream" : "xr12";
    const ipInput = document.getElementById("ipInput");
    const portInput = document.getElementById("portInput");

    const liveIp = activeSettingsTarget === "gostream" ? gostreamState.ip : state.ip;
    const livePort = activeSettingsTarget === "gostream" ? gostreamState.port : state.port;
    if (ipInput) ipInput.value = liveIp || ip;
    if (portInput) portInput.value = livePort || port;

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

    const defaultIp = activeSettingsTarget === "gostream" ? "192.168.1.72" : "192.168.1.44";
    const defaultPort = activeSettingsTarget === "gostream" ? 19010 : 10024;
    const ip = (ipInput ? ipInput.value.trim() : "") || defaultIp;
    const port = (portInput ? parseInt(portInput.value, 10) : 0) || defaultPort;

    closeSettingsModal();
    showToast(`Connecting to ${ip}:${port}...`);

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
    // Default to rows layout
    const savedLayout = localStorage.getItem("xr12_layout_mode");
    if (savedLayout === "rows") {
        currentLayout = "rows";
    } else {
        currentLayout = "rows";
        localStorage.setItem("xr12_layout_mode", "rows");
    }
    const surface = document.getElementById("mixerSurface");
    const toggleText = document.getElementById("layoutToggleText");
    if (surface) {
        surface.className = `mixer-surface ${currentLayout}-layout`;
    }
    if (toggleText) {
        toggleText.textContent = currentLayout === "cols" ? "ROWS" : "COLS";
    }

    setupFaderInteractions();
    setupGainKnobs();
    setupHymnInteractions();
    updateHymnDisplay("901");
    initWebSocket();

    window.addEventListener("resize", refreshAllFaderPositions);

    // Keep WebSocket alive
    setInterval(() => {
        sendWs({ action: "ping" });
    }, 15000);
});
