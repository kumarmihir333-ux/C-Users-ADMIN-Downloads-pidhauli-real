(() => {
  const toggle = document.querySelector('#chatToggle');
  const panel = document.querySelector('#chatPanel');
  const close = document.querySelector('#chatClose');
  const form = document.querySelector('#chatForm');
  const input = document.querySelector('#chatInput');
  const send = document.querySelector('#chatSend');
  const messages = document.querySelector('#chatMessages');
  const voiceInput = document.querySelector('#chatVoiceInput');
  const voiceLanguage = document.querySelector('#chatVoiceLanguage');
  const voiceLanguageLabel = document.querySelector('#chatVoiceLanguageLabel');
  const voiceStatus = document.querySelector('#chatVoiceStatus');
  const fieldContext = document.querySelector('#chatFieldContext');
  const promptButtons = [...document.querySelectorAll('[data-chat-prompt]')];
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const turns = [];
  let recognition = null;
  let activeSpeaker = null;
  const isHindi = () => voiceLanguage.value === 'hi-IN';
  const localized = (english, hindi) => isHindi() ? hindi : english;

  window.pidhauliSetField = (sampleId) => {
    window.pidhauliSelectedFieldId = typeof sampleId === 'string' && sampleId ? sampleId : null;
    promptButtons.forEach((button) => { button.disabled = !window.pidhauliSelectedFieldId; });
    fieldContext.textContent = window.pidhauliSelectedFieldId
      ? `Field selected: ${window.pidhauliSelectedFieldId}. Gemini will use its saved field evidence.`
      : 'Select a grid or field to ask about its saved evidence.';
  };
  window.pidhauliSetField(window.pidhauliSelectedFieldId || null);

  const setVoiceStatus = (text) => {
    voiceStatus.textContent = text;
    voiceStatus.hidden = !text;
  };

  const stopRecognition = () => {
    if (recognition && voiceInput.getAttribute('aria-pressed') === 'true') recognition.stop();
  };

  const stopSpeaking = () => {
    if (activeSpeaker) {
      activeSpeaker.textContent = '🔊';
      activeSpeaker.setAttribute('aria-label', localized('Listen to reply', 'जवाब सुनें'));
      activeSpeaker.title = localized('Listen to reply', 'जवाब सुनें');
      activeSpeaker = null;
    }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  };

  const listenToReply = (text, button) => {
    if (!('speechSynthesis' in window) || !('SpeechSynthesisUtterance' in window)) {
      setVoiceStatus(localized(
        'Spoken replies are not supported in this browser.',
        'इस ब्राउज़र में जवाब सुनने की सुविधा उपलब्ध नहीं है।'
      ));
      return;
    }
    if (activeSpeaker === button && window.speechSynthesis.speaking) {
      stopSpeaking();
      return;
    }

    stopSpeaking();
    const language = /[\u0900-\u097F]/.test(text) ? 'hi-IN' : 'en-US';
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = language;
    const voices = window.speechSynthesis.getVoices();
    utterance.voice = voices.find((voice) => voice.lang.toLowerCase().startsWith(language.slice(0, 2).toLowerCase())) || null;
    activeSpeaker = button;
    button.textContent = '■';
    button.setAttribute('aria-label', localized('Stop speaking', 'सुनना बंद करें'));
    button.title = localized('Stop speaking', 'सुनना बंद करें');
    utterance.onend = stopSpeaking;
    utterance.onerror = stopSpeaking;
    window.speechSynthesis.speak(utterance);
  };

  messages.querySelectorAll('.chat-speak').forEach((button) => {
    const text = button.parentElement.querySelector('.chat-message').textContent;
    button.addEventListener('click', () => listenToReply(text, button));
  });

  const addMessage = (text, role, agent = null) => {
    if (role === 'assistant') {
      const wrapper = document.createElement('div');
      wrapper.className = 'chat-assistant-reply';
      const message = document.createElement('p');
      message.className = 'chat-message assistant';
      message.textContent = text;
      const listen = document.createElement('button');
      listen.className = 'chat-speak';
      listen.type = 'button';
      listen.textContent = '🔊';
      listen.setAttribute('aria-label', localized('Listen to reply', 'जवाब सुनें'));
      listen.title = localized('Listen to reply', 'जवाब सुनें');
      listen.addEventListener('click', () => listenToReply(text, listen));
      wrapper.append(message, listen);
      if (agent && agent.workflow) {
        const trace = document.createElement('small');
        trace.className = 'chat-agent-trace';
        trace.textContent = `${agent.confidence || 'Field evidence'} · ${agent.workflow}`;
        wrapper.append(trace);
      }
      messages.append(wrapper);
    } else {
      const message = document.createElement('p');
      message.className = `chat-message ${role}`;
      message.textContent = text;
      messages.append(message);
    }
    messages.scrollTop = messages.scrollHeight;
  };

  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) input.focus();
  };

  toggle.addEventListener('click', () => setOpen(panel.hidden));
  close.addEventListener('click', () => {
    stopRecognition();
    stopSpeaking();
    setOpen(false);
    toggle.focus();
  });

  promptButtons.forEach((button) => {
    button.addEventListener('click', () => {
      if (!window.pidhauliSelectedFieldId) return;
      input.value = button.dataset.chatPrompt || '';
      form.requestSubmit();
    });
  });

  if (!SpeechRecognition) {
    voiceInput.disabled = true;
    voiceInput.title = 'Voice input is not supported in this browser. / इस ब्राउज़र में आवाज़ इनपुट उपलब्ध नहीं है।';
    voiceInput.setAttribute('aria-label', voiceInput.title);
  } else {
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onstart = () => {
      voiceInput.classList.add('is-recording');
      voiceInput.setAttribute('aria-pressed', 'true');
      voiceInput.setAttribute('aria-label', localized('Stop voice input', 'आवाज़ इनपुट रोकें'));
      voiceInput.title = localized('Stop voice input', 'आवाज़ इनपुट रोकें');
      setVoiceStatus(localized('Listening… speak now', 'सुन रहा है… बोलें'));
    };
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .slice(event.resultIndex)
        .map((result) => result[0].transcript)
        .join(' ')
        .trim();
      if (transcript) {
        input.value = [input.value.trim(), transcript].filter(Boolean).join(' ');
        input.focus();
        setVoiceStatus(localized(
          'Voice added. Review it before sending.',
          'आवाज़ लिख दी गई। भेजने से पहले जाँच लें।'
        ));
      }
    };
    recognition.onerror = (event) => {
      const errors = {
        'not-allowed': localized(
          'Microphone access was denied. Allow it in your browser settings.',
          'माइक्रोफ़ोन की अनुमति नहीं मिली। ब्राउज़र सेटिंग में अनुमति दें।'
        ),
        'service-not-allowed': localized(
          'Speech recognition is blocked by your browser.',
          'आपके ब्राउज़र ने आवाज़ पहचानने की अनुमति नहीं दी।'
        ),
        'no-speech': localized(
          'No speech detected. Tap the microphone and try again.',
          'आवाज़ नहीं मिली। माइक्रोफ़ोन दबाकर फिर कोशिश करें।'
        ),
        'network': localized(
          'Speech recognition needs an internet connection.',
          'आवाज़ पहचानने के लिए इंटरनेट कनेक्शन ज़रूरी है।'
        ),
        'audio-capture': localized(
          'No microphone was found on this device.',
          'इस डिवाइस पर माइक्रोफ़ोन नहीं मिला।'
        )
      };
      setVoiceStatus(errors[event.error] || localized(
        'Voice input stopped. Please try again.',
        'आवाज़ इनपुट रुक गया। फिर कोशिश करें।'
      ));
    };
    recognition.onend = () => {
      voiceInput.classList.remove('is-recording');
      voiceInput.setAttribute('aria-pressed', 'false');
      voiceInput.setAttribute('aria-label', localized('Speak your message', 'अपना संदेश बोलें'));
      voiceInput.title = localized('Speak your message', 'अपना संदेश बोलें');
    };
    voiceInput.addEventListener('click', () => {
      if (voiceInput.getAttribute('aria-pressed') === 'true') {
        stopRecognition();
        return;
      }
      stopSpeaking();
      setVoiceStatus('');
      recognition.lang = voiceLanguage.value;
      try {
        recognition.start();
      } catch (error) {
        setVoiceStatus(localized(
          'Voice input could not start. Please try again.',
          'आवाज़ इनपुट शुरू नहीं हो सका। फिर कोशिश करें।'
        ));
      }
    });
  }

  voiceLanguage.addEventListener('change', () => {
    voiceLanguageLabel.textContent = localized('Voice input', 'आवाज़ इनपुट');
    messages.querySelectorAll('.chat-speak').forEach((button) => {
      button.setAttribute(
        'aria-label',
        button === activeSpeaker
          ? localized('Stop speaking', 'सुनना बंद करें')
          : localized('Listen to reply', 'जवाब सुनें')
      );
      button.title = button.getAttribute('aria-label');
    });
    if (!voiceInput.classList.contains('is-recording') && !voiceInput.disabled) {
      voiceInput.setAttribute('aria-label', localized('Speak your message', 'अपना संदेश बोलें'));
      voiceInput.title = localized('Speak your message', 'अपना संदेश बोलें');
    }
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    stopRecognition();
    const text = input.value.trim();
    if (!text || send.disabled) return;

    addMessage(text, 'user');
    input.value = '';
    send.disabled = true;
    send.textContent = '…';
    const conversation = [
      ...turns.slice(-4).flatMap((turn) => [
        { role: 'user', content: turn.user },
        { role: 'assistant', content: turn.assistant }
      ]),
      { role: 'user', content: text }
    ];

    try {
      const requestBody = { messages: conversation };
      if (window.pidhauliSelectedFieldId) requestBody.sample_id = window.pidhauliSelectedFieldId;
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestBody)
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Pidhauli could not reply.');
      if (typeof result.reply !== 'string' || !result.reply.trim()) {
        throw new Error('Pidhauli returned an empty reply. Please try again.');
      }
      turns.push({ user: text, assistant: result.reply });
      addMessage(result.reply, 'assistant', result.agent || null);
    } catch (error) {
      addMessage(error.message || 'Pidhauli could not reply. Please try again.', 'error');
    } finally {
      send.disabled = false;
      send.textContent = 'Send';
      input.focus();
    }
  });
})();
