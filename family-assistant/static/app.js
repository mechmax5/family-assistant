(() => {
  const transcript = document.getElementById('transcript');
  const chatForm = document.getElementById('chat-form');
  const chatInput = document.getElementById('chat-input');
  const dialBtn = document.getElementById('dial-btn');
  const dialHint = document.getElementById('dial-hint');
  const vuMeter = document.getElementById('vu-meter');
  const ttsToggle = document.getElementById('tts-toggle');
  const noKeyBanner = document.getElementById('no-key-banner');
  const assistantNameEl = document.getElementById('assistant-name');

  const timerForm = document.getElementById('timer-form');
  const timerLabelInput = document.getElementById('timer-label');
  const timerDurationInput = document.getElementById('timer-duration');
  const timerUnitSelect = document.getElementById('timer-unit');
  const timersList = document.getElementById('timers-list');

  let history = [];
  let assistantName = 'Nova';
  const seenDone = new Set(); // timers we've already alarmed for

  // ---------------- Status / TTS preference ----------------

  fetch('/api/status').then(r => r.json()).then(status => {
    assistantName = status.assistant_name || 'Nova';
    assistantNameEl.textContent = assistantName;
    document.title = assistantName;
    if (!status.has_key) noKeyBanner.classList.remove('hidden');
    const saved = localStorage.getItem('fa_tts');
    ttsToggle.checked = saved === null ? !!status.tts_default : saved === '1';
  }).catch(() => {});

  ttsToggle.addEventListener('change', () => {
    localStorage.setItem('fa_tts', ttsToggle.checked ? '1' : '0');
  });

  // ---------------- Chat ----------------

  function addMessage(role, text) {
    const div = document.createElement('div');
    div.className = `msg ${role}`;
    const label = document.createElement('div');
    label.className = 'msg-label';
    label.textContent = role === 'user' ? 'you' : role === 'error' ? assistantName : assistantName;
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.textContent = text;
    div.appendChild(label);
    div.appendChild(body);
    transcript.appendChild(div);
    transcript.scrollTop = transcript.scrollHeight;
    return body;
  }

  function speak(text) {
    if (!ttsToggle.checked || !text) return;
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 1.02;
    window.speechSynthesis.speak(utter);
  }

  async function sendMessage(text) {
    text = text.trim();
    if (!text) return;
    addMessage('user', text);
    history.push({ role: 'user', content: text });
    chatInput.value = '';
    vuMeter.classList.add('active');
    dialBtn.classList.add('thinking');

    const bodyEl = addMessage('assistant', '');
    let fullText = '';
    let gotError = false;

    try {
      const resp = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }),
      });
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split('\n\n');
        buffer = events.pop();
        for (const evt of events) {
          if (!evt.startsWith('data: ')) continue;
          const jsonStr = evt.slice(6);
          let payload;
          try { payload = JSON.parse(jsonStr); } catch { continue; }
          if (payload.error) {
            gotError = true;
            if (payload.error === 'no_api_key') {
              bodyEl.textContent = `I don't have an API key set up yet — ask whoever manages this hub to add one in Settings ⚙️`;
              noKeyBanner.classList.remove('hidden');
            } else {
              bodyEl.textContent = payload.error;
            }
            bodyEl.parentElement.classList.add('error');
            continue;
          }
          const delta = payload.choices && payload.choices[0] && payload.choices[0].delta;
          if (delta && delta.content) {
            fullText += delta.content;
            bodyEl.textContent = fullText;
            transcript.scrollTop = transcript.scrollHeight;
          }
        }
      }
    } catch (e) {
      gotError = true;
      bodyEl.textContent = 'Something went wrong reaching the assistant. Is the Pi still running?';
      bodyEl.parentElement.classList.add('error');
    }

    vuMeter.classList.remove('active');
    dialBtn.classList.remove('thinking');

    if (!gotError && fullText) {
      history.push({ role: 'assistant', content: fullText });
      speak(fullText);
    }
  }

  chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    sendMessage(chatInput.value);
  });

  // ---------------- Voice input (Web Speech API) ----------------

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognizer = null;
  let listening = false;

  if (SpeechRecognition) {
    recognizer = new SpeechRecognition();
    recognizer.continuous = false;
    recognizer.interimResults = false;
    recognizer.lang = 'en-US';

    recognizer.onresult = (e) => {
      const said = e.results[0][0].transcript;
      sendMessage(said);
    };
    recognizer.onerror = () => {
      dialHint.textContent = 'Didn\u2019t catch that — tap to try again';
    };
    recognizer.onend = () => {
      listening = false;
      dialBtn.classList.remove('listening');
      dialHint.textContent = 'Tap to talk, or type below';
    };

    dialBtn.addEventListener('click', () => {
      if (listening) {
        recognizer.stop();
        return;
      }
      listening = true;
      dialBtn.classList.add('listening');
      dialHint.textContent = 'Listening…';
      try { recognizer.start(); } catch (e) { /* already started */ }
    });
  } else {
    dialHint.textContent = 'Voice needs Chrome — type below instead';
    dialBtn.addEventListener('click', () => chatInput.focus());
  }

  // ---------------- Timers ----------------

  function formatTime(seconds) {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function beep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.type = 'sine';
      o.frequency.value = 880;
      g.gain.value = 0.15;
      o.connect(g); g.connect(ctx.destination);
      o.start();
      setTimeout(() => { o.stop(); ctx.close(); }, 700);
    } catch (e) { /* audio not available */ }
  }

  async function refreshTimers() {
    try {
      const resp = await fetch('/api/timers');
      const list = await resp.json();
      timersList.innerHTML = '';
      if (list.length === 0) {
        timersList.innerHTML = '<p class="timers-empty">No timers running.</p>';
      }
      for (const t of list) {
        if (t.remaining === 0 && !seenDone.has(t.id)) {
          seenDone.add(t.id);
          beep();
          addMessage('assistant', `⏰ "${t.label}" is done!`);
        }
        const progress = t.total ? 1 - (t.remaining / t.total) : 1;
        const card = document.createElement('div');
        card.className = 'timer-card';
        card.innerHTML = `
          <div class="timer-ring" style="--progress:${progress}"></div>
          <div class="timer-info">
            <div class="timer-label">${escapeHtml(t.label)}</div>
            <div class="timer-remaining">${formatTime(t.remaining)}</div>
          </div>
          <button class="timer-cancel" aria-label="Cancel">✕</button>
        `;
        card.querySelector('.timer-cancel').addEventListener('click', async () => {
          await fetch(`/api/timers/${t.id}`, { method: 'DELETE' });
          refreshTimers();
        });
        timersList.appendChild(card);
      }
    } catch (e) { /* Pi might be busy, try again next tick */ }
  }

  function escapeHtml(s) {
    const div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
  }

  timerForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const label = timerLabelInput.value.trim() || 'Timer';
    const duration = parseFloat(timerDurationInput.value);
    const unit = parseInt(timerUnitSelect.value, 10);
    if (!duration || duration <= 0) return;
    await fetch('/api/timers', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label, seconds: Math.round(duration * unit) }),
    });
    timerLabelInput.value = '';
    timerDurationInput.value = '';
    refreshTimers();
  });

  refreshTimers();
  setInterval(refreshTimers, 1000);
})();
