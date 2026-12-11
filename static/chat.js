// LapWise AI chat widget.
// Sends the message plus recent conversation history to /assistant, which
// answers with Gemini (if an API key is configured) or the offline
// dataset assistant. Product cards returned by the server are rendered
// under the reply.
(() => {
  const panel = document.getElementById('lapwise-chat-panel');
  const toggle = document.getElementById('lapwise-chat-toggle');
  const closeBtn = document.getElementById('lapwise-chat-close');
  const form = document.getElementById('lapwise-chat-form');
  const input = document.getElementById('lapwise-chat-input');
  const messages = document.getElementById('lapwise-chat-messages');
  const modeLabel = document.getElementById('lapwise-chat-mode');
  if (!panel || !form) return;

  const history = [];

  // Put the same cute robot avatar in the chat header.
  const header = panel.querySelector('header');
  const toggleAvatar = toggle.querySelector('.robot-avatar');
  if (header && toggleAvatar && !header.querySelector('.chat-avatar')) {
    const avatarWrap = document.createElement('div');
    avatarWrap.className = 'chat-avatar';
    avatarWrap.append(toggleAvatar.cloneNode(true));
    header.prepend(avatarWrap);
  }

  let greeted = false;
  toggle.onclick = () => {
    panel.classList.toggle('open');
    if (panel.classList.contains('open')) {
      input.focus();
      if (!greeted) {
        greeted = true;
        const typing = addMessage('Thinking', 'bot-msg typing');
        setTimeout(() => {
          typing.classList.remove('typing');
          typing.textContent =
            'Yes, I am fine and ready to help you 😊\n' +
            'Which laptop are you looking for? Aap apna budget aur use bata ' +
            "dein — jaise 'study ke liye 80k tak' ya 'gaming laptop under " +
            "2 lakh'. Main best options ke saath ye bhi bata dunga ke woh " +
            'kis provider (store) ke paas available hain. Budget 50k ya 1.5 lakh likhna bhi chalega, aur used laptop chahiye to bas "used laptop 50k" keh dein.';
          showChips();
          messages.scrollTop = messages.scrollHeight;
        }, 850);
      }
    }
  };

  // Quick-reply chips so users can start with one tap.
  const chipsBox = document.createElement('div');
  chipsBox.id = 'lapwise-chat-chips';
  function showChips() {
    if (chipsBox.childElementCount) return;
    [
      ['🎓 Study laptop under 80k', 'I need a laptop for study under 80k'],
      ['♻️ Used laptop 50k', 'Used laptop under 50k for study'],
      ['🎮 Gaming laptop', 'Gaming laptop under 3 lakh'],
      ['💻 Programming laptop', 'Programming laptop under 1.5 lakh'],
      ['📱 Tablet for drawing', 'Tablet for drawing under 1 lakh'],
      ['🏪 Provider ke paas available?', 'Ye laptops kis provider ke paas available hain?'],
    ].forEach(([label, message]) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'chat-chip';
      chip.textContent = label;
      chip.onclick = () => {
        input.value = message;
        form.requestSubmit();
      };
      chipsBox.append(chip);
    });
    form.before(chipsBox);
  }
  closeBtn.onclick = () => panel.classList.remove('open');

  function addMessage(text, className) {
    const bubble = document.createElement('div');
    bubble.className = className;
    bubble.textContent = text;
    messages.append(bubble);
    messages.scrollTop = messages.scrollHeight;
    return bubble;
  }

  function addProductCard(item) {
    const card = document.createElement('div');
    card.className = 'ai-result';
    const title = document.createElement('strong');
    title.textContent = item.name;
    card.append(title);
    if (item.specs) {
      const specs = document.createElement('p');
      specs.textContent = item.specs;
      card.append(specs);
    }
    const price = document.createElement('p');
    price.textContent = 'PKR ' + Number(item.price).toLocaleString() +
      (item.score !== null && item.score !== undefined ? ' · Value ' + item.score + '/100' : '');
    card.append(price);
    if (item.condition) {
      const cond = document.createElement('p');
      cond.textContent = 'Condition: ' + item.condition;
      card.append(cond);
    }
    if (item.retailer) {
      const retailer = document.createElement('p');
      retailer.textContent = '🏪 Available at: ' + item.retailer +
        (item.availability ? ' · ' + item.availability : '');
      card.append(retailer);
    }
    if (item.url) {
      const link = document.createElement('a');
      link.href = item.url;
      link.textContent = 'Explore on LapWise';
      card.append(link);
    }
    if (item.product_url) {
      const store = document.createElement('a');
      store.href = item.product_url;
      store.target = '_blank';
      store.rel = 'noopener';
      store.textContent = 'Visit Store';
      card.append(document.createTextNode(' · '), store);
    }
    if (item.google) {
      const google = document.createElement('a');
      google.href = item.google;
      google.target = '_blank';
      google.rel = 'noopener';
      google.textContent = 'Google search';
      card.append(document.createTextNode(' · '), google);
    }
    messages.append(card);
  }

  form.onsubmit = async (event) => {
    event.preventDefault();
    const value = input.value.trim();
    if (!value) return;
    addMessage(value, 'user-msg');
    input.value = '';
    chipsBox.remove();
    const waiting = addMessage('Thinking', 'bot-msg typing');
    try {
      const data = new FormData();
      data.append('message', value);
      data.append('history', JSON.stringify(history.slice(-8)));
      const response = await fetch('/assistant', { method: 'POST', body: data });
      const result = await response.json();
      waiting.classList.remove('typing');
      waiting.textContent = result.reply || 'Sorry, I could not answer that. Please try again.';
      history.push({ role: 'user', text: value });
      history.push({ role: 'model', text: waiting.textContent });
      if (modeLabel) {
        modeLabel.textContent = result.mode === 'gemini'
          ? 'Powered by Gemini AI'
          : 'Dataset mode · add a Gemini key for AI replies';
      }
      (result.products || result.laptops || []).forEach(addProductCard);
    } catch (error) {
      waiting.classList.remove('typing');
      waiting.textContent = 'Assistant unavailable. Please try again.';
    }
    messages.scrollTop = messages.scrollHeight;
  };
})();
