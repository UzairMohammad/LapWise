# LapWise Data Collector — Roman Urdu Guide

Ye chhota sa program (`update_data.py`) internet se taza laptop listings
laa kar LapWise ke dataset ko update karta hai, taake website par purani
prices ki jagah nayi prices dikhen. Website bilkul same rehti hai — sirf
data badalta hai.

## Data kahan se aata hai?

Sirf un websites se jinki ijazat (robots.txt / terms) hai:

1. **Mega.pk** — naye laptops (`mega.pk/laptop-price-pakistan/`,
   pehli asal run mein 181 mile, 170 sahi nikle).
2. **Shophive** — laptops
   (`shophive.com/laptops-computers/laptops`, takreeban 233 products,
   16 har page par, `?p=2` wali pagination). Sale walay card par do
   prices hoti hain; program kam wali (asal) price leta hai.

## Used laptops kahan se aate hain? (students ke budget ke liye)

Students ka asal budget 40 hazar se 1 lakh hota hai, aur naya laptop
1 lakh se neeche milta hi nahi. Is liye used laptops ki **asal
dukaanon** se data liya jata hai (11 Dec 2026 ko check kiya gaya —
dono ki robots.txt listing pages ki ijazat deti hai aur terms mein
scraping ki pabandi nahi):

3. **NN Laptops** (Hafeez Center, Lahore) — used laptops
   (`nnlaptops.com/shop/used-laptops`, **406 in stock**, 60 har page
   par, `?page=2` pagination; zyada se zyada 8 pages / 400 laptops).
   Specs title mein hote hain, masalan "HP 250 G9 | Core i3-1215U |
   16GB RAM | 256GB SSD — Rs 80,000". **Sold out** walay skip ho jate
   hain, sirf bikne walay rehte hain.
4. **ITStock** (Islamabad) — used laptops
   (`itstock.pk/product-category/used-laptops/`, takreeban **63
   products**, 16 har page par, `/page/2/` pagination; zyada se zyada
   6 pages). Masalan Dell Latitude 3300 (i5 8th gen, 8GB, 256GB SSD)
   Rs 65,000 ka. Out of stock walay skip ho jate hain.

In dono ka Condition "Used" aur Retailer dukaan ka naam hota hai, taake
website par saaf pata chale ke ye used hai aur kahan milega. Mega.pk
par used section hai hi nahi (Refurbished page par 0 products the), is
liye used stock inhi dukaanon se aata hai.

## Tablets aur accessories kahan se aate hain?

Wohi do websites, wohi polite tareeqa:

- **Mega.pk tablets** (`mega.pk/multimediatablets/`, takreeban 56 items) —
  card par specs ki bullets aur price PKR mein milti hai.
- **Shophive tablets** (`shophive.com/tablets`, takreeban 133 products) —
  is category mein tablet accessories (screen protector, pencil nibs
  waghera) bhi mile hue hain, program unhein naam dekh kar alag kar deta
  hai, sirf asal tablets rehte hain. Jin cards par price nahi, woh bhi
  chhor diye jate hain.
- **Mega.pk accessories** — sirf chuni hui subcategories, sahi URLs
  11 Dec 2026 ko verify kiye gaye: mouse (`mega.pk/mouse/`, 90),
  keyboard (`mega.pk/laptopkeyboard/`, 70), laptop bags
  (`mega.pk/laptopbag/`, 35), chargers (`mega.pk/laptopcharger/`, 60)
  aur headphones (`mega.pk/headphones/`, 76). Har subcategory se
  zyada se zyada 40 items. Pagination `/laptopkeyboard/2/` wali shakal
  farz ki gayi hai (baaki Mega listings jaisi); agli run par confirm
  ho jayegi.
- **Shophive accessories** (`laptop-accessories`, 923 products) — saare
  nahi lete, zyada se zyada 100 items, taake site par bojh na pare aur
  dataset saaf rahe.

Caps: kul tablets zyada se zyada 200 (`--max-tablets`), kul accessories
zyada se zyada 250 (`--max-accessories`). COMING SOON aur bina price
walay items skip ho jate hain.

## Paklap, Galaxy.pk, Daraz, OLX aur Techmen kyun nahi?

- **Paklap aur Galaxy.pk** ke aage Cloudflare ka bot-check laga hai, yani
  woh khud keh rahe hain ke program se data na lo. Hum woh check bypass
  nahi karte — ye ghalat bhi hai aur viva mein pakra bhi jayega.
- **Daraz aur OLX** ki terms mein saaf likha hai ke automated tareeqe
  se (spiders, robots, crawlers, data mining tools) data lena mana hai.
  Is liye wahan se used laptop nahi le sakte, chahe wahan bohat hain —
  is ke bajaye NN Laptops aur ITStock jaisi asal dukaanon se lete hain
  jahan ijazat hai. Ye baat viva mein saaf kehni hai.
- **Techmen** (Hafeez Centre) ke aage Cloudflare ka block page hai
  (11 Dec 2026 ko check kiya), is liye woh bhi nahi liya.
- **Mohit Computers** (Saddar, Karachi) ki catalogue JavaScript se
  banti hai, plain HTML mein cards aate hi nahi, is liye filhaal skip
  hai — sirf 14 used laptops the wahan.

