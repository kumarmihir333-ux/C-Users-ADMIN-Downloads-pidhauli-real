(() => {
  const toggle = document.querySelector('#chatToggle');
  const panel = document.querySelector('#chatPanel');
  const close = document.querySelector('#chatClose');
  const form = document.querySelector('#chatForm');
  const input = document.querySelector('#chatInput');
  const send = document.querySelector('#chatSend');
  const messages = document.querySelector('#chatMessages');
  const turns = [];

  const addMessage = (text, role) => {
    const message = document.createElement('p');
    message.className = `chat-message ${role}`;
    message.textContent = text;
    messages.append(message);
    messages.scrollTop = messages.scrollHeight;
  };

  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) input.focus();
  };

  toggle.addEventListener('click', () => setOpen(panel.hidden));
  close.addEventListener('click', () => {
    setOpen(false);
    toggle.focus();
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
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
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ messages: conversation })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Pidhauli could not reply.');
      if (typeof result.reply !== 'string' || !result.reply.trim()) {
        throw new Error('Pidhauli returned an empty reply. Please try again.');
      }
      turns.push({ user: text, assistant: result.reply });
      addMessage(result.reply, 'assistant');
    } catch (error) {
      addMessage(error.message || 'Pidhauli could not reply. Please try again.', 'error');
    } finally {
      send.disabled = false;
      send.textContent = 'Send';
      input.focus();
    }
  });
})();
