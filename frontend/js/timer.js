/**
 * js/timer.js – Live-Timer, Start/Stop, Haupt-Anzeige
 */

const startAudio = new Audio('race-start-beeps-125125.mp3');
startAudio.preload = 'auto';
// Beginn des „Go“-Tons in der Datei (hoher 990-Hz-Ton nach drei 550-Hz-Pieptönen), gemessen
// mit ffmpeg: 3,024 s. Bei einer anderen Audiodatei neu messen!
const START_AUDIO_GO_SEC = 3.024;

// Serverzeit, zu der der Go-Ton erklingt – aus der aktuellen Wiedergabeposition berechnet.
// So zählen Verzögerungen beim Abspielen oder ein verspäteter Timer nicht mit.
function goTimeFromAudio() {
    return serverNow() + (START_AUDIO_GO_SEC - startAudio.currentTime) * 1000;
}

/* ── Live-Timer ──────────────────────────────────────────────── */
// Läuft per requestAnimationFrame (pausiert automatisch in versteckten Tabs) und nur,
// solange jemand läuft. Die Zeilen-Timer werden nach jedem renderTable() einmal gesucht,
// nicht bei jedem Tick. Aktualisiert wird höchstens alle 50 ms.
let _liveRowTimers = [];
let _liveTimerFrame = null;
let _liveTimerLast = 0;

function refreshLiveTimers() {
    _liveRowTimers = [...document.querySelectorAll('.row-live-timer')];
    const p = participants[activeIndex];
    const mainRunning = activeIndex !== -1 && p && p.start_time && !p.end_time;
    if ((_liveRowTimers.length > 0 || mainRunning) && _liveTimerFrame === null) {
        _liveTimerFrame = requestAnimationFrame(liveTimerTick);
    }
}

function liveTimerTick(now) {
    const p = participants[activeIndex];
    const mainRunning = activeIndex !== -1 && p && p.start_time && !p.end_time;
    if (!mainRunning && _liveRowTimers.length === 0) { _liveTimerFrame = null; return; }

    if (now - _liveTimerLast >= 50) {
        _liveTimerLast = now;
        if (mainRunning) updateLiveTimerDisplay(p.start_time, document.getElementById('mainTimer'));
        _liveRowTimers.forEach(span => updateLiveTimerDisplay(span.dataset.start, span));
    }
    _liveTimerFrame = requestAnimationFrame(liveTimerTick);
}

function updateLiveTimerDisplay(startTimeIso, element) {
    if (!element || !startTimeIso) return;
    const start = new Date(startTimeIso).getTime();
    const diff  = Math.round(serverNow() - start);
    if (diff < 0) return;

    const hours = Math.floor(diff / 3600000);
    const mins  = Math.floor((diff % 3600000) / 60000);
    const secs  = Math.floor((diff % 60000) / 1000);
    const ms    = String(diff % 1000).padStart(3, '0');

    const mainTimer = document.getElementById('mainTimer');
    if (element === mainTimer) {
        element.textContent = `${String(hours).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${ms}`;
    } else {
        element.textContent = `${(diff / 1000).toFixed(3)}s`;
    }
}

/* ── Teilnehmer auswählen ────────────────────────────────────── */
function selectParticipant(index) {
    activeIndex = index;
    updateActiveDisplay();
    renderTable();
}

