import { AgentMicrophone, AgentPlayer, AgentSession } from './vendor/deepgram-agents-0.2.0.js';

(() => {
  const startButton = document.querySelector('#sicoStart');
  const stopButton = document.querySelector('#sicoStop');
  const status = document.querySelector('#sicoStatus');
  const transcript = document.querySelector('#sicoTranscript');
  const panel = document.querySelector('#chatPanel');
  const toggle = document.querySelector('#chatToggle');
  const closeButton = document.querySelector('#chatClose');
  let session = null;
  let microphone = null;
  let player = null;
  let audioUnlockContext = null;
  let ending = false;
  let currentLanguage = 'en';

  const localized = (english, hindi) => currentLanguage === 'hi' ? hindi : english;

  const setStatus = (english, hindi = english) => {
    status.textContent = localized(english, hindi);
  };

  const addTranscript = (role, text) => {
    if (!text || typeof text !== 'string') return;
    const line = document.createElement('p');
    line.dataset.role = role;
    line.textContent = `${role === 'assistant' ? 'Sico' : 'You'}: ${text}`;
    transcript.append(line);
    transcript.scrollTop = transcript.scrollHeight;
  };

  const cleanup = (message) => {
    ending = true;
    if (microphone) microphone.stop();
    if (session) session.disconnect();
    if (player) player.dispose();
    if (audioUnlockContext && audioUnlockContext.state !== 'closed') {
      audioUnlockContext.close().catch(() => {});
    }
    session = null;
    microphone = null;
    player = null;
    audioUnlockContext = null;
    startButton.disabled = false;
    startButton.hidden = false;
    stopButton.disabled = false;
    stopButton.hidden = true;
    setStatus(message || 'Tap to start a voice session.', 'बात करने के लिए टैप करें।');
  };

  const requestToken = async () => {
    const response = await fetch('/api/deepgram-token', {
      method: 'POST',
      headers: { Accept: 'application/json' },
      cache: 'no-store'
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Sico could not start securely.');
    if (typeof result.access_token !== 'string' || !result.access_token) {
      throw new Error('Sico received an invalid access token.');
    }
    return result.access_token;
  };

  const start = async () => {
    if (session || startButton.disabled) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
      setStatus(
        'Live voice needs microphone access and a supported browser over HTTPS.',
        'लाइव आवाज़ के लिए HTTPS पर माइक्रोफ़ोन अनुमति और समर्थित ब्राउज़र ज़रूरी है।'
      );
      return;
    }

    ending = false;
    currentLanguage = 'en';
    startButton.disabled = true;
    stopButton.hidden = false;
    setStatus('Connecting securely to Sico…', 'Sico से सुरक्षित कनेक्शन जोड़ा जा रहा है…');
    let readyTimer;
    let readyResolve;
    let readyReject;
    const ready = new Promise((resolve, reject) => {
      readyResolve = resolve;
      readyReject = reject;
    });

    try {
      audioUnlockContext = new AudioContext();
      await audioUnlockContext.resume();
      player = new AgentPlayer({ sampleRate: 24000 });
      session = new AgentSession({
        auth: { tokenFactory: requestToken },
        url: 'https://api.in.deepgram.com',
        audio: {
          input: { encoding: 'linear16', sampleRate: 16000 },
          output: { encoding: 'linear16', sampleRate: 24000 }
        },
        reconnect: { enabled: false },
        tags: ['pidhauli', 'sico'],
        agent: {
          listen: {
            provider: {
              type: 'deepgram',
              version: 'v2',
              model: 'flux-general-multi',
              language_hints: ['en', 'hi']
            }
          },
          think: {
            provider: {
              type: 'google',
              model: 'gemini-2.5-flash',
              temperature: 0.4
            },
            prompt: 'You are Sico, a friendly voice farming assistant for the Pidhauli agricultural market website in Begusarai, Bihar, India. Match the user’s language on every turn: answer in Hindi when they speak Hindi, and in English when they speak English. Keep spoken answers natural and concise. Explain how to use the website and provide general farming information. Do not claim to see live weather, market prices, account details, or satellite analysis unless the user tells you that information. Treat prices as indicative. For pesticide, health, financial, or crop-loss decisions, state uncertainty and recommend qualified local advice. Never request passwords, API keys, or other secrets.'
          },
          speak: {
            provider: {
              type: 'deepgram',
              version: 'v2',
              model: 'flux-meena-en'
            }
          },
          greeting: 'Namaste! I’m Sico, your farming assistant. You can speak with me in English or Hindi.'
        }
      });

      session.on('settings-applied', () => readyResolve());
      session.on('error', (event) => {
        const detail = event?.description || event?.code;
        const failure = new Error(detail || 'Sico encountered a voice service error.');
        readyReject(failure);
        if (!ending) cleanup('Sico encountered a voice service error. Please try again.');
      });
      session.on('sdk-error', (error) => {
        if (ending) return;
        readyReject(error);
        cleanup('Sico could not connect. Check the service setup and try again.', 'Sico कनेक्ट नहीं हो सका। सेटअप जाँचकर फिर कोशिश करें।');
      });
      session.on('disconnected', (reason) => {
        if (!ending) cleanup('Sico disconnected. Tap to start again.', 'Sico डिस्कनेक्ट हो गया। फिर शुरू करने के लिए टैप करें।');
      });
      session.on('settings-applied', () => {
        if (!ending) setStatus('Sico is listening. Speak naturally in English or Hindi.', 'Sico सुन रहा है। हिंदी या अंग्रेज़ी में बोलें।');
      });
      session.on('conversation-text', (event) => {
        if (ending || !session) return;
        if (event.role === 'user') {
          currentLanguage = /[\u0900-\u097F]/.test(event.content) ? 'hi' : 'en';
          session.updateSpeak({
            provider: {
              type: 'deepgram',
              version: 'v2',
              model: currentLanguage === 'hi' ? 'flux-pallavi-hi' : 'flux-meena-en'
            }
          });
          setStatus('Sico is listening.', 'Sico सुन रहा है।');
        } else if (event.role === 'assistant') {
          setStatus('Sico is speaking…', 'Sico बोल रहा है…');
        }
        addTranscript(event.role, event.content);
      });
      session.on('agent-thinking', () => {
        if (!ending) setStatus('Sico is thinking…', 'Sico जवाब सोच रहा है…');
      });
      session.on('agent-started-speaking', () => {
        if (!ending) setStatus('Sico is speaking…', 'Sico बोल रहा है…');
      });
      session.on('agent-audio-done', () => {
        if (!ending) setStatus('Sico is listening.', 'Sico सुन रहा है।');
      });
      session.on('user-started-speaking', () => player?.interrupt());
      session.on('audio', (chunk) => player?.queue(chunk));

      readyTimer = window.setTimeout(
        () => readyReject(new Error('Sico took too long to prepare. Check your connection and try again.')),
        15000
      );
      await session.connect();
      await ready;
      window.clearTimeout(readyTimer);
      if (ending || !session) return;

      const activeMicrophone = new AgentMicrophone((audio) => session?.sendAudio(audio), {
        sampleRate: 16000,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true
      });
      microphone = activeMicrophone;
      await activeMicrophone.start();
      if (ending) {
        activeMicrophone.stop();
        return;
      }
      startButton.hidden = true;
      startButton.disabled = false;
      setStatus('Sico is listening. Speak naturally in English or Hindi.', 'Sico सुन रहा है। हिंदी या अंग्रेज़ी में बोलें।');
    } catch (error) {
      window.clearTimeout(readyTimer);
      cleanup(error.message || 'Sico could not start. Check microphone permission and try again.');
    }
  };

  startButton.addEventListener('click', start);
  stopButton.addEventListener('click', () => cleanup('Voice session ended.'));
  closeButton.addEventListener('click', () => cleanup('Tap to start a voice session.', 'बात करने के लिए टैप करें।'));
  toggle.addEventListener('click', () => {
    if (!panel.hidden) cleanup('Tap to start a voice session.', 'बात करने के लिए टैप करें।');
  }, true);
  window.addEventListener('pagehide', () => cleanup('Voice session ended.'));
})();