## Program polite (shareef) tareeqe se chalta hai

- Har request ke darmiyan **kam az kam 2 second** ka waqfa hai, is se kam
  ho hi nahi sakta.
- Program apna naam (User-Agent) bata kar jata hai, chhupta nahi.
- Agar koi site 403 ya 429 error de (yani "ruk jao"), to program us site
  ko wahin chhor deta hai, zor nahi lagata.
- Pages ki had hai (`--max-pages`), poori website nahi khangalta.
- Agar kisi source se **0 listings** aayen to program saaf WARNING
  likhta hai ke konsi source aur konsa URL khaali raha, taake khamoshi
  se data ghayab na ho. Baaki sources chalte rehte hain, poori run
  fail nahi hoti.

## Khud chalana ho to

Pehle collector ki libraries install karo (website wali
`requirements.txt` ko haath mat lagao):

```
pip install -r collector/requirements.txt
```

Phir project ke main folder se:

```
# Sirf test — data laa kar dikhayega, kuch save nahi karega
python collector/update_data.py --dry-run --limit 20

# Asal update — naya data save ho jayega
python collector/update_data.py
```

Kaam ke options:

- `--limit 20` — sirf 20 laptops laao (testing ke liye)
- `--max-pages 3` — har site se zyada se zyada 3 pages
- `--months 3` — kitne mahino baad dobara update ho (default 3)
- `--if-due` — agar data abhi naya hai to kuch mat karo, chup chaap band
  ho jao
- `--max-tablets 200` / `--max-accessories 250` — tablets/accessories ki had
- `--skip-products` — sirf laptops update karo, tablets/accessories nahi

## Har 3 mahine baad khud update kaise hoga?

Asal collection **GitHub Actions** par chalti hai
(`.github/workflows/update-data.yml`), kyunke PythonAnywhere free
account se Mega.pk / Shophive tak access band hai. Workflow har mahine
ki 5 tareekh ko check karti hai aur ye command chalati hai:

```
python collector/update_data.py --if-due --months 3
```

Phir hoga ye: check har mahine chalega, lekin `--if-due` ki wajah se program
pehle `data_meta.json` mein dekhega ke aakhri update kab hua tha. Agar
3 mahine nahi hue, to woh foran band ho jayega — koi scraping nahi hogi.
Jis din 3 mahine pure honge, us din asal collection chalegi aur data
update ho jayega. Yani scraping zyada se zyada har 3 mahine mein ek dafa.

- Ek note: PythonAnywhere free account se Mega.pk / Shophive tak
  access band hai (11 Dec 2026 ko test mein proxy ne har request rok
  di). Is liye asal collection **GitHub Actions** par chalti hai
  (`.github/workflows/update-data.yml`): woh har mahine check karke,
  3 mahine pure hon to, naya data repository mein save kar deti hai.
  Phir website par `git pull` + Reload se naya data live ho jata hai.

## Data kahan save hota hai? Purana data kharab to nahi hoga?

- Naya data `dataset/processed/lapwise_live.csv` mein jata hai, bilkul
  wohi columns jo purane dataset ke hain.
- Saath mein `dataset/processed/data_meta.json` banta hai jis mein
  **last updated ki tareekh**, sources aur counts hote hain. Website par
  "Data last updated: [tareekh]" yehi file parh kar dikhaya jayega.
- **Validation:** naya data tabhi save hota hai jab kam az kam **50 sahi
  laptops** milen jin ki price, RAM aur storage teeno mojood hon. Agar
  kam milen ya sites band hon, to program error de kar band ho jata hai
  aur **purana data bilkul mehfooz rehta hai**.
- Save karne se pehle purani live file ka timestamp wala backup bhi ban
  jata hai, aur file pehle temporary naam se likh kar phir rename hoti
  hai — aadhi file kabhi nahi banti.
- Tablets/accessories ka naya data
  `dataset/processed/tablets_accessories_live.csv` mein jata hai, bilkul
  wohi columns jo starter catalogue ke hain. **Validation:** kam az kam
  **30 sahi items** jin mein **10 tablets** lazmi hon, tabhi save hota
  hai; warna purana starter catalogue hi chalta rehta hai aur program
  error de kar band ho jata hai — laptops ka data bhi us run mein save
  nahi hota, taake aadha update kabhi na ho.
- `data_meta.json` mein ab laptops ke saath tablets aur accessories ke
  counts bhi hote hain, aur last updated ki tareekh wohi ek hai.

## Website naye data par kab switch hogi?

App is tarah set hai ke woh pehle live files dekhti hai:
`lapwise_live.csv` (kam az kam 50 laptops hon to) aur
`tablets_accessories_live.csv` (kam az kam 30 items hon to). Agar live
file na ho ya chhoti ho, to purana dataset / starter catalogue hi use
hota hai. Is tarah ghalat ya aadha data kabhi website par nahi jata,
aur "Data last updated" wali line `data_meta.json` se aati hai.

## Tests

Parser tests offline chalte hain, koi website nahi khulti:

```
cd collector
python -m unittest discover -s tests -v
```