function updateActiveDisplay() {
    const activeSection     = document.getElementById('activeSection');
    const activeName        = document.getElementById('activeName');
    const activeStartNumber = document.getElementById('activeStartNumber');
    const mainTimer         = document.getElementById('mainTimer');
    const mainActionBtn     = document.getElementById('mainActionBtn');
    const viewActivePdfBtn  = document.getElementById('viewActivePdfBtn');

    if (activeIndex === -1 || !participants[activeIndex]) {
        if (activeSection) activeSection.style.display = 'none';
        return;
    }

    const p = participants[activeIndex];
    if (activeSection) activeSection.style.display = 'block';

    const tagsHtml = renderTagBadges(p.tags, 'center-tags mobile-hideable-tags');
    if (activeName)     activeName.innerHTML        = `${escapeHtml(p.name)}${tagsHtml}`;
    if (activeStartNumber) activeStartNumber.textContent = `#${p.start_number}`;

    if (viewActivePdfBtn) {
        viewActivePdfBtn.onclick = (e) => { e.stopPropagation(); downloadSignedPdf(activeIndex); };
    }

    if (p.start_time && !p.end_time) {
        const canStop = hasPermission('can_stop');
        if (mainActionBtn) {
            mainActionBtn.textContent = canStop ? 'STOP DRÜCKEN' : 'STOPPEN (KEINE BERECHTIGUNG)';
            mainActionBtn.style.background = canStop ? 'var(--accent-red)' : 'grey';
            mainActionBtn.disabled = !canStop;
        }
    } else {
        const canStart = hasPermission('can_start');
        if (mainActionBtn) {
            mainActionBtn.textContent = canStart ? 'START DRÜCKEN' : 'STARTEN (KEINE BERECHTIGUNG)';
            mainActionBtn.style.background = canStart ? 'var(--accent-green)' : 'grey';
            mainActionBtn.disabled = !canStart;
        }
        if (mainTimer) mainTimer.textContent = p.duration ? p.duration.toFixed(1) + 's' : '00:00:00.0';
    }
    refreshLiveTimers();
}

/* ── Start/Stop Hauptaktion ──────────────────────────────────── */
async function handleMainAction() {
    if (!currentRace || activeIndex === -1 || editMode) return;
    const p = participants[activeIndex];

    const isReady = !p.start_time || p.end_time;
    if (isReady && !hasPermission('can_start')) { showToast('Fehlende Berechtigung: Starten', 'warning'); return; }
    if (!isReady && !hasPermission('can_stop'))  { showToast('Fehlende Berechtigung: Stoppen', 'warning'); return; }

    // Zeitstempel in Serverzeit (Uhrabgleich), damit Start- und Stopp-Gerät zusammenpassen
    const now = new Date(serverNow()).toISOString();
    const mainActionBtn = document.getElementById('mainActionBtn');

    if (!p.start_time || p.end_time) {
        if (startMode === 'delayed') {
            if (mainActionBtn) { mainActionBtn.disabled = true; mainActionBtn.textContent = 'WARTE AUF START...'; }
            // Startzeit = Moment des Go-Tons. Sie wird aus der Wiedergabeposition des Tons berechnet,
            // nicht aus dem Tastendruck: Der Browser braucht unterschiedlich lange, bis der Ton läuft.
            startAudio.currentTime = 0;
            let goAt = serverNow() + START_AUDIO_GO_SEC * 1000;   // falls kein Ton abgespielt werden kann
            let audioOk = false;
            try {
                await startAudio.play();   // erfüllt, sobald die Wiedergabe begonnen hat
                audioOk = true;
                goAt = goTimeFromAudio();
            } catch (e) {
                showToast('Startton konnte nicht abgespielt werden – Start ohne Ton in 3 Sekunden.', 'warning');
            }
            setTimeout(async () => {
                // Kurz vor dem Senden noch einmal aus der Wiedergabeposition nachrechnen (genauer, und
                // korrekt auch dann, wenn dieser Timer verspätet feuert, solange der Ton noch läuft)
                if (audioOk && !startAudio.paused && !startAudio.ended) goAt = goTimeFromAudio();
                const startAt = new Date(Math.round(goAt)).toISOString();
                try {
                    await apiCall(`/${currentRace}/start/${p.start_number}`, 'POST', { timestamp: startAt });
                } finally {
                    if (mainActionBtn) mainActionBtn.disabled = false;
                }
                await fetchParticipants();
            }, Math.max(0, goAt - serverNow()));
        } else {
            await apiCall(`/${currentRace}/start/${p.start_number}`, 'POST', { timestamp: now });
            await fetchParticipants();
        }
    } else {
        await apiCall(`/${currentRace}/stop/${p.start_number}`, 'POST', { timestamp: now });
        const sortedLocal = [...participants].sort((a, b) => a.start_number - b.start_number);
        const currentLocalIdx = sortedLocal.findIndex(person => person.start_number === p.start_number);
        const nextPerson = sortedLocal.find((person, i) => i > currentLocalIdx && !person.end_time);
        if (nextPerson) {
            activeIndex = participants.findIndex(person => person.start_number === nextPerson.start_number);
        }
        await fetchParticipants();
    }
}

