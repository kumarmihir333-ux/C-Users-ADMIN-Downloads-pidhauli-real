const menuToggle = document.querySelector('.menu-toggle');
const primaryNav = document.querySelector('.primary-nav');

menuToggle.addEventListener('click', () => {
  const isOpen = menuToggle.getAttribute('aria-expanded') === 'true';
  menuToggle.setAttribute('aria-expanded', String(!isOpen));
  menuToggle.setAttribute('aria-label', isOpen ? 'Open navigation' : 'Close navigation');
  primaryNav.classList.toggle('is-open', !isOpen);
});

primaryNav.addEventListener('click', (event) => {
  if (event.target.closest('a')) {
    menuToggle.setAttribute('aria-expanded', 'false');
    menuToggle.setAttribute('aria-label', 'Open navigation');
    primaryNav.classList.remove('is-open');
  }
});

const plotSearch = document.querySelector('#plot-search');
const plotType = document.querySelector('#plot-type');
const plotArea = document.querySelector('#plot-area');
const listingCards = [...document.querySelectorAll('.listing-card')];
const listingEmpty = document.querySelector('#listing-empty');

plotSearch.addEventListener('submit', (event) => {
  event.preventDefault();
  const selectedType = plotType.value;
  const selectedArea = plotArea.value;
  let visibleCount = 0;

  listingCards.forEach((card) => {
    const matchesType = selectedType === 'all' || card.dataset.type === selectedType;
    const matchesArea = selectedArea === 'all' || card.dataset.area === selectedArea;
    card.hidden = !matchesType || !matchesArea;
    if (!card.hidden) visibleCount += 1;
  });

  listingEmpty.hidden = visibleCount > 0;
  document.querySelector('#plots').scrollIntoView({ behavior: 'smooth' });
});

const amountInput = document.querySelector('#investment-amount');
const yearsInput = document.querySelector('#investment-years');
const rateInput = document.querySelector('#growth-rate');

function formatLakh(amount) {
  return `₹${Number.isInteger(amount) ? amount : amount.toFixed(1)} lakh`;
}

function updateCalculator() {
  const amount = Number(amountInput.value);
  const years = Number(yearsInput.value);
  const rate = Number(rateInput.value);
  const futureValue = amount * (1 + rate / 100) ** years;

  document.querySelector('#amount-value').textContent = formatLakh(amount);
  document.querySelector('#years-value').textContent = years;
  document.querySelector('#rate-value').textContent = rate;
  document.querySelector('#future-value').innerHTML = `${formatLakh(futureValue).replace(' lakh', '')} <small>lakh</small>`;
  document.querySelector('#starting-value').textContent = formatLakh(amount);
  document.querySelector('#result-rate').textContent = `${rate}% / year`;
  document.querySelector('#result-years').textContent = `${years} ${years === 1 ? 'year' : 'years'}`;
}

[amountInput, yearsInput, rateInput].forEach((input) => input.addEventListener('input', updateCalculator));
updateCalculator();

document.querySelector('#contact-form').addEventListener('submit', (event) => {
  if (window.location.protocol === 'file:') {
    event.preventDefault();
    document.querySelector('#form-message').textContent =
      'Deploy this site to Netlify to receive inquiries. Your details were not sent.';
  }
});
