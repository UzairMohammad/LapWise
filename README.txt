LAPWISE - Intelligent Laptop, Tablet & Accessories Advisor
============================================================

RUN (Windows):
  1. Open Command Prompt in this LapWise folder.
  2. pip install -r requirements.txt
  3. cd app
  4. python app.py
  5. Open http://127.0.0.1:5000/

Requirements: Flask and pandas only (see requirements.txt).

FEATURES
--------
1. Category selection - the home page first asks what the user is looking
   for: Laptops, Tablets, or Laptop Accessories (/explore).
2. Budget Finder, Smart Recommendations, Laptop Comparison, Market
   Analytics and laptop detail pages (dataset of ~520 laptops, PKR).
3. Price Estimator (/price-estimator) - the user selects specifications
   from 5 dropdown blocks (Processor, RAM, Storage, Graphics, Condition)
   and LapWise estimates the required budget from the most similar laptops
   in the dataset, with a price range, confidence level and the closest
   matching laptops. This is a dataset-based estimate, so no separate
   model training is needed.
4. LapWise AI assistant (chat button on every page) - see below.

LAPWISE AI ASSISTANT (GEMINI)
-----------------------------
The chatbot answers intelligently using Google's Gemini API (free tier),
grounded in the LapWise dataset so recommended products and prices always
come from the dataset. It understands English and Roman Urdu and remembers
the recent conversation.

To enable Gemini mode (one time, free):
  1. Go to https://aistudio.google.com/apikey and sign in with a Google
     account.
  2. Click "Create API key" and copy the key.
  3. In this LapWise folder, copy ".env.example", rename the copy to
     ".env", and paste your key like this:
         GEMINI_API_KEY=your_key_here
  4. Restart the app (python app.py). The chat header will now say
     "Powered by Gemini AI".

IMPORTANT: never share your .env file, never paste the key in chat or
commit it to GitHub (.gitignore already excludes it). The key stays on
your computer; only the server (app.py) uses it.

Without a key the assistant still works in "Dataset mode": it answers
common questions and recommends laptops/tablets/accessories from the
dataset using built-in rules. So the site never breaks.

TABLETS & ACCESSORIES DATA
--------------------------
Tablets and accessories live in:
    dataset/processed/tablets_accessories.csv
This is a starter catalogue (14 tablets, 20 accessories) with approximate
PKR market prices. No new model training is required for these categories:
the same dataset-driven approach as laptops is used. To add real listings,
just add rows to the CSV with the same columns:
    Product_ID, Category (Tablet/Accessory), Type, Brand, Model,
    Key_Specs, Price_PKR, Usage, Condition

PROJECT FILES
-------------
  app/app.py                 Flask routes + assistant + estimator logic
  templates/*.html           Pages (home, explore, budget finder,
                             recommendations, comparison, price estimator,
                             analytics, laptop details)
  static/style.css           All styling
  static/chat.js             LapWise AI chat widget
  dataset/processed/         Laptop datasets + tablets/accessories CSV
  models/best_price_model.pkl  Old saved model (no longer used by the app)
  .env.example               Template for the Gemini API key
  requirements.txt           flask, pandas

DEPLOY ON THE INTERNET (RENDER)
-------------------------------
1. Push this folder to a GitHub repository (never commit .env).
2. On render.com: New + -> Web Service -> connect the repository.
   render.yaml in this folder already contains the build/start
   commands (pip install + gunicorn).
3. In Render Environment settings add GEMINI_API_KEY with your
   free Google AI Studio key.
4. Deploy. Render gives a public URL like
   https://lapwise.onrender.com that opens on any phone.
Note: the free tier sleeps after inactivity, so the first open
can take 30-60 seconds.
