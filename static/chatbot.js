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
  const questProgress = document.querySelector('#chunchunQuestProgress');
  const questCount = document.querySelector('#chunchunQuestCount');
  const guideStatus = document.querySelector('#chunchunGuideStatus');
  const pageHint = document.querySelector('#chunchunPageHint');
  const pageHintText = document.querySelector('#chunchunPageHintText');
  const missionKeys = ['location', 'draw', 'save', 'history', 'diary', 'weather', 'chat'];
  const questStorageKey = 'pidhauli-chunchun-quest-v1';
  let completedMissions = new Set();
  try {
    const stored = JSON.parse(localStorage.getItem(questStorageKey) || '[]');
    if (Array.isArray(stored)) completedMissions = new Set(stored.filter((key) => missionKeys.includes(key)));
  } catch (_) { /* The guide works without browser storage. */ }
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
      ? `Field selected: ${window.pidhauliSelectedFieldId}. Chunchun can use its saved field evidence.`
      : 'Select a grid or field to ask about its saved evidence.';
    if (window.pidhauliSelectedFieldId) {
      window.dispatchEvent(new CustomEvent('pidhauli:field-selected', { detail: { sampleId: window.pidhauliSelectedFieldId } }));
    }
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
      const wasTourSpeaker = activeSpeaker.id === 'chunchunTourSpeak';
      activeSpeaker.textContent = '🔊';
      activeSpeaker.setAttribute('aria-label', localized('Listen to reply', 'जवाब सुनें'));
      activeSpeaker.title = localized('Listen to reply', 'जवाब सुनें');
      activeSpeaker = null;
      if (wasTourSpeaker && typeof tourVoiceStatus !== 'undefined') {
        tourVoiceStatus.textContent = localized('Tap the speaker to hear this again.', 'दोबारा सुनने के लिए स्पीकर दबाएँ।');
      }
    }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  };

  const listenToReply = (text, button) => {
    if (!('speechSynthesis' in window) || !('SpeechSynthesisUtterance' in window)) {
      if (button.id === 'chunchunTourSpeak' && typeof tourVoiceStatus !== 'undefined') {
        tourVoiceStatus.textContent = localized('Automatic voice is unavailable here; the written explanation remains visible.', 'इस ब्राउज़र में आवाज़ उपलब्ध नहीं है; लिखी हुई बात यहाँ पढ़ें।');
      }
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
    utterance.onerror = () => {
      stopSpeaking();
      if (button.id === 'chunchunTourSpeak') {
        tourVoiceStatus.textContent = localized('Voice did not start; the written explanation is still here.', 'आवाज़ शुरू नहीं हुई; लिखी हुई बात यहाँ पढ़ें।');
      }
    };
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

  const renderQuest = () => {
    questProgress.value = completedMissions.size;
    questCount.textContent = `${completedMissions.size} / ${missionKeys.length}`;
    document.querySelectorAll('[data-guide-action]').forEach((button) => {
      const complete = completedMissions.has(button.dataset.guideAction);
      button.classList.toggle('is-done', complete);
      button.title = complete ? 'Mission explored' : 'Show me this part of Pidhauli';
    });
  };

  const showPageHint = (message) => {
    pageHintText.textContent = message;
    pageHint.hidden = false;
  };

  const tour = document.querySelector('#chunchunTour');
  const tourBird = document.querySelector('#chunchunTourBird');
  const tourCard = document.querySelector('.chunchun-tour-card');
  const tourStepLabel = document.querySelector('#chunchunTourStep');
  const tourTitle = document.querySelector('#chunchunTourTitle');
  const tourText = document.querySelector('#chunchunTourText');
  const tourNext = document.querySelector('#chunchunTourNext');
  const tourSpeak = document.querySelector('#chunchunTourSpeak');
  const tourLanguage = document.querySelector('#chunchunTourLanguage');
  const tourVoiceStatus = document.querySelector('#chunchunTourVoiceStatus');
  const narrateTourStep = (text) => {
    listenToReply(text, tourSpeak);
    if (activeSpeaker === tourSpeak) {
      tourVoiceStatus.textContent = localized('Chunchun is speaking. The written explanation stays here.', 'चुंचुन बोल रही है। लिखी हुई बात भी यहाँ पढ़ सकते हैं।');
    }
  };
  let tourStepIndex = -1;
  let tourSpeechText = '';
  let tourTarget = null;
  const tourSteps = [
    { target: '#hero-title', title: ['A field story starts here', 'खेत की कहानी यहाँ से शुरू'], text: ['Pidhauli helps you make a simple record of your land and each crop season. Chunchun will walk you through it.', 'Pidhauli में आप अपनी ज़मीन और हर फसल का आसान रिकॉर्ड रख सकते हैं। चुंचुन आपको एक-एक कदम दिखाएगा।'] },
    { target: '#how-title', title: ['Three small steps', 'तीन आसान कदम'], text: ['Find your place, mark the field boundary, then keep a crop-season record. You can stop or skip any step.', 'अपनी जगह खोजें, खेत की मेड़ बनाएँ और फसल का रिकॉर्ड रखें। आप कोई भी कदम छोड़ सकते हैं।'] },
    { target: '#research-title', title: ['What the satellite can see', 'उपग्रह क्या दिखाता है'], text: ['The map contains 24,000 monthly data windows across 200 research grids. NDVI shows greenness; it does not confirm the crop or predict yield.', 'नक्शे में 200 शोध-ग्रिड के 24,000 महीनों का डेटा है। NDVI हरियाली दिखाता है—फसल की पहचान या उपज की पक्की भविष्यवाणी नहीं।'] },
    { target: '#locateDevice', title: ['Find your place', 'अपनी जगह खोजें'], text: ['Tap the location button only if you want the map centered on your phone. You can also move the map yourself.', 'फोन की जगह पर नक्शा लाने के लिए बटन दबाएँ। यह आपकी इच्छा है; नक्शा खुद भी खिसका सकते हैं।'] },
    { target: '#startMeasure', title: ['Trace your field', 'अपने खेत की मेड़ बनाएँ'], text: ['Tap Draw field boundary, mark at least three corners on the map, then tap Finish. The area is an estimate, not an official survey.', 'Draw field boundary दबाएँ, नक्शे पर कम-से-कम तीन कोने चुनें और Finish दबाएँ। यह अनुमान है, सरकारी नाप नहीं।'] },
    { target: '#recordCustomField', fallback: '#startMeasure', title: ['Save and connect history', 'सहेजें और पुराना रिकॉर्ड जोड़ें'], text: ['Save the boundary to connect it with existing research-grid observations that overlap the field. The old observations are linked, not copied.', 'खेत सहेजने पर उससे मिलते शोध-ग्रिड के पुराने रिकॉर्ड जुड़ते हैं। डेटा की नकल नहीं बनती।'], fallbackText: ['After finishing the boundary, tap “Save field & link history”. If you have already saved a field, select it on the map.', 'मेड़ पूरी करने के बाद “Save field & link history” दबाएँ। खेत पहले से सहेजा है तो नक्शे पर उसे चुनें।'] },
    { target: '#fieldGridHistory', fallback: '#map', title: ['Read the field’s story', 'खेत का पुराना रिकॉर्ड देखें'], text: ['Here you can see saved greenness readings linked to the field. They summarize overlapping grids, not exact measurements of every part of your land.', 'यहाँ खेत से जुड़े हरियाली के पुराने रिकॉर्ड दिखते हैं। ये मिलते ग्रिड का सार हैं, खेत के हर हिस्से की अलग नाप नहीं।'], fallbackText: ['After you save and select a field, its linked satellite history appears in the field record.', 'खेत सहेजकर चुनने पर उसका जुड़ा हुआ उपग्रह रिकॉर्ड यहाँ दिखेगा।'] },
    { target: '#fieldDiaryDetails', fallback: '#startMeasure', title: ['Keep a season diary', 'फसल के काम की तारीख़ लिखें'], text: ['Record sowing, irrigation, fertilizer, manure, harvest or sale dates. Read the sharing note first; these public-field diary entries are optional.', 'बुआई, सिंचाई, खाद, कटाई या बिक्री की तारीख़ लिखें। पहले साझा करने की जानकारी पढ़ें; यह वैकल्पिक है।'], fallbackText: ['Save or select a field first. Its diary lets you record sowing, irrigation, inputs, harvest and sale dates.', 'पहले खेत सहेजें या चुनें। फिर बुआई, सिंचाई, खाद, कटाई और बिक्री की तारीख़ लिख सकेंगे।'] },
    { target: '#toggleWeatherMismatch', title: ['Compare similar weather', 'मिलते मौसम की तुलना करें'], text: ['This research view compares greenness during months with similar rainfall and temperature. A comparison is a clue to study, not a crop diagnosis.', 'यह शोध वाला नक्शा मिलती बारिश और तापमान में हरियाली की तुलना करता है। यह जाँचने का संकेत है, फसल की पक्की जाँच नहीं।'], open: () => { document.querySelector('.research-tools').open = true; } },
    { target: '#closing-section', title: ['A shared local picture', 'इलाके की साझा जानकारी'], text: ['When farmers choose to add records, they can help build a clearer picture of local seasons. More records do not automatically prove what caused a result.', 'किसानों की मर्ज़ी से जुड़े रिकॉर्ड इलाके के मौसम को समझने में मदद कर सकते हैं। ज़्यादा रिकॉर्ड अपने-आप किसी नतीजे का कारण साबित नहीं करते।'] },
    { target: '#chatToggle', title: ['Meet Chunchun', 'चुंचुन से पूछें'], text: ['Ask about a selected field, or ask how to use the map. Tap the microphone to speak Hindi or English. Chunchun will explain evidence, not promise perfect dates, doses, prices or buyers.', 'चुने हुए खेत या नक्शे के बारे में पूछें। माइक दबाकर हिंदी या अंग्रेज़ी में बोलें। चुंचुन रिकॉर्ड समझाएगा, पक्की तारीख़, खाद की मात्रा, भाव या खरीदार का वादा नहीं करेगा।'] }
  ];

  const positionCompanion = (target) => {
    if (!target || tour.hidden) return;
    const rect = target.getBoundingClientRect();
    const birdWidth = 82;
    const birdHeight = 92;
    const left = Math.max(12, Math.min(window.innerWidth - birdWidth - 12, rect.left + Math.min(rect.width * 0.72, rect.width - birdWidth)));
    const top = Math.max(78, Math.min(window.innerHeight - birdHeight - 110, rect.top + Math.min(rect.height * 0.48, 150)));
    tourBird.style.left = `${left}px`;
    tourBird.style.top = `${top}px`;
    const cardRect = tourCard.getBoundingClientRect();
    const cardWidth = cardRect.width || Math.min(340, window.innerWidth - 28);
    const cardHeight = cardRect.height || 180;
    let cardLeft = left > window.innerWidth * 0.55 ? left - cardWidth - 12 : left + birdWidth + 12;
    cardLeft = Math.max(12, Math.min(window.innerWidth - cardWidth - 12, cardLeft));
    let cardTop = top - Math.min(cardHeight * 0.55, 110);
    cardTop = Math.max(12, Math.min(window.innerHeight - cardHeight - 12, cardTop));
    tourCard.style.left = `${cardLeft}px`;
    tourCard.style.top = `${cardTop}px`;
    tourCard.classList.toggle('points-right', cardLeft < left);
    tourBird.classList.toggle('faces-left', cardLeft < left);
  };

  const closeChunchunTour = () => {
    tour.hidden = true;
    if (tourTarget) tourTarget.classList.remove('chunchun-focus');
    tourTarget = null;
    tourStepIndex = -1;
    stopSpeaking();
  };

  const showTourStep = (index) => {
    if (index >= tourSteps.length) {
      guideStatus.textContent = localized('Tour complete! Choose any field quest whenever you need a reminder.', 'यात्रा पूरी हुई! किसी भी कदम को दोबारा देखने के लिए खेत-यात्रा चुनें।');
      closeChunchunTour();
      return;
    }
    tourStepIndex = index;
    const step = tourSteps[index];
    let target = document.querySelector(step.target);
    const hiddenInside = (element) => !element || Boolean(element.closest('[hidden]')) || element.getClientRects().length === 0;
    let useFallback = false;
    if (hiddenInside(target) && step.fallback) {
      target = document.querySelector(step.fallback);
      useFallback = true;
    }
    if (step.open) step.open();
    if (!target) target = document.querySelector('#map');
    if (tourTarget) tourTarget.classList.remove('chunchun-focus');
    tourTarget = target;
    tour.hidden = false;
    pageHint.hidden = true;
    setOpen(false);
    tourStepLabel.textContent = `${index + 1} / ${tourSteps.length} · ${localized('Field tour', 'खेत की यात्रा')}`;
    tourTitle.textContent = localized(step.title[0], step.title[1]);
    tourSpeechText = localized(useFallback && step.fallbackText ? step.fallbackText[0] : step.text[0], useFallback && step.fallbackText ? step.fallbackText[1] : step.text[1]);
    tourText.textContent = tourSpeechText;
    tourNext.textContent = index === tourSteps.length - 1 ? localized('Finish · पूरा करें', 'पूरा करें') : localized('Next · आगे', 'आगे');
    tourLanguage.textContent = isHindi() ? 'English' : 'हिन्दी';
    guideStatus.textContent = tourSpeechText;
    target.classList.add('chunchun-focus');
    target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center' });
    narrateTourStep(tourSpeechText);
    window.setTimeout(() => positionCompanion(target), 650);
  };

  const showCompanionAt = (message, target) => {
    tourStepIndex = -1;
    tour.hidden = false;
    pageHint.hidden = true;
    setOpen(false);
    if (tourTarget) tourTarget.classList.remove('chunchun-focus');
    tourTarget = target;
    tourStepLabel.textContent = localized('Chunchun explains · चुंचुन समझाता है', 'चुंचुन समझाता है');
    tourTitle.textContent = localized('One small step', 'एक छोटा कदम');
    tourSpeechText = message;
    tourText.textContent = message;
    tourLanguage.textContent = isHindi() ? 'English' : 'हिन्दी';
    tourNext.textContent = localized('Continue · आगे', 'आगे');
    target.classList.add('chunchun-focus');
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    narrateTourStep(tourSpeechText);
    window.setTimeout(() => positionCompanion(target), 650);
  };

  tourNext.addEventListener('click', () => {
    if (tourStepIndex < 0) closeChunchunTour();
    else showTourStep(tourStepIndex + 1);
  });
  document.querySelector('#chunchunTourClose').addEventListener('click', closeChunchunTour);
  tourSpeak.addEventListener('click', () => listenToReply(tourSpeechText, tourSpeak));
  tourLanguage.addEventListener('click', () => {
    voiceLanguage.value = isHindi() ? 'en-US' : 'hi-IN';
    voiceLanguage.dispatchEvent(new Event('change'));
    tourLanguage.textContent = isHindi() ? 'English' : 'हिन्दी';
    if (tourStepIndex >= 0) showTourStep(tourStepIndex);
    else if (tourSpeechText) {
      narrateTourStep(tourSpeechText);
    }
  });
  window.addEventListener('resize', () => positionCompanion(tourTarget));

  const markMission = (key, message) => {
    if (!missionKeys.includes(key)) return;
    const wasComplete = completedMissions.has(key);
    completedMissions.add(key);
    try { localStorage.setItem(questStorageKey, JSON.stringify([...completedMissions])); } catch (_) { /* Optional progress memory. */ }
    renderQuest();
    if (message && !wasComplete) {
      guideStatus.textContent = message;
      if (!tour.hidden && tourStepIndex < 0 && tourTarget) showCompanionAt(message, tourTarget);
      else showPageHint(message);
    }
  };

  const focusPageTarget = (selector, message, options = {}) => {
    const target = document.querySelector(selector);
    if (!target) {
      guideStatus.textContent = 'That part is not available right now. Try choosing another field quest.';
      return;
    }
    if (options.open) options.open();
    document.querySelectorAll('.chunchun-focus').forEach((item) => item.classList.remove('chunchun-focus'));
    guideStatus.textContent = message;
    showCompanionAt(message, target);
  };

  document.querySelectorAll('[data-guide-action]').forEach((button) => {
    button.addEventListener('click', () => {
      const action = button.dataset.guideAction;
      const hasField = Boolean(window.pidhauliSelectedFieldId);
      if (action === 'chat') {
        guideStatus.textContent = localized(
          'Ask in your own words, or tap the microphone and speak in Hindi or English.',
          'अपनी भाषा में पूछें या माइक दबाकर हिंदी में बोलें।'
        );
        setOpen(true);
        return;
      }
      if (action === 'location') {
        focusPageTarget('#locateDevice', localized(
          'Tap “Find my location” if you want to center the map on your phone. Location access is optional; you can move the map yourself.',
          'अपनी जगह नक्शे पर देखने के लिए “Find my location” दबाएँ। अनुमति देना ज़रूरी नहीं; नक्शा खुद भी खिसका सकते हैं।'
        ));
      } else if (action === 'draw') {
        focusPageTarget('#startMeasure', localized(
          'Tap “Draw field boundary”, tap at least three field corners, then choose Finish.',
          '“Draw field boundary” दबाएँ। खेत के कम-से-कम तीन कोनों पर टैप करें, फिर Finish दबाएँ।'
        ));
      } else if (action === 'save') {
        const saveButton = document.querySelector('#recordCustomField');
        if (!hasField && saveButton && !saveButton.hidden && !saveButton.disabled) {
          focusPageTarget('#recordCustomField', localized(
            'Tap here to save your field and link it to existing satellite observations.',
            'खेत सहेजने और पुराने उपग्रह रिकॉर्ड से जोड़ने के लिए यहाँ दबाएँ।'
          ));
        } else if (hasField) {
          markMission('save', localized('This field is already selected and saved.', 'यह खेत पहले से चुना और सहेजा हुआ है।'));
          focusPageTarget('#fieldResearchDetails', localized('Your selected field is saved. Open its records here.', 'आपका खेत सहेजा हुआ है। इसके रिकॉर्ड यहाँ खोलें।'), { open: () => { document.querySelector('#fieldResearchDetails').open = true; } });
        } else {
          focusPageTarget('#startMeasure', localized(
            'First draw your field, finish the boundary, then choose “Save field & link history”.',
            'पहले मेड़ बनाएँ और Finish दबाएँ। फिर “Save field & link history” चुनें।'
          ));
        }
      } else if (action === 'history') {
        if (!hasField) {
          focusPageTarget('#startMeasure', localized(
            'Draw and save a field first. Chunchun can then show its saved satellite history.',
            'पहले खेत बनाएँ और सहेजें। फिर चुंचुन उसका उपग्रह रिकॉर्ड दिखाएगा।'
          ));
        } else {
          focusPageTarget('#fieldGridHistory', localized(
            'These existing readings come from research grids that overlap your field; they are not exact measurements of every point inside it.',
            'ये पुराने रिकॉर्ड आपके खेत से मिलते शोध-ग्रिड से आए हैं; ये खेत के हर हिस्से की अलग नाप नहीं हैं।'
          ));
        }
      } else if (action === 'diary') {
        if (!hasField) {
          focusPageTarget('#startMeasure', localized(
            'Choose a grid or draw and save your field first. Then you can record sowing, irrigation, input, harvest, and sale dates.',
            'पहले खेत चुनें या बनाकर सहेजें। फिर बुआई, सिंचाई, खाद, कटाई और बिक्री की तारीख़ लिखें।'
          ));
        } else {
          focusPageTarget('#fieldDiaryDetails', localized(
            'Open this section to record a farm activity. Read the sharing note first; adding a diary entry is optional.',
            'खेती का काम दर्ज करने के लिए इसे खोलें। पहले साझा करने की जानकारी पढ़ें; दर्ज करना आपकी इच्छा है।'
          ), { open: () => { document.querySelector('#fieldResearchDetails').open = true; document.querySelector('#fieldDiaryDetails').open = true; } });
        }
      } else if (action === 'weather') {
        focusPageTarget('#toggleWeatherMismatch', localized(
          'Tap to compare greenness with past months that had similar rainfall and temperature. This is a research signal, not a crop diagnosis.',
          'मिलती-जुलती बारिश और तापमान वाले पुराने महीनों से हरियाली की तुलना देखने के लिए दबाएँ। यह शोध का संकेत है, फसल की पक्की जाँच नहीं।'
        ), { open: () => { document.querySelector('.research-tools').open = true; } });
      }
    });
  });

  document.querySelector('#chunchunPageHintClose').addEventListener('click', () => { pageHint.hidden = true; });
  document.querySelector('#locateDevice').addEventListener('click', () => markMission('location', 'You tried the location tool. You can also pan the map yourself.'));
  document.querySelector('#finishMeasure').addEventListener('click', () => markMission('draw', 'Boundary drawn! Next, save the field to connect its existing history.'));
  window.addEventListener('pidhauli:field-selected', () => {
    markMission('save');
    markMission('history', 'Field selected! Chunchun can now use its saved field evidence.');
  });
  window.addEventListener('pidhauli:field-saved', () => markMission('save', 'Field saved! Its map boundary is now linked to matching research-grid history.'));
  window.addEventListener('pidhauli:satellite-analyzed', () => markMission('history', 'Satellite analysis saved for this field.'));
  window.addEventListener('pidhauli:diary-saved', () => markMission('diary', 'First field activity saved. Each date helps build a stronger local picture over time.'));
  window.addEventListener('pidhauli:weather-ready', () => markMission('weather', 'Weather comparison is ready. Explore the highlighted cells on the map.'));
  pageHint.hidden = true;
  renderQuest();
  let autoStartTour = true;
  try {
    autoStartTour = !sessionStorage.getItem('pidhauli-chunchun-tour-started-v1');
    if (autoStartTour) sessionStorage.setItem('pidhauli-chunchun-tour-started-v1', '1');
  } catch (_) { /* Automatic tour still works when session storage is unavailable. */ }
  if (autoStartTour) window.setTimeout(() => showTourStep(0), 900);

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

    markMission('chat', 'You asked Chunchun a question. You can ask about a selected field or how to use the site.');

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
