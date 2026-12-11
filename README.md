# 💻 LapWise — Intelligent Laptop, Tablet & Accessories Advisor

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Flask](https://img.shields.io/badge/Flask-Web%20App-black)
![Pandas](https://img.shields.io/badge/Pandas-Data%20Analysis-150458)
![Gemini AI](https://img.shields.io/badge/Gemini-AI%20Assistant-8E75B2)
![Dataset](https://img.shields.io/badge/Dataset-711%20Laptops-success)

LapWise helps users in Pakistan choose the right laptop, tablet or accessory
for their budget and use case. It combines real listings collected from Pakistani retailers
(711 laptops — new and used — plus tablets and accessories, refreshed
every 3 months) with smart recommendations, a
specification-based price estimator, side-by-side comparison, market analytics
and an AI assistant powered by Google Gemini.

**🌐 Live Demo:** [https://uzairmuhammad.pythonanywhere.com](https://uzairmuhammad.pythonanywhere.com)

## ✨ Features

- **Category selection** — start by choosing Laptops, Tablets or Laptop Accessories
- **Budget Finder** — laptops within your budget, with provider and stock status
- **Smart Recommendations** — by use case: programming, gaming, AI/ML, video
  editing and office work, ranked by a Value Score (performance + affordability)
- **Price Estimator** — pick 5 specifications from dropdowns (processor, RAM,
  storage, graphics, condition) and get an estimated budget with a price range
  and confidence level, calculated from similar laptops in the dataset
- **Laptop Comparison** — compare 2–3 laptops side by side
- **Market Analytics** — brand and RAM-wise price statistics
- **Provider information** — every laptop shows where it is available
  (Mega.pk, Shophive, NN Laptops for used) with condition, price and a
  Visit Store link
- **Natural budget input** — type `50k`, `1.5 lakh` or `50000`; used laptops
  for student budgets start around PKR 20,000
- **LapWise AI Assistant** — a cute animated robot chatbot that greets you,
  understands English and Roman Urdu, remembers the conversation, and
  recommends products grounded in the dataset. It works with the Gemini API
  and falls back to an offline dataset assistant when no API key is set
- **Animated, responsive UI** — scroll-reveal cards, hover effects, a floating
  robot avatar and a mobile-friendly layout

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask |
| Data | Pandas, CSV datasets |
| Frontend | HTML (Jinja templates), CSS, JavaScript |
| AI | Google Gemini API (`gemini-2.5-flash`) with offline fallback |
| Deployment | PythonAnywhere (live), Microsoft Store (PWA package, in certification) |

## 📊 Dataset

- **711 laptops** collected from real retailer listings: 327 new
  (Mega.pk + Shophive) and 384 used (NN Laptops), plus 149 tablets and
  233 accessories (as of 2026-12-11; median laptop price PKR 189,999)
- A scheduled collector (`collector/update_data.py`, run by GitHub Actions)
  re-collects listings every 3 months; the site footer shows the
  last-updated date. See `collector/README.md`.
- The original 520-laptop dataset (85 verified + 435 market-calibrated
  records) is kept in the repo as the fallback dataset.

## 🚀 Run Locally

```bash
pip install -r requirements.txt
cd app
python app.py
```

Then open http://127.0.0.1:5000/ in your browser.

### Enable the Gemini AI assistant (optional, free)

1. Get a free API key from [Google AI Studio](https://aistudio.google.com/apikey)
2. Copy `.env.example`, rename the copy to `.env`
3. Put your key in it: `GEMINI_API_KEY=your_key_here`
4. Restart the app — the chat header will say "Powered by Gemini AI"

Without a key, the assistant still works in offline dataset mode.
Never commit your `.env` file or share your API key.

## 🌐 Deployment

Live at [uzairmuhammad.pythonanywhere.com](https://uzairmuhammad.pythonanywhere.com).
LapWise is also an installable PWA and has been submitted to the
Microsoft Store (in certification). `render.yaml` is included for
Render-style deployments.

## 📁 Project Structure

```
LapWise/
├── app/
│   └── app.py              # Flask routes, recommendation & estimator logic, AI assistant
├── templates/              # Jinja HTML pages
├── static/
│   ├── style.css           # Theme, animations, responsive layout
│   ├── chat.js             # AI chat widget
│   └── animations.js       # Scroll reveal, hero glow, card tilt
├── dataset/processed/      # Laptop + tablets/accessories CSV datasets
├── render.yaml             # Render deployment config
├── requirements.txt
└── .env.example            # Template for the Gemini API key
```

## 🔮 Future Improvements

- User accounts with saved favourites and price alerts
- More tablets and accessories with verified listings

---

Built with ❤️ by **Uzair** as a university project.