/* ── Polling ─────────────────────────────────────────────────── */
// Alle 2 s die Teilnehmer, die Rennliste nur jede 5. Runde (10 s). In einem versteckten
// Tab wird nicht abgefragt; beim Zurückkehren sofort einmal aktualisiert.
let _pollTick = 0;
let _pollRunning = false;

async function pollOnce(force = false) {
    const adminApp = document.getElementById('adminApp');
    if (_pollRunning || document.hidden || !adminApp || adminApp.style.display !== 'block') return;
    _pollRunning = true;   // keine überlappenden Abfragen bei langsamem Netz
    try {
        if (force || _pollTick % 5 === 0) await fetchSessions();
        if (Date.now() - _clockLastAttempt > 5 * 60 * 1000) syncClockAndWarn();
        if (currentRace && !editMode) await fetchParticipants();
        _pollTick++;
    } finally {
        _pollRunning = false;
    }
}

function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(() => pollOnce(), 2000);
    syncClockAndWarn();
}

// Uhr beim Start und danach alle 5 Minuten (bzw. nach dem Zurückkehren in den Tab) abgleichen
let _clockWarned = false;
let _clockLastAttempt = 0;
async function syncClockAndWarn() {
    _clockLastAttempt = Date.now();   // auch bei Fehlschlag erst in 5 min erneut versuchen
    const best = await syncClock();
    const mainTimer = document.getElementById('mainTimer');
    if (!best) {
        if (mainTimer) mainTimer.title = 'Uhrabgleich mit dem Server fehlgeschlagen – es wird die Geräteuhr verwendet';
        return;
    }
    if (mainTimer) {
        mainTimer.title = `Uhr mit Server abgeglichen (Genauigkeit ±${clockAccuracyMs} ms, Geräteuhr weicht ${(clockOffsetMs / 1000).toFixed(2)} s ab)`;
    }
    if (Math.abs(clockOffsetMs) > 2000 && !_clockWarned) {
        _clockWarned = true;
        showToast(`Die Uhr dieses Geräts weicht ${Math.abs(clockOffsetMs / 1000).toFixed(1)} s von der Serverzeit ab. Zeiten werden automatisch korrigiert.`, 'warning');
    }
}

document.addEventListener('visibilitychange', () => {
    if (!document.hidden && pollInterval) pollOnce(true);
});

/* ── Keyboard navigation ─────────────────────────────────────── */
window.onkeydown = (e) => {
    const isInput = e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable;
    if (e.key === ' ' && !isInput) { e.preventDefault(); handleMainAction(); }

    if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && !isInput) {
        e.preventDefault();
        let displayList = participants.filter(p => !currentTag || (p.tags && p.tags.includes(currentTag)));
        displayList.sort((a, b) => a.start_number - b.start_number);
        if (displayList.length === 0) return;

        let pIndex = displayList.findIndex(p => participants.indexOf(p) === activeIndex);
        if (e.key === 'ArrowDown') pIndex = Math.min(pIndex + 1, displayList.length - 1);
        else                       pIndex = Math.max(pIndex - 1, 0);
        selectParticipant(participants.indexOf(displayList[pIndex]));

        const activeRow = document.querySelector('.active-row');
        if (activeRow) activeRow.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
    if ((e.metaKey || e.ctrlKey) && e.key === 'p') { e.preventDefault(); openExportMenu(); }
};
